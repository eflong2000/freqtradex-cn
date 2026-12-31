#!/usr/bin/env python
"""天勤 DataDownloader CSV → freqtrade feather 转换层（freqtradex-cn）

输入：小尼 12-26 天勤数据（Harness/quant_research/l2_liquidation_20261226/data/raw/{SYM}_{tf}.csv）
  列：datetime(北京时间, tz-naive), datetime_nano, {KQ.m@XXX.sym}.open/high/low/close, volume, open_oi, close_oi
输出：freqtrade 数据目录 {dst}/{SYM}_USDT_USDT-{tf}-futures.feather（**--dst 必须指向 config exchange 对应目录，
  本仓 config_futures_cn 的 exchange=binanceusdm ⇒ dst=user_data/data/binanceusdm/futures，勿写 binance/futures**）
  列：date(ms, UTC) / open / high / low / close / volume（freqtrade 标准 6 列）
  附加：{SYM}_USDT_USDT-{tf}-open_interest.feather（open_oi/close_oi 独立落盘，不混入标准格式）

铁律（口径先写死，不回调）：
  - 时区：天勤 datetime = 北京时间 naive → 减 8h → UTC。夜盘 21:00 北京 = 13:00 UTC 同日；
    夜盘 02:30 北京 = 前一日 18:30 UTC（K 线序列仍按时间升序，freqtrade 不关心自然日归属）
  - 价格：raw as returned，不做复权、不做换月处理（换月口径在 Phase 2.2 单独写死）
  - volume：天勤 bar 成交量（手）原值直传；OI 进附加文件不混入
  - pair 命名：{SYM}/USDT:USDT（**USDT=CNY 语义占位**——回测引擎伪装 binance 交易所，金额单位失真；
    Phase 3.2 成本模型用合约乘数/price_tick 还原真实 CNY 口径），文件名 {SYM}_USDT_USDT-{tf}-futures.feather

用法：
  python scripts/tqsdk_to_freqtrade.py --src <csv目录> --dst <freqtrade数据目录> --tf 5m [--symbols AU AG JM ...]
  缺省 symbols = 全部 10 品种（au/ag/jm/sc/m/ma/ta/rb/sa/ru）
"""
import argparse
import re
import sys
from pathlib import Path

import pandas as pd

# 品种：文件前缀 → 标准简码（与 symbol_info_10.csv 对齐）
DEFAULT_SYMBOLS = ["AU", "AG", "JM", "SC", "M", "MA", "TA", "RB", "SA", "RU"]

# 国内品种 → Binance USD-M 真实永续 pair 伪装映射（引擎 pair 校验强制 pair in markets，无官方绕过口）
# 文件名用伪装名（BTC_USDT_USDT 等），内容=对应国内品种数据；真名对照见 docs/pair_mask.md
CN_MASK_MAP = {
    "AU": "BTC_USDT_USDT",
    "AG": "ETH_USDT_USDT",
    "JM": "SOL_USDT_USDT",
    "SC": "BNB_USDT_USDT",
    "M": "XRP_USDT_USDT",
    "MA": "DOGE_USDT_USDT",
    "TA": "ADA_USDT_USDT",
    "RB": "AVAX_USDT_USDT",
    "SA": "LINK_USDT_USDT",
    "RU": "LTC_USDT_USDT",
}

# 天勤列名模式：{cont}.{field}，field ∈ open/high/low/close/volume/open_oi/close_oi
_FIELD_PAT = re.compile(r"^(?P<cont>KQ\.m@.+?)\.(?P<field>open|high|low|close|volume|open_oi|close_oi)$")


def parse_frame(csv_path: Path) -> tuple[str, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """读单个天勤 CSV，返回 (symbol, 标准6列frame, OI frame, 源OHLCV列)。"""
    df = pd.read_csv(csv_path)
    # 解析品种列（取第一列 KQ.m@ 开头的列名提取 symbol）
    cont_cols = [c for c in df.columns if c.startswith("KQ.m@")]
    if not cont_cols:
        raise ValueError(f"{csv_path}: 无 KQ.m@ 列，格式不符")
    cont = _FIELD_PAT.match(cont_cols[0]).group("cont")
    # 主连代码 → symbol：KQ.m@SHFE.ag → AG；KQ.m@CZCE.MA → MA；KQ.m@DCE.jm → JM；KQ.m@INE.sc → SC
    m = re.match(r"KQ\.m@[A-Z]+\.(?P<sym>.+)", cont)
    if not m:
        raise ValueError(f"{csv_path}: 主连代码 {cont} 无法解析 symbol")
    sym = m.group("sym").upper()

    # 时间：北京时间 naive → UTC（tz-aware，与 freqtrade feather 标准一致）
    dt_utc = (pd.to_datetime(df["datetime"]) - pd.Timedelta(hours=8)).dt.tz_localize("UTC")

    src_ohlcv = pd.DataFrame({
        "open": df[f"{cont}.open"].astype("float64"),
        "high": df[f"{cont}.high"].astype("float64"),
        "low": df[f"{cont}.low"].astype("float64"),
        "close": df[f"{cont}.close"].astype("float64"),
        "volume": df[f"{cont}.volume"].astype("float64"),
    })
    std = pd.DataFrame({"date": dt_utc, **{c: src_ohlcv[c] for c in ("open", "high", "low", "close", "volume")}})
    oi = pd.DataFrame({
        "date": dt_utc,
        "open_oi": df[f"{cont}.open_oi"],
        "close_oi": df[f"{cont}.close_oi"],
    })
    return sym, std, oi, src_ohlcv


def qc_frame(sym: str, tf: str, std: pd.DataFrame, src_ohlcv: pd.DataFrame) -> None:
    """QC：行数一致 + date 升序 + 无 NaN + OHLC 合法 + **值级全量比对**（与源 CSV 逐位相等，防未来加复权/换月时值错位）。"""
    assert len(std) == len(src_ohlcv), f"{sym} {tf}: 行数 {len(std)} != 源 {len(src_ohlcv)}"
    assert std["date"].is_monotonic_increasing, f"{sym} {tf}: date 非升序"
    assert not std[["open", "high", "low", "close", "volume"]].isna().any().any(), f"{sym} {tf}: 存在 NaN"
    assert (std["low"] <= std["high"]).all(), f"{sym} {tf}: low>high 非法"
    assert (std["low"] <= std["open"]).all() and (std["open"] <= std["high"]).all(), f"{sym} {tf}: open 出界"
    assert (std["low"] <= std["close"]).all() and (std["close"] <= std["high"]).all(), f"{sym} {tf}: close 出界"
    for col in ("open", "high", "low", "close", "volume"):
        assert std[col].equals(src_ohlcv[col]), f"{sym} {tf}: {col} 值级比对不一致"
    print(f"[QC OK] {sym} {tf}: {len(std)} 行 · 值级逐位一致 · {std['date'].min()} → {std['date'].max()} (UTC)")


def apply_roll_exclusion(sym: str, std: pd.DataFrame, roll_csv: Path, zone_half: int | None = None, tf: str = "5m") -> tuple[pd.DataFrame, list]:
    """换月剔除窗口（龙哥 12-27 裁死：剔除换月窗口，不前复权）。

    窗口缺省 = roll_records 自带 zone [zone_start_dt, zone_end_dt]（北京时间，转 UTC 闭区间剔除）。
    zone_half=N 敏感性模式：
      tf=5m：索引相对（boundary_index_5m 前后各 N 根连续 bar）——对齐小尼 roll_records 口径；
             绝对时间不可用（boundary 前常是休市空档，会漏行）
      tf=60m：绝对时间区间（boundary_dt−N×5min ~ boundary_dt+(N−1)×5min，−8h 转 UTC）时间戳匹配
   双源判定（roll_records 自身口径）：官方 KQ.m@ 切换日 ∪ daily close_oi 反超(ratio>1.4 或 <1/1.4)。
    返回 (剔除后frame, 剔除记录列表)。"""
    rolls = pd.read_csv(roll_csv, encoding="utf-8-sig")
    rolls = rolls[rolls["product"] == sym.lower()]
    mask = pd.Series(False, index=std.index)
    records = []
    for _, r in rolls.iterrows():
        if zone_half is not None and tf == "5m":
            # 索引相对（对齐小尼 roll_records 口径）：boundary 前后各 N 根连续 bar。
            # 12-31 修复（龙哥裁）：起点收缩到 boundary（不往前剔）——boundary 前
            # N 根跨休市会误伤换月前一日正常 bar（同 else 分支修复）。
            bi = int(r["boundary_index_5m"])
            lo = max(0, bi)
            hi = min(len(std) - 1, bi + zone_half - 1)
            hit = pd.Series(False, index=std.index)
            hit.iloc[lo:hi + 1] = True
            zs, ze = str(std["date"].iloc[lo]), str(std["date"].iloc[hi])
        else:
            if zone_half is not None and tf == "60m":
                # 60m：boundary 绝对时间区间（boundary_dt 是北京时间 naive）
                b = pd.Timestamp(str(r["boundary_dt"])) - pd.Timedelta(hours=8)
                zs = b - pd.Timedelta(minutes=5 * zone_half)
                ze = b + pd.Timedelta(minutes=5 * (zone_half - 1))
            else:
                zs = pd.Timestamp(str(r["zone_start_dt"])) - pd.Timedelta(hours=8)
                ze = pd.Timestamp(str(r["zone_end_dt"])) - pd.Timedelta(hours=8)
                # 12-31 修复（龙哥裁）：zone 起点不得早于 boundary_dt——roll_records
                # 的 zone 是「boundary 前 N 根连续 bar」，会跨休市误伤换月前一日
                # 正常交易 bar（SC 2025-02-17 血例：14:00-14:55 日盘尾被剔 → 24 根
                # 人为缺口，止损延迟 1h 成交）。boundary 之前的旧合约数据本身连续
                # 无污染，收缩到 boundary 只剔除切换后新合约首段（防跨合约平仓污染）。
                b = pd.Timestamp(str(r["boundary_dt"])) - pd.Timedelta(hours=8)
                if b > zs:
                    zs = b
            zs, ze = zs.tz_localize("UTC"), ze.tz_localize("UTC")
            hit = (std["date"] >= zs) & (std["date"] <= ze)
            zs, ze = str(zs), str(ze)
        mask |= hit
        records.append({"roll_date": str(r["roll_date"]), "zone_utc": [str(zs), str(ze)],
                        "n_excluded": int(hit.sum()),
                        "old_contract": str(r.get("old_contract", "")),
                        "new_contract": str(r.get("new_contract", ""))})
    return std[~mask], records


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True, help="天勤 CSV 目录")
    ap.add_argument("--dst", required=True, help="freqtrade 数据目录（须与 config exchange 对应：本仓=user_data/data/binanceusdm/futures）")
    ap.add_argument("--tf", default="5m", help="周期 5m/1m/60m")
    ap.add_argument("--symbols", nargs="+", default=None, help="品种列表（缺省=10 品种）")
    ap.add_argument("--roll-records", default=None, help="换月剔除 roll_records.csv（缺省=不剔除，raw 全量）")
    ap.add_argument("--roll-zone-half", type=int, default=None, help="换月窗口半宽N根5m：zone=[boundary-N×5min, boundary+(N-1)×5min]（敏感性 12/24/36；缺省=用 roll_records 自带 zone）")
    args = ap.parse_args()

    src_dir = Path(args.src)
    dst_dir = Path(args.dst)
    dst_dir.mkdir(parents=True, exist_ok=True)
    symbols = args.symbols or DEFAULT_SYMBOLS

    done, failed = [], []
    manifest_all = {}
    # freqtrade timeframe 文件名映射：60m→1h（freqtrade 内部 60m=1h 但文件名按传入字符串）
    tf_file = {"60m": "1h"}.get(args.tf, args.tf)
    for sym in symbols:
        src_file = src_dir / f"{sym}_{args.tf}.csv"
        if not src_file.exists():
            failed.append((sym, "源文件不存在"))
            continue
        try:
            sym_parsed, std, oi, src_ohlcv = parse_frame(src_file)
            qc_frame(sym, args.tf, std, src_ohlcv)
            excl_records = []
            if args.roll_records:
                std, excl_records = apply_roll_exclusion(sym, std, Path(args.roll_records),
                                                         args.roll_zone_half, tf=args.tf)
                oi = oi.loc[std.index]
                print(f"[换月剔除] {sym} {args.tf}: 剔除 {len(src_ohlcv) - len(std)} 行 / {len(excl_records)} 个窗口")
            pair = f"{CN_MASK_MAP[sym]}-{tf_file}"
            std.to_feather(dst_dir / f"{pair}-futures.feather")
            oi.to_feather(dst_dir / f"{pair}-open_interest.feather")
            done.append(sym)
            if excl_records:
                manifest_all[sym] = excl_records
        except Exception as e:  # noqa: BLE001 转换失败逐品种报，不中断
            failed.append((sym, str(e)))
    print(f"[DONE] 转换完成 {len(done)}/{len(symbols)}: {done}")
    if manifest_all:
        import json as _json
        mf = dst_dir / f"roll_exclusion_manifest_{args.tf}.json"
        mf.write_text(_json.dumps({
            "schema": "roll_exclusion_manifest/v1",
            "tf": args.tf,
            "rule": "zone=[roll_records.zone_start_dt, zone_end_dt] 北京时间-8h→UTC 闭区间剔除；双源=官方切换∪OI反超(ratio>1.4或<1/1.4)",
            "roll_records_source": str(args.roll_records),
            "per_symbol": manifest_all,
        }, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        print(f"[MANIFEST] {mf}")
    if failed:
        print(f"[FAIL] {failed}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

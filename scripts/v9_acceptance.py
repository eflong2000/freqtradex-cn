# -*- coding: utf-8 -*-
"""v9 五臂验收总脚本（可复跑，口径单一源——小尼第 20 轮 P2 补齐）

对 user_data/backtest_results 下的 v9 臂 zip + v8c 基线 zip 逐臂计算：
  - CN 折算：毛利/费用/净利（复刻 cn_cost_restate 口径，per-trade compute_cn_cost）
  - realized 回撤（原始口径，逐笔已平仓 net 累积）
  - 单笔风险 max（首张止损单口径：|open−first_sl|×amount / 原始权益，sidecar 绑定）
  - Calmar = 年化（净利/2年/100万）/ realized 回撤
  - gap 亏损占比：exit_reason∈{stop_loss,trailing_stop_loss} 且实际出场价越过
    首损 >2 tick 的笔（CN 净亏）/ 全部亏损笔 CN 净亏合计
  - 主动止盈/被动止损拆分（engine profit_abs + CN 双口径）

sidecar 绑定：按 mtime 与 zip 对齐（多 run 残留时 fail-closed，不得跨 run 污染）。
缺失 zip（如 arma 初跑已删）显式标注，不静默跳过。

运行：.venv/Scripts/python.exe scripts/v9_acceptance.py
"""
import sys
import json
import zipfile
import glob
import os
from pathlib import Path
from collections import OrderedDict

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "user_data" / "strategies"))

from cn_cost import compute_cn_cost, get_price_tick  # noqa: E402

PAIR_OF = {"AU": "BTC/USDT:USDT", "AG": "ETH/USDT:USDT", "JM": "SOL/USDT:USDT",
           "SC": "BNB/USDT:USDT", "M": "XRP/USDT:USDT", "MA": "DOGE/USDT:USDT",
           "TA": "ADA/USDT:USDT", "RB": "AVAX/USDT:USDT", "SA": "LINK/USDT:USDT",
           "RU": "LTC/USDT:USDT"}
SYM_OF = {v: k for k, v in PAIR_OF.items()}


def _load_specs():
    with open(ROOT / "user_data" / "configs" / "cn_futures_specs.json",
              encoding="utf-8") as f:
        return json.load(f)["specs"]


def _mult_of(sym: str) -> float:
    return float(_load_specs()[sym]["multiplier"])

ORIGINAL_EQUITY = 1000000.0
ACTIVE_TP = {"bi_sell_tp", "cov_1", "cov_1p", "seg_cover", "seg_sell"}
SL_REASONS = ("stop_loss", "trailing_stop_loss")
RESULTS = ROOT / "user_data" / "backtest_results"

# 臂 → zip 名模式（跑批产物）；旧 arma 初跑 zip 已删（实现偏离产物，数字见小尼
# 第 20 轮回执），修复版 zip 由 fix 跑批生成，两者都按 glob 自动发现
ARM_PATTERNS = OrderedDict([
    ("v8c", "combo_1m_v8c-*.zip"),
    ("haircut", "v9_haircut-*.zip"),
    ("static", "v9_static-*.zip"),
    ("arma_old_作废", "v9_arma-*.zip"),
    ("armc_old_作废", "v9_armc-*.zip"),
    ("gate", "v9_haircut_gate-*.zip"),
    ("arma_fix", "v9_arma_fix-*.zip"),
    ("armc_fix", "v9_armc_fix-*.zip"),
])


def _beijing_date(iso: str) -> str:
    from datetime import datetime, timezone, timedelta
    dt = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    dt = dt.astimezone(timezone(timedelta(hours=8)))
    # P2-② 期货交易日口径：夜盘 21:00 起归次一交易日（与 cn_cost_restate 同构）
    d = dt + timedelta(days=1) if dt.hour >= 21 else dt
    return d.strftime("%Y-%m-%d")


def _sl_key(pair: str, open_date: str, is_short: bool) -> str:
    """sidecar key 复刻：{pair}|{open_date_utc:%Y-%m-%d %H:%M:%S}|{is_short}
    （策略 dump 用 trade.open_date_utc naive UTC 格式化）。"""
    from datetime import datetime
    dt = datetime.fromisoformat(str(open_date).replace("Z", "+00:00"))
    if dt.tzinfo is not None:
        dt = dt.replace(tzinfo=None)
    return f"{pair}|{dt:%Y-%m-%d %H:%M:%S}|{is_short}"


def load_zip(zp: Path):
    with zipfile.ZipFile(zp) as z:
        main = [n for n in z.namelist() if n.endswith(".json") and "_config" not in n][0]
        d = json.loads(z.read(main))
    sname = "ChanSmartMoneyStrategyCN"
    keys = list(d.get("strategy", {}).keys())
    if sname not in keys:
        cand = [k for k in keys if k.startswith("ChanSmartMoney")]
        if len(cand) == 1:
            sname = cand[0]
        else:
            raise KeyError(f"{zp.name}: strategy keys={keys}")
    return d["strategy"][sname]["trades"], zp.stat().st_mtime


def load_sidecar(zp_mtime: float, tolerance_s: float = 300):
    """按 mtime 绑定 sidecar（zip 生成时刻 ≈ sidecar dump 时刻，容差 5min）。"""
    sls = sorted(RESULTS.glob("_first_sl_*.json"))
    hit = [p for p in sls if abs(p.stat().st_mtime - zp_mtime) <= tolerance_s]
    if len(hit) != 1:
        return None, [p.name for p in sls]
    with open(hit[0], encoding="utf-8") as f:
        return json.load(f), [p.name for p in sls]


def analyze(name, trades, first_sl):
    per_trade = []  # dict: net_cn, gross, reason, is_gap
    for t in trades:
        sym = SYM_OF.get(t["pair"])
        lots = int(round(t["amount"] / _mult_of(sym)))  # amount=吨数，lots=手数
        close_today = _beijing_date(t["open_date"]) == _beijing_date(t["close_date"])
        cb = compute_cn_cost(sym, float(t["open_rate"]), float(t["close_rate"]),
                             lots=lots, side="short" if t.get("is_short") else "long",
                             close_today=close_today, slip_ticks=0, caliber="primary")
        direction = -1.0 if t.get("is_short") else 1.0
        gross = (float(t["close_rate"]) - float(t["open_rate"])) * t["amount"] * direction
        net_cn = gross - cb.fee_open - cb.fee_close
        per_trade.append({
            "net_cn": net_cn, "reason": t.get("exit_reason"),
            "is_short": bool(t.get("is_short")),
            "open_rate": float(t["open_rate"]), "close_rate": float(t["close_rate"]),
        })
    total_net = sum(p["net_cn"] for p in per_trade)
    # realized 回撤（原始口径）：逐笔累积曲线
    curve, eq = [], ORIGINAL_EQUITY
    for p in per_trade:
        eq += p["net_cn"]
        curve.append(eq)
    peak, mdd = ORIGINAL_EQUITY, 0.0
    for v in curve:
        peak = max(peak, v)
        mdd = max(mdd, (peak - v) / ORIGINAL_EQUITY)
    # 单笔风险（sidecar 首损口径；sidecar key = pair|open_date|is_short）
    max_risk_pct = 0.0
    n_sl_hit = 0
    if first_sl:
        for t, p in zip(trades, per_trade):
            entry_sl = first_sl.get(t["pair"], {}).get(
                _sl_key(t["pair"], t["open_date"], bool(t.get("is_short"))))
            if entry_sl is None:
                continue
            n_sl_hit += 1
            sl = float(entry_sl)
            risk = abs(p["open_rate"] - sl) * t["amount"]
            max_risk_pct = max(max_risk_pct, risk / ORIGINAL_EQUITY * 100)
    # gap 判定：SL 退出且出场价越过首损 >2 tick（双边口径，小尼第 19 轮钉）
    gap_net = 0.0
    n_gap = 0
    for p, t in zip(per_trade, trades):
        if p["reason"] not in SL_REASONS:
            continue
        sl_val = None
        if first_sl:
            entry_sl = first_sl.get(t["pair"], {}).get(
                _sl_key(t["pair"], t["open_date"], bool(t.get("is_short"))))
            if entry_sl is not None:
                sl_val = float(entry_sl)
        overrun = False
        if sl_val is not None:
            sym = SYM_OF[t["pair"]]
            tick = get_price_tick(sym)
            if p["is_short"]:
                overrun = p["close_rate"] > sl_val + 2 * tick
            else:
                overrun = p["close_rate"] < sl_val - 2 * tick
        if overrun:
            n_gap += 1
            if p["net_cn"] < 0:
                gap_net += -p["net_cn"]
    # 总亏损 = 全部亏损笔 CN 净亏（含非 SL 退出笔——小尼口径「全部 CN 亏损」）
    loss_net = sum(-p["net_cn"] for p in per_trade if p["net_cn"] < 0)
    gap_pct = gap_net / loss_net * 100 if loss_net > 0 else float("nan")
    # TP/SL 拆分（engine + CN）
    def split():
        tp_e = sl_e = tp_c = sl_c = 0.0
        for p, t in zip(per_trade, trades):
            if p["reason"] in ACTIVE_TP:
                tp_e += float(t.get("profit_abs", 0.0))
                tp_c += p["net_cn"]
            elif p["reason"] in SL_REASONS:
                sl_e += float(t.get("profit_abs", 0.0))
                sl_c += p["net_cn"]
        return tp_e, sl_e, tp_c, sl_c
    tp_e, sl_e, tp_c, sl_c = split()
    ann = (total_net / 2.0) / ORIGINAL_EQUITY * 100
    calmar = ann / (mdd * 100) if mdd > 0 else float("inf")
    print(f"[{name}] {len(trades)}笔 CN净利 {total_net:,.2f} 回撤 {mdd*100:.4f}% "
          f"年化 {ann:.4f}% Calmar {calmar:.4f} gap占比 {gap_pct:.4f}% (gap{n_gap}笔)")
    print(f"   单笔max {max_risk_pct:.4f}% (sidecar命中{n_sl_hit}/{len(trades)}) | "
          f"TP引擎 {tp_e:,.2f}/CN {tp_c:,.2f} | SL引擎 {sl_e:,.2f}/CN {sl_c:,.2f}")
    return {"n": len(trades), "net": total_net, "mdd": mdd * 100, "ann": ann,
            "calmar": calmar, "gap_pct": gap_pct, "n_gap": n_gap,
            "max_risk": max_risk_pct, "tp_e": tp_e, "sl_e": sl_e,
            "tp_c": tp_c, "sl_c": sl_c}


def main():
    zips = sorted(RESULTS.glob("*.zip"))
    by_mtime = [(zp.stat().st_mtime, zp) for zp in zips]
    print("== 可复跑 v9 验收总脚本（口径单一源）==")
    for arm, pattern in ARM_PATTERNS.items():
        hits = sorted(RESULTS.glob(pattern))
        if not hits:
            print(f"[{arm}] 无产物（{'初跑已删/作废' if '作废' in arm else '待跑/已清理'}）")
            continue
        for zp in hits:
            try:
                trades, zm = load_zip(zp)
                first_sl, all_sl = load_sidecar(zm)
                if first_sl is None:
                    print(f"[{arm}] {zp.name}: sidecar 绑定失败（mtime 无唯一匹配，"
                          f"目录 {len(all_sl)} 个残留）——单笔/gap 口径降级 None")
                analyze(f"{arm}|{zp.name}", trades, first_sl)
            except Exception as e:
                print(f"[{arm}] {zp.name}: 失败 {type(e).__name__}: {e}")


if __name__ == "__main__":
    main()

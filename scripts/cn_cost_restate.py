# -*- coding: utf-8 -*-
"""cn_cost 后处理逐笔重算（S2 §6 契约落码 · 第 12 轮 P2-1）

读回测 zip，逐笔按品种真实费用（大有实付价主口径）重算净利：
  精确净利 = (close−open)×amount×方向 − 开费 − 平费（平今/平昨按北京时间同日判定）
引擎内 fee（单值等效费率 6.33e-5）仅近似——本脚本给出精确口径的经济结论。

用法：
  .venv/Scripts/python.exe scripts/cn_cost_restate.py <zip路径> [--caliber primary]
输出：逐品种汇总表（笔数/总净利/胜率/PF/总费用）+ 引擎口径 vs CN 口径对比。
"""
import argparse
import json
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "user_data" / "strategies"))

from cn_cost import compute_cn_cost  # noqa: E402

PAIR_OF = {"AU": "BTC/USDT:USDT", "AG": "ETH/USDT:USDT", "JM": "SOL/USDT:USDT",
           "SC": "BNB/USDT:USDT", "M": "XRP/USDT:USDT", "MA": "DOGE/USDT:USDT",
           "TA": "ADA/USDT:USDT", "RB": "AVAX/USDT:USDT", "SA": "LINK/USDT:USDT",
           "RU": "LTC/USDT:USDT"}
SYM_OF = {v: k for k, v in PAIR_OF.items()}


def _beijing_date(ts: str) -> str:
    """UTC ISO → 北京时间日期（YYYY-MM-DD），平今判定口径。"""
    from datetime import datetime, timedelta, timezone
    dt = datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(
        timezone(timedelta(hours=8)))
    return dt.strftime("%Y-%m-%d")


def main(zip_path: str, caliber: str = "primary") -> int:
    zp = Path(zip_path)
    with zipfile.ZipFile(zp) as z:
        main_name = [n for n in z.namelist() if n.endswith(".json") and "_config" not in n][0]
        d = json.loads(z.read(main_name))
    sname = "ChanSmartMoneyStrategyCN"
    if sname not in d.get("strategy", {}):
        print(f"[FAIL] zip 内无 {sname}: keys={list(d.get('strategy', {}).keys())}")
        return 1
    trades = d["strategy"][sname]["trades"]
    print(f"[{zp.name}] {len(trades)} 笔，口径={caliber}")

    per_sym = {}
    for t in trades:
        sym = SYM_OF.get(t["pair"])
        if sym is None:
            print(f"[FAIL] 未知 pair {t['pair']}")
            return 1
        lots = int(round(t["amount"] / _mult_of(sym)))  # amount=吨数，lots=手数
        close_today = _beijing_date(t["open_date"]) == _beijing_date(t["close_date"])
        cb = compute_cn_cost(sym, float(t["open_rate"]), float(t["close_rate"]),
                             lots=lots, side="short" if t.get("is_short") else "long",
                             close_today=close_today, slip_ticks=0, caliber=caliber)
        direction = -1.0 if t.get("is_short") else 1.0
        gross = (float(t["close_rate"]) - float(t["open_rate"])) * t["amount"] * direction
        net_cn = gross - cb.fee_open - cb.fee_close
        row = per_sym.setdefault(sym, {"n": 0, "gross": 0.0, "net_cn": 0.0,
                                       "fee_cn": 0.0, "net_eng": 0.0,
                                       "wins": 0, "win_sum": 0.0, "loss_sum": 0.0})
        row["n"] += 1
        row["gross"] += gross
        row["net_cn"] += net_cn
        row["fee_cn"] += cb.fee_open + cb.fee_close
        row["net_eng"] += float(t.get("profit_abs", 0.0))
        if net_cn > 0:
            row["wins"] += 1
            row["win_sum"] += net_cn
        elif net_cn < 0:
            row["loss_sum"] += -net_cn

    print("\n品种      笔数   毛利(CN)    费用(CN)    净利(CN)   净利(引擎)   CN胜率   CN盈亏比")
    total_n = total_gross = total_fee = total_net_cn = total_net_eng = 0
    for sym, r in sorted(per_sym.items()):
        total_n += r["n"]; total_gross += r["gross"]; total_fee += r["fee_cn"]
        total_net_cn += r["net_cn"]; total_net_eng += r["net_eng"]
        wr = r["wins"] / r["n"] * 100
        pf = r["win_sum"] / r["loss_sum"] if r["loss_sum"] > 0 else float("inf")
        print(f"{sym:4s}  {r['n']:>5d}  {r['gross']:>10.2f}  {r['fee_cn']:>9.2f}  "
              f"{r['net_cn']:>10.2f}  {r['net_eng']:>11.2f}  {wr:>5.1f}%  {pf:>8.2f}")
    print(f"\n合计    {total_n:>5d}  {total_gross:>10.2f}  {total_fee:>9.2f}  "
          f"{total_net_cn:>10.2f}  {total_net_eng:>11.2f}")
    print(f"\n[结论] CN 主口径净利 {total_net_cn:.2f} 元 vs 引擎等效费率净利 "
          f"{total_net_eng:.2f} 元（差 {total_net_cn - total_net_eng:+.2f} 元，"
          f"{'CN更乐观' if total_net_cn > total_net_eng else 'CN更保守'}——"
          f"引擎单值费率对固定额品种价格漂移的失真方向）")
    return 0


def _mult_of(sym: str) -> float:
    specs = _load_specs()
    return float(specs[sym]["multiplier"])


def _load_specs() -> dict:
    with open(ROOT / "user_data" / "configs" / "cn_futures_specs.json",
              encoding="utf-8") as f:
        return json.load(f)["specs"]


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("zip_path")
    ap.add_argument("--caliber", default="primary",
                    choices=["primary", "exchange_base", "surcharge4x"])
    args = ap.parse_args()
    sys.exit(main(args.zip_path, args.caliber))

"""跳空 haircut 系数依据 v2：额外亏损率分布（龙哥裁示公式）
extra_loss_rate = max(0, |gap%| − 止损距离率)，仅取 >0 样本，取 P95/P99
- |gap%|：7 年历史开盘跳段 |open−prev_close|/prev_close
- 止损距离率：v8c 每品种计划 1R 首损距离中位数（|open−first_sl|/open，memo 口径）
裁示：haircut 系数用「额外亏损率」分位数，不是「跳空幅度」分位数——两者差一个止损距离
"""
import json
import os
import zipfile
import sys
import numpy as np
import pandas as pd

sys.path.insert(0, "scripts")
sys.path.insert(0, "user_data/strategies")
from cn_cost import get_price_tick

ROOT = r"C:/Users/win10/Hermes-Agent/freqtradex-cn"
DATA = os.path.join(ROOT, "user_data", "data", "binanceusdm", "futures")
PAIR2SYM = {"BTC/USDT:USDT": "AU", "ETH/USDT:USDT": "AG", "SOL/USDT:USDT": "JM",
            "BNB/USDT:USDT": "SC", "XRP/USDT:USDT": "M", "DOGE/USDT:USDT": "MA",
            "ADA/USDT:USDT": "TA", "AVAX/USDT:USDT": "RB", "LINK/USDT:USDT": "SA",
            "LTC/USDT:USDT": "RU"}

# 1) v8c 各品种计划1R首损距离率（median, %）——从 sidecar（含tick）反推 memo 口径
SL = ROOT + r"/user_data/backtest_results/_first_sl_15492.json"
d = json.load(open(SL, encoding="utf-8"))
stop_dist = {}
for pair, sym in PAIR2SYM.items():
    tick = get_price_tick(sym)
    dists = []
    for k, sl in d.get(pair, {}).items():
        # key = pair|od|is_short —— 需要 open 价；从 trades zip 里取
        pass
    stop_dist[sym] = None  # 下面从 trades 统一算

z = zipfile.ZipFile(ROOT + r"/user_data/backtest_results/combo_1m_v8c-2026-12-31_10-11-20.zip")
main = [n for n in z.namelist() if n.endswith(".json") and "_config" not in n][0]
trades = json.loads(z.read(main))["strategy"]["ChanSmartMoneyStrategyCN"]["trades"]
dist_by_sym = {}
for t in trades:
    pair = t["pair"]
    sym = PAIR2SYM[pair]
    od = t["open_date"].replace("+00:00", "")
    is_s = bool(t.get("is_short"))
    sl = d.get(pair, {}).get(f"{pair}|{od}|{is_s}")
    if sl is None:
        continue
    tick = get_price_tick(sym)
    sl_plan = sl + tick if not is_s else sl - tick   # memo 口径（不含1tick滑点）
    dist_pct = abs(t["open_rate"] - sl_plan) / t["open_rate"] * 100
    dist_by_sym.setdefault(sym, []).append(dist_pct)

print("品种  止损距离率median%  |gap|>stop的样本数  额外亏损率P50/P90/P95/P99%")
summary = {}
for pair, sym in PAIR2SYM.items():
    p = os.path.join(DATA, f"{pair.replace('/', '_').replace(':', '_')}-5m-futures.feather")
    if not os.path.exists(p):
        print(f"{sym} 数据缺失")
        continue
    df = pd.read_feather(p).sort_values("date").reset_index(drop=True)
    dts = pd.to_datetime(df["date"])
    idx_open = np.nonzero(((dts.dt.hour.isin([1, 13])) & (dts.dt.minute == 0)).to_numpy())[0]
    stop_med = float(np.median(dist_by_sym.get(sym, [1.0])))
    extra = []
    for i in idx_open:
        if i == 0:
            continue
        pc = float(df.iloc[i - 1]["close"])
        co = float(df.iloc[i]["open"])
        if pc <= 0:
            continue
        gap_pct = abs(co - pc) / pc * 100
        e = gap_pct - stop_med
        if e > 0:
            extra.append(e)
    if not extra:
        print(f"{sym} 无 |gap|>止损距离 样本")
        continue
    g = np.array(extra)
    qs = np.percentile(g, [50, 90, 95, 99])
    summary[sym] = {"stop_med": stop_med, "n": len(g), "p50": qs[0], "p90": qs[1],
                    "p95": qs[2], "p99": qs[3]}
    print(f"{sym:4s} {stop_med:8.3f}       {len(g):5d}            "
          f"{qs[0]:6.3f} / {qs[1]:6.3f} / {qs[2]:6.3f} / {qs[3]:6.3f}")

print("\n[等权均值]")
for k in ["p50", "p90", "p95", "p99"]:
    vals = [v[k] for v in summary.values()]
    print(f"  {k}: {np.mean(vals):.3f}%  (range {min(vals):.3f}~{max(vals):.3f}%)")
print(f"  止损距离率 median 等权: {np.mean([v['stop_med'] for v in summary.values()]):.3f}%")
print(f"  |gap|>止损 样本合计: {sum(v['n'] for v in summary.values())}")

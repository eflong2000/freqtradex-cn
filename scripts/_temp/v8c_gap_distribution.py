"""10 品种历史开盘跳空分布（P50/P90/P95/P99）——跳空 haircut 系数数据依据
口径：真实休市跳段（北京 9:00 日盘开盘 = UTC 01:00；北京 21:00 夜盘开盘 = UTC 13:00）
|gap| = |开盘 bar open − 前一根 bar close|，百分比 = |gap|/前收
数据：user_data/data/binanceusdm/futures/{pair}-5m-futures.feather（伪装价格，
百分比口径可迁移，绝对价不可用于真实品种）
"""
import os
import glob
import numpy as np
import pandas as pd

ROOT = r"C:/Users/win10/Hermes-Agent/freqtradex-cn"
DATA = os.path.join(ROOT, "user_data", "data", "binanceusdm", "futures")
PAIR2SYM = {"BTC/USDT:USDT": "AU", "ETH/USDT:USDT": "AG", "SOL/USDT:USDT": "JM",
            "BNB/USDT:USDT": "SC", "XRP/USDT:USDT": "M", "DOGE/USDT:USDT": "MA",
            "ADA/USDT:USDT": "TA", "AVAX/USDT:USDT": "RB", "LINK/USDT:USDT": "SA",
            "LTC/USDT:USDT": "RU"}

print("品种  跳段  n      P50%    P90%    P95%    P99%    max%")
summary = {}
for pair, sym in PAIR2SYM.items():
    p = os.path.join(DATA, f"{pair.replace('/', '_').replace(':', '_')}-5m-futures.feather")
    if not os.path.exists(p):
        print(f"{sym} 数据缺失: {p}")
        continue
    df = pd.read_feather(p)
    if "date" not in df.columns or len(df) == 0:
        continue
    df = df.sort_values("date").reset_index(drop=True)
    dts = pd.to_datetime(df["date"])
    hours = dts.dt.hour
    # 开盘 bar：UTC 01:00（北京 9:00 日盘）与 UTC 13:00（北京 21:00 夜盘）
    open_mask = hours.isin([1, 13]) & (dts.dt.minute == 0)
    idx_open = np.nonzero(open_mask.to_numpy())[0]
    gaps_pct = []
    for i in idx_open:
        if i == 0:
            continue
        prev_close = float(df.iloc[i - 1]["close"])
        cur_open = float(df.iloc[i]["open"])
        if prev_close > 0:
            gaps_pct.append(abs(cur_open - prev_close) / prev_close * 100)
    if not gaps_pct:
        print(f"{sym} 无跳段数据")
        continue
    g = np.array(gaps_pct)
    qs = np.percentile(g, [50, 90, 95, 99])
    summary[sym] = {"n": len(g), "p50": qs[0], "p90": qs[1], "p95": qs[2],
                    "p99": qs[3], "max": g.max()}
    print(f"{sym:4s} {len(g):5d}  {qs[0]:6.3f}  {qs[1]:6.3f}  {qs[2]:6.3f}  "
          f"{qs[3]:6.3f}  {g.max():6.3f}")

# 汇总：全品种加权平均（各品种等权）
print("\n[全品种等权均值]")
for k in ["p50", "p90", "p95", "p99", "max"]:
    vals = [v[k] for v in summary.values()]
    print(f"  {k}: {np.mean(vals):.3f}%  (max {max(vals):.3f}%)")

# 另算: 夜盘开盘 vs 日盘开盘分别的分布（时段差异）
print("\n[时段拆分: 北京9时(UTC01) vs 北京21时(UTC13)]")
for label, h in (("日盘开盘(北京9时)", 1), ("夜盘开盘(北京21时)", 13)):
    allg = []
    for pair, sym in PAIR2SYM.items():
        p = os.path.join(DATA, f"{pair.replace('/', '_').replace(':', '_')}-5m-futures.feather")
        if not os.path.exists(p):
            continue
        df = pd.read_feather(p).sort_values("date").reset_index(drop=True)
        dts = pd.to_datetime(df["date"])
        idx_open = np.nonzero(((dts.dt.hour == h) & (dts.dt.minute == 0)).to_numpy())[0]
        for i in idx_open:
            if i == 0:
                continue
            pc = float(df.iloc[i - 1]["close"])
            co = float(df.iloc[i]["open"])
            if pc > 0:
                allg.append(abs(co - pc) / pc * 100)
    g = np.array(allg)
    print(f"  {label}: n={len(g)}  P50={np.percentile(g,50):.3f}%  "
          f"P90={np.percentile(g,90):.3f}%  P95={np.percentile(g,95):.3f}%  "
          f"P99={np.percentile(g,99):.3f}%  max={g.max():.3f}%")

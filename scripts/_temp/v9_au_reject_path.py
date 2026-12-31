"""AU 拒绝路径定位：用真实 BTC feather 跑 populate → 信号 → custom_stake_amount 分支
（龙哥裁示可能 B：信号有但被 stake 层拒绝——引擎 backtesting.py:1172 静默跳过不计数）
"""
import sys
sys.path.insert(0, "user_data/strategies")
sys.path.insert(0, "scripts")
import json
import pandas as pd

import freqtrade
from freqtrade.configuration import Configuration
from freqtrade.resolvers import StrategyResolver
from freqtrade.data.dataprovider import DataProvider

cfg = Configuration.from_files(["user_data/configs/config_futures_cn.json"])
# 只加载 BTC
cfg["strategy"] = "ChanSmartMoneyStrategyCN"
cfg["pair_whitelist"] = ["BTC/USDT:USDT"]
cfg["exchange"]["pair_whitelist"] = ["BTC/USDT:USDT"]

strategy = StrategyResolver.load_strategy(cfg)
strategy.dp = DataProvider(cfg, None, None)

df = pd.read_feather("user_data/data/binanceusdm/futures/BTC_USDT_USDT-5m-futures.feather")
df = df[df["date"] >= "2025-01-01"].reset_index(drop=True)
print("bars:", len(df), "范围:", df["date"].iloc[0], "→", df["date"].iloc[-1])

meta = {"pair": "BTC/USDT:USDT"}
dfi = strategy.advise_indicators(df.copy(), meta)
dft = strategy.advise_entry(dfi, meta)
n_el = int(dft["enter_long"].sum())
n_es = int(dft["enter_short"].sum())
print(f"enter_long {n_el}  enter_short {n_es}")
sig = dft[(dft["enter_long"] == 1) | (dft["enter_short"] == 1)]
if len(sig) == 0:
    print("无信号")
else:
    print("首批信号:")
    for _, r in sig.head(8).iterrows():
        print("  ", r["date"], "long" if r["enter_long"] else "short", r.get("enter_tag"))
    # 对第一个信号跑 custom_stake_amount 各分支
    r = sig.iloc[0]
    pair = "BTC/USDT:USDT"
    side = "long" if r["enter_long"] else "short"
    rate = float(r["open"])
    stake = strategy.custom_stake_amount(
        pair=pair, current_time=r["date"], current_rate=rate,
        proposed_stake=30000.0, min_stake=10.0, max_stake=cfg["dry_run_wallet"],
        leverage=1.0, entry_tag=r.get("enter_tag"), side=side)
    print(f"custom_stake_amount({side}) = {stake}")
    if stake == 0:
        # 手动走分支定位
        print("--- 分支定位 ---")
        try:
            fs = strategy._first_stop_for_stake(pair, r["date"], r.get("enter_tag"),
                                                side, rate)
            print("first_stop:", fs)
        except Exception as e:
            print("first_stop 异常:", e)
        from cn_cost import get_margin_rate, get_multiplier
        from cn_cost import to_original_equity
        m = get_multiplier("AU")
        mr = get_margin_rate("AU")
        print("mult:", m, "margin_rate:", mr, "一手保证金:", rate * m * mr)
        print("原始权益:", to_original_equity(cfg["dry_run_wallet"]))
        ml = __import__("cn_cost").max_lots_for_budget("AU", rate,
                                                       to_original_equity(cfg["dry_run_wallet"]),
                                                       side=side)
        print("margin_lots:", ml)
        if fs is not None:
            dist = abs(rate - fs)
            risk_budget = to_original_equity(cfg["dry_run_wallet"]) * 0.015
            print("dist:", dist, "per_risk:", dist * m, "risk_budget:", risk_budget,
                  "risk_lots:", int(risk_budget / (dist * m)))

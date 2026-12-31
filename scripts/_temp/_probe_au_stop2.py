"""AU first_stop=None 重验：注入 dp 缓存后走完整链
（前次探针未把 advise 结果塞进 dp → get_analyzed_dataframe 空 → first_stop=None 是探针伪影）
"""
import sys
sys.path.insert(0, "user_data/strategies")
sys.path.insert(0, "scripts")
import pandas as pd
from freqtrade.configuration import Configuration
from freqtrade.resolvers import StrategyResolver
from freqtrade.data.dataprovider import DataProvider

cfg = Configuration.from_files(["user_data/configs/config_futures_cn.json"])
cfg["strategy"] = "ChanSmartMoneyStrategyCN"
cfg["pair_whitelist"] = ["BTC/USDT:USDT"]
cfg["exchange"]["pair_whitelist"] = ["BTC/USDT:USDT"]
strategy = StrategyResolver.load_strategy(cfg)
strategy.dp = DataProvider(cfg, None, None)
df = pd.read_feather("user_data/data/binanceusdm/futures/BTC_USDT_USDT-5m-futures.feather")
df = df[(df["date"] >= "2024-12-01") & (df["date"] < "2025-02-01")].reset_index(drop=True)
meta = {"pair": "BTC/USDT:USDT"}
dft = strategy.advise_entry(strategy.advise_indicators(df.copy(), meta), meta)
# 关键：把分析结果注入 dp（回测引擎在 advise 后就是这么做的）
from freqtrade.enums import CandleType
strategy.dp._set_cached_df("BTC/USDT:USDT", strategy.timeframe, dft, CandleType.SPOT)
sig = dft[(dft["enter_long"] == 1) | (dft["enter_short"] == 1)].iloc[0]
r = sig
side = "short" if r["enter_short"] else "long"
rate = float(r["open"])
print("信号 bar:", r["date"], side, r.get("enter_tag"))
fs = strategy._first_stop_for_stake("BTC/USDT:USDT", r["date"],
                                    r.get("enter_tag"), side, rate)
print("first_stop:", fs)
print("  chan_stop_ref_s:", r.get("chan_stop_ref_s"),
      " chan_zs_low:", r.get("chan_zs_low"),
      " chan_stop_ref2_s:", r.get("chan_stop_ref2_s"))
stake = strategy.custom_stake_amount(
    pair="BTC/USDT:USDT", current_time=r["date"], current_rate=rate,
    proposed_stake=30000.0, min_stake=10.0, max_stake=cfg["dry_run_wallet"],
    leverage=1.0, entry_tag=r.get("enter_tag"), side=side)
print("custom_stake_amount =", stake)
if stake > 0:
    print(">>> AU 可入场！归因推翻，需重查 0 笔原因")
else:
    print(">>> stake 仍 0，继续分支定位")
    from cn_cost import max_lots_for_budget, to_original_equity
    m = 1000.0  # AU 乘数
    ml = max_lots_for_budget("AU", rate, to_original_equity(cfg["dry_run_wallet"]),
                             side=side)
    print("  margin_lots:", ml, " dist:", None if fs is None else abs(rate - fs),
          " per_risk:", None if fs is None else abs(rate - fs) * m)

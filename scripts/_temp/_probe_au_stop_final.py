"""AU first_stop 重验终版：完整复刻回测 dp 状态（futures candle_type + slice 到信号 bar）"""
import sys
sys.path.insert(0, "user_data/strategies")
sys.path.insert(0, "scripts")
import pandas as pd
from freqtrade.configuration import Configuration
from freqtrade.resolvers import StrategyResolver
from freqtrade.data.dataprovider import DataProvider
from freqtrade.enums import CandleType
from freqtrade.persistence import Trade
Trade.use_db = False  # 回测内存模式（与引擎一致）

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
ct_cfg = cfg.get("candle_type_def", CandleType.SPOT)
strategy.dp._set_cached_df("BTC/USDT:USDT", strategy.timeframe, dft, ct_cfg)
sig = dft[(dft["enter_long"] == 1) | (dft["enter_short"] == 1)].iloc[0]
sig_pos = int(dft.index.get_loc(sig.name))
strategy.dp._DataProvider__slice_index["BTC/USDT:USDT"] = sig_pos
r = sig
side = "short" if r["enter_short"] else "long"
rate = float(r["open"])
ct = r["date"]
print("信号 bar:", ct, side, r.get("enter_tag"), "| candle_type:", ct_cfg)
dataframe, _ = strategy.dp.get_analyzed_dataframe("BTC/USDT:USDT", strategy.timeframe)
print("dp df:", len(dataframe), "根，尾行:", dataframe["date"].iloc[-1])
idx = strategy._open_candle_index(dataframe["date"], ct)
print("idx:", idx, "| 定位行:", dataframe["date"].iloc[max(idx, 0)])
row = dataframe.iloc[max(idx, 0)]
print("chan_stop_ref_s:", row.get("chan_stop_ref_s"), "| zs_low:", row.get("chan_zs_low"),
      "| ref2_s:", row.get("chan_stop_ref2_s"), "| amp_s:", row.get("chan_stop_amp_s"))
fs = strategy._first_stop_for_stake("BTC/USDT:USDT", ct, r.get("enter_tag"), side, rate)
print("first_stop:", fs)
stake = strategy.custom_stake_amount(
    pair="BTC/USDT:USDT", current_time=ct, current_rate=rate,
    proposed_stake=30000.0, min_stake=10.0, max_stake=cfg["dry_run_wallet"],
    leverage=1.0, entry_tag=r.get("enter_tag"), side=side)
print("custom_stake_amount =", stake)
if stake and stake > 0:
    print(">>> AU 可入场——前次归因(背驰结构缺失)被推翻，需重查")
else:
    print(">>> stake=0，分支定位：")
    from cn_cost import max_lots_for_budget, to_original_equity
    ml = max_lots_for_budget("AU", rate, to_original_equity(cfg["dry_run_wallet"]), side=side)
    print("    margin_lots:", ml)
    if fs is not None:
        dist = abs(rate - fs)
        print("    dist:", dist, "per_risk:", dist * 1000.0,
              "risk_budget:", to_original_equity(cfg["dry_run_wallet"]) * 0.015)

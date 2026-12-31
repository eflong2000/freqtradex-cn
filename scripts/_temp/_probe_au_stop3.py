"""AU first_stop=None 精确定位：idx / row 取值逐层打印"""
import sys
sys.path.insert(0, "user_data/strategies")
sys.path.insert(0, "scripts")
import pandas as pd
from freqtrade.configuration import Configuration
from freqtrade.resolvers import StrategyResolver
from freqtrade.data.dataprovider import DataProvider
from freqtrade.enums import CandleType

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
from freqtrade.enums import CandleType as _CT
_ct = cfg.get("candle_type_def", _CT.SPOT)
strategy.dp._set_cached_df("BTC/USDT:USDT", strategy.timeframe, dft, _ct)
# runmode 非 live 时需 slice index（回测引擎会设置），此处手动补齐
sig_pos = dft.index.get_loc(sig.index[0])
strategy.dp._DataProvider__slice_index["BTC/USDT:USDT"] = int(sig_pos)
print("candle_type:", _ct, "runmode:", strategy.dp.runmode)
sig = dft[(dft["enter_long"] == 1) | (dft["enter_short"] == 1)].iloc[0]
r = sig
side = "short" if r["enter_short"] else "long"
rate = float(r["open"])
ct = r["date"]
print("信号 bar date:", repr(ct), type(ct))
dataframe, _ = strategy.dp.get_analyzed_dataframe("BTC/USDT:USDT", strategy.timeframe)
print("dp 内 dataframe:", len(dataframe), "columns:", list(dataframe.columns[:12]))
idx = strategy._open_candle_index(dataframe["date"], ct)
print("idx:", idx)
row = dataframe.iloc[max(idx, 0)]
print("定位 row date:", repr(row["date"]))
print("  chan_stop_ref_s:", row.get("chan_stop_ref_s"), " chan_stop_amp_s:", row.get("chan_stop_amp_s"))
fs = strategy._first_stop_for_stake("BTC/USDT:USDT", ct, r.get("enter_tag"), side, rate)
print("first_stop:", fs)

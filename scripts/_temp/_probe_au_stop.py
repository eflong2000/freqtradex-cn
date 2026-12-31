import sys
import traceback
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
sig = dft[(dft["enter_long"] == 1) | (dft["enter_short"] == 1)].iloc[0]
r = sig
side = "short"
rate = float(r["open"])
print("信号 bar:", r["date"], side, r.get("enter_tag"))
try:
    fs = strategy._first_stop_for_stake("BTC/USDT:USDT", r["date"],
                                        r.get("enter_tag"), side, rate)
    print("first_stop:", fs)
except Exception:
    traceback.print_exc()
# 运行时链 1:1 复刻源
try:
    sp = strategy._entry_stop_price_short("BTC/USDT:USDT", r["date"], rate)
    print("_entry_stop_price_short:", sp)
except Exception as e:
    print("_entry_stop_price_short 异常:", type(e).__name__, str(e)[:300])
# 该 bar 的缠论标签列
row = dft[dft["date"] == r["date"]].iloc[0]
for c in ["chan_bsp_sshort", "chan_bsp_sshort_tag", "chan_bs_short", "chan_s_short",
          "chan_b_short", "smc_sweep_bear_recent", "smc_fvg_bear", "smc_killzone"]:
    print(f"  {c} = {row.get(c)}")

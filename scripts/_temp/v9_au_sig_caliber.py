"""AU 1 月信号口径核（小尼第 20 轮：82 vs 11 差异）：
- A 口径：custom_stake_amount 实际调用数（AuProbe 日志行）
- B 口径：advise 后 2025-01 的 enter_long/enter_short=1 的 bar 数
- C 口径：B 中「信号首 bar」（前一根无同 tag 信号）
输出三口径对比，定位 82 vs 11 来源。
"""
import sys
sys.path.insert(0, "user_data/strategies")
sys.path.insert(0, "scripts")
import pandas as pd
from freqtrade.configuration import Configuration
from freqtrade.resolvers import StrategyResolver
from freqtrade.data.dataprovider import DataProvider
from freqtrade.enums import CandleType
from freqtrade.persistence import Trade

Trade.use_db = False
ROOT = r"C:/Users/win10/Hermes-Agent/freqtradex-cn"
cfg = Configuration.from_files([ROOT + r"/user_data/configs/config_futures_cn.json"])
cfg["strategy"] = "ChanSmartMoneyStrategyCN"
cfg["pair_whitelist"] = ["BTC/USDT:USDT"]
cfg["exchange"]["pair_whitelist"] = ["BTC/USDT:USDT"]
strategy = StrategyResolver.load_strategy(cfg)
strategy.dp = DataProvider(cfg, None, None)
df = pd.read_feather(ROOT + r"/user_data/data/binanceusdm/futures/BTC_USDT_USDT-5m-futures.feather")
df = df[(df["date"] >= "2024-12-01") & (df["date"] < "2025-03-01")].reset_index(drop=True)
meta = {"pair": "BTC/USDT:USDT"}
dft = strategy.advise_entry(strategy.advise_indicators(df.copy(), meta), meta)
jan = dft[(dft["date"] >= "2025-01-01") & (dft["date"] < "2025-02-01")]
sig = jan[(jan["enter_long"] == 1) | (jan["enter_short"] == 1)]
print("B 口径 2025-01 信号 bar 数:", len(sig))
print("  方向:", int(sig["enter_long"].sum()), "多", int(sig["enter_short"].sum()), "空")
# C 口径：信号首 bar（连续信号只算一次）
d = dft.copy()
d["sig"] = ((d["enter_long"] == 1) | (d["enter_short"] == 1)).astype(int)
d["sig_prev"] = d["sig"].shift(1).fillna(0)
firsts = d[(d["sig"] == 1) & (d["sig_prev"] == 0)]
jan_firsts = firsts[(firsts["date"] >= "2025-01-01") & (firsts["date"] < "2025-02-01")]
print("C 口径 2025-01 信号首 bar 数:", len(jan_firsts))
# 与 stake 调用口径对比：freqtrade 对每个 sig=1 的 bar 调 stake（B 口径=调用数上限）
print("结论：若 AuProbe 日志=82 行 stake 调用，而 B=上面数字——差异来源需对齐")

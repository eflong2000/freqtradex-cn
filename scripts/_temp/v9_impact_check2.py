"""修正版影响面核查：用正确止损位列（chan_stop_ref/chan_zs 等，非 chan_bs_*）
1) AU 信号 bar 的 chan_stop_ref / chan_stop_ref_s 值验证
2) 9 品种 2024-12~2025-01：回退默认结构位列（chan_stop_ref/ref_s/ref2/ref2_s/zs_low/zs_high）非空率
3) AU 全年信号 tag 分布已知（1p 53%），补：AU 信号中 3a/2 通道占比（这些通道走中枢/前高低，不依赖笔结构）
"""
import sys
sys.path.insert(0, "user_data/strategies")
sys.path.insert(0, "scripts")
import pandas as pd
from freqtrade.configuration import Configuration
from freqtrade.resolvers import StrategyResolver
from freqtrade.data.dataprovider import DataProvider

ROOT = r"C:/Users/win10/Hermes-Agent/freqtradex-cn"
cfg = Configuration.from_files([ROOT + r"/user_data/configs/config_futures_cn.json"])
cfg["strategy"] = "ChanSmartMoneyStrategyCN"
strategy = StrategyResolver.load_strategy(cfg)
strategy.dp = DataProvider(cfg, None, None)

COLS = ["chan_stop_ref", "chan_stop_ref_s", "chan_stop_ref2", "chan_stop_ref2_s",
        "chan_zs_low", "chan_zs_high"]
PAIRS = ["BTC/USDT:USDT", "ETH/USDT:USDT", "SOL/USDT:USDT", "BNB/USDT:USDT",
         "XRP/USDT:USDT", "DOGE/USDT:USDT", "ADA/USDT:USDT", "AVAX/USDT:USDT",
         "LINK/USDT:USDT", "LTC/USDT:USDT"]
SYM = {"BTC/USDT:USDT": "AU", "ETH/USDT:USDT": "AG", "SOL/USDT:USDT": "JM",
       "BNB/USDT:USDT": "SC", "XRP/USDT:USDT": "M", "DOGE/USDT:USDT": "MA",
       "ADA/USDT:USDT": "TA", "AVAX/USDT:USDT": "RB", "LINK/USDT:USDT": "SA",
       "LTC/USDT:USDT": "RU"}

print("== 2') 9 品种回退结构位列非空率（2024-12~2025-01）==")
for pair in PAIRS:
    sym = SYM[pair]
    fp = ROOT + r"/user_data/data/binanceusdm/futures/" + \
        pair.replace("/", "_").replace(":", "_") + "-5m-futures.feather"
    df = pd.read_feather(fp)
    df = df[(df["date"] >= "2024-12-01") & (df["date"] < "2025-02-01")].reset_index(drop=True)
    dft = strategy.advise_indicators(df.copy(), {"pair": pair})
    n = len(dft)
    parts = []
    for col in COLS:
        if col in dft.columns:
            nn = dft[col].notna().sum()
            nz = (dft[col] > 0).sum()
            parts.append(f"{col.replace('chan_stop_ref','R').replace('chan_zs','ZS')}:{nz}/{n}")
        else:
            parts.append(f"{col}:缺失")
    print(f"  {sym}: " + "  ".join(parts))

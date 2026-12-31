"""伪装数据影响面核查（龙哥裁示）：v8c 通道分布 + 9 品种背驰结构列 None 检查 + AU 信号 1p 占比
1) v8c 487 笔 enter_tag 通道分布（zip trades）
2) 9 品种 2024-12~2025-01 样本：advise_indicators 后 chan_bs_short/chan_s_short/chan_b_short
   （背驰结构止损位列）的 None/NaN 比例——识别「背驰结构缺失」影响面
3) AU 全年信号 tag 分布（1p 背驰通道占比）
"""
import sys
import json
import zipfile
sys.path.insert(0, "user_data/strategies")
sys.path.insert(0, "scripts")
import numpy as np
import pandas as pd
from collections import Counter

ROOT = r"C:/Users/win10/Hermes-Agent/freqtradex-cn"

# 1) v8c 通道分布
print("== 1) v8c 487 笔 enter_tag 通道分布 ==")
z = zipfile.ZipFile(ROOT + r"/user_data/backtest_results/combo_1m_v8c-2026-12-31_10-11-20.zip")
main = [n for n in z.namelist() if n.endswith(".json") and "_config" not in n][0]
trades = json.loads(z.read(main))["strategy"]["ChanSmartMoneyStrategyCN"]["trades"]
c = Counter(t.get("enter_tag", "?") for t in trades)
for k, v in c.most_common():
    print(f"  {k}: {v}")
print(f"  1p 通道合计: {sum(v for k, v in c.items() if '1p' in k)} / {len(trades)}")

# 2) 9 品种背驰结构列 None 检查
print("\n== 2) 9 品种背驰结构列 None 检查（2024-12~2025-01 样本）==")
from freqtrade.configuration import Configuration
from freqtrade.resolvers import StrategyResolver
from freqtrade.data.dataprovider import DataProvider

cfg = Configuration.from_files([ROOT + r"/user_data/configs/config_futures_cn.json"])
cfg["strategy"] = "ChanSmartMoneyStrategyCN"
PAIRS = ["BTC/USDT:USDT", "ETH/USDT:USDT", "SOL/USDT:USDT", "BNB/USDT:USDT",
         "XRP/USDT:USDT", "DOGE/USDT:USDT", "ADA/USDT:USDT", "AVAX/USDT:USDT",
         "LINK/USDT:USDT", "LTC/USDT:USDT"]
SYM = {"BTC/USDT:USDT": "AU", "ETH/USDT:USDT": "AG", "SOL/USDT:USDT": "JM",
       "BNB/USDT:USDT": "SC", "XRP/USDT:USDT": "M", "DOGE/USDT:USDT": "MA",
       "ADA/USDT:USDT": "TA", "AVAX/USDT:USDT": "RB", "LINK/USDT:USDT": "SA",
       "LTC/USDT:USDT": "RU"}
COLS = ["chan_bs_short", "chan_s_short", "chan_b_short", "chan_bs_buy", "chan_s_buy", "chan_b_buy"]
strategy = StrategyResolver.load_strategy(cfg)
strategy.dp = DataProvider(cfg, None, None)
results = {}
for pair in PAIRS:
    sym = SYM[pair]
    fp = ROOT + r"/user_data/data/binanceusdm/futures/" + \
        pair.replace("/", "_").replace(":", "_") + "-5m-futures.feather"
    df = pd.read_feather(fp)
    df = df[(df["date"] >= "2024-12-01") & (df["date"] < "2025-02-01")].reset_index(drop=True)
    dft = strategy.advise_indicators(df.copy(), {"pair": pair})
    nonnull = {}
    for col in COLS:
        if col in dft.columns:
            nn = dft[col].notna().sum()
            nonnull[col] = nn
        else:
            nonnull[col] = "列缺失"
    n = len(dft)
    results[sym] = nonnull
    line = f"  {sym} ({n} bar): " + "  ".join(
        f"{col.split('_')[2][:1]}{'短' if 'short' in col else '买'}:{nonnull[col]}" if nonnull[col] != "列缺失" else f"{col}:缺失"
        for col in COLS)
    print(line)

print("\n== 3) AU 全年信号 tag 分布 ==")
df_au = pd.read_feather(ROOT + r"/user_data/data/binanceusdm/futures/BTC_USDT_USDT-5m-futures.feather")
dft = strategy.advise_entry(strategy.advise_indicators(df_au.copy(), {"pair": "BTC/USDT:USDT"}),
                            {"pair": "BTC/USDT:USDT"})
sig = dft[(dft["enter_long"] == 1) | (dft["enter_short"] == 1)]
ct = Counter(sig.get("enter_tag", "?"))
for k, v in ct.most_common():
    print(f"  {k}: {v}")
n_1p = sum(v for k, v in ct.items() if "1p" in str(k))
print(f"  1p 背驰通道占比: {n_1p}/{len(sig)} = {n_1p/len(sig)*100:.0f}%")

"""AU 0 笔归因核查（龙哥裁示：A信号缺失/B约束拒绝/C数据异常，逐笔证据）
1) v6/v7/v8c 各版本 AU 笔数对照（若 v6/v7 有 AU 而 v8c 0 笔 → 组合约束拒绝，B）
2) BTC feather 数据完整性 vs 其他品种（行数/范围/缺失，C 排除）
3) AU-only 短回测看信号产生与拒绝（A/B 区分）
"""
import json
import os
import zipfile
import glob

ROOT = r"C:/Users/win10/Hermes-Agent/freqtradex-cn"
RES = os.path.join(ROOT, "user_data", "backtest_results")

# 1) 各版本 AU(BTC/USDT:USDT) 笔数
print("== 1) 各版本 AU 笔数 ==")
for zip_path in sorted(glob.glob(os.path.join(RES, "combo_1m_v*.zip"))):
    name = os.path.basename(zip_path)
    z = zipfile.ZipFile(zip_path)
    mains = [n for n in z.namelist() if n.endswith(".json") and "_config" not in n]
    if not mains:
        continue
    data = json.loads(z.read(mains[0]))
    strat = data.get("strategy", {}).get("ChanSmartMoneyStrategyCN", {})
    trades = strat.get("trades", [])
    n_au = sum(1 for t in trades if t["pair"] == "BTC/USDT:USDT")
    n_tot = len(trades)
    n_by_pair = {}
    for t in trades:
        n_by_pair[t["pair"]] = n_by_pair.get(t["pair"], 0) + 1
    print(f"  {name[:28]:28s} 总 {n_tot:3d}  AU(BTC) {n_au:3d}  分布: "
          + "  ".join(f"{k.split('/')[0]}={v}" for k, v in sorted(n_by_pair.items())))
    # Rejected signals
    print(f"     RejectedEntrySignals={strat.get('rejected_signals', 'N/A')}")

# 2) BTC feather 数据完整性
print("\n== 2) BTC feather 数据完整性 ==")
import pandas as pd
DATA = os.path.join(ROOT, "user_data", "data", "binanceusdm", "futures")
btc = pd.read_feather(os.path.join(DATA, "BTC_USDT_USDT-5m-futures.feather"))
d = pd.to_datetime(btc["date"])
print(f"  BTC: {len(btc)} 行  {d.min()} → {d.max()}")
for other in ["XRP_USDT_USDT", "BNB_USDT_USDT"]:
    df2 = pd.read_feather(os.path.join(DATA, f"{other}-5m-futures.feather"))
    d2 = pd.to_datetime(df2["date"])
    print(f"  {other}: {len(df2)} 行  {d2.min()} → {d2.max()}")
print("  BTC 小时分布:", dict(d.dt.hour.value_counts().head(6)))
print("  BTC 价格范围:", btc["close"].min(), "→", btc["close"].max())

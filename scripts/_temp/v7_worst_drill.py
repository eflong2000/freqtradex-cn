"""v7 最差 10 笔深挖：exit_reason / 跳空 / trailing 放大路径"""
import json
import zipfile

ROOT = r"C:/Users/win10/Hermes-Agent/freqtradex-cn"
PAIR_INFO = {
    "BTC/USDT:USDT": ("AU", 1000), "ETH/USDT:USDT": ("AG", 15),
    "SOL/USDT:USDT": ("JM", 60), "BNB/USDT:USDT": ("SC", 1000),
    "XRP/USDT:USDT": ("M", 10), "DOGE/USDT:USDT": ("MA", 10),
    "ADA/USDT:USDT": ("TA", 5), "AVAX/USDT:USDT": ("RB", 10),
    "LINK/USDT:USDT": ("SA", 20), "LTC/USDT:USDT": ("RU", 10),
}
z = zipfile.ZipFile(ROOT + r"/user_data/backtest_results/combo_1m_v7-2026-12-31_03-31-36.zip")
main = [n for n in z.namelist() if n.endswith(".json") and "_config" not in n][0]
data = json.loads(z.read(main))
trades = data["strategy"]["ChanSmartMoneyStrategyCN"]["trades"]
sl_map = json.load(open(ROOT + r"/user_data/backtest_results/_first_sl_14400.json", encoding="utf-8"))

rows = []
for t in trades:
    pair = t["pair"]
    sym, mult = PAIR_INFO[pair]
    od = t["open_date"].replace("+00:00", "")
    is_s = bool(t.get("is_short"))
    sl = sl_map.get(pair, {}).get(f"{pair}|{od}|{is_s}")
    if sl is None:
        continue
    dist = abs(t["open_rate"] - sl)
    lots = t.get("stake_amount", 0) / (t["open_rate"] * mult)
    nominal_pct = dist * lots * mult / 1e6 * 100
    rows.append((t.get("profit_abs", 0), t.get("exit_reason", "?"), t, sym, mult, lots,
                 nominal_pct, sl, dist))

worst = sorted(rows, key=lambda x: x[0])[:10]
print(f"{'品种':<4}{'日期':<11}{'方向':<3}{'退出理由':<22}{'名义风险%':>8}{'实际CN':>10}"
      f"{'open':>9}{'sl':>10}{'close':>9}{'手数':>7}")
for pa, er, t, sym, mult, lots, npct, sl, dist in worst:
    sd = "空" if t.get("is_short") else "多"
    # 跳空量：成交价越过止损价的幅度
    gap = ""
    if t.get("close_rate") is not None:
        if not t.get("is_short"):
            overshoot = sl - t["close_rate"]     # 多头：成交价低于止损价多少
        else:
            overshoot = t["close_rate"] - sl     # 空头：成交价高于止损价多少
        gap = f" 越损{overshoot:+.2f}"
    print(f"{sym:<4}{t['open_date'][:10]:<11}{sd:<3}{er:<22}{npct:>7.2f}%{pa:>10.0f}"
          f"{t['open_rate']:>9.1f}{sl:>10.2f}{t['close_rate']:>9.1f}{lots:>7.1f}{gap}")
# 统计退出理由分布（全部 516 笔）
from collections import Counter
c = Counter(t.get("exit_reason", "?") for t in trades)
print("\n退出理由分布:", dict(c))
# 最差5笔的退出理由
print("最差5笔退出理由:", [r[1] for r in worst[:5]])

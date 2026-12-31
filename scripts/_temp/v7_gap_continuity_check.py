"""v7 跳空穿越 20 笔 exit bar 时间连续性核查 v2（龙哥 12-31 裁）
判定 v2：interval=5min → 连续 bar（单 bar 内剧烈波动=真实行情）；
interval>5min → 检查 prev_ts/exit_ts 是否落在国内期货时段边界
（上午末10:10→10:30 / 午休11:25→13:30 / 下午末14:55→21:00 / 夜盘末22:55→次日09:00
/ 夜盘末02:25→09:00）→ 边界=真实休市跳段；非边界=数据缺口。
"""
import json
import zipfile
from datetime import timezone, timedelta

import pandas as pd

ROOT = r"C:/Users/win10/Hermes-Agent/freqtradex-cn"
PAIR2SYM = {"BTC/USDT:USDT": "AU", "ETH/USDT:USDT": "AG", "SOL/USDT:USDT": "JM",
            "BNB/USDT:USDT": "SC", "XRP/USDT:USDT": "M", "DOGE/USDT:USDT": "MA",
            "ADA/USDT:USDT": "TA", "AVAX/USDT:USDT": "RB", "LINK/USDT:USDT": "SA",
            "LTC/USDT:USDT": "RU"}
TICK = {"BTC/USDT:USDT": 0.02, "ETH/USDT:USDT": 1, "SOL/USDT:USDT": 0.5,
        "BNB/USDT:USDT": 0.1, "XRP/USDT:USDT": 1, "DOGE/USDT:USDT": 1,
        "ADA/USDT:USDT": 2, "AVAX/USDT:USDT": 1, "LINK/USDT:USDT": 1,
        "LTC/USDT:USDT": 1}
UTC8 = timezone(timedelta(hours=8))
# 时段边界（北京 hh:mm）：(最后一根 bar, 下一时段第一根 bar)
BOUNDARY = {(10, 10): (10, 30), (11, 25): (13, 30), (14, 55): (21, 0),
            (22, 55): (9, 0), (2, 25): (9, 0), (15, 0): (21, 0)}


def bj(ts):
    b = ts.astimezone(UTC8)
    return b.hour, b.minute


def is_boundary(prev_ts, exit_ts):
    ph, pm = bj(prev_ts)
    eh, em = bj(exit_ts)
    # 允许跨任意天数（周末/节假日）
    for (ph0, pm0), (eh0, em0) in BOUNDARY.items():
        if (ph, pm) == (ph0, pm0) and (eh, em) == (eh0, em0):
            return True
    # 上午中场：10:10→10:30；另外 14:55→21:00 与 15:00→21:00 都算
    return False


z = zipfile.ZipFile(ROOT + r"/user_data/backtest_results/combo_1m_v7-2026-12-31_03-31-36.zip")
main = [n for n in z.namelist() if n.endswith(".json") and "_config" not in n][0]
trades = json.loads(z.read(main))["strategy"]["ChanSmartMoneyStrategyCN"]["trades"]
sl_map = json.load(open(ROOT + r"/user_data/backtest_results/_first_sl_14400.json",
                        encoding="utf-8"))

gap_trades = []
for t in trades:
    if t.get("exit_reason") not in ("stop_loss", "trailing_stop_loss"):
        continue
    od = t["open_date"].replace("+00:00", "")
    is_s = bool(t.get("is_short"))
    s = sl_map.get(t["pair"], {}).get(f"{t['pair']}|{od}|{is_s}")
    if s is None:
        continue
    tick = TICK[t["pair"]]
    over = (t["close_rate"] - s if is_s else s - t["close_rate"])
    if over > tick * 2:
        gap_trades.append((t, over, s))

print(f"跳空穿越 {len(gap_trades)} 笔，exit bar 时间连续性 v2：\n")
cont = real = dgap = 0
for t, over, s in sorted(gap_trades, key=lambda x: -x[1]):
    sym = PAIR2SYM[t["pair"]]
    exit_ts = pd.Timestamp(t["close_date"])
    fname = t["pair"].split("/")[0] + "_USDT_USDT-5m-futures.feather"
    df = pd.read_feather(ROOT + f"/user_data/data/binanceusdm/futures/{fname}")
    pos = (df["date"] == exit_ts).to_numpy().nonzero()[0]
    if len(pos) == 0:
        verdict = "⛔exit bar 未找到"
        dgap += 1
    else:
        i = pos[0]
        prev_ts = df["date"].iloc[i - 1]
        interval = (exit_ts - prev_ts).total_seconds() / 60
        if interval == 5:
            verdict = "连续bar(5m内跳空)"
            cont += 1
        elif is_boundary(prev_ts, exit_ts):
            verdict = "真实休市跳段"
            real += 1
        else:
            verdict = f"⛔数据缺口(prev {bj(prev_ts)[0]:02d}:{bj(prev_ts)[1]:02d} → exit {bj(exit_ts)[0]:02d}:{bj(exit_ts)[1]:02d})"
            dgap += 1
    print(f"{sym} {t['open_date'][:10]} {'空' if t.get('is_short') else '多'} "
          f"exit={t['close_date'][5:16]} 越损{over:+.2f} → {verdict}")

print(f"\n汇总: 连续bar {cont} / 真实休市跳段 {real} / 数据缺口 {dgap}")

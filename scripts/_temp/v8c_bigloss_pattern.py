"""v8c 大幅亏损交易规律分析（龙哥问：大幅亏损在什么情况下发生，能否找到规律）
口径：CN 净利（含费，compute_cn_cost）；大亏定义 = CN 净利 < -1.5×单笔预算(22,500)
维度：退出类型×跳空 / 方向 / 品种 / 时段(北京) / 持仓时长 / 名义风险
"""
import json
import zipfile
import sys
from collections import defaultdict

sys.path.insert(0, "scripts")
from cn_cost_restate import compute_cn_cost, _mult_of, _beijing_date
from cn_cost import get_price_tick

ROOT = r"C:/Users/win10/Hermes-Agent/freqtradex-cn"
PAIR2SYM = {"BTC/USDT:USDT": "AU", "ETH/USDT:USDT": "AG", "SOL/USDT:USDT": "JM",
            "BNB/USDT:USDT": "SC", "XRP/USDT:USDT": "M", "DOGE/USDT:USDT": "MA",
            "ADA/USDT:USDT": "TA", "AVAX/USDT:USDT": "RB", "LINK/USDT:USDT": "SA",
            "LTC/USDT:USDT": "RU"}
MULT = {"AU": 1000, "AG": 15, "JM": 60, "SC": 1000, "M": 10, "MA": 10,
        "TA": 5, "RB": 10, "SA": 20, "RU": 10}

ZIP = ROOT + r"/user_data/backtest_results/combo_1m_v8c-2026-12-31_10-11-20.zip"
SL = ROOT + r"/user_data/backtest_results/_first_sl_15492.json"
EQUITY = 1000000.0

d = json.load(open(SL, encoding="utf-8"))
z = zipfile.ZipFile(ZIP)
main = [n for n in z.namelist() if n.endswith(".json") and "_config" not in n][0]
trades = json.loads(z.read(main))["strategy"]["ChanSmartMoneyStrategyCN"]["trades"]

rows = []
for t in trades:
    pair = t["pair"]
    od = t["open_date"].replace("+00:00", "")
    is_s = bool(t.get("is_short"))
    sl = d.get(pair, {}).get(f"{pair}|{od}|{is_s}")
    if sl is None:
        continue
    sym = PAIR2SYM[pair]
    mult = MULT[sym]
    tick = get_price_tick(sym)
    amount = t.get("amount", 0)
    lots = amount / mult
    n_lots = int(round(amount / _mult_of(sym)))
    close_today = _beijing_date(t["open_date"]) == _beijing_date(t["close_date"])
    cb = compute_cn_cost(sym, float(t["open_rate"]), float(t["close_rate"]),
                         lots=n_lots, side="short" if is_s else "long",
                         close_today=close_today, slip_ticks=0, caliber="primary")
    direction = -1.0 if is_s else 1.0
    gross = (float(t["close_rate"]) - float(t["open_rate"])) * amount * direction
    cn_net = gross - cb.fee_open - cb.fee_close
    # 计划1R名义风险
    risk_memo = (abs(t["open_rate"] - sl) * lots * mult) - tick * amount
    # 跳空：止损类越损>2tick
    gap = False
    over_pts = 0.0
    if t.get("exit_reason") in ("stop_loss", "trailing_stop_loss"):
        over_pts = (sl - t["close_rate"]) if not is_s else (t["close_rate"] - sl)
        gap = over_pts > 2 * tick + 1e-9
    # 时段（北京）：退出时刻
    from datetime import datetime, timezone, timedelta
    close_bj = datetime.fromisoformat(t.get("close_date", t["open_date"])) + timedelta(hours=8)
    open_bj = datetime.fromisoformat(t["open_date"]) + timedelta(hours=8)
    dur_h = (datetime.fromisoformat(t.get("close_date", t["open_date"]))
             - datetime.fromisoformat(t["open_date"])).total_seconds() / 3600
    rows.append({
        "sym": sym, "od": t["open_date"][:10], "is_short": is_s, "cn_net": cn_net,
        "exit": t.get("exit_reason", ""), "gap": gap, "over_pts": over_pts,
        "risk_pct": risk_memo / EQUITY * 100,
        "close_bj_h": close_bj.hour, "open_bj_h": open_bj.hour,
        "dur_h": dur_h, "lots": n_lots,
    })

n = len(rows)
print(f"=== v8c {n} 笔 CN 净利规律分析 ===\n")
nets = sorted(r["cn_net"] for r in rows)
print(f"[分布] min {nets[0]:+,.0f} / p5 {nets[int(n*.05)]:+,.0f} / median {nets[n//2]:+,.0f} "
      f"/ p95 {nets[int(n*.95)]:+,.0f} / max {nets[-1]:+,.0f}")
n_win = sum(1 for x in nets if x > 0)
n_loss = sum(1 for x in nets if x < 0)
tot_win = sum(x for x in nets if x > 0)
tot_loss = sum(x for x in nets if x < 0)
print(f"[盈亏] 盈 {n_win} 笔 +{tot_win:+,.0f} / 亏 {n_loss} 笔 {tot_loss:+,.0f}  "
      f"盈亏比 {abs(tot_win/tot_loss):.2f}")

# 大亏定义：>1.5×预算 22,500
big = [r for r in rows if r["cn_net"] < -22500]
print(f"\n[大亏>22,500(1.5×预算)] {len(big)} 笔 合计 {sum(r['cn_net'] for r in big):+,.0f} "
      f"占全部亏损 {abs(sum(r['cn_net'] for r in big)/tot_loss*100):.1f}%")
print(f"  其中跳空穿越 {sum(1 for r in big if r['gap'])} / {len(big)} 笔 = "
      f"{sum(1 for r in big if r['gap'])/len(big)*100:.0f}%")
for r in sorted(big, key=lambda x: x["cn_net"]):
    print(f"  {r['sym']} {r['od']} {'空' if r['is_short'] else '多'} {r['cn_net']:+,.0f} "
          f"exit={r['exit']} {'⛔'+str(round(r['over_pts'],1))+'点' if r['gap'] else ''} "
          f"risk={r['risk_pct']:.2f}% dur={r['dur_h']:.0f}h closeBJ={r['close_bj_h']}时")

# 按退出类型 × 跳空分组
print("\n[按退出×跳空分组]")
grp = defaultdict(lambda: [0, 0.0])
for r in rows:
    k = (r["exit"], r["gap"])
    grp[k][0] += 1
    grp[k][1] += r["cn_net"]
for k in sorted(grp.keys(), key=lambda x: -grp[x][1]):
    print(f"  {k[0]:24s} 跳空={str(k[1]):5s}  {grp[k][0]:3d} 笔  净利 {grp[k][1]:+,.0f}")

# 跳空 vs 非跳空 全部止损类
print("\n[止损类: 跳空 vs 非跳空]")
sl_rows = [r for r in rows if r["exit"] in ("stop_loss", "trailing_stop_loss")]
sl_gap = [r for r in sl_rows if r["gap"]]
sl_ng = [r for r in sl_rows if not r["gap"]]
print(f"  非跳空 {len(sl_ng)} 笔 净利合计 {sum(r['cn_net'] for r in sl_ng):+,.0f} "
      f"均 {sum(r['cn_net'] for r in sl_ng)/len(sl_ng):+,.0f}")
print(f"  跳空   {len(sl_gap)} 笔 净利合计 {sum(r['cn_net'] for r in sl_gap):+,.0f} "
      f"均 {sum(r['cn_net'] for r in sl_gap)/len(sl_gap):+,.0f}")

# 方向
print("\n[按方向]")
for side in (False, True):
    rs = [r for r in rows if r["is_short"] == side]
    bg = [r for r in rs if r["cn_net"] < -22500]
    print(f"  {'空' if side else '多'} {len(rs)} 笔 净利 {sum(r['cn_net'] for r in rs):+,.0f} "
          f"大亏 {len(bg)} 笔 其中跳空 {sum(1 for r in bg if r['gap'])}")

# 品种
print("\n[按品种: 大亏笔数/跳空笔数]")
for sym in sorted(set(r["sym"] for r in rows)):
    rs = [r for r in rows if r["sym"] == sym]
    bg = [r for r in rs if r["cn_net"] < -22500]
    gp = sum(1 for r in rs if r["gap"])
    print(f"  {sym:3s} {len(rs):3d} 笔  净利 {sum(r['cn_net'] for r in rs):+12,.0f}  "
          f"大亏 {len(bg)}  跳空 {gp}")

# 退出时刻（北京）分布：跳空交易的 close 时段
print("\n[跳空笔退出时刻(北京)]")
from collections import Counter
c = Counter(r["close_bj_h"] for r in sl_gap)
for h in sorted(c):
    print(f"  {h:2d} 时: {c[h]} 笔")
print("[大亏笔退出时刻(北京)]")
c2 = Counter(r["close_bj_h"] for r in big)
for h in sorted(c2):
    print(f"  {h:2d} 时: {c2[h]} 笔")

# 持仓时长
print("\n[持仓时长]")
print(f"  大亏笔 dur: min {min(r['dur_h'] for r in big):.0f}h / median "
      f"{sorted(r['dur_h'] for r in big)[len(big)//2]:.0f}h / max {max(r['dur_h'] for r in big):.0f}h")
print(f"  全部笔 dur: median {sorted(r['dur_h'] for r in rows)[n//2]:.0f}h")
# 隔夜/跨休市：入场到退场跨越 01:00 或 13:00 UTC 开盘的笔数（近似：dur>某阈值或跨日）
n_cross = sum(1 for r in big if r["dur_h"] > 6)
print(f"  大亏笔中持仓>6h(大概率隔夜/跨休市): {n_cross}/{len(big)}")

# 大亏的出场原因分布
print("\n[大亏笔 exit_reason]")
c3 = Counter(r["exit"] for r in big)
for k, v in c3.most_common():
    print(f"  {k}: {v}")

"""combo v8c 验收（第19轮更正版）：龙哥裁决②两行并列 + 计划1R/sidecar双口径 + 双边跳空
口径纪律（小尼第19轮复验 + 龙哥裁决四）：
- 约束判据 = 计划 1R（memo：|open−入场首损|×手数×乘数，不含出场滑点 tick）
- sidecar first_sl 含 after-slippage tick（多 −tick / 空 +tick，n=exit_slippage_ticks=1）
  → risk_memo = |open−sidecar_sl|×amount − tick×amount（小尼公式，487笔全>0）
- sidecar 含 tick 口径 = 压力读数，并列披露，不入约束判定
- 跳空穿越 = 止损类（stop_loss + trailing_stop_loss）越损 > 2×tick（双边口径，与 v7 同）
- 事件扫描 close-first（引擎语义：同 bar 先平后开，backtesting.py:1541-1583/1638-1641）
"""
import json
import zipfile
import sys

sys.path.insert(0, "scripts")
from cn_cost_restate import compute_cn_cost, _mult_of, _beijing_date

ROOT = r"C:/Users/win10/Hermes-Agent/freqtradex-cn"
EQUITY = 1000000.0
COMB_BUDGET = EQUITY * 0.04   # 40,000
SYM_CAP = EQUITY * 0.02       # 20,000

PAIR2SYM = {"BTC/USDT:USDT": "AU", "ETH/USDT:USDT": "AG", "SOL/USDT:USDT": "JM",
            "BNB/USDT:USDT": "SC", "XRP/USDT:USDT": "M", "DOGE/USDT:USDT": "MA",
            "ADA/USDT:USDT": "TA", "AVAX/USDT:USDT": "RB", "LINK/USDT:USDT": "SA",
            "LTC/USDT:USDT": "RU"}
MULT = {"AU": 1000, "AG": 15, "JM": 60, "SC": 1000, "M": 10, "MA": 10,
        "TA": 5, "RB": 10, "SA": 20, "RU": 10}
from cn_cost import get_price_tick

ZIP = ROOT + r"/user_data/backtest_results/combo_1m_v8c-2026-12-31_10-11-20.zip"
SL = ROOT + r"/user_data/backtest_results/_first_sl_15492.json"

d = json.load(open(SL, encoding="utf-8"))
z = zipfile.ZipFile(ZIP)
main = [n for n in z.namelist() if n.endswith(".json") and "_config" not in n][0]
data = json.loads(z.read(main))
trades = data["strategy"]["ChanSmartMoneyStrategyCN"]["trades"]

rows = []
n_sl_miss = 0
for t in trades:
    pair = t["pair"]
    od = t["open_date"].replace("+00:00", "")
    is_s = bool(t.get("is_short"))
    sl = d.get(pair, {}).get(f"{pair}|{od}|{is_s}")
    sym = PAIR2SYM[pair]
    mult = MULT[sym]
    tick = get_price_tick(sym)
    if sl is None:
        n_sl_miss += 1
        continue
    lots = t.get("stake_amount", 0) / (t["open_rate"] * mult)
    amount = t.get("amount", lots * mult)
    # 双口径风险（元）：sidecar 含 tick（压力） / memo 计划 1R（约束）
    risk_sidecar = abs(t["open_rate"] - sl) * lots * mult
    risk_memo = risk_sidecar - tick * amount
    if risk_memo <= 0:  # 计划首损必须在风险侧，负值=口径错，fail-loud
        raise ValueError(f"risk_memo<=0: {sym} {od} risk_sidecar={risk_sidecar} tick*amount={tick*amount}")
    # CN 净利（主口径，含费）
    n_lots = int(round(amount / _mult_of(sym)))
    close_today = _beijing_date(t["open_date"]) == _beijing_date(t["close_date"])
    cb = compute_cn_cost(sym, float(t["open_rate"]), float(t["close_rate"]),
                         lots=n_lots, side="short" if is_s else "long",
                         close_today=close_today, slip_ticks=0, caliber="primary")
    direction = -1.0 if is_s else 1.0
    gross = (float(t["close_rate"]) - float(t["open_rate"])) * amount * direction
    cn_net = gross - cb.fee_open - cb.fee_close
    rows.append({
        "pair": pair, "sym": sym, "od": od, "is_short": is_s,
        "open": t["open_rate"], "sl": sl, "dist": abs(t["open_rate"] - sl),
        "lots": lots, "amount": amount, "tick": tick,
        "risk_sidecar": risk_sidecar, "risk_memo": risk_memo,
        "pct_sidecar": risk_sidecar / EQUITY * 100,
        "pct_memo": risk_memo / EQUITY * 100,
        "profit_abs": t.get("profit_abs", 0), "cn_net": cn_net,
        "exit_reason": t.get("exit_reason", ""),
        "close_rate": t.get("close_rate", 0),
        "open_dt": t["open_date"], "close_dt": t.get("close_date", t["open_date"]),
    })

print(f"=== combo v8c: {len(trades)} 笔, sidecar 缺失 {n_sl_miss} 笔 ===")

# ①1a 单笔风险（双口径）
ps = sorted(r["pct_sidecar"] for r in rows)
pm = sorted(r["pct_memo"] for r in rows)
print(f"[①1a 单笔·sidecar含tick(压力)] min {ps[0]:.2f}% / median {ps[len(ps)//2]:.2f}% / max {ps[-1]:.2f}%  超1.5%: {sum(1 for x in ps if x>1.5+1e-9)}  超2%: {sum(1 for x in ps if x>2+1e-9)}")
print(f"[①1a 单笔·计划1R(约束)]     min {pm[0]:.2f}% / median {pm[len(pm)//2]:.2f}% / max {pm[-1]:.2f}%  超1.5%: {sum(1 for x in pm if x>1.5+1e-9)}  超2%: {sum(1 for x in pm if x>2+1e-9)}")

# ①1b/1c 组合时点扫描（close-first 引擎语义，双口径）
def scan(risk_key):
    events = []
    for r in rows:
        events.append((r["open_dt"], 1, r[risk_key], (r["pair"], r["od"])))
        events.append((r["close_dt"], 0, -r[risk_key], (r["pair"], r["od"])))
    events.sort(key=lambda e: (e[0], e[1]))
    open_risk = {}
    comb_max = 0.0
    comb_over = 0
    comb_over_list = []
    sym_cur = {}
    sym_max = {}
    sym_over = 0
    for dt, _, risk, key in events:
        if risk > 0:
            open_risk[key] = risk
        else:
            open_risk.pop(key, None)
        comb = sum(open_risk.values())
        if comb > comb_max:
            comb_max = comb
        if comb > COMB_BUDGET + 1e-6:
            comb_over += 1
            comb_over_list.append((dt, comb))
    # 品种峰值：重扫（逐事件）
    events2 = []
    for r in rows:
        events2.append((r["open_dt"], 1, r[risk_key], r["sym"]))
        events2.append((r["close_dt"], 0, -r[risk_key], r["sym"]))
    events2.sort(key=lambda e: (e[0], e[1]))
    sym_cur2 = {}
    for dt, _, risk, sym in events2:
        sym_cur2[sym] = sym_cur2.get(sym, 0.0) + risk
        if sym_cur2[sym] > sym_max.get(sym, 0.0):
            sym_max[sym] = sym_cur2[sym]
        if sym_cur2[sym] > SYM_CAP + 1e-6:
            sym_over += 1
    return comb_max, comb_over, comb_over_list, sym_max, sym_over

cm_side, co_side, col_side, sm_side, so_side = scan("risk_sidecar")
cm_memo, co_memo, col_memo, sm_memo, so_memo = scan("risk_memo")
print(f"[①1b 组合总预算 4%={COMB_BUDGET:,.0f}]")
print(f"   约束(计划1R): 峰值 {cm_memo:,.2f} ({cm_memo/EQUITY*100:.4f}%)  超限时点 {co_memo}")
print(f"   压力(sidecar含tick): 峰值 {cm_side:,.2f} ({cm_side/EQUITY*100:.4f}%)  超限时点 {co_side}")
print(f"[①1c 品种cap 2%={SYM_CAP:,.0f}]")
print(f"   约束(计划1R): " + "  ".join(f"{s}={v:,.2f}" for s, v in sorted(sm_memo.items(), key=lambda x: -x[1]) if v > 0)[:400] + f"  超限 {so_memo}")
print(f"   压力(sidecar): " + "  ".join(f"{s}={v:,.2f}" for s, v in sorted(sm_side.items(), key=lambda x: -x[1]) if v > 0)[:400] + f"  超限 {so_side}")

# ② 压力披露：最差5（CN净利排序）+ 双边跳空
worst = sorted(rows, key=lambda x: x["cn_net"])[:5]
print(f"[② 最差5笔 CN净利(含费)]")
gap_rows = []
for r in rows:
    if r["exit_reason"] in ("stop_loss", "trailing_stop_loss"):
        over = (r["sl"] - r["close_rate"]) if not r["is_short"] else (r["close_rate"] - r["sl"])
        if over > 2 * r["tick"] + 1e-9:
            gap_rows.append((over, r))
gap_rows.sort()
for r in worst:
    gap = "⛔跳空穿越" if r in [g[1] for g in gap_rows] else ""
    print(f"   {r['sym']} {r['od'][:10]} {'空' if r['is_short'] else '多'} "
          f"CN净利={r['cn_net']:+,.2f} 计划1R={r['pct_memo']:.2f}% "
          f"(sidecar口径={r['pct_sidecar']:.2f}%) exit={r['exit_reason']} close={r['close_rate']} {gap}")
print(f"[② 跳空穿越(双边: stop_loss+trailing, 越损>2tick)] {len(gap_rows)} 笔")
n_sl_gap = sum(1 for g, r in gap_rows if r["exit_reason"] == "stop_loss")
n_tr_gap = sum(1 for g, r in gap_rows if r["exit_reason"] == "trailing_stop_loss")
print(f"   stop_loss {n_sl_gap} + trailing_stop_loss {n_tr_gap} = {len(gap_rows)}")
for over, r in gap_rows:
    print(f"   ⛔ {r['sym']} {r['od'][:10]} {'空' if r['is_short'] else '多'} "
          f"越损={over:.4f}点 exit={r['exit_reason']} CN净利={r['cn_net']:+,.2f} 计划1R={r['pct_memo']:.2f}%")

# ④ 交易集
print(f"[④ 交易集] v7=516 笔 → v8c={len(trades)} 笔")
tot_cn = sum(r["cn_net"] for r in rows)
print(f"[合计] {len(rows)} 笔 CN净利 {tot_cn:+,.2f} 元")

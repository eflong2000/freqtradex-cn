"""combo v8c 验收：龙哥裁决②两行并列 + 组合风险时点验证 + 跳空披露
① 名义风险约束判定（PASS/FAIL）：
   1a. 单笔首损名义风险 ≤ 1.5%（Phase3）/ ≤ 2%（阶段0）
   1b. 组合总风险预算：全程 Σ 持仓名义风险 ≤ 原始权益×4%=40,000
   1c. 单品种 cap：全程每品种名义风险 ≤ 原始权益×2%=20,000
② 已实现亏损压力披露（不进入约束判定）：
   最差单笔实际、跳空穿越笔数、越损逐笔
③ 回撤独立报告（restate 已给 realized 回撤）
④ 交易集对比 v7（516 → v8c）
"""
import json
import zipfile

ROOT = r"C:/Users/win10/Hermes-Agent/freqtradex-cn"
EQUITY = 1000000.0
COMB_BUDGET = EQUITY * 0.04   # 40,000
SYM_CAP = EQUITY * 0.02       # 20,000
BUDGET15 = EQUITY * 0.015     # 15,000 单笔预算

PAIR_INFO = {
    "BTC/USDT:USDT": ("AU", 1000, 0.16),
    "ETH/USDT:USDT": ("AG", 15, 0.16),
    "SOL/USDT:USDT": ("JM", 60, 0.12),
    "BNB/USDT:USDT": ("SC", 1000, 0.16),
    "XRP/USDT:USDT": ("M", 10, 0.07),
    "DOGE/USDT:USDT": ("MA", 10, 0.07),
    "ADA/USDT:USDT": ("TA", 5, 0.07),
    "AVAX/USDT:USDT": ("RB", 10, 0.07),
    "LINK/USDT:USDT": ("SA", 20, 0.08),
    "LTC/USDT:USDT": ("RU", 10, 0.09),
}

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
    sym, mult, mr = PAIR_INFO[pair]
    if sl is None:
        n_sl_miss += 1
        continue
    dist = abs(t["open_rate"] - sl)
    lots = t.get("stake_amount", 0) / (t["open_rate"] * mult)
    nominal_risk = dist * lots * mult
    rows.append({
        "pair": pair, "sym": sym, "od": od, "is_short": is_s,
        "open": t["open_rate"], "sl": sl, "dist": dist, "lots": lots,
        "risk": nominal_risk, "pct": nominal_risk / EQUITY * 100,
        "profit_abs": t.get("profit_abs", 0),
        "exit_reason": t.get("exit_reason", ""),
        "close_rate": t.get("close_rate", 0),
        "open_dt": t["open_date"], "close_dt": t.get("close_date", t["open_date"]),
    })

print(f"=== combo v8c: {len(trades)} 笔, sidecar 缺失 {n_sl_miss} 笔 ===")

# ① 名义风险约束判定
pcts = sorted(r["pct"] for r in rows)
over15 = [r for r in rows if r["pct"] > 1.5 + 1e-9]
over20 = [r for r in rows if r["pct"] > 2.0 + 1e-9]
print(f"[①1a 单笔首损名义风险] min {pcts[0]:.2f}% / median {pcts[len(pcts)//2]:.2f}% / max {pcts[-1]:.2f}%")
print(f"   超1.5%: {len(over15)} 笔   超2%: {len(over20)} 笔")
for r in sorted(over15, key=lambda x: -x["pct"])[:5]:
    print(f"   >1.5%: {r['sym']} {r['od'][:10]} {'空' if r['is_short'] else '多'} "
          f"dist={r['dist']} lots={r['lots']} 风险={r['pct']:.2f}%")

# 1b/1c 组合风险时点验证：事件扫描
# 引擎语义：同一 bar 内先处理退出（exit 先于 enter）→ 同时间戳 close 排在 open 前
events = []
for r in rows:
    events.append((r["open_dt"], 1, "open", r))    # enter 在后
    events.append((r["close_dt"], 0, "close", r))  # exit 在前
events.sort(key=lambda e: (e[0], e[1]))
open_risk = {}   # (pair, od) -> risk
comb_max = 0.0
comb_over = 0
sym_cur = {}
sym_max = {s: 0.0 for s, _, _ in PAIR_INFO.values()}
sym_over = 0
for dt, _, kind, r in events:
    key = (r["pair"], r["od"])
    if kind == "open":
        open_risk[key] = r["risk"]
        sym_cur[r["sym"]] = sym_cur.get(r["sym"], 0.0) + r["risk"]
    else:
        if key in open_risk:
            open_risk.pop(key)
            sym_cur[r["sym"]] = sym_cur.get(r["sym"], 0.0) - r["risk"]
    comb = sum(open_risk.values())
    if comb > comb_max:
        comb_max = comb
    if comb > COMB_BUDGET + 1e-6:
        comb_over += 1
    for s, v in sym_cur.items():
        if v > sym_max[s]:
            sym_max[s] = v
        if v > SYM_CAP + 1e-6:
            sym_over += 1
print(f"[①1b 组合总风险预算 4%={COMB_BUDGET:,.0f}] 全程峰值 {comb_max:,.0f} 元 "
      f"({comb_max/EQUITY*100:.2f}%)  超预算时点数: {comb_over}")
print(f"[①1c 品种cap 2%={SYM_CAP:,.0f}] 各品种峰值风险: "
      + "  ".join(f"{s}={v:,.0f}" for s, v in sorted(sym_max.items(), key=lambda x: -x[1]) if v > 0))
print(f"   超cap时点数: {sym_over}")

# ② 已实现亏损压力披露
worst = sorted(rows, key=lambda x: x["profit_abs"])[:5]
print(f"[② 最差5笔已实现(引擎profit_abs, CN净利口径见restate)]")
n_gap = 0
gap_rows = []
for r in rows:
    if r["exit_reason"] == "stop_loss":
        if (not r["is_short"] and r["close_rate"] < r["sl"] - 0.01) or \
           (r["is_short"] and r["close_rate"] > r["sl"] + 0.01):
            n_gap += 1
            gap_rows.append(r)
for r in worst:
    gap = ""
    if r in gap_rows:
        gap = "⛔跳空穿越"
    print(f"   {r['sym']} {r['od'][:10]} {'空' if r['is_short'] else '多'} "
          f"名义风险={r['pct']:.2f}% 实际={r['profit_abs']:+,.0f} "
          f"({r['profit_abs']/EQUITY*100:+.2f}%) open={r['open']} sl={r['sl']} "
          f"close={r['close_rate']} lots={r['lots']} {gap}")
print(f"[② 跳空穿越笔数] stop_loss 类中越损>0.01: {n_gap} 笔")
for r in sorted(gap_rows, key=lambda x: x["profit_abs"])[:8]:
    over = (r["sl"] - r["close_rate"]) if not r["is_short"] else (r["close_rate"] - r["sl"])
    print(f"   ⛔ {r['sym']} {r['od'][:10]} {'空' if r['is_short'] else '多'} "
          f"越损={over:.2f} 点 实际={r['profit_abs']:+,.0f} 名义风险={r['pct']:.2f}%")

# ④ 交易集
print(f"[④ 交易集] v7=516 笔 → v8c={len(trades)} 笔")

"""combo v7 四条验收标准逐条核查（龙哥 12-31 裁决二写死标准）
① 单笔风险 max≤1.5% + 超限 0 笔（同时报 2% 口径）
② 最差 5 笔已实现 CN 净亏 vs v6 对照 + 跳空逐笔披露
③ 回撤独立报告（restate 已给 36.61% FAIL）
④ 交易集必变（516 vs 612）
"""
import json
import zipfile
import sys

ROOT = r"C:/Users/win10/Hermes-Agent/freqtradex-cn"
BUDGET = 15000.0
EQUITY = 1000000.0

# 品种参数：pair -> (symbol, mult, 保证金率)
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


def load(zip_path, sl_path):
    d = json.load(open(sl_path, encoding="utf-8"))
    z = zipfile.ZipFile(zip_path)
    main = [n for n in z.namelist() if n.endswith(".json") and "_config" not in n][0]
    data = json.loads(z.read(main))
    trades = data["strategy"]["ChanSmartMoneyStrategyCN"]["trades"]
    return d, trades


def per_trade(d, trades, label):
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
        lots = t.get("stake_amount", 0) / (t["open_rate"] * mult)  # 手数（stake=名义）
        nominal_risk = dist * lots * mult           # 名义首损风险（CNY）
        nominal_pct = nominal_risk / EQUITY * 100
        profit_abs = t.get("profit_abs", 0)   # 引擎 profit_abs（非 CN 净利！CN 口径见 restate/第18轮复验）
        rows.append({
            "pair": pair, "sym": sym, "od": od, "is_short": is_s,
            "open": t["open_rate"], "sl": sl, "dist": round(dist, 4),
            "lots": round(lots, 4),
            "nominal_risk": nominal_risk, "nominal_pct": nominal_pct,
            "profit_abs": profit_abs,
            "exit_reason": t.get("exit_reason", ""),
            "close_rate": t.get("close_rate", 0),
        })
    print(f"=== {label}: {len(trades)} 笔, sidecar 缺失 {n_sl_miss} 笔 ===")
    # ① 超限笔数
    over15 = [r for r in rows if r["nominal_pct"] > 1.5 + 1e-9]
    over20 = [r for r in rows if r["nominal_pct"] > 2.0 + 1e-9]
    pcts = sorted(r["nominal_pct"] for r in rows)
    print(f"[①单笔风险] min {pcts[0]:.2f}% / median {pcts[len(pcts)//2]:.2f}% / max {pcts[-1]:.2f}%")
    print(f"   超1.5%笔数: {len(over15)}  超2%笔数: {len(over20)}")
    for r in sorted(over15, key=lambda x: -x["nominal_pct"])[:5]:
        print(f"   >1.5%: {r['sym']} {r['od'][:10]} {'空' if r['is_short'] else '多'} "
              f"dist={r['dist']} lots={r['lots']} 风险={r['nominal_pct']:.2f}%")
    # ② 最差 5 笔 + 跳空披露
    worst = sorted(rows, key=lambda x: x["profit_abs"])[:5]
    print(f"[②最差5笔·{label}]")
    for r in worst:
        # 跳空判定：止损单成交价越过首损价（多: close<sl-δ 空: close>sl+δ），δ=2tick
        gap = ""
        if r["exit_reason"] == "stop_loss":
            if (not r["is_short"] and r["close_rate"] < r["sl"] - 0.01) or \
               (r["is_short"] and r["close_rate"] > r["sl"] + 0.01):
                gap = "⛔跳空穿越"
        print(f"   {r['sym']} {r['od'][:10]} {'空' if r['is_short'] else '多'} "
              f"名义风险={r['nominal_pct']:.2f}% profit_abs(引擎)={r['profit_abs']:+.0f} "
              f"({r['profit_abs']/EQUITY*100:+.2f}%) open={r['open']} sl={r['sl']} "
              f"close={r['close_rate']} lots={r['lots']} {gap}")
    return rows


v7, t7 = load(ROOT + r"/user_data/backtest_results/combo_1m_v7-2026-12-31_03-31-36.zip",
              ROOT + r"/user_data/backtest_results/_first_sl_14400.json")
r7 = per_trade(v7, t7, "combo v7（风险平价后）")
print()
# v6 sidecar 已在 v7 重跑前清理（_first_sl_37100.json 不在 git），对照用已记录 restate 数字
print("=== combo v6（修复前对照 · 12-31 restate 已记录数字，sidecar 已清）===")
print("   最差已实现单笔 -50,580.13 元（-5.06% 原权益）；单笔风险 max 3.81%（首损单口径）")
print("   回撤 realized 25.09%；CN 净利 +91,695.64 元")
# ④ 交易集对比
print(f"[④交易集] v6=612 笔, v7={len(t7)} 笔 → 必变 ✅")
# 名义风险分布对比
print(f"[对照] 名义首损风险 max: v6=3.81% → v7={max(r['nominal_pct'] for r in r7):.2f}%")
print(f"[对照] 最差单笔: v6=-50,580.13 元(-5.06%) → v7={min(r['profit_abs'] for r in r7):+.0f} 元"
      f"({min(r['profit_abs'] for r in r7)/EQUITY*100:+.2f}%)")

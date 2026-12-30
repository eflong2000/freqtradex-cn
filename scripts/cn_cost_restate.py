# -*- coding: utf-8 -*-
"""cn_cost 后处理逐笔重算（S2 §6 契约落码 · 第 12 轮 P2-1）

读回测 zip，逐笔按品种真实费用（大有实付价主口径）重算净利：
  精确净利 = (close−open)×amount×方向 − 开费 − 平费（平今/平昨按北京时间同日判定）
引擎内 fee（单值等效费率 6.33e-5）仅近似——本脚本给出精确口径的经济结论。

用法：
  .venv/Scripts/python.exe scripts/cn_cost_restate.py <zip路径> [--caliber primary]
输出：逐品种汇总表（笔数/总净利/胜率/PF/总费用）+ 引擎口径 vs CN 口径对比。
"""
import argparse
import json
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "user_data" / "strategies"))

from cn_cost import NOMINAL_MULT, compute_cn_cost  # noqa: E402

PAIR_OF = {"AU": "BTC/USDT:USDT", "AG": "ETH/USDT:USDT", "JM": "SOL/USDT:USDT",
           "SC": "BNB/USDT:USDT", "M": "XRP/USDT:USDT", "MA": "DOGE/USDT:USDT",
           "TA": "ADA/USDT:USDT", "RB": "AVAX/USDT:USDT", "SA": "LINK/USDT:USDT",
           "RU": "LTC/USDT:USDT"}
SYM_OF = {v: k for k, v in PAIR_OF.items()}


def _beijing_date(ts: str) -> str:
    """UTC ISO → 北京时间日期（YYYY-MM-DD），平今判定口径。"""
    from datetime import datetime, timedelta, timezone
    dt = datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(
        timezone(timedelta(hours=8)))
    # P2-② 修：期货交易日口径——夜盘 21:00 起归次一交易日
    # （T日21:00~T+1日15:00 属 T+1 交易日），非自然日
    d = dt + timedelta(days=1) if dt.hour >= 21 else dt
    return d.strftime("%Y-%m-%d")


def main(zip_path: str, caliber: str = "primary", original_equity: float = 1000000.0) -> int:
    zp = Path(zip_path)
    with zipfile.ZipFile(zp) as z:
        main_name = [n for n in z.namelist() if n.endswith(".json") and "_config" not in n][0]
        d = json.loads(z.read(main_name))
    sname = "ChanSmartMoneyStrategyCN"
    if sname not in d.get("strategy", {}):
        print(f"[FAIL] zip 内无 {sname}: keys={list(d.get('strategy', {}).keys())}")
        return 1
    trades = d["strategy"][sname]["trades"]
    print(f"[{zp.name}] {len(trades)} 笔，口径={caliber}")

    per_sym = {}
    for t in trades:
        sym = SYM_OF.get(t["pair"])
        if sym is None:
            print(f"[FAIL] 未知 pair {t['pair']}")
            return 1
        lots = int(round(t["amount"] / _mult_of(sym)))  # amount=吨数，lots=手数
        close_today = _beijing_date(t["open_date"]) == _beijing_date(t["close_date"])
        cb = compute_cn_cost(sym, float(t["open_rate"]), float(t["close_rate"]),
                             lots=lots, side="short" if t.get("is_short") else "long",
                             close_today=close_today, slip_ticks=0, caliber=caliber)
        direction = -1.0 if t.get("is_short") else 1.0
        gross = (float(t["close_rate"]) - float(t["open_rate"])) * t["amount"] * direction
        net_cn = gross - cb.fee_open - cb.fee_close
        row = per_sym.setdefault(sym, {"n": 0, "gross": 0.0, "net_cn": 0.0,
                                       "fee_cn": 0.0, "net_eng": 0.0,
                                       "wins": 0, "win_sum": 0.0, "loss_sum": 0.0})
        row["n"] += 1
        row["gross"] += gross
        row["net_cn"] += net_cn
        row["fee_cn"] += cb.fee_open + cb.fee_close
        row["net_eng"] += float(t.get("profit_abs", 0.0))
        if net_cn > 0:
            row["wins"] += 1
            row["win_sum"] += net_cn
        elif net_cn < 0:
            row["loss_sum"] += -net_cn

    print("\n品种      笔数   毛利(CN)    费用(CN)    净利(CN)   净利(引擎)   CN胜率   CN盈亏比")
    total_n = total_gross = total_fee = total_net_cn = total_net_eng = 0
    for sym, r in sorted(per_sym.items()):
        total_n += r["n"]; total_gross += r["gross"]; total_fee += r["fee_cn"]
        total_net_cn += r["net_cn"]; total_net_eng += r["net_eng"]
        wr = r["wins"] / r["n"] * 100
        pf = r["win_sum"] / r["loss_sum"] if r["loss_sum"] > 0 else float("inf")
        print(f"{sym:4s}  {r['n']:>5d}  {r['gross']:>10.2f}  {r['fee_cn']:>9.2f}  "
              f"{r['net_cn']:>10.2f}  {r['net_eng']:>11.2f}  {wr:>5.1f}%  {pf:>8.2f}")
    print(f"\n合计    {total_n:>5d}  {total_gross:>10.2f}  {total_fee:>9.2f}  "
          f"{total_net_cn:>10.2f}  {total_net_eng:>11.2f}")
    print(f"\n[结论] CN 主口径净利 {total_net_cn:.2f} 元 vs 引擎等效费率净利 "
          f"{total_net_eng:.2f} 元（差 {total_net_cn - total_net_eng:+.2f} 元，"
          f"{'CN更乐观' if total_net_cn > total_net_eng else 'CN更保守'}——"
          f"引擎单值费率对固定额品种价格漂移的失真方向）")

    # ---- 风险约束折算（龙哥 12-30 裁死 P1-1②限定二）----
    # 名义化口径 vs 原始权益口径对照表：折算系数 = 原始权益/名义化钱包 = 0.07。
    # 绝对盈亏是真实名义盈亏不折算；比率指标（收益率/回撤）按原始权益重锚。
    # 原始口径回撤超 20%（阶段 0 约束）即判不通过。
    # 口径声明（第 13 轮 P1-3 修）：回撤为 realized-equity 曲线（逐笔已平仓 net
    #   累积），不含持仓期逐 bar 浮亏/止损路径——真 MDD 需逐 bar 重建（挂账）。
    #   单笔风险 = |open − initial_stop_loss_abs| × amount（名义），/原始权益。
    ORIGINAL_EQUITY = original_equity
    NOMINAL_EQUITY = ORIGINAL_EQUITY * NOMINAL_MULT
    # equity 曲线（CN 主口径逐笔累积）
    equity = []
    running = NOMINAL_EQUITY
    peak = running
    max_dd_abs = 0.0
    risk_abs = []  # 单笔风险（名义金额，止损距离×数量）
    worst_profit = []  # 已实现单笔亏损（对比参考）
    for t in trades:
        sym = SYM_OF.get(t["pair"])
        lots = int(round(t["amount"] / _mult_of(sym)))
        close_today = _beijing_date(t["open_date"]) == _beijing_date(t["close_date"])
        cb = compute_cn_cost(sym, float(t["open_rate"]), float(t["close_rate"]),
                             lots=lots, side="short" if t.get("is_short") else "long",
                             close_today=close_today, slip_ticks=0, caliber=caliber)
        direction = -1.0 if t.get("is_short") else 1.0
        net = (float(t["close_rate"]) - float(t["open_rate"])) * t["amount"] * direction \
            - cb.fee_open - cb.fee_close
        running += net
        peak = max(peak, running)
        max_dd_abs = max(max_dd_abs, peak - running)
        equity.append(running)
        # P1-3 修：单笔风险 = 止损距离 × 数量（名义金额），非止损价本身
        sl_abs = float(t.get("initial_stop_loss_abs") or 0.0)
        if sl_abs > 0:
            dist = abs(float(t["open_rate"]) - sl_abs)
            risk_abs.append(dist * float(t["amount"]))
        worst_profit.append(net)
    profit_pct_nominal = total_net_cn / NOMINAL_EQUITY * 100
    profit_pct_original = total_net_cn / ORIGINAL_EQUITY * 100
    dd_pct_nominal = max_dd_abs / NOMINAL_EQUITY * 100
    dd_pct_original = max_dd_abs / ORIGINAL_EQUITY * 100
    risk_original = [r * 100.0 / ORIGINAL_EQUITY for r in risk_abs]
    print("\n===== 名义化口径 vs 原始权益口径（龙哥 12-30 裁死限定二）=====")
    print(f"名义化钱包: {NOMINAL_EQUITY:,.0f}（原始权益 {ORIGINAL_EQUITY:,.0f} × {NOMINAL_MULT:.4f}"
          f"=1/7% 最小保证金率） | 折算系数 = {ORIGINAL_EQUITY / NOMINAL_EQUITY:.4f}")
    print(f"收益率:  名义口径 {profit_pct_nominal:+.2f}% → 原始口径 {profit_pct_original:+.2f}%")
    print(f"最大回撤: 名义口径 {dd_pct_nominal:.2f}% → 原始口径 {dd_pct_original:.2f}% "
          f"（realized-equity 口径，不含持仓浮亏——真 MDD 逐 bar 重建挂账）")
    if risk_original:
        print(f"单笔风险（|open−止损|×数量/原始权益): min {min(risk_original):.2f}% / "
              f"median {sorted(risk_original)[len(risk_original)//2]:.2f}% / "
              f"max {max(risk_original):.2f}%")
    if worst_profit:
        wp = min(worst_profit)
        print(f"最差已实现单笔 net: {wp:,.2f} 元（{wp / ORIGINAL_EQUITY * 100:+.2f}% "
              f"原权益）——对比阶段0「每笔限亏1~2万」与 Phase3「单笔风险≤1.5%」")
    # 判定（裁示限定二原文）：原始口径回撤 ≤20%；单笔风险按阶段0约束另报
    verdict = "PASS" if dd_pct_original <= 20.0 else "FAIL"
    print(f"[风控判据] 原始口径 realized-回撤 {dd_pct_original:.2f}% ≤ 20%（阶段 0 约束）→ {verdict}")
    if risk_original and max(risk_original) > 20.0:
        print(f"[风控警示] 单笔风险 max {max(risk_original):.2f}% 原权益 > 阶段0"
              f"「每笔限亏1~2万」上限——仓位与止损组合超风控底线，需报裁调整"
              f"（proposed 下调或止损收紧，勿自行改制度）")
    return 0 if verdict == "PASS" else 1


def _mult_of(sym: str) -> float:
    specs = _load_specs()
    return float(specs[sym]["multiplier"])


def _load_specs() -> dict:
    with open(ROOT / "user_data" / "configs" / "cn_futures_specs.json",
              encoding="utf-8") as f:
        return json.load(f)["specs"]


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("zip_path")
    ap.add_argument("--caliber", default="primary",
                    choices=["primary", "exchange_base", "surcharge4x"])
    ap.add_argument("--equity", type=float, default=1000000.0,
                    help="原始权益（龙哥 12-30 令本金 100 万）")
    args = ap.parse_args()
    sys.exit(main(args.zip_path, args.caliber, args.equity))

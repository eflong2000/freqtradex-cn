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


def main(zip_path: str, caliber: str = "primary", original_equity: float = 1000000.0,
         first_sl_dir: str = "") -> int:
    zp = Path(zip_path)
    with zipfile.ZipFile(zp) as z:
        main_name = [n for n in z.namelist() if n.endswith(".json") and "_config" not in n][0]
        d = json.loads(z.read(main_name))
    sname = "ChanSmartMoneyStrategyCN"
    strat_keys = list(d.get("strategy", {}).keys())
    if sname not in d.get("strategy", {}):
        # v9 子类臂：取唯一 strategy key（V9 子类沿用同 trades 结构）
        if len(strat_keys) == 1 and strat_keys[0].startswith("ChanSmartMoney"):
            sname = strat_keys[0]
        else:
            print(f"[FAIL] zip 内无 {sname}: keys={strat_keys}")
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

    # ---- 风险约束折算（龙哥 12-30 裁死 P1-1②限定二 + 用户 12-30 14:47 口径）----
    # 名义化口径 vs 原始权益口径对照表：折算系数 = 原始权益/名义化钱包 = 0.07。
    # 绝对盈亏是真实名义盈亏不折算；比率指标（收益率/回撤）按原始权益重锚。
    # 原始口径回撤超 20%（阶段 0 约束）即判不通过。
    # 口径声明（第 13 轮 P1-3 修）：回撤为 realized-equity 曲线（逐笔已平仓 net
    #   累积），不含持仓期逐 bar 浮亏/止损路径——真 MDD 需逐 bar 重建（挂账）。
    # 单笔风险主口径（用户 12-30 14:47）：进场后首张止损单触发亏损 =
    #   |open − sl_price| × amount（sl_price 来自策略 sidecar _first_sl_*.json
    #   的 after_fill 首值）；initial_stop_loss_abs（−20% 静态占位）仅作极端值参考。
    ORIGINAL_EQUITY = original_equity
    NOMINAL_EQUITY = ORIGINAL_EQUITY * NOMINAL_MULT
    # 读 sidecar：pair → trade_id → 首张止损单价（第 15 轮起 dump 全量 dict）
    # P2 收尾项 3（12-31）：多文件防护——目录下 >1 个 _first_sl_*.json 时 fail-closed
    # （并行回测多进程残留无法确定本轮对应文件，.update 互覆=跨 run 污染）；
    # 支持直接传单文件路径（按本轮 zip 绑定）。
    first_sl: dict = {}
    if first_sl_dir:
        p = Path(first_sl_dir)
        if p.is_file():
            sl_files = [p]
        else:
            sl_files = sorted(p.glob("_first_sl_*.json"))
        if len(sl_files) > 1:
            print(f"[FAIL] sidecar 目录存在 {len(sl_files)} 个 _first_sl_*.json"
                  f"（多 run 残留，无法确定本轮对应文件，防跨 run 覆盖污染）: "
                  f"{[f.name for f in sl_files]}")
            print("[提示] 运行前清目录（仅保留本轮 run 的 sidecar）或直接传单文件路径")
            return 2
        for f in sl_files:
            try:
                d = json.loads(f.read_text(encoding="utf-8"))
                if "sl" in d and "pair" in d:
                    # 旧单 pair 格式
                    first_sl.setdefault(d.get("pair", ""), {}).update(d.get("sl", {}))
                else:
                    # 新全量格式 {pair: {key: price}}
                    for pk, sub in d.items():
                        if isinstance(sub, dict):
                            first_sl.setdefault(pk, {}).update(sub)
            except (OSError, json.JSONDecodeError):
                continue
    # equity 曲线（CN 主口径逐笔累积）
    equity = []
    running = NOMINAL_EQUITY
    peak = running
    max_dd_abs = 0.0
    risk_sl_abs = []  # 单笔风险·首张止损单口径（用户 14:47 主口径）
    risk_static_abs = []  # 单笔风险·−20% 静态占位参考（极端值）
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
        amt = float(t["amount"])
        op = float(t["open_rate"])
        # 主口径：首张止损单（sidecar 键 = pair|open_date|is_short）
        sl_key = f"{t['pair']}|{str(t['open_date'])[:19]}|{t.get('is_short', False)}"
        sl = first_sl.get(t["pair"], {}).get(sl_key)
        if sl:
            risk_sl_abs.append(abs(op - float(sl)) * amt)
        # 参考口径：−20% 静态占位
        sl_static = float(t.get("initial_stop_loss_abs") or 0.0)
        if sl_static > 0:
            risk_static_abs.append(abs(op - sl_static) * amt)
        worst_profit.append(net)
    profit_pct_nominal = total_net_cn / NOMINAL_EQUITY * 100
    profit_pct_original = total_net_cn / ORIGINAL_EQUITY * 100
    dd_pct_nominal = max_dd_abs / NOMINAL_EQUITY * 100
    dd_pct_original = max_dd_abs / ORIGINAL_EQUITY * 100
    risk_sl_original = [r * 100.0 / ORIGINAL_EQUITY for r in risk_sl_abs]
    risk_static_original = [r * 100.0 / ORIGINAL_EQUITY for r in risk_static_abs]
    print("\n===== 名义化口径 vs 原始权益口径（龙哥 12-30 裁死限定二）=====")
    print(f"名义化钱包: {NOMINAL_EQUITY:,.0f}（原始权益 {ORIGINAL_EQUITY:,.0f} × {NOMINAL_MULT:.4f}"
          f"=1/7% 最小保证金率） | 折算系数 = {ORIGINAL_EQUITY / NOMINAL_EQUITY:.4f}")
    print(f"收益率:  名义口径 {profit_pct_nominal:+.2f}% → 原始口径 {profit_pct_original:+.2f}%")
    print(f"最大回撤: 名义口径 {dd_pct_nominal:.2f}% → 原始口径 {dd_pct_original:.2f}% "
          f"（realized-equity 口径，不含持仓浮亏——真 MDD 逐 bar 重建挂账）")
    if risk_sl_original:
        print(f"单笔风险·首张止损单口径（用户 14:47 主口径，|open−首止损|×数量/原始权益）: "
              f"min {min(risk_sl_original):.2f}% / median "
              f"{sorted(risk_sl_original)[len(risk_sl_original)//2]:.2f}% / "
              f"max {max(risk_sl_original):.2f}%")
    elif risk_static_original:
        print("[提示] sidecar 未采集到首张止损单（sidecar 缺失或未指定 --first-sl-dir），"
              "单笔风险退用 −20% 静态占位口径；指定 sidecar 后自动切首张止损单主口径")
    if risk_static_original:
        print(f"单笔风险·−20% 静态占位参考（极端值）: max {max(risk_static_original):.2f}%")
    if worst_profit:
        wp = min(worst_profit)
        print(f"最差已实现单笔 net: {wp:,.2f} 元（{wp / ORIGINAL_EQUITY * 100:+.2f}% "
              f"原权益）——对比阶段0「每笔限亏1~2万」与 Phase3「单笔风险≤1.5%」")
    # 判定分列（小尼第 14 轮 P1-5 修）：回撤 20% 与单笔风险 2%/1.5% 分列，不混用阈值
    dd_fail = dd_pct_original > 20.0
    print(f"[风控判据·回撤] 原始口径 realized-回撤 {dd_pct_original:.2f}% ≤ 20%"
          f"（阶段 0 约束）→ {'FAIL' if dd_fail else 'PASS'}")
    # 单笔风险判据行：sidecar 空（无首张止损单）时按 −20% 静态也判（小尼 P1-5：
    # 不能静默跳过判据行），并标注口径来源
    if risk_sl_original:
        rr, src = max(risk_sl_original), "首张止损单口径"
    elif risk_static_original:
        rr, src = max(risk_static_original), "−20%静态（首张止损单未测，极端上界）"
    else:
        rr, src = None, ""
    risk_fail = False
    if rr is not None:
        over_s0 = rr > 2.0  # 阶段0：单笔风险额2%=每笔限亏1~2万（100万×2%=2万）
        over_p3 = rr > 1.5  # Phase3 流水线设计：单笔风险≤1.5%
        risk_fail = over_s0 or over_p3  # 任一阈值 FAIL 即风险闸 FAIL（fail-closed）
        tag = "FAIL" if risk_fail else "PASS"
        print(f"[风控判据·单笔风险] max {rr:.2f}% 原始权益（{src}）：阶段0 2%（每笔限亏≤2万）"
              f"→ {'FAIL' if over_s0 else 'PASS'}；"
              f"Phase3 ≤1.5% → {'FAIL' if over_p3 else 'PASS'}")
    # 总闸 AND（小尼 P2 收尾项 2 · 12-31）：回撤与单笔风险分列输出判据，
    # 任一 FAIL ⇒ 总 verdict=FAIL 且退出码非 0（防回撤 PASS 而单笔 FAIL 时 rc=0 放行机读闸）
    verdict = "PASS" if (not dd_fail and not risk_fail) else "FAIL"
    print(f"[总闸] 回撤 {'PASS' if not dd_fail else 'FAIL'} AND 单笔风险 "
          f"{'PASS' if not risk_fail else 'FAIL'} → 总 verdict={verdict}")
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
    ap.add_argument("--first-sl-dir", default="user_data/backtest_results",
                    help="首张止损单 sidecar 目录（策略 after_fill 记录 _first_sl_*.json）")
    args = ap.parse_args()
    sys.exit(main(args.zip_path, args.caliber, args.equity, args.first_sl_dir))

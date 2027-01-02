# -*- coding: utf-8 -*-
"""A0-M 双成本基线重算（横向条款 §7 第 0 步，龙哥 01-02 裁「按钉死执行」）。

钉死口径（xiaoke_cost_stats_terms_20270102.md §1）：
  - A0-M = A0 七年 1777 笔剔除 3 笔封板止损（SA 2021-07-28 / JM 2022-12-05 /
    MA 2026-03-18，触板 bar 止损成交=回测假象）→ 1774 笔
  - 套一（A0-M₁）: 统一成交额比例费 6.33e-05/边 + 零滑点（回测现用口径）
  - 套二（A0-M₂）: 国内期货真实付价（cn_cost primary）+ 每边 1 tick 滑点
  - 配对纪律: 模块套一 vs A0-M₁、模块套二 vs A0-M₂，不得跨套配对
  - 验证锚（小克推算，0.02% 估算口径）: A0-M₁ ≈ −0.0176R、A0-M₂ ≈ −0.052R
    （=M₁−0.034R/1tick 估算）——**真实 1 tick（品种 price_tick）修正后：
    A0-M₂ = −0.0694R、1tick 差 = +0.0518R**（小尼 01-02 20:24 复算逐位确认）
"""
import json
import sys
import zipfile
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "user_data" / "strategies"))
sys.path.insert(0, str(ROOT / "scripts"))

from cn_cost import compute_cn_cost  # noqa: E402
from k4_acceptance import PAIR2SYM, _beijing_date, _hold_days, _load_specs  # noqa: E402

RESULTS = ROOT / "user_data" / "backtest_results"
TICK1_RATE = 6.33e-05  # 套一 成交额比例费/边
# （已移除 TICK1_SLIP=0.0002 死常量——套二滑点改走 cn_cost 的品种 price_tick×lots×2）
# 3 笔封板止损（scan_limit_stop.py 全量扫描实锤，01-02）；pair 是币 pair，用 sym 匹配
EXCLUDE = {
    ("SA", "2021-07-28 14:00:00"),
    ("JM", "2022-12-05 14:00:00"),
    ("MA", "2026-03-18 13:00:00"),
}


def _mult_of(sym):
    return float(_load_specs()[sym]["multiplier"])


def load_a0():
    zps = sorted(RESULTS.glob("k4_A0-*.zip"))
    zp = zps[-1]
    with zipfile.ZipFile(zp) as z:
        main = [n for n in z.namelist() if n.endswith(".json") and "_config" not in n][0]
        d = json.loads(z.read(main))
    sname = [k for k in d["strategy"] if k.startswith("ChanSmartMoney")][0]
    return zp, d["strategy"][sname]["trades"]


def first_sl_for(zp):
    from k4_acceptance import load_arm
    return load_arm(zp)[1]


def rows_a0m(trades, first_sl):
    """剔除 3 笔封板后，逐笔算套一/套二净利与 R。"""
    rows = []
    for t in trades:
        pair, close_d = t["pair"], str(t["close_date"])
        sym = PAIR2SYM[pair]
        # 封板笔判定（scan 实锤的 3 笔，按 sym + close_date 前 19 字符）
        is_excl = any(sym == s and close_d.startswith(cd) for s, cd in EXCLUDE)
        lots = int(round(t["amount"] / _mult_of(sym)))
        close_today = _beijing_date(t["open_date"]) == _beijing_date(t["close_date"])
        direction = -1.0 if t.get("is_short") else 1.0
        notional = t["amount"] * float(t["open_rate"])
        gross = (float(t["close_rate"]) - float(t["open_rate"])) * t["amount"] * direction
        # 套一：成交额比例费 6.33e-05/边 ×2，零滑点（USDT 口径）
        net1 = gross - 2 * TICK1_RATE * notional
        # 套二：真实付价费（cn_cost primary）+ 每边 1 tick 滑点（品种 price_tick×lots×2）
        # （横向条款「1 tick」= 品种最小变动价位；0.02% 只是 L19 的估算注，非钉死值）
        cb2 = compute_cn_cost(sym, float(t["open_rate"]), float(t["close_rate"]),
                              lots=lots, side="short" if t.get("is_short") else "long",
                              close_today=close_today, slip_ticks=1, caliber="primary")
        net2 = gross - cb2.fee_open - cb2.fee_close - cb2.slip
        # 风险：|open − first_sl| × amount（币口径，套一套二同分母）
        sl = None
        if first_sl:
            from k4_acceptance import _sl_key
            e = first_sl.get(pair, {}).get(
                _sl_key(pair, t["open_date"], bool(t.get("is_short"))))
            if e is not None:
                sl = float(e)
        risk = None if sl is None else abs(float(t["open_rate"]) - sl) * t["amount"]
        rows.append({
            "pair": pair, "sym": sym, "net1": net1, "net2": net2,
            "risk": risk, "excluded": is_excl,
            "year": int(_beijing_date(t["open_date"])[:4]),
        })
    return rows


def report(name, rows, key, risk_key="risk"):
    rs = [r for r in rows if not r["excluded"] and r[risk_key] and r[risk_key] > 0]
    n = len(rs)
    total = sum(r[key] for r in rs)
    exp = sum(r[key] / r[risk_key] for r in rs) / n if n else float("nan")
    exp_cnw = sum(r[key] for r in rs) / sum(r[risk_key] for r in rs) if rs else float("nan")
    wins = sum(1 for r in rs if r[key] > 0)
    # PF 简化（赢笔净利和/亏笔净利和绝对值）
    gw = sum(r[key] for r in rs if r[key] > 0)
    gl = -sum(r[key] for r in rs if r[key] < 0)
    pf = gw / gl if gl else float("inf")
    print(f"[{name}] {n}笔(剔除{len(rows)-n}) 净利 {total:,.2f} "
          f"expectancy {exp:.4f}R(等权) {exp_cnw:.4f}R(金额加权) "
          f"PF {pf:.4f} 胜率 {wins/n:.1%}")
    for y0, y1, lab in [(2020, 2022, "2020-22"), (2023, 2024, "2023-24"),
                        (2025, 2026, "2025-26")]:
        seg = [r for r in rs if y0 <= r["year"] <= y1]
        if seg:
            e = sum(r[key] / r[risk_key] for r in seg) / len(seg)
            print(f"  {lab}: {len(seg)}笔 净利 {sum(r[key] for r in seg):,.2f} R {e:+.4f}")
    return exp


def main():
    arm = sys.argv[1] if len(sys.argv) > 1 else "A0"
    zps = sorted(RESULTS.glob(f"k4_{arm}-*.zip"))
    if not zps:
        print(f"无 {arm} 产物")
        return
    zp = zps[-1]
    with zipfile.ZipFile(zp) as z:
        mainj = [n for n in z.namelist() if n.endswith(".json") and "_config" not in n][0]
        d = json.loads(z.read(mainj))
    sname = [k for k in d["strategy"] if k.startswith("ChanSmartMoney")][0]
    trades = d["strategy"][sname]["trades"]
    first_sl = first_sl_for(zp)
    rows = rows_a0m(trades, first_sl)
    print(f"{arm} 产物 {zp.name}, {len(trades)} 笔, sidecar={first_sl is not None}")
    e1 = report(f"{arm}-M₁(套一 6.33e-05零滑点)", rows, "net1")
    e2 = report(f"{arm}-M₂(套二 真实付价+1tick)", rows, "net2")
    print(f"\n{arm} 双成本: M₁ {e1:+.4f}R / M₂ {e2:+.4f}R (1tick差 {e1-e2:+.4f}R)")
    if arm == "A0":
        print(f"验证锚: A0-M₁≈−0.0176R 实测 {e1:+.4f}R; "
              f"A0-M₂ 真实tick修正值 −0.0694R 实测 {e2:+.4f}R "
              f"(0.02%估算锚−0.052R已废弃,1tick差 {e1-e2:+.4f}R)")


if __name__ == "__main__":
    main()

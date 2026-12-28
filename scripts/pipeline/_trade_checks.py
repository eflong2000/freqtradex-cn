"""B-09 / P2-1 repro trade-level 三查（纯函数，供 p3_repro.compare 与持久测试共用）

小尼第 2 轮复验 P2-1 补全：
  ① 明细全量字段完整（非前 5 笔抽查）——pair/open_date/profit_abs/profit_ratio/is_short
  ② 先判 NaN 再算 Σ（NaN 与任何数比较均 False，必须先排除）
  ③ Σprofit_abs 与 profit_total_abs 自洽（1e-6）
  ④ trades 非 list（摘要形态）/空列表 → fail-closed 不 skip
"""
import math

REQUIRED_FIELDS = ("pair", "open_date", "profit_abs", "profit_ratio", "is_short")


def check_trade_level(trades, baseline_trades: int, profit_total_abs: float) -> tuple[bool, list]:
    """trade-level 三查。返回 (ok, 消息列表)；任一查不过即 ok=False 且给出原因。

    trades: 明细列表（或非 list 摘要形态）
    baseline_trades: 基准笔数（明细笔数必须等于它）
    profit_total_abs: zip 汇总的 Σ 值（与逐笔重算比对）
    """
    msgs = []
    if not isinstance(trades, list):
        msgs.append(f"❌ trades 非明细列表（type={type(trades).__name__}）——无法逐笔校验，fail-closed")
        return False, msgs
    if not trades:
        msgs.append("❌ 明细为空列表（0 笔）")
        return False, msgs
    # ① 全量字段扫描
    miss = sorted({k for t in trades for k in REQUIRED_FIELDS if k not in t})
    if miss:
        msgs.append(f"❌ 明细缺字段: {miss}（全量 {len(trades)} 笔扫描）")
        return False, msgs
    # 明细笔数 == 基准笔数
    if len(trades) != baseline_trades:
        msgs.append(f"❌ 明细笔数 {len(trades)} ≠ 基准 {baseline_trades}")
        return False, msgs
    # ② 先判 NaN（NaN 会污染 Σ，必须先排除）
    nan_cnt = sum(1 for t in trades if math.isnan(float(t["profit_abs"])))
    if nan_cnt:
        msgs.append(f"❌ profit_abs NaN {nan_cnt} 笔")
        return False, msgs
    # ③ Σ 自洽
    tot = sum(t["profit_abs"] for t in trades)
    drift = abs(tot - profit_total_abs)
    if drift > 1e-6:
        msgs.append(f"❌ Σprofit_abs {tot:.6f} ≠ profit_total_abs {profit_total_abs:.6f}"
                    f"（差 {drift:.2e} > 1e-6，明细与汇总不自洽）")
        return False, msgs
    msgs.append(f"✅ {len(trades)} 笔明细：全量字段完整 + 零 NaN + Σprofit_abs 自洽（漂移 {drift:.2e}）")
    return True, msgs

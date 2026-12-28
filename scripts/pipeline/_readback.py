"""P1-A：zip 读回验证公共模块（timerange 读回死代码修复）

小尼第 2 轮复验（12-28 龙哥裁）：原实现读 zip 顶层 backtest_start——
顶层无此键（真实值在 d["strategy"][策略名]["backtest_start"] 且为字符串，
实测形态 '2024-03-01 00:00:00'），恒 None → isinstance 检查不命中 → 静默跳过 = 死代码。

修复：
  - 读嵌套路径 d["strategy"][strategy]["backtest_start"]（字符串形态断言）
  - 字符串解析日期与预期 timerange 起点比较
  - zip 内 timerange 字段（实测 '20240301-20260920'，与请求同格式）逐字比对
  - 四阶段（repro/wf/ablation/shadow）全接；「改 timerange 必炸」造牙见 tests/test_readback.py
"""
from datetime import datetime


def verify_timerange_readback(d: dict, strategy: str, expected_timerange: str) -> None:
    """从回测 zip JSON 读回并验证 timerange；任何不一致 raise RuntimeError（fail-closed）。

    expected_timerange: "YYYYMMDD-YYYYMMDD"（本次请求值）。
    """
    # ① 嵌套路径读回（真实值在 strategy 块内，zip 顶层无此键）
    try:
        s = d["strategy"][strategy]
    except (KeyError, TypeError) as e:
        raise RuntimeError(
            f"[readback] d['strategy'][{strategy!r}] 缺失（{e}）——zip 读回失败") from e
    # ② backtest_start 读回 + 字符串形态断言
    try:
        bs = s["backtest_start"]
    except KeyError as e:
        raise RuntimeError(
            f"[readback] strategy 块内 backtest_start 缺失（{e}）——zip 读回失败") from e
    if not isinstance(bs, str):
        raise RuntimeError(
            f"[readback] backtest_start 非字符串（type={type(bs).__name__}）——形态不符即拒")
    # ③ 字符串解析：日期部分与预期起点比较
    try:
        got_date = datetime.strptime(bs[:10], "%Y-%m-%d").date()
    except ValueError as e:
        raise RuntimeError(
            f"[readback] backtest_start {bs!r} 无法解析（{e}）——zip 读回失败") from e
    parts = expected_timerange.split("-")
    if len(parts) != 2 or len(parts[0]) != 8:
        raise RuntimeError(
            f"[readback] 预期 timerange 形态非法: {expected_timerange!r}（须 YYYYMMDD-YYYYMMDD）")
    exp_date = datetime.strptime(parts[0], "%Y%m%d").date()
    if got_date != exp_date:
        raise RuntimeError(
            f"[readback] backtest_start={bs!r}（{got_date}）≠ 请求起点 {parts[0]}"
            f"（{exp_date}）——改 timerange 必炸")
    # ④ zip 内 timerange 字段逐字比对（存在则必须等于请求值）
    if "timerange" in s:
        if s["timerange"] != expected_timerange:
            raise RuntimeError(
                f"[readback] zip timerange={s['timerange']!r} ≠ 请求 {expected_timerange}"
                f"——改 timerange 必炸")
    else:
        raise RuntimeError(
            "[readback] strategy 块内 timerange 字段缺失——zip 读回失败")

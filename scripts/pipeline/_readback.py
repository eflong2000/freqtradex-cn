"""P1-A：zip 读回验证公共模块（timerange 读回死代码修复 + 首锚语义修正）

小尼第 2 轮复验（12-28 龙哥裁）：原实现读 zip 顶层 backtest_start——
顶层无此键（真实值在 d["strategy"][策略名]["backtest_start"] 且为字符串，
实测形态 '2024-03-01 00:00:00'），恒 None → isinstance 检查不命中 → 静默跳过 = 死代码。

码哥 12-29 复验（P1，阻断）：首锚「backtest_start == 请求 timerange 起点」语义错——
freqtrade 的 backtest_start 是**实际数据起点**（受数据缺失影响），不等于请求起点。
实测 zw24 数据 1 月缺失、2-12 才有首 bar：timerange=20200102-20261225（请求值），
backtest_start='2020-02-12 16:00:00' → 判相等必误炸，四阶段真实跑全部无法闭环。

修复后双锚语义：
  - 首锚（方向性）：backtest_start 日期 ≥ 请求起点日期——数据起点可晚于请求起点
    （数据缺失），但**不早于**请求起点（早于=回测窗口早于请求=改 timerange 或引擎异常→炸）
  - 主锚（逐字）：zip timerange 字段 == 请求值——覆盖全部改 timerange 场景
「改 timerange 必炸」由主锚全兜；首锚只做方向性防御。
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
    # ③ 预期 timerange 形态
    parts = expected_timerange.split("-")
    if len(parts) != 2 or len(parts[0]) != 8:
        raise RuntimeError(
            f"[readback] 预期 timerange 形态非法: {expected_timerange!r}（须 YYYYMMDD-YYYYMMDD）")
    exp_date = datetime.strptime(parts[0], "%Y%m%d").date()
    # ④ 首锚（方向性）：backtest_start=实际数据起点（受数据缺失影响，可晚于请求起点——
    #    zw24 实测 2-12 才有首 bar vs 请求 1-02 放行）；早于请求起点=改 timerange/异常 → 炸
    try:
        got_date = datetime.strptime(bs[:10], "%Y-%m-%d").date()
    except ValueError as e:
        raise RuntimeError(
            f"[readback] backtest_start {bs!r} 无法解析（{e}）——zip 读回失败") from e
    if got_date < exp_date:
        raise RuntimeError(
            f"[readback] backtest_start={bs!r}（{got_date}）早于请求起点 {parts[0]}"
            f"（{exp_date}）——改 timerange 必炸（回测窗口早于请求）")
    # ⑤ 主锚（逐字）：zip 内 timerange 字段与请求值逐字比对（覆盖全部改 timerange 场景）
    if "timerange" in s:
        if s["timerange"] != expected_timerange:
            raise RuntimeError(
                f"[readback] zip timerange={s['timerange']!r} ≠ 请求 {expected_timerange}"
                f"——改 timerange 必炸")
    else:
        raise RuntimeError(
            "[readback] strategy 块内 timerange 字段缺失——zip 读回失败")

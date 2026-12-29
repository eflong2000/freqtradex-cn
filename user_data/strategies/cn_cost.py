# -*- coding: utf-8 -*-
"""Phase 3.2 S3 · 国内期货成本计算模块（策略层，不触 scripts/pipeline/ 管道层）

数据源：user_data/configs/cn_futures_specs.json（S1 落码，交易所基准 + 加收档位）
口径（龙哥 12-29 C2 裁）：
  主口径 = 交易所基准手续费 × 加收档位 4（银河期货官网公开默认）
  平今/平昨三分：close_today=True 用平今档，否则平昨档
  滑点 = 跳数滑点法，与手续费独立建模（9-03 小尼教训，不合并合成跳数）
  保证金多空分列（S1 表 long/short）

用法：
  from cn_cost import CN_COST, compute_cn_cost
  cb = compute_cn_cost("AU", 800.0, 810.0, lots=1, side="long",
                       close_today=False, slip_ticks=1)
"""
import json
from dataclasses import dataclass
from pathlib import Path

SPECS_PATH = Path(__file__).resolve().parents[2] / "user_data" / "configs" / "cn_futures_specs.json"

_SPECS: dict = {}
_DEFAULT_OVERRIDE = False


def _load_specs() -> dict:
    """加载 S1 规格表（懒加载 + 进程内缓存）"""
    global _SPECS
    if not _SPECS:
        with open(SPECS_PATH, encoding="utf-8") as f:
            _SPECS = json.load(f)["specs"]
    return _SPECS


@dataclass
class CostBreakdown:
    """单笔成本明细（单位：元）"""
    symbol: str
    lots: int
    side: str                 # long / short
    close_today: bool
    slip_ticks: int
    notional: float           # 名义价值
    fee_open: float           # 开仓手续费（含档位）
    fee_close: float          # 平仓手续费（含档位，按平今/平昨三分）
    slip: float               # 滑点（跳数法，独立项）
    margin: float             # 占用保证金（多空分列）
    per_tick: float           # 每跳金额 = tick × 乘数


def _surcharge_factor(spec: dict) -> float:
    """加收档位：主口径 4×（银河官网默认）；_DEFAULT_OVERRIDE=True 时退回交易所基准 1×"""
    return 1.0 if _DEFAULT_OVERRIDE else float(spec.get("surcharge", {}).get("factor", 4.0))


def compute_cn_cost(symbol: str, entry_price: float, exit_price: float,
                    lots: int = 1, side: str = "long", close_today: bool = False,
                    slip_ticks: int = 1) -> CostBreakdown:
    """计算一笔国内期货开平仓的成本明细。

    :param symbol: 品种（AU/AG/JM/SC/M/MA/TA/RB/SA/RU，大小写不敏感）
    :param entry_price: 开仓价（信号价）
    :param exit_price: 平仓价（信号价）
    :param lots: 手数（整数）
    :param side: 方向 long/short
    :param close_today: 是否当日平仓（True 用平今档，False 平昨档）
    :param slip_ticks: 滑点跳数（开+平各扣 N 跳；N=0 无滑点）
    """
    specs = _load_specs()
    spec = specs.get(symbol.upper())
    if spec is None:
        raise KeyError(f"品种 {symbol} 不在 S1 规格表（cn_futures_specs.json）")

    mult = float(spec["multiplier"])
    tick = float(spec["price_tick"])
    factor = _surcharge_factor(spec)
    comm = spec["commission"]

    # 手续费：三分结构（开/平昨/平今）× 档位
    if comm["type"] == "fixed":
        fee_open_base = float(comm["open"])
        fee_close_base = float(comm["close_today"] if close_today else comm["close_yday"])
    elif comm["type"] == "ratio":
        fee_open_base = entry_price * mult * float(comm["open"])
        fee_close_base = exit_price * mult * float(comm["close_today"] if close_today else comm["close_yday"])
    else:
        raise ValueError(f"未知手续费结构 {comm['type']!r}（仅支持 fixed/ratio）")

    fee_open = fee_open_base * factor * lots
    fee_close = fee_close_base * factor * lots

    # 滑点：跳数法独立项（开+平各 N 跳）
    per_tick = tick * mult
    slip = 2 * slip_ticks * per_tick * lots

    # 名义价值与保证金（多空分列）
    notional = entry_price * mult * lots
    margin_rate = float(spec["margin_rate"][side])
    margin = notional * margin_rate

    return CostBreakdown(
        symbol=symbol.upper(), lots=lots, side=side, close_today=close_today,
        slip_ticks=slip_ticks, notional=notional, fee_open=fee_open,
        fee_close=fee_close, slip=slip, margin=margin, per_tick=per_tick,
    )


def max_lots_for_budget(symbol: str, price: float, budget: float, side: str = "long") -> int:
    """预算约束下可开最大整数手（保证金约束，多空分列）"""
    specs = _load_specs()
    spec = specs.get(symbol.upper())
    if spec is None:
        raise KeyError(f"品种 {symbol} 不在 S1 规格表")
    mult = float(spec["multiplier"])
    margin_rate = float(spec["margin_rate"][side])
    lots = int(budget // (price * mult * margin_rate))
    return max(lots, 1)


def get_price_tick(symbol: str) -> float:
    """查询品种最小变动价位（元/单位），供滑点回调使用"""
    specs = _load_specs()
    spec = specs.get(symbol.upper())
    if spec is None:
        raise KeyError(f"品种 {symbol} 不在 S1 规格表")
    return float(spec["price_tick"])

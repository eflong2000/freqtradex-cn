# -*- coding: utf-8 -*-
"""Phase 3.2 S3 · 国内期货成本计算模块（策略层，不触 scripts/pipeline/ 管道层）

数据源：user_data/configs/cn_futures_specs.json（S1 落码）
主口径（用户 2026-12-30 06:07 供图 + 06:09「同意」裁，覆盖 12-29 C2）：
  actual_fee = 6 品种大有实付价（AU/AG/JM/SC/M/RB，口径真相源主栏实测）
  user_ref_fee = 4 品种用户供图参考（MA/TA/SA/RU，表列 +0.01 元/手/边）
  原「交易所基准 + 加收档位 4×（银河默认）」退为备查/上界（caliber 参数可切）。
计费：单边费 = base(三分) + addon_per_side_per_lot × lots
  ratio base = 成交额 × 费率；fixed base = 每手元 × lots；主跑 factor=1。
平今/平昨按三分字段真值：AU 平今 0.06、AG 平今 0.00001（同开仓）、
  TA/RU 平今 0（免收）、SC 平今 0.03。
滑点 = 跳数滑点法，与手续费独立建模（9-03 小尼教训，不合并合成跳数）。
保证金多空分列（S1 表 long/short）。

用法：
  from cn_cost import compute_cn_cost, get_price_tick, max_lots_for_budget
  cb = compute_cn_cost("AU", 800.0, 810.0, lots=1, side="long",
                       close_today=False, slip_ticks=1)          # 主口径（默认）
  cb = compute_cn_cost("AG", ..., caliber="exchange_base")       # 备查：交易所基准
  cb = compute_cn_cost("AG", ..., caliber="surcharge4x")         # 备查：上界 4×
"""
import json
from dataclasses import dataclass
from pathlib import Path

SPECS_PATH = Path(__file__).resolve().parents[2] / "user_data" / "configs" / "cn_futures_specs.json"

_SPECS: dict = {}

VALID_CALIBERS = ("primary", "exchange_base", "surcharge4x")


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
    caliber: str              # primary / exchange_base / surcharge4x
    notional: float           # 名义价值
    fee_open: float           # 开仓手续费（主口径 base+addon；备查口径×档位）
    fee_close: float          # 平仓手续费（按平今/平昨三分）
    slip: float               # 滑点（跳数法，独立项）
    margin: float             # 占用保证金（多空分列）
    per_tick: float           # 每跳金额 = tick × 乘数


def _resolve_fee_spec(spec: dict, caliber: str) -> tuple[dict, float]:
    """按口径解析手续费块，返回 (费率块, 档位系数)。

    primary：actual_fee（大有实付价）或 user_ref_fee（用户供图参考），factor=1
    exchange_base：commission（交易所基准），factor=1
    surcharge4x：commission × surcharge.factor（银河默认上界）
    """
    if caliber == "primary":
        fee = spec.get("actual_fee") or spec.get("user_ref_fee")
        if fee is None:
            raise KeyError(f"{spec['cn_name']} 无 actual_fee/user_ref_fee 块（主口径不可算）")
        return fee, 1.0
    if caliber == "exchange_base":
        return spec["commission"], 1.0
    if caliber == "surcharge4x":
        return spec["commission"], float(spec.get("surcharge", {}).get("factor", 4.0))
    raise ValueError(f"未知口径 {caliber!r}（仅支持 {VALID_CALIBERS}）")


def _validate_inputs(lots: int, slip_ticks: int, side: str,
                     entry_price: float, exit_price: float) -> None:
    """入参校验：非法值 fail-loud，不静默算出荒谬成本"""
    # bool 是 int 子类（lots=True 会通过 isinstance(int)）——显式拒绝
    if isinstance(lots, bool) or not isinstance(lots, int) or lots <= 0:
        raise ValueError(f"lots 必须为正整数，得到 {lots!r}")
    if isinstance(slip_ticks, bool) or not isinstance(slip_ticks, int) or slip_ticks < 0:
        raise ValueError(f"slip_ticks 必须为非负整数，得到 {slip_ticks!r}")
    if side not in ("long", "short"):
        raise ValueError(f"side 仅支持 long/short，得到 {side!r}")
    if not isinstance(entry_price, (int, float)) or isinstance(entry_price, bool) or entry_price <= 0:
        raise ValueError(f"entry_price 必须为正数，得到 {entry_price!r}")
    if not isinstance(exit_price, (int, float)) or isinstance(exit_price, bool) or exit_price <= 0:
        raise ValueError(f"exit_price 必须为正数，得到 {exit_price!r}")


def compute_cn_cost(symbol: str, entry_price: float, exit_price: float,
                    lots: int = 1, side: str = "long", close_today: bool = False,
                    slip_ticks: int = 1, caliber: str = "primary") -> CostBreakdown:
    """计算一笔国内期货开平仓的成本明细。

    :param symbol: 品种（AU/AG/JM/SC/M/MA/TA/RB/SA/RU，大小写不敏感）
    :param entry_price: 开仓价（信号价）
    :param exit_price: 平仓价（信号价）
    :param lots: 手数（正整数）
    :param side: 方向 long/short
    :param close_today: 是否当日平仓（True 用平今档，False 平昨档）
    :param slip_ticks: 滑点跳数（开+平各扣 N 跳；N=0 无滑点）
    :param caliber: 口径 primary（主）/ exchange_base（备查）/ surcharge4x（上界备查）
    """
    _validate_inputs(lots, slip_ticks, side, entry_price, exit_price)
    if caliber not in VALID_CALIBERS:
        raise ValueError(f"未知口径 {caliber!r}（仅支持 {VALID_CALIBERS}）")

    specs = _load_specs()
    spec = specs.get(symbol.upper())
    if spec is None:
        raise KeyError(f"品种 {symbol} 不在 S1 规格表（cn_futures_specs.json）")

    mult = float(spec["multiplier"])
    tick = float(spec["price_tick"])
    fee_spec, factor = _resolve_fee_spec(spec, caliber)
    addon = float(fee_spec.get("addon_per_side_per_lot", 0.0))
    # commission 备查块用 type 字段，actual_fee/user_ref_fee 用 mode 字段——兼容读取
    mode = fee_spec.get("mode") or fee_spec.get("type")
    if mode not in ("fixed", "ratio"):
        raise ValueError(f"未知手续费结构 {mode!r}（仅支持 fixed/ratio）")

    # 手续费：三分结构（开/平昨/平今）× 档位 + addon×lots（主口径 user_ref_fee 每边 +0.01）
    if mode == "fixed":
        fee_open = (float(fee_spec["open"]) * factor + addon) * lots
        fee_close_base = float(fee_spec["close_today"] if close_today else fee_spec["close_yday"])
        fee_close = (fee_close_base * factor + addon) * lots
    else:
        fee_open = (entry_price * mult * float(fee_spec["open"]) * factor + addon) * lots
        fee_close_base = float(fee_spec["close_today"] if close_today else fee_spec["close_yday"])
        fee_close = (exit_price * mult * fee_close_base * factor + addon) * lots

    # 滑点：跳数法独立项（开+平各 N 跳）
    per_tick = tick * mult
    slip = 2 * slip_ticks * per_tick * lots

    # 名义价值与保证金（多空分列）
    notional = entry_price * mult * lots
    margin_rate = float(spec["margin_rate"][side])
    margin = notional * margin_rate

    return CostBreakdown(
        symbol=symbol.upper(), lots=lots, side=side, close_today=close_today,
        slip_ticks=slip_ticks, caliber=caliber, notional=notional, fee_open=fee_open,
        fee_close=fee_close, slip=slip, margin=margin, per_tick=per_tick,
    )


def max_lots_for_budget(symbol: str, price: float, budget: float, side: str = "long") -> int:
    """预算约束下可开最大整数手（保证金约束，多空分列）。

    预算不足一手（含 0/负数）→ 返回 0（拒开，不强行 1 手超保证金）。
    """
    specs = _load_specs()
    spec = specs.get(symbol.upper())
    if spec is None:
        raise KeyError(f"品种 {symbol} 不在 S1 规格表")
    if budget <= 0:
        return 0
    mult = float(spec["multiplier"])
    margin_rate = float(spec["margin_rate"][side])
    per_lot = price * mult * margin_rate
    # 除法 + 容差吸收浮点误差（恰好一手时 2006.2/2006.199999... = 0.9999999 不得误判 0）
    lots = int(budget / per_lot + 1e-6)
    return lots if lots > 0 else 0


def get_price_tick(symbol: str) -> float:
    """查询品种最小变动价位（元/单位），供滑点回调使用"""
    specs = _load_specs()
    spec = specs.get(symbol.upper())
    if spec is None:
        raise KeyError(f"品种 {symbol} 不在 S1 规格表")
    return float(spec["price_tick"])


def get_multiplier(symbol: str) -> float:
    """查询品种合约乘数（单位/手），供整数手 stake 计算使用"""
    specs = _load_specs()
    spec = specs.get(symbol.upper())
    if spec is None:
        raise KeyError(f"品种 {symbol} 不在 S1 规格表")
    return float(spec["multiplier"])


def get_margin_rate(symbol: str, side: str = "long") -> float:
    """查询品种保证金率（多空分列），供 leverage 回调使用"""
    specs = _load_specs()
    spec = specs.get(symbol.upper())
    if spec is None:
        raise KeyError(f"品种 {symbol} 不在 S1 规格表")
    if side not in ("long", "short"):
        raise ValueError(f"side 仅支持 long/short，得到 {side!r}")
    return float(spec["margin_rate"][side])


# ---- 钱包名义化放大倍数（龙哥 12-30 裁死：依据写死，不得拍脑袋）----
# 依据：S1 规格表 10 品种交易所基准保证金率（多空分列）的**最小值** 7%
#   （M/MA/TA/RB 四品种 0.07；SA 0.08、RU 0.09、JM 0.12、AU/AG/SC 0.16）。
#   放大倍数 = 1 / 0.07 = 14.285714...。
# 用途：仅让保证金率公式 lots=floor(proposed/(价格×乘数×保证金率)) 在引擎内跑通
#   （引擎 stake≤可用余额不随 leverage 放大），**不代表实际杠杆**。
# 风险锚：折算系数 = 原始权益 / 名义化钱包，回测收益率/回撤/单笔风险
#   必须折算回原始权益口径（见 scripts/cn_cost_restate.py 对照表）。
NOMINAL_MULT = 1.0 / 0.07


def to_original_equity(nominal_amount: float) -> float:
    """【单一折算源 · 龙哥 12-31 裁死】名义化金额 → 原始权益口径金额。

    所有「名义化钱包/引擎金额 → 原始口径」的折算必须走本函数，禁止各处
    各写 /NOMINAL_MULT（12-31 量纲 bug 教训：risk 分支折了、margin 分支漏折，
    保证金约束放大 14.28 倍形同虚设——单一入口 + 跨分支测试堵复发）。
    折算系数 = 1 / NOMINAL_MULT = 0.07（原始权益/名义化钱包）。
    """
    if nominal_amount <= 0:
        return 0.0
    return nominal_amount / NOMINAL_MULT


def max_lots_nominal(symbol: str, price: float, budget: float) -> int:
    """【已废弃 · 12-30 龙哥裁】名义全额口径被保证金率口径取代
    （max_lots_for_budget）。保留此 stub 防历史引用断裂。"""
    specs = _load_specs()
    spec = specs.get(symbol.upper())
    if spec is None:
        raise KeyError(f"品种 {symbol} 不在 S1 规格表")
    if budget <= 0 or price <= 0:
        return 0
    per_lot = price * float(spec["multiplier"])
    lots = int(budget / per_lot + 1e-6)
    return lots if lots > 0 else 0

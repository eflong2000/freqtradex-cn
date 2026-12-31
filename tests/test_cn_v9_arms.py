# -*- coding: utf-8 -*-
"""v9 机制造牙（龙哥 12-31 预注册冻结 + 小克放行落码 + 小尼第 20 轮复验钉死口径）

裁死锚：
  1. haircut 主臂：单笔预算 × scale[sym]（品种特定，P99 解释 B 冻结值），
     未知品种不缩放（scale.get 默认 1.0）；组合 4%/2% cap 不乘（haircut 只缩单笔）。
  2. 对照臂 static：单笔预算 × 0.1484 全品种统一。
  3. ArmA：DD = (raw_peak − raw_total) / 1_000_000（冻结式 abs/1M 绝对差额，
     非相对比例——相对口径下名义/原始缩放约掉致零触发，小尼第 20 轮钉死）。
     档位 5/10/15 → 0.75/0.5/0.25 乘在组合 cap（4%/2%），单笔 1.5% 不动；
     对称恢复（DD 回落 scale 回升）；peak 只升不降。
     区分牙（小尼反例）：raw 新高 1.5m → 回落 1.3m：相对 13.33%→0.50（错）；
     绝对 (1.5m−1.3m)/1m=20% → 0.25（对）。
  4. ArmC：单笔 1.5% 预算**不变**，组合 cap ×0.5（4%→2%/2%→1%）。
  5. 门控（haircut_gate）：UTC 6/14 时（北京 14/22 时=休市前 1h）custom_stake_amount
     返 0；其他时段正常；非 gate 模式不受时段影响。
  6. V9_MODE=None（基线）：预算与 v8c 完全一致（零变化回归）。

运行：.venv/Scripts/python.exe -m unittest discover -s tests -v
"""
import sys
import unittest
from pathlib import Path
from unittest import mock

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "user_data" / "strategies"))
sys.path.insert(0, str(ROOT / "scripts"))

from cn_cost import NOMINAL_MULT  # noqa: E402
from ChanSmartMoneyStrategyCN import ChanSmartMoneyStrategyCN  # noqa: E402
from ChanSmartMoneyV9Haircut import ChanSmartMoneyV9Haircut  # noqa: E402
from ChanSmartMoneyV9Static import ChanSmartMoneyV9Static  # noqa: E402
from ChanSmartMoneyV9ArmA import ChanSmartMoneyV9ArmA  # noqa: E402
from ChanSmartMoneyV9ArmC import ChanSmartMoneyV9ArmC  # noqa: E402
from ChanSmartMoneyV9HaircutGate import ChanSmartMoneyV9HaircutGate  # noqa: E402

WALLET = 1000000.0 * NOMINAL_MULT  # 14285714 名义
BASE_BUDGET = 1000000.0 * 0.015   # 15000 元/笔


def _make(cls, wallet=None):
    """构造策略实例：不经 __init__，手工注入 config 与 wallets mock。"""
    s = object.__new__(cls)
    s.config = {"dry_run_wallet": wallet if wallet is not None else WALLET}
    s.dp = mock.Mock()
    s.dp.get_analyzed_dataframe = lambda pair, tf: (pd.DataFrame(), {})
    s.wallets = mock.Mock()
    return s


class TestV9BudgetScale(unittest.TestCase):
    """单笔预算缩放：haircut 品种特定 / static 统一 / armc 单笔不变 / 基线不变。"""

    def test_baseline_unchanged(self):
        s = _make(ChanSmartMoneyStrategyCN)
        self.assertAlmostEqual(s._risk_budget("AU"), BASE_BUDGET, places=6)

    def test_haircut_pair_specific(self):
        s = _make(ChanSmartMoneyV9Haircut)
        self.assertAlmostEqual(s._risk_budget("AU"), BASE_BUDGET * 0.1718, places=4)
        self.assertAlmostEqual(s._risk_budget("AG"), BASE_BUDGET * 0.1176, places=4)
        self.assertAlmostEqual(s._risk_budget("SA"), BASE_BUDGET * 0.2090, places=4)
        # 品种间有差异（品种特定，非等权）
        self.assertNotAlmostEqual(s._risk_budget("AU"), s._risk_budget("SA"), places=2)

    def test_haircut_unknown_sym_unscaled(self):
        s = _make(ChanSmartMoneyV9Haircut)
        self.assertAlmostEqual(s._risk_budget("XX"), BASE_BUDGET, places=6)

    def test_static_uniform(self):
        s = _make(ChanSmartMoneyV9Static)
        for sym in ["AU", "AG", "SC"]:
            self.assertAlmostEqual(s._risk_budget(sym), BASE_BUDGET * 0.1484, places=4)

    def test_armc_single_trade_budget_unchanged(self):
        """ArmC 单笔 1.5% 不变（小尼第 20 轮钉：单笔×0.5=实现偏离，须删）。"""
        s = _make(ChanSmartMoneyV9ArmC)
        self.assertAlmostEqual(s._risk_budget("AU"), BASE_BUDGET, places=6)


class TestArmAScale(unittest.TestCase):
    """ArmA DD 分层：冻结式 (raw_peak−raw_total)/1M 绝对差额；档位/恢复/peak 单调。"""

    def _total(self, s, v):
        s.wallets.get_total_stake_amount = lambda: float(v)
        return s._arm_a_scale()

    def test_abs_formula_distinguishing(self):
        """区分牙（小尼反例）：raw 新高 150万→回落 130万：
        相对 13.33%→0.50（旧错口径）；冻结绝对 (1.5m−1.3m)/1m=20%→0.25（对）。"""
        s = _make(ChanSmartMoneyV9ArmA)
        self._total(s, 1500000.0)                    # 新 peak（raw）
        self.assertEqual(self._total(s, 1300000.0), 0.25)  # 绝对 DD=20% → 0.25

    def test_v8c_level_dd_triggers(self):
        """v8c 路径：raw 峰值 14,998,431 → 低谷 14,717,498（小尼实读引擎 wallet），
        绝对 DD=(14,998,431−14,717,498)/1m=28.09% → 0.25 档（旧相对口径 1.87% 零触发）。"""
        s = _make(ChanSmartMoneyV9ArmA)
        self._total(s, 14998431.0)
        self.assertEqual(self._total(s, 14717498.0), 0.25)

    def test_tiers(self):
        s = _make(ChanSmartMoneyV9ArmA)
        self._total(s, WALLET)                       # peak = 1428.57万 raw
        self.assertEqual(self._total(s, WALLET), 1.0)          # DD=0
        self.assertEqual(self._total(s, WALLET - 40000), 1.0)  # DD=4% <5%
        self.assertEqual(self._total(s, WALLET - 60000), 0.75)  # DD=6% → 0.75
        self.assertEqual(self._total(s, WALLET - 110000), 0.5)  # DD=11% → 0.5
        self.assertEqual(self._total(s, WALLET - 200000), 0.25)  # DD=20% → 0.25

    def test_symmetric_recovery(self):
        s = _make(ChanSmartMoneyV9ArmA)
        self._total(s, WALLET)                    # 先立 peak
        self._total(s, WALLET - 200000)           # DD=20% → 0.25
        self.assertEqual(self._total(s, WALLET - 100000), 0.5)  # 回 10% → 0.5
        self.assertEqual(self._total(s, WALLET - 10000), 1.0)   # 回 1% → 1.0

    def test_peak_monotonic(self):
        """peak 只升不降：新高后 DD 以新高为基准。"""
        s = _make(ChanSmartMoneyV9ArmA)
        self._total(s, WALLET + 300000)           # 新 peak
        self.assertEqual(s._arm_a_peak, WALLET + 300000)
        self._total(s, WALLET + 300000 - 104800)  # 自新 peak 跌 104,800=10.48% → 0.5
        self.assertEqual(s._arm_a_scale(), 0.5)

    def test_comb_cap_mult_modes(self):
        self.assertEqual(_make(ChanSmartMoneyStrategyCN)._v9_comb_cap_mult(), 1.0)
        self.assertEqual(_make(ChanSmartMoneyV9Haircut)._v9_comb_cap_mult(), 1.0)
        self.assertEqual(_make(ChanSmartMoneyV9ArmC)._v9_comb_cap_mult(), 0.5)
        a = _make(ChanSmartMoneyV9ArmA)
        a.wallets.get_total_stake_amount = lambda: float(WALLET)
        self.assertEqual(a._v9_comb_cap_mult(), 1.0)
        a.wallets.get_total_stake_amount = lambda: float(WALLET - 80000)
        self.assertEqual(a._v9_comb_cap_mult(), 0.75)  # DD=8% → 0.75（≥5% 且 <10%）


class TestGate(unittest.TestCase):
    """时段门控：UTC 6/14 时返 0；其他时段不受影响；非 gate 模式不受时段影响。"""

    def _stake_at(self, cls, hour, mode_expected_not_none):
        s = _make(cls)
        # first_stop 正常路径 mock：直接构造 memo 场景太重，走门控分支前的
        # custom_stake_amount 全程——需要 _first_stop_for_stake 返回非 None。
        s._first_stop_for_stake = mock.Mock(return_value=100.0)
        s._open_nominal_risk = lambda sym=None: 0.0
        from cn_cost import get_multiplier, get_price_tick
        ts = pd.Timestamp(f"2025-01-02 {hour:02d}:00:00", tz="UTC")
        r = s.custom_stake_amount(
            pair="XRP/USDT:USDT", current_time=ts, current_rate=100.0,
            proposed_stake=30000.0, min_stake=10.0, max_stake=WALLET,
            leverage=1.0, entry_tag="smc_chan_3a", side="long")
        return r

    def test_gate_hours_blocked(self):
        for hour in (6, 14):
            r = self._stake_at(ChanSmartMoneyV9HaircutGate, hour, True)
            self.assertEqual(r, 0.0, f"UTC{hour} 应被门控拦截")

    def test_other_hours_pass(self):
        for hour in (1, 5, 7, 13, 15):
            r = self._stake_at(ChanSmartMoneyV9HaircutGate, hour, True)
            self.assertGreater(r, 0.0, f"UTC{hour} 不应被拦截")

    def test_non_gate_mode_unaffected(self):
        for cls in (ChanSmartMoneyStrategyCN, ChanSmartMoneyV9Haircut):
            r = self._stake_at(cls, 14, True)
            self.assertGreater(r, 0.0, "非 gate 模式 UTC14 不应被拦截")


if __name__ == "__main__":
    unittest.main()

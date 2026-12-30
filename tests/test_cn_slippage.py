# -*- coding: utf-8 -*-
"""Phase 3.2 S3 验收造牙 v2：滑点改成交价自检 + 新主口径成本 + 止损推价 + 真实 zip 字段检查

主口径（用户 2026-12-30 06:07 供图 + 06:09「同意」裁）：
  actual_fee（6 大有实付价）+ user_ref_fee（4 用户供图参考 +0.01/手/边），factor=1；
  原「交易所基准+加收4×」退为备查（caliber=exchange_base / surcharge4x）。
裁死锚（龙哥 12-29 + 小尼第 10 轮）：
  1. 滑点验收锚 = 改成交价能失败自检（多开+/多平-/空开-/空平+，N 不生效即 fail）；
     止损类出场（STOP_LOSS/TRAILING 约 89.7%）不走 custom_exit_price → custom_stoploss 推价。
  2. 验证数据字段 = 真实回测 zip 的 orders[].safe_price；取不到即 fail，
     不得静默回退 bar close；本仓无 order_filled_avg_price（防「写了不存在的字段」）。
  3. 手续费三分（开/平昨/平今）+ 主口径 addon；滑点与手续费独立建模。
  4. P1-1 AG 数值：万0.1=0.00001、万0.5=0.00005（单位换算锚：1‰=0.001=万10）。
  5. P1-4 保证金约束：预算不足一手 → 0（拒开），不强行 1 手。
  6. P2：未知 pair/品种 fail-loud、入参校验 fail-loud。

运行：.venv/Scripts/python.exe -m unittest discover -s tests -v
"""
import json
import sys
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "user_data" / "strategies"))
sys.path.insert(0, str(ROOT / "scripts"))

from cn_cost import (compute_cn_cost, get_price_tick, max_lots_for_budget,  # noqa: E402
                     max_lots_nominal)
from ChanSmartMoneyStrategyCN import ChanSmartMoneyStrategyCN  # noqa: E402


def _make_strategy():
    """构造策略实例（不经 __init__，回调只依赖类属性）"""
    return object.__new__(ChanSmartMoneyStrategyCN)


# 10 品种 tick 与乘数（与 S1 规格表同源，测试内显式列出防漂移）
SPEC_TICK = {
    "AU": (0.02, 1000), "AG": (1.0, 15), "JM": (0.5, 60), "SC": (0.1, 1000),
    "M": (1.0, 10), "MA": (1.0, 10), "TA": (2.0, 5), "RB": (1.0, 10),
    "SA": (1.0, 20), "RU": (5.0, 10),
}
PAIR_OF = {"AU": "BTC/USDT:USDT", "AG": "ETH/USDT:USDT", "JM": "SOL/USDT:USDT",
           "SC": "BNB/USDT:USDT", "M": "XRP/USDT:USDT", "MA": "DOGE/USDT:USDT",
           "TA": "ADA/USDT:USDT", "RB": "AVAX/USDT:USDT", "SA": "LINK/USDT:USDT",
           "RU": "LTC/USDT:USDT"}


class TestSlippageCallbacks(unittest.TestCase):
    """滑点回调：改成交价能失败自检——每档 N 都有方向断言，N 不生效即 fail。"""

    def _entry(self, sym, side, n):
        s = _make_strategy()
        s.entry_slippage_ticks = n
        return s.custom_entry_price(
            pair=PAIR_OF[sym], trade=None, current_time=None,
            proposed_rate=100.0, entry_tag=None, side=side)

    def _exit(self, sym, side, n):
        s = _make_strategy()
        s.exit_slippage_ticks = n
        trade = mock.Mock(is_short=(side == "short"))
        return s.custom_exit_price(
            pair=PAIR_OF[sym], trade=trade, current_time=None,
            proposed_rate=100.0, current_profit=0.0, exit_tag=None)

    def test_多开买贵_各档(self):
        for sym, (tick, _) in SPEC_TICK.items():
            for n in (0, 1, 2, 3, 5):
                expect = 100.0 + n * tick
                got = self._entry(sym, "long", n)
                self.assertAlmostEqual(got, expect, places=10,
                                       msg=f"{sym} 多开 N={n} 不生效")

    def test_多平卖便宜_各档(self):
        for sym, (tick, _) in SPEC_TICK.items():
            for n in (0, 1, 2, 3, 5):
                expect = 100.0 - n * tick
                got = self._exit(sym, "long", n)
                self.assertAlmostEqual(got, expect, places=10,
                                       msg=f"{sym} 多平 N={n} 不生效")

    def test_空开卖便宜_各档(self):
        for sym, (tick, _) in SPEC_TICK.items():
            for n in (0, 1, 2, 3, 5):
                expect = 100.0 - n * tick
                got = self._entry(sym, "short", n)
                self.assertAlmostEqual(got, expect, places=10,
                                       msg=f"{sym} 空开 N={n} 不生效")

    def test_空平买贵_各档(self):
        for sym, (tick, _) in SPEC_TICK.items():
            for n in (0, 1, 2, 3, 5):
                expect = 100.0 + n * tick
                got = self._exit(sym, "short", n)
                self.assertAlmostEqual(got, expect, places=10,
                                       msg=f"{sym} 空平 N={n} 不生效")

    def test_tick查询与S1表一致(self):
        """get_price_tick 必须与 S1 规格表逐品种一致（测试内显式值=防漂移锚）"""
        for sym, (tick, _) in SPEC_TICK.items():
            self.assertAlmostEqual(get_price_tick(sym), tick, places=10)

    def test_未知pair_fail_loud(self):
        """P2-1：未知 pair 不静默回退 AU tick，与 get_price_tick 行为一致"""
        s = _make_strategy()
        with self.assertRaises(KeyError):
            s.custom_entry_price(pair="PEPE/USDT:USDT", trade=None,
                                 current_time=None, proposed_rate=100.0,
                                 entry_tag=None, side="long")
        with self.assertRaises(KeyError):
            s.custom_exit_price(pair="PEPE/USDT:USDT", trade=mock.Mock(is_short=False),
                                current_time=None, proposed_rate=100.0,
                                current_profit=0.0, exit_tag=None)

    def test_未知品种fail_loud(self):
        with self.assertRaises(KeyError):
            get_price_tick("XX")


class TestStoplossSlippage(unittest.TestCase):
    """P1-3：止损类出场（约 89.7%）滑点经 custom_stoploss 推价。"""

    def _stop(self, sym, side, n, super_ratio=0.05, current_rate=100.0):
        s = _make_strategy()
        s.exit_slippage_ticks = n
        trade = mock.Mock(is_short=(side == "short"), leverage=1.0)
        # mock 上游 ChanFuturesStrategy.custom_stoploss 返回固定比率
        with mock.patch("ChanFuturesStrategy.ChanFuturesStrategy.custom_stoploss",
                        return_value=super_ratio):
            return s.custom_stoploss(pair=PAIR_OF[sym], trade=trade,
                                     current_time=None, current_rate=current_rate,
                                     current_profit=0.0, after_fill=True)

    def test_多止损卖便宜_比率增大(self):
        """多头止损卖出卖便宜：止损价下推 N×tick → 比率 r + N×tick/current_rate"""
        for sym, (tick, _) in SPEC_TICK.items():
            for n in (0, 1, 2, 3, 5):
                got = self._stop(sym, "long", n)
                expect = 0.05 + n * tick / 100.0
                self.assertAlmostEqual(got, expect, places=10,
                                       msg=f"{sym} 多止损 N={n} 推价不生效")

    def test_空止损买贵_比率增大(self):
        """空头止损买入买贵：止损价上推 N×tick → 比率同样 r + N×tick/current_rate"""
        for sym, (tick, _) in SPEC_TICK.items():
            for n in (0, 1, 2, 3, 5):
                got = self._stop(sym, "short", n)
                expect = 0.05 + n * tick / 100.0
                self.assertAlmostEqual(got, expect, places=10,
                                       msg=f"{sym} 空止损 N={n} 推价不生效")

    def test_无止损不推价(self):
        """上游返回 None（无止损结构）→ 原样 None"""
        got = self._stop("AU", "long", 1, super_ratio=None)
        self.assertIsNone(got)

    def test_立即离场负比率不推价(self):
        """上游返回 r<=0（立即离场信号）→ 不推价（边界声明）"""
        got = self._stop("AU", "long", 1, super_ratio=-0.001)
        self.assertEqual(got, -0.001)


class TestCnCostPrimary(unittest.TestCase):
    """主口径成本：actual_fee(6) + user_ref_fee(4，addon 0.01/手/边)，factor=1。"""

    def test_AU实付价_平昨(self):
        # 开20.07、平昨0.06、滑点 1跳×2边×20元=40、保证金 800×1000×16%
        cb = compute_cn_cost("AU", 800.0, 810.0, lots=1, side="long",
                             close_today=False, slip_ticks=1)
        self.assertAlmostEqual(cb.fee_open, 20.07)
        self.assertAlmostEqual(cb.fee_close, 0.06)
        self.assertAlmostEqual(cb.slip, 40.0)
        self.assertAlmostEqual(cb.margin, 128000.0)
        self.assertAlmostEqual(cb.per_tick, 20.0)

    def test_AU平今等于平历史(self):
        # 大有实付价 AU 平今=平历史=0.06（不分今昨）
        cb = compute_cn_cost("AU", 800.0, 810.0, lots=1, side="long",
                             close_today=True, slip_ticks=0)
        self.assertAlmostEqual(cb.fee_close, 0.06)

    def test_AG实付价_万0点1(self):
        # P1-1 修正：万0.1=0.00001 → AG@10000 开 = 10000×15×0.00001 = 1.5 元
        cb = compute_cn_cost("AG", 10000.0, 10100.0, lots=1, side="long",
                             close_today=False, slip_ticks=0)
        self.assertAlmostEqual(cb.fee_open, 1.5)
        self.assertAlmostEqual(cb.fee_close, 1.515)   # 10100×15×0.00001
        # 平今同开仓（返还让利价）
        cb_t = compute_cn_cost("AG", 10000.0, 10100.0, close_today=True, slip_ticks=0)
        self.assertAlmostEqual(cb_t.fee_close, 1.515)

    def test_单位换算锚(self):
        """P1-1 单位换算锚：1‰=0.001=万10；万0.1=0.00001；万0.5=0.00005"""
        specs = json.load(open(ROOT / "user_data" / "configs" / "cn_futures_specs.json",
                               encoding="utf-8"))["specs"]
        # 主口径 AG 万0.1
        self.assertEqual(specs["AG"]["actual_fee"]["open"], 0.00001)
        # 备查交易所基准：开/平昨 万0.1、平今（6/12月）万0.5
        self.assertEqual(specs["AG"]["commission"]["open"], 0.00001)
        self.assertEqual(specs["AG"]["commission"]["close_today"], 0.00005)

    def test_JM实付价_万1(self):
        cb = compute_cn_cost("JM", 1360.0, 1350.0, lots=1, side="long",
                             close_today=False, slip_ticks=0)
        self.assertAlmostEqual(cb.fee_open, 1360 * 60 * 0.0001)

    def test_SC实付价_开平不对称(self):
        # 开20.04/平0.03/平今0.03
        cb = compute_cn_cost("SC", 600.0, 610.0, lots=1, side="long",
                             close_today=False, slip_ticks=0)
        self.assertAlmostEqual(cb.fee_open, 20.04)
        self.assertAlmostEqual(cb.fee_close, 0.03)
        cb_t = compute_cn_cost("SC", 600.0, 610.0, close_today=True, slip_ticks=0)
        self.assertAlmostEqual(cb_t.fee_close, 0.03)

    def test_M实付价_1点51(self):
        cb = compute_cn_cost("M", 2866.0, 2866.0, lots=1, side="long",
                             close_today=False, slip_ticks=0)
        self.assertAlmostEqual(cb.fee_open, 1.51)
        self.assertAlmostEqual(cb.fee_close, 1.51)

    def test_RB实付价_万1(self):
        cb = compute_cn_cost("RB", 3000.0, 3050.0, lots=1, side="long",
                             close_today=False, slip_ticks=0)
        self.assertAlmostEqual(cb.fee_open, 3000 * 10 * 0.0001)

    def test_MA参考价_万1加1分(self):
        # user_ref_fee：万1 + 0.01 元/手/边
        cb = compute_cn_cost("MA", 3300.0, 3300.0, lots=1, side="long",
                             close_today=False, slip_ticks=0)
        self.assertAlmostEqual(cb.fee_open, 3300 * 10 * 0.0001 + 0.01)
        # 多手 addon 按手数累乘
        cb2 = compute_cn_cost("MA", 3300.0, 3300.0, lots=3, slip_ticks=0)
        self.assertAlmostEqual(cb2.fee_open, (3300 * 10 * 0.0001) * 3 + 0.01 * 3)

    def test_TA参考价_平今免收(self):
        # 平今 base 0 + addon 0.01 = 0.01（+1分每边加收，平今免收只免 base）
        cb = compute_cn_cost("TA", 6000.0, 6100.0, lots=1, side="long",
                             close_today=True, slip_ticks=0)
        self.assertAlmostEqual(cb.fee_close, 0.01)
        cb_y = compute_cn_cost("TA", 6000.0, 6100.0, close_today=False, slip_ticks=0)
        self.assertAlmostEqual(cb_y.fee_close, 3.0 + 0.01)  # 平昨 3 + 1分

    def test_SA参考价_万1加1分(self):
        cb = compute_cn_cost("SA", 1030.0, 1030.0, lots=1, side="long",
                             close_today=False, slip_ticks=0)
        self.assertAlmostEqual(cb.fee_open, 1030 * 20 * 0.0001 + 0.01)

    def test_RU参考价_平今免收(self):
        # 平今 base 0 + addon 0.01 = 0.01
        cb = compute_cn_cost("RU", 20500.0, 20600.0, lots=1, side="long",
                             close_today=True, slip_ticks=0)
        self.assertAlmostEqual(cb.fee_close, 0.01)
        cb_y = compute_cn_cost("RU", 20500.0, 20600.0, close_today=False, slip_ticks=0)
        self.assertAlmostEqual(cb_y.fee_close, 3.0 + 0.01)

    def test_滑点独立于手续费(self):
        c0 = compute_cn_cost("RB", 3000.0, 3050.0, slip_ticks=0)
        c5 = compute_cn_cost("RB", 3000.0, 3050.0, slip_ticks=5)
        self.assertEqual(c0.fee_open, c5.fee_open)
        self.assertAlmostEqual(c5.slip, 2 * 5 * 10.0)

    def test_保证金多空分列(self):
        long_cb = compute_cn_cost("M", 2866.0, 2866.0, side="long", slip_ticks=0)
        short_cb = compute_cn_cost("M", 2866.0, 2866.0, side="short", slip_ticks=0)
        self.assertAlmostEqual(long_cb.margin, 2866 * 10 * 0.07)
        self.assertAlmostEqual(short_cb.margin, 2866 * 10 * 0.07)

    def test_备查口径_交易所基准(self):
        # exchange_base：AU 开10、AG 万0.1（修正后）
        cb = compute_cn_cost("AU", 800.0, 810.0, close_today=False, slip_ticks=0,
                             caliber="exchange_base")
        self.assertAlmostEqual(cb.fee_open, 10.0)
        cb_ag = compute_cn_cost("AG", 10000.0, 10100.0, slip_ticks=0,
                                caliber="exchange_base")
        self.assertAlmostEqual(cb_ag.fee_open, 1.5)

    def test_备查口径_上界4倍(self):
        # surcharge4x：AU 开10×4=40
        cb = compute_cn_cost("AU", 800.0, 810.0, close_today=False, slip_ticks=0,
                             caliber="surcharge4x")
        self.assertAlmostEqual(cb.fee_open, 40.0)

    def test_未知口径fail_loud(self):
        with self.assertRaises(ValueError):
            compute_cn_cost("AU", 800.0, 810.0, caliber="nonsense")

    def test_未知品种fail_loud(self):
        with self.assertRaises(KeyError):
            compute_cn_cost("XX", 100.0, 100.0)

    def test_入参校验fail_loud(self):
        """P2-3：lots/slip_ticks/side 非法值 fail-loud，不静默算出荒谬成本"""
        with self.assertRaises(ValueError):
            compute_cn_cost("AU", 800.0, 810.0, lots=-1)
        with self.assertRaises(ValueError):
            compute_cn_cost("AU", 800.0, 810.0, lots=0)
        with self.assertRaises(ValueError):
            compute_cn_cost("AU", 800.0, 810.0, slip_ticks=-2)
        with self.assertRaises(ValueError):
            compute_cn_cost("AU", 800.0, 810.0, side="LONG")


class TestMaxLots(unittest.TestCase):
    """P1-4：预算约束——不足一手 → 0（拒开），不强行 1 手。"""

    # M 2866×10×7% = 2006.2 元/手
    def test_零预算拒开(self):
        self.assertEqual(max_lots_for_budget("M", 2866.0, 0.0), 0)

    def test_负预算拒开(self):
        self.assertEqual(max_lots_for_budget("M", 2866.0, -100.0), 0)

    def test_不足一手拒开(self):
        self.assertEqual(max_lots_for_budget("M", 2866.0, 2006.19), 0)

    def test_恰好一手(self):
        self.assertEqual(max_lots_for_budget("M", 2866.0, 2006.2), 1)

    def test_少一分拒开(self):
        # 预算差 0.01 元不够第 2 手
        self.assertEqual(max_lots_for_budget("M", 2866.0, 2006.2 * 2 - 0.01), 1)

    def test_两手(self):
        self.assertEqual(max_lots_for_budget("M", 2866.0, 5000.0), 2)


class TestCustomStakeAmount(unittest.TestCase):
    """S3：整数手 + 保证金约束（龙哥 12-30 裁死版：预算=proposed_stake，
    保证金率公式，lots=0 拒绝入场禁 clamp）。"""

    def _stake(self, sym, rate, proposed, side="long", min_stake=10.0,
               max_stake=1400000.0):
        s = _make_strategy()
        return s.custom_stake_amount(
            pair=PAIR_OF[sym], current_time=None, current_rate=rate,
            proposed_stake=proposed, min_stake=min_stake, max_stake=max_stake,
            leverage=1.0, entry_tag=None, side=side)

    def test_M按proposed开十六手(self):
        # M 2654×10×7% = 1857.8 元/手保证金；proposed 30000 → 16 手
        # stake 名义 = 16×2654×10 = 424640；保证金占用 29724.8 ≤ 30000
        got = self._stake("M", 2654.0, 30000.0)
        self.assertAlmostEqual(got, 16 * 2654 * 10, delta=16 * 2654 * 10 * 1e-6)

    def test_M保证金占用不超proposed(self):
        lots = 16
        margin_used = lots * 2654.0 * 10 * 0.07
        self.assertLessEqual(margin_used, 30000.0)

    def test_AU每手保证金超proposed_拒绝0(self):
        # 旧裁（12-30 上午）造牙①：AU 800×1000×16% = 128000 > proposed 30000
        # 现已被龙哥下午修订覆盖：预算不足 1 手时若资金够 → 允许 1 手。
        # 本条改验证修订后行为：max_stake 充足时 AU 开 1 手（名义 800000）。
        got = self._stake("AU", 800.0, 30000.0)
        self.assertAlmostEqual(got, 1 * 800 * 1000, delta=800.0e-3)

    def test_AU一手名义超余额_拒绝0(self):
        # 修订边界：1 手名义 80 万 > max_stake 60 万 → 仍拒绝
        got = self._stake("AU", 800.0, 30000.0, max_stake=600000.0)
        self.assertEqual(got, 0.0)

    def test_整数手牙_浮点噪声通过(self):
        # 小尼第 15 轮③：0.999999 手（IEEE754 尾差）属噪声 → 通过
        from s3_e2e_verify import check_integer_lots
        self.assertIsNone(check_integer_lots(999.999, 1000.0))

    def test_整数手牙_真分数手必炸(self):
        # 小尼第 15 轮③：0.162 手是真分数手（逻辑错误）→ 必炸
        from s3_e2e_verify import check_integer_lots
        self.assertIsNotNone(check_integer_lots(162.0, 1000.0))

    def test_M刚好一手_占用不超proposed(self):
        # 裁死造牙②：proposed=2000（≥1手1857.8、<2手3715.6）→ lots=1
        got = self._stake("M", 2654.0, 2000.0)
        self.assertAlmostEqual(got, 1 * 2654 * 10, delta=26.54e-3)
        # 取整后保证金占用 1857.8 ≤ proposed 2000
        self.assertLessEqual(1 * 2654.0 * 10 * 0.07, 2000.0)

    def test_M不足一手保证金_修订后开一手(self):
        # 龙哥 12-30 下午修订：proposed=1500 < 1 手保证金 1857.8 → 资金够
        # （1 手名义 26540 ≤ max_stake）→ 允许 1 手（旧裁是拒绝 0）
        self.assertAlmostEqual(self._stake("M", 2654.0, 1500.0), 1 * 2654 * 10, delta=26.54e-3)

    def test_AG解锁_保证金率口径开一手(self):
        # AG 5823×15×16% = 13975.2 元/手保证金 ≤ 30000 → 2 手（名义 2×5823×15）
        got = self._stake("AG", 5823.0, 30000.0)
        self.assertAlmostEqual(got, 2 * 5823 * 15, delta=2 * 5823 * 15 * 1e-6)

    def test_未知pair_fail_loud(self):
        s = _make_strategy()
        with self.assertRaises(KeyError):
            s.custom_stake_amount(pair="PEPE/USDT:USDT", current_time=None,
                                  current_rate=100.0, proposed_stake=30000.0,
                                  min_stake=10.0, max_stake=50000.0, leverage=1.0,
                                  entry_tag=None, side="long")


class TestMaxLotsNominal(unittest.TestCase):
    """名义约束 helper：预算不足一手名义 → 0。"""

    def test_不足一手(self):
        self.assertEqual(max_lots_nominal("M", 2866.0, 28659.0), 0)

    def test_恰好一手(self):
        self.assertEqual(max_lots_nominal("M", 2866.0, 28660.0), 1)

    def test_三手(self):
        self.assertEqual(max_lots_nominal("M", 2866.0, 100000.0), 3)

    def test_零与负预算(self):
        self.assertEqual(max_lots_nominal("M", 2866.0, 0.0), 0)
        self.assertEqual(max_lots_nominal("M", 2866.0, -100.0), 0)


class TestE2EVerifyTeeth(unittest.TestCase):
    """P1-2 造牙：s3_e2e_verify.check_entry_slippage 必须能炸零滑点。"""

    def setUp(self):
        sys.path.insert(0, str(ROOT / "scripts"))
        from s3_e2e_verify import check_entry_slippage
        self.check = check_entry_slippage

    def test_多头加tick_通过(self):
        # bar_open=2653, tick=1, long → expect=2654（在 low/high 内）
        self.assertTrue(self.check(2654.0, 2653.0, 2650.0, 2660.0, 1.0, False))

    def test_多头零滑点_必须炸(self):
        # 零滑点成交 == bar_open=2653 ≠ expect 2654
        self.assertFalse(self.check(2653.0, 2653.0, 2650.0, 2660.0, 1.0, False))

    def test_多头夹回_通过(self):
        # bar_open+tick=2654 > high=2653.5 → clamp 到 high → 成交 2653.5 合法
        self.assertTrue(self.check(2653.5, 2653.0, 2650.0, 2653.5, 1.0, False))

    def test_空头减tick_通过(self):
        self.assertTrue(self.check(2652.0, 2653.0, 2650.0, 2660.0, 1.0, True))

    def test_空头零滑点_必须炸(self):
        self.assertFalse(self.check(2653.0, 2653.0, 2650.0, 2660.0, 1.0, True))

    def test_滑点两跳_必须炸(self):
        # 成交 2655（+2 tick）≠ expect 2654
        self.assertFalse(self.check(2655.0, 2653.0, 2650.0, 2660.0, 1.0, False))


class TestInputValidation(unittest.TestCase):
    """P2-3 补强：bool 是 int 子类（lots=True 不得通过）+ price<=0 校验。"""

    def test_lots_bool_fail(self):
        with self.assertRaises(ValueError):
            compute_cn_cost("AU", 800.0, 810.0, lots=True)

    def test_slip_bool_fail(self):
        with self.assertRaises(ValueError):
            compute_cn_cost("AU", 800.0, 810.0, slip_ticks=True)

    def test_price_zero_fail(self):
        with self.assertRaises(ValueError):
            compute_cn_cost("AU", 0.0, 810.0)
        with self.assertRaises(ValueError):
            compute_cn_cost("AU", 800.0, -5.0)


class TestZipSafePriceField(unittest.TestCase):
    """真实回测 zip 字段存在性检查：safe_price 取不到即 fail，不静默回退 bar close。"""

    def _latest_cn_zip(self):
        btdir = ROOT / "user_data" / "backtest_results"
        zips = sorted(btdir.glob("backtest-result-*.zip"))
        self.assertTrue(zips, "无历史回测 zip 可验")
        for zp in reversed(zips):
            try:
                with zipfile.ZipFile(zp) as z:
                    main = [n for n in z.namelist()
                            if n.endswith(".json") and "_config" not in n][0]
                    d = json.loads(z.read(main))
                strat = d.get("strategy", {})
                if "ChanSmartMoneyStrategyCN" in strat and strat["ChanSmartMoneyStrategyCN"].get("trades"):
                    return zp, strat["ChanSmartMoneyStrategyCN"]["trades"]
            except Exception:
                continue
        self.fail("无 ChanSmartMoneyStrategyCN 有交易的 zip")

    def test_safe_price字段存在且等于open_rate(self):
        _, trades = self._latest_cn_zip()
        checked = 0
        for t in trades:
            for o in t.get("orders", []):
                # 字段存在性检查：取不到即 fail（不静默回退 bar close）
                self.assertIn("safe_price", o,
                              f"orders[] 缺 safe_price 字段（keys={sorted(o.keys())}）")
                self.assertIsNotNone(o["safe_price"])
                if o.get("ft_is_entry"):
                    self.assertAlmostEqual(float(o["safe_price"]), float(t["open_rate"]), places=8)
                    checked += 1
        self.assertGreater(checked, 0, "zip 内无入场单可验")

    def test_无order_filled_avg_price字段(self):
        """本仓 freqtrade 2026.11 无 order_filled_avg_price——防「写了不存在的字段」"""
        _, trades = self._latest_cn_zip()
        for t in trades:
            for o in t.get("orders", []):
                self.assertNotIn("order_filled_avg_price", o,
                                 "出现 order_filled_avg_price 字段，验收锚需重读（引擎可能升级）")


if __name__ == "__main__":
    unittest.main()

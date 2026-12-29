# -*- coding: utf-8 -*-
"""Phase 3.2 S3 验收造牙：滑点改成交价自检 + 成本计算 + 真实 zip 字段存在性检查

裁死锚（龙哥 12-29）：
  1. 滑点验收锚 = 改成交价能失败自检——构造已知开仓，成交价 = 信号价 ± N×tick
     （多开+/多平-/空开-/空平+），N 不生效即 fail。
  2. 验证数据字段 = 真实回测 zip 的 orders[].safe_price（本仓 freqtrade 2026.11
     无 order_filled_avg_price——小尼实测 orders[] keys）；取不到即 fail，
     不得静默回退 bar close（P1-A 同族「写了不存在的字段」教训）。
  3. 手续费三分（开/平昨/平今）+ 加收档位 4×；滑点与手续费独立建模。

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

from cn_cost import compute_cn_cost, get_price_tick, max_lots_for_budget  # noqa: E402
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

    def test_未知品种fail_loud(self):
        with self.assertRaises(KeyError):
            get_price_tick("XX")


class TestCnCost(unittest.TestCase):
    """成本计算：手续费三分×档位4 + 滑点独立 + 保证金多空分列 + 整数手。"""

    def test_AU固定额_档位4_平昨(self):
        # 开10×4=40、平昨10×4=40、滑点 1跳×2边×20元=40、保证金 800×1000×16%
        cb = compute_cn_cost("AU", 800.0, 810.0, lots=1, side="long",
                             close_today=False, slip_ticks=1)
        self.assertAlmostEqual(cb.fee_open, 40.0)
        self.assertAlmostEqual(cb.fee_close, 40.0)
        self.assertAlmostEqual(cb.slip, 40.0)          # 2 × 1跳 × 20元
        self.assertAlmostEqual(cb.margin, 128000.0)    # 800×1000×0.16
        self.assertAlmostEqual(cb.per_tick, 20.0)

    def test_AU平今免收(self):
        # 交易所基准 AU 平今=0 → 档位4 下仍为 0
        cb = compute_cn_cost("AU", 800.0, 810.0, lots=1, side="long",
                             close_today=True, slip_ticks=0)
        self.assertAlmostEqual(cb.fee_close, 0.0)

    def test_TA平今免收(self):
        cb = compute_cn_cost("TA", 6000.0, 6100.0, lots=1, side="long",
                             close_today=True, slip_ticks=0)
        self.assertAlmostEqual(cb.fee_close, 0.0)

    def test_AG比例_万0点1档位4(self):
        # 万0.1 × 4 = 万0.4；开仓价 10000 × 15kg × 0.0004 = 60 元
        cb = compute_cn_cost("AG", 10000.0, 10100.0, lots=1, side="long",
                             close_today=False, slip_ticks=0)
        self.assertAlmostEqual(cb.fee_open, 60.0)
        self.assertAlmostEqual(cb.fee_close, 60.6)     # 10100×15×0.0004

    def test_JM比例_万1档位4(self):
        cb = compute_cn_cost("JM", 1360.0, 1350.0, lots=1, side="long",
                             close_today=False, slip_ticks=0)
        self.assertAlmostEqual(cb.fee_open, 1360 * 60 * 0.0004)

    def test_滑点独立于手续费(self):
        # 滑点是独立项：slip_ticks 不影响 fee
        c0 = compute_cn_cost("RB", 3000.0, 3050.0, slip_ticks=0)
        c5 = compute_cn_cost("RB", 3000.0, 3050.0, slip_ticks=5)
        self.assertEqual(c0.fee_open, c5.fee_open)
        self.assertAlmostEqual(c5.slip, 2 * 5 * 10.0)  # 2边×5跳×10元

    def test_保证金多空分列(self):
        # M 豆粕 7%/7% 相等也分列；断言字段独立存在
        long_cb = compute_cn_cost("M", 2866.0, 2866.0, side="long", slip_ticks=0)
        short_cb = compute_cn_cost("M", 2866.0, 2866.0, side="short", slip_ticks=0)
        self.assertAlmostEqual(long_cb.margin, 2866 * 10 * 0.07)
        self.assertAlmostEqual(short_cb.margin, 2866 * 10 * 0.07)

    def test_整数手(self):
        # M 2866×10×7%=2006.2 元/手；预算 5000 → 2 手
        lots = max_lots_for_budget("M", 2866.0, 5000.0, side="long")
        self.assertEqual(lots, 2)

    def test_未知品种fail_loud(self):
        with self.assertRaises(KeyError):
            compute_cn_cost("XX", 100.0, 100.0)


class TestZipSafePriceField(unittest.TestCase):
    """真实回测 zip 字段存在性检查：safe_price 取不到即 fail，不静默回退 bar close。"""

    def _latest_cn_zip(self):
        btdir = ROOT / "user_data" / "backtest_results"
        zips = sorted(btdir.glob("backtest-result-*.zip"))
        self.assertTrue(zips, "无历史回测 zip 可验")
        # 取含 ChanSmartMoneyStrategyCN 且有交易的最近一个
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
                # 实证：safe_price == open_rate（入场单）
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

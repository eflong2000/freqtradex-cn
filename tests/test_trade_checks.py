"""B-09/P2-1 持久测试：repro trade-level 三查（每条查各有能失败的自检）

小尼第 2 轮复验 P2-1 三查：①全量字段完整 ②先判 NaN 再算 Σ ③Σprofit_abs 自洽
④非 list/空列表 fail-closed。汇总三项全等 ≠ 明细一致——每条路径都能失败。
运行：.venv/Scripts/python.exe -m unittest discover -s tests -v
"""
import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "pipeline"))
from _trade_checks import check_trade_level  # noqa: E402


def _trade(profit_abs=10.0):
    return {"pair": "AU/USDT", "open_date": "2024-03-01 08:00:00",
            "profit_abs": profit_abs, "profit_ratio": 0.01, "is_short": False}


class TestTradeLevelFail(unittest.TestCase):
    """三查每条都能失败（能失败自检——不是基线绿了就完事）。"""

    def test_非list_必fail(self):
        ok, msgs = check_trade_level({"trades": 2}, 2, 20.0)
        self.assertFalse(ok)
        self.assertIn("非明细列表", msgs[0])

    def test_空列表_必fail(self):
        ok, msgs = check_trade_level([], 2, 20.0)
        self.assertFalse(ok)

    def test_缺字段_必fail(self):
        t = _trade()
        del t["profit_ratio"]
        ok, msgs = check_trade_level([t], 1, 10.0)
        self.assertFalse(ok)
        self.assertIn("缺字段", msgs[0])

    def test_笔数不符_必fail(self):
        ok, msgs = check_trade_level([_trade()], 5, 10.0)
        self.assertFalse(ok)
        self.assertIn("笔数", msgs[0])

    def test_NaN_必fail(self):
        # NaN 与任何数比较均 False，必须先判——漏判会污染 Σ
        ok, msgs = check_trade_level([_trade(float("nan"))], 1, 10.0)
        self.assertFalse(ok)
        self.assertIn("NaN", msgs[0])

    def test_Σ不自洽_必fail(self):
        # 逐笔 Σ=10.0，汇总自称 99.0 → 漂移 > 1e-6
        ok, msgs = check_trade_level([_trade(10.0)], 1, 99.0)
        self.assertFalse(ok)
        self.assertIn("不自洽", msgs[0])


class TestTradeLevelPass(unittest.TestCase):
    """正常路径必须放行。"""

    def test_自洽_放行(self):
        trades = [_trade(3.5), _trade(-1.5)]
        ok, msgs = check_trade_level(trades, 2, 2.0)
        self.assertTrue(ok)
        self.assertIn("✅", msgs[0])


if __name__ == "__main__":
    unittest.main()

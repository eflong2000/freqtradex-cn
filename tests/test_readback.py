"""P1-A 持久测试：zip 读回验证（timerange 读回必炸）——C 批首件提前入库

龙哥 12-28 裁：P1-A timerange 读回死代码（原实现读 zip 顶层 backtest_start 恒 None
静默跳过）。修复后每条路径都要有「能失败」的自检：改 timerange 必炸。
运行：.venv/Scripts/python.exe -m unittest discover -s tests -v
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "pipeline"))
from _readback import verify_timerange_readback  # noqa: E402


def _zip_dict(bs: str = "2024-03-01 00:00:00", timerange: str = "20240301-20260920",
              strat: str = "ChanSmartMoneyStrategy"):
    """构造与真实 zip JSON 同构的最小结构（实测形态：backtest_start 为字符串）。"""
    return {"strategy": {strat: {"backtest_start": bs, "timerange": timerange}}}


class TestReadbackPass(unittest.TestCase):
    """正常路径：读回一致必须放行。"""

    def test_一致放行(self):
        d = _zip_dict()
        verify_timerange_readback(d, "ChanSmartMoneyStrategy", "20240301-20260920")  # 不抛即过

    def test_日期零时零分正常(self):
        d = _zip_dict(bs="2024-03-01 00:00:00")
        verify_timerange_readback(d, "ChanSmartMoneyStrategy", "20240301-20260920")


class TestReadbackFail(unittest.TestCase):
    """改 timerange 必炸（P1-A 核心：读回验证必须能失败，不能静默跳过）。"""

    def test_改timerange_起点必炸(self):
        # 请求 20240301，zip 里 backtest_start=2024-04-01 → 必炸
        d = _zip_dict(bs="2024-04-01 00:00:00")
        with self.assertRaisesRegex(RuntimeError, "改 timerange 必炸"):
            verify_timerange_readback(d, "ChanSmartMoneyStrategy", "20240301-20260920")

    def test_zip_timerange字段与请求不一致必炸(self):
        d = _zip_dict(timerange="20240302-20260920")
        with self.assertRaisesRegex(RuntimeError, "改 timerange 必炸"):
            verify_timerange_readback(d, "ChanSmartMoneyStrategy", "20240301-20260920")

    def test_嵌套路径缺strategy必炸(self):
        with self.assertRaisesRegex(RuntimeError, "zip 读回失败"):
            verify_timerange_readback({"strategy": {}}, "不存在策略", "20240301-20260920")

    def test_缺backtest_start必炸(self):
        with self.assertRaisesRegex(RuntimeError, "zip 读回失败"):
            verify_timerange_readback(
                {"strategy": {"S": {"timerange": "20240301-20260920"}}}, "S", "20240301-20260920")

    def test_backtest_start非字符串必炸(self):
        d = _zip_dict()
        d["strategy"]["ChanSmartMoneyStrategy"]["backtest_start"] = 1709251200000
        with self.assertRaisesRegex(RuntimeError, "非字符串"):
            verify_timerange_readback(d, "ChanSmartMoneyStrategy", "20240301-20260920")

    def test_backtest_start无法解析必炸(self):
        d = _zip_dict(bs="垃圾时间字符串")
        with self.assertRaisesRegex(RuntimeError, "无法解析"):
            verify_timerange_readback(d, "ChanSmartMoneyStrategy", "20240301-20260920")

    def test_缺timerange字段必炸(self):
        d = {"strategy": {"S": {"backtest_start": "2024-03-01 00:00:00"}}}
        with self.assertRaisesRegex(RuntimeError, "timerange 字段缺失"):
            verify_timerange_readback(d, "S", "20240301-20260920")

    def test_预期timerange形态非法必炸(self):
        d = _zip_dict()
        with self.assertRaisesRegex(RuntimeError, "形态非法"):
            verify_timerange_readback(d, "ChanSmartMoneyStrategy", "2024-03-01")


if __name__ == "__main__":
    unittest.main()

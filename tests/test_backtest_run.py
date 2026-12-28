"""B-09 剩余项持久测试：每 run 唯一前缀定位产物（旧 zip 拒读）

旧 zip 拒读的结构化实现：--backtest-directory <prefix> 生成 <prefix>-<UTCts>.zip，
locate_zip 按本次前缀 glob 恰 1 个才放行——0 个（未产出）/多个（前缀冲突或他 run
残留）都 fail-closed。每一条都有「能失败」的自检。
运行：.venv/Scripts/python.exe -m unittest discover -s tests -v
"""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "pipeline"))
import _backtest_run  # noqa: E402


class TestLocateZip(unittest.TestCase):
    """locate_zip：恰 1 放行 / 0 炸 / 多炸（旧 zip 拒读=前缀精确匹配，他 run 产物不算）。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.patch = mock.patch.object(_backtest_run, "BT_DIR", Path(self.tmp.name))
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def test_恰1_放行(self):
        (Path(self.tmp.name) / "run_wf_20261229_010000_123456-2026-12-28_17-00-00.zip").write_bytes(b"x")
        p = _backtest_run.locate_zip("run_wf_20261229_010000_123456")
        self.assertEqual(p.name, "run_wf_20261229_010000_123456-2026-12-28_17-00-00.zip")

    def test_零个_必炸(self):
        with self.assertRaises(SystemExit) as cm:
            _backtest_run.locate_zip("run_wf_none")
        self.assertEqual(cm.exception.code, 1)

    def test_多个_必炸(self):
        for i in range(2):
            (Path(self.tmp.name) / f"run_wf_x-2026-12-28_17-00-0{i}.zip").write_bytes(b"x")
        with self.assertRaises(SystemExit) as cm:
            _backtest_run.locate_zip("run_wf_x")
        self.assertEqual(cm.exception.code, 1)

    def test_他run前缀_不匹配(self):
        # 目录里有他 run 的旧 zip（不同前缀）——本次前缀定位 0 个 → 炸（旧 zip 拒读）
        (Path(self.tmp.name) / "run_shadow_old-2026-12-28_17-00-00.zip").write_bytes(b"x")
        (Path(self.tmp.name) / "backtest-result-2026-12-28_00-26-47.zip").write_bytes(b"x")
        with self.assertRaises(SystemExit) as cm:
            _backtest_run.locate_zip("run_wf_20261229_new")
        self.assertEqual(cm.exception.code, 1)


class TestMakeRunPrefix(unittest.TestCase):
    """make_run_prefix：前缀唯一（微秒时间戳），形态含 stage。"""

    def test_形态(self):
        p = _backtest_run.make_run_prefix("wf")
        self.assertTrue(p.startswith("run_wf_"), p)

    def test_连续生成不重复(self):
        a = _backtest_run.make_run_prefix("wf")
        b = _backtest_run.make_run_prefix("wf")
        self.assertNotEqual(a, b)


if __name__ == "__main__":
    unittest.main()

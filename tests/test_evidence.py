"""P1-B/P1-C/P1-D 持久测试：证据收集（version 取行 / strategy SHA 列表 / fail-closed）

龙哥 12-28 裁：
  P1-B freqtrade_version 取错行——首行是 OS 行（实测 "Operating System: ..."），
      版本在 "Freqtrade Version:" 行；取错行必炸（能失败自检）。
  P1-C strategy SHA 指错文件——记实际跑的全部策略文件列表，空/长度不匹配 fail。
  P1-D seed=None 无解释 / 数据哈希缺失 → fail-closed。
运行：.venv/Scripts/python.exe -m unittest discover -s tests -v
"""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "pipeline"))
import _evidence  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
STRAT_REAL = str(REPO / "user_data" / "strategies" / "ChanSmartMoneyStrategy.py")
DATADIR_Z24 = str(REPO / "user_data" / "data" / "z24")


class TestFreqtradeVersion(unittest.TestCase):
    """P1-B：取行必须命中 'Freqtrade Version:' 行，取错行/缺行 → None（fail-closed）。"""

    def _run_mock(self, stdout: str, rc: int = 0):
        m = mock.Mock()
        m.returncode = rc
        m.stdout = stdout
        m.stderr = ""
        return m

    def test_OS行在前_取到版本行(self):
        out = ("Operating System:\tWindows-10-10.0.19045-SP0\n"
               "Python Version:\t\tPython 3.12.13\n"
               "CCXT Version:\t\t4.5.99\n\n"
               "Freqtrade Version:\tfreqtrade 2026.11\n")
        with mock.patch.object(_evidence.subprocess, "run", return_value=self._run_mock(out)):
            v = _evidence.freqtrade_version("python")
        self.assertEqual(v, "freqtrade 2026.11")

    def test_仅OS行无版本行_返回None(self):
        out = "Operating System:\tWindows-10-10.0.19045-SP0\nPython Version:\t\tPython 3.12.13\n"
        with mock.patch.object(_evidence.subprocess, "run", return_value=self._run_mock(out)):
            v = _evidence.freqtrade_version("python")
        self.assertIsNone(v)

    def test_版本行形态不符_返回None(self):
        # 版本值缺 freqtrade 字样 → 不收
        out = "Operating System:\tWindows\nFreqtrade Version:\t2026.11\n"
        with mock.patch.object(_evidence.subprocess, "run", return_value=self._run_mock(out)):
            v = _evidence.freqtrade_version("python")
        self.assertIsNone(v)

    def test_命令失败_返回None(self):
        with mock.patch.object(_evidence.subprocess, "run", return_value=self._run_mock("", rc=1)):
            v = _evidence.freqtrade_version("python")
        self.assertIsNone(v)


class TestStrategyShaList(unittest.TestCase):
    """P1-C：SHA 列表——空/文件缺失即 fail；正常返回相对路径键的 dict。"""

    def test_文件缺失_返回None(self):
        self.assertIsNone(_evidence.strategy_sha_list([str(REPO / "不存在.py")]))

    def test_空列表_返回空dict(self):
        self.assertEqual(_evidence.strategy_sha_list([]), {})

    def test_正常_键为相对路径(self):
        out = _evidence.strategy_sha_list([STRAT_REAL])
        self.assertIsNotNone(out)
        self.assertEqual(len(out), 1)
        self.assertIn("user_data/strategies/ChanSmartMoneyStrategy.py", out)
        self.assertEqual(len(out["user_data/strategies/ChanSmartMoneyStrategy.py"]), 64)


class TestDataManifestShas(unittest.TestCase):
    """P1-D：数据哈希——datadir 无换月 manifest → None。"""

    def test_有manifest目录(self):
        out = _evidence.data_manifest_shas(DATADIR_Z24)
        self.assertIsNotNone(out)
        self.assertEqual(set(out), {"roll_exclusion_manifest_5m.json",
                                    "roll_exclusion_manifest_60m.json"})

    def test_无manifest目录_返回None(self):
        with tempfile.TemporaryDirectory() as td:
            self.assertIsNone(_evidence.data_manifest_shas(td))


class TestCollectFailClosed(unittest.TestCase):
    """P1-B/C/D fail-closed：任一证据缺失即 raise RuntimeError（能失败自检）。"""

    def setUp(self):
        patcher = mock.patch.object(_evidence, "freqtrade_version",
                                    return_value="freqtrade 2026.11")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_strategy_files为空_必炸(self):
        with self.assertRaisesRegex(RuntimeError, "P1-C fail-closed"):
            _evidence.collect("python", [["python", "-m", "freqtrade"]],
                              STRAT_REAL, [], seed_note="n")

    def test_strategy文件缺失_必炸(self):
        with self.assertRaisesRegex(RuntimeError, "P1-C fail-closed"):
            _evidence.collect("python", [["python"]], STRAT_REAL,
                              [str(REPO / "不存在.py")], seed_note="n")

    def test_expect数量不符_必炸(self):
        with self.assertRaisesRegex(RuntimeError, "P1-C fail-closed"):
            _evidence.collect("python", [["python"]], STRAT_REAL, [STRAT_REAL],
                              seed_note="n", expect_strategy_count=5)

    def test_seed为None且无note_必炸(self):
        with self.assertRaisesRegex(RuntimeError, "P1-D fail-closed"):
            _evidence.collect("python", [["python"]], STRAT_REAL, [STRAT_REAL])

    def test_datadir无manifest且无note_必炸(self):
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaisesRegex(RuntimeError, "P1-D fail-closed"):
                _evidence.collect("python", [["python"]], STRAT_REAL, [STRAT_REAL],
                                  datadir=td, seed_note="n")

    def test_version为None_必炸(self):
        with mock.patch.object(_evidence, "freqtrade_version", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "P1-B fail-closed"):
                _evidence.collect("python", [["python"]], STRAT_REAL, [STRAT_REAL],
                                  seed_note="n")

    def test_正常路径_返回完整证据(self):
        ev = _evidence.collect("python", [["python", "-m", "freqtrade", "backtesting"]],
                               STRAT_REAL, [STRAT_REAL], datadir=DATADIR_Z24,
                               seed_note="未指定；策略无随机组件",
                               expect_strategy_count=1)
        self.assertEqual(ev["freqtrade_version"], "freqtrade 2026.11")
        self.assertIn("strategy_sha256_list", ev)
        self.assertEqual(ev["seed"], {"value": None, "note": "未指定；策略无随机组件"})
        self.assertIsNotNone(ev["data_manifest_sha256"])
        self.assertEqual(ev["command"], [["python", "-m", "freqtrade", "backtesting"]])


if __name__ == "__main__":
    unittest.main()

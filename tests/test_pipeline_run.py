"""C 批剩余：pipeline_run CLI 透传/参数注入持久测试（能失败自检测试集）

测 build_stage_extra 纯函数：CLI 显式（pass_args）优先、配置块补缺省、
datadir/debug 前置、presets nargs 拆开、regime 无注入。
「能失败」：显式优先的反例——配置块里给的缺省值不能覆盖 CLI 显式值；
presets 反例——不能合并成单个 --presets=x（argparse nargs='+' 会把含空格字符串当单值）。
运行：.venv/Scripts/python.exe -m unittest discover -s tests -v
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "pipeline"))
import pipeline_run  # noqa: E402


CFG = {
    "strategy": "ChanSmartMoneyStrategyCN",
    "datadir": "user_data/data/zw24",
    "timerange": "20200102-20261225",
    "repro": {"config": "user_data/configs/config_binance_repro.json",
              "strategy": "ChanSmartMoneyStrategy",
              "timerange": "20240301-20260920",
              "baseline": {"trades": 205, "pct": 78.78, "winrate": 55.6}},
    "wf": {"config": "user_data/configs/config_futures_cn.json",
           "start": "20200101", "end": "20261225", "fold_months": 6,
           "purge_days": 14, "warmup_days": 90},
    "ablation": {"config": "user_data/configs/config_futures_cn.json",
                 "presets": ["base", "no_smc", "no_vol"]},
    "shadow": {"config": "user_data/configs/config_futures_cn.json"},
}


class TestReproInject(unittest.TestCase):
    def test_配置块三键注入(self):
        extra = pipeline_run.build_stage_extra("repro", CFG, [])
        self.assertIn("--config=user_data/configs/config_binance_repro.json", extra)
        self.assertIn("--strategy=ChanSmartMoneyStrategy", extra)
        self.assertIn("--timerange=20240301-20260920", extra)
        self.assertIn("--baseline-trades=205", extra)
        self.assertIn("--baseline-pct=78.78", extra)
        self.assertIn("--baseline-winrate=55.6", extra)

    def test_显式优先_配置不覆盖(self):
        extra = pipeline_run.build_stage_extra("repro", CFG, ["--timerange=20250101-20251201"])
        self.assertIn("--timerange=20250101-20251201", extra)
        self.assertNotIn("--timerange=20240301-20260920", extra)


class TestWfInject(unittest.TestCase):
    def test_顶层strategy与wf块注入(self):
        extra = pipeline_run.build_stage_extra("wf", CFG, [])
        self.assertIn("--strategy=ChanSmartMoneyStrategyCN", extra)
        self.assertIn("--fold-months=6", extra)
        self.assertIn("--purge-days=14", extra)
        self.assertIn("--warmup-days=90", extra)

    def test_显式优先_start不被覆盖(self):
        extra = pipeline_run.build_stage_extra("wf", CFG, ["--start", "20260701"])
        self.assertIn("--start", extra)
        self.assertNotIn("--start=20200101", extra)


class TestAblationShadowInject(unittest.TestCase):
    def test_presets拆开注入(self):
        extra = pipeline_run.build_stage_extra("ablation", CFG, [])
        self.assertEqual(extra.count("--presets"), 1)
        i = extra.index("--presets")
        self.assertEqual(extra[i + 1:i + 4], ["base", "no_smc", "no_vol"])

    def test_shadow注入(self):
        extra = pipeline_run.build_stage_extra("shadow", CFG, [])
        self.assertIn("--config=user_data/configs/config_futures_cn.json", extra)
        self.assertIn("--timerange=20200102-20261225", extra)


class TestGlobalInject(unittest.TestCase):
    def test_datadir与debug前置(self):
        extra = pipeline_run.build_stage_extra("wf", CFG, ["--start=20260701"],
                                               datadir="user_data/data/z24", debug=True)
        self.assertEqual(extra[0], "--debug")
        self.assertEqual(extra[1], "--datadir")
        self.assertEqual(extra[2], "user_data/data/z24")

    def test_regime无注入(self):
        extra = pipeline_run.build_stage_extra("regime", CFG, ["--zip", "x.zip"])
        self.assertEqual(extra, ["--zip", "x.zip"])

    def test_无配置无datadir无debug(self):
        extra = pipeline_run.build_stage_extra("wf", None, ["--start=1"])
        self.assertEqual(extra, ["--start=1"])


if __name__ == "__main__":
    unittest.main()

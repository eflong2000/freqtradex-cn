"""C 批剩余：pipeline_run CLI 透传/参数注入持久测试（能失败自检测试集）

测 build_stage_extra 纯函数：CLI 显式（pass_args）优先、配置块补缺省、
datadir/debug 前置、presets nargs 拆开、regime 无注入。
「能失败」：显式优先的反例——配置块里给的缺省值不能覆盖 CLI 显式值；
presets 反例——不能合并成单个 --presets=x（argparse nargs='+' 会把含空格字符串当单值）。
运行：.venv/Scripts/python.exe -m unittest discover -s tests -v
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "pipeline"))
import _stage_guard  # noqa: E402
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


class TestIntegrationChain(unittest.TestCase):
    """小尼第 4 轮阻断 1 集成造牙：真实 pipeline 配置→build_stage_extra→write_receipt→
    stage_receipt_guard 全链——锁死「测试全绿但真实注入四阶段 exit 2」盲区。

    根因：receipt.config_path=pipeline 配置 ≠ stage 实际 --config=freqtrade 配置。
    修复后 receipt 增记 stage_config_*，guard 绑定校验用 stage_config 字段。
    本用例用真实 pipeline 配置（tests/fixtures/_p22_dryrun.json 闭合配置）走全链。
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = Path(self.tmp.name) / "pipeline_out"
        self.out.mkdir()
        self.pipe_patch = mock.patch.object(pipeline_run, "PIPELINE_OUT", self.out)
        self.guard_patch = mock.patch.object(_stage_guard, "PIPELINE_OUT", self.out)
        self.pipe_patch.start()
        self.guard_patch.start()
        self.addCleanup(self.pipe_patch.stop)
        self.addCleanup(self.guard_patch.stop)

    def test_真实配置全链_wf_放行(self):
        fxt = Path(__file__).resolve().parent / "fixtures"
        pipe_cfg = fxt / "_p22_dryrun.json"
        cfg = json.loads(pipe_cfg.read_text(encoding="utf-8"))
        # ① build_stage_extra：真实注入（--config=freqtrade 回测配置）
        extra = pipeline_run.build_stage_extra("wf", cfg, [])
        stage_cfg = next(a[len("--config="):] for a in extra if a.startswith("--config="))
        # ② write_receipt：pipeline_run 真实写凭据（config_path=pipeline 配置 +
        #    stage_config_path=stage 实际回测配置，REPO 化绝对路径）
        stage_abs = Path(stage_cfg)
        stage_abs = stage_abs if stage_abs.is_absolute() else (pipeline_run.REPO / stage_abs)
        pipeline_run.write_receipt("wf", "passed", [], cfg_path=pipe_cfg,
                                   stage_cfg_path=stage_abs)
        # ③ guard：stage 收到真实注入 argv → 必须 passed（修复前此步 exit 2）
        with mock.patch.object(sys, "argv", ["p3_wf.py", "--config", stage_cfg]):
            st = _stage_guard.stage_receipt_guard("wf")
        self.assertEqual(st, "passed")

    def test_真实配置全链_不同config_必炸(self):
        fxt = Path(__file__).resolve().parent / "fixtures"
        pipe_cfg = fxt / "_p22_dryrun.json"
        cfg = json.loads(pipe_cfg.read_text(encoding="utf-8"))
        extra = pipeline_run.build_stage_extra("wf", cfg, [])
        stage_cfg = next(a[len("--config="):] for a in extra if a.startswith("--config="))
        stage_abs = Path(stage_cfg)
        stage_abs = stage_abs if stage_abs.is_absolute() else (pipeline_run.REPO / stage_abs)
        pipeline_run.write_receipt("wf", "passed", [], cfg_path=pipe_cfg,
                                   stage_cfg_path=stage_abs)
        # 拿 receipt 顶替其他配置跑 → exit 2（receipt 不绑定本次调用配置）
        with mock.patch.object(sys, "argv", ["p3_wf.py",
                                             "--config", "user_data/configs/other.json"]):
            with self.assertRaises(SystemExit) as cm:
                _stage_guard.stage_receipt_guard("wf")
        self.assertEqual(cm.exception.code, 2)

    def test_P2a_显式config覆盖_被receipt记录_放行(self):
        # 小尼第 5 轮 P2-a：显式 --config 覆盖必须被 receipt 记录（resolve_stage_cfg
        # 用 pass_args），否则 guard 误杀显式覆盖
        fxt = Path(__file__).resolve().parent / "fixtures"
        pipe_cfg = fxt / "_p22_dryrun.json"
        cfg = json.loads(pipe_cfg.read_text(encoding="utf-8"))
        explicit = "user_data/configs/config_futures_cn.json"
        sc = pipeline_run.resolve_stage_cfg("wf", cfg, ["--config=" + explicit], pipe_cfg)
        self.assertEqual(sc, (pipeline_run.REPO / explicit).resolve())
        pipeline_run.write_receipt("wf", "passed", [], cfg_path=pipe_cfg, stage_cfg_path=sc)
        with mock.patch.object(sys, "argv", ["p3_wf.py", "--config", explicit]):
            st = _stage_guard.stage_receipt_guard("wf")
        self.assertEqual(st, "passed")

    def test_P2c_regime绑定pipeline配置_放行(self):
        # 小尼第 5 轮 P2-c：regime 无独立回测配置——resolve_stage_cfg 回退 pipeline
        # 配置本身；guard 对无 --config 的 regime 绑定该配置放行
        fxt = Path(__file__).resolve().parent / "fixtures"
        pipe_cfg = fxt / "_p22_dryrun.json"
        cfg = json.loads(pipe_cfg.read_text(encoding="utf-8"))
        sc = pipeline_run.resolve_stage_cfg("regime", cfg, [], pipe_cfg)
        self.assertEqual(sc, pipe_cfg.resolve())
        pipeline_run.write_receipt("regime", "passed", [], cfg_path=pipe_cfg,
                                   stage_cfg_path=sc)
        with mock.patch.object(sys, "argv", ["p3_regime.py", "--zip", "x.zip"]):
            st = _stage_guard.stage_receipt_guard("regime")
        self.assertEqual(st, "passed")

    def test_P2b_skipped带stage_config_debug放行(self):
        # 小尼第 5 轮 P2-b：skipped receipt 也带 stage_config（有 cfg 时），
        # stage 仅 --debug（无 --no-receipt-check）走 guard → skipped 放行
        fxt = Path(__file__).resolve().parent / "fixtures"
        pipe_cfg = fxt / "_p22_dryrun.json"
        cfg = json.loads(pipe_cfg.read_text(encoding="utf-8"))
        sc = pipeline_run.resolve_stage_cfg("wf", cfg, [], pipe_cfg)
        pipeline_run.write_receipt("wf", "skipped", [], "--skip-preflight --debug（显式调试）",
                                   cfg_path=pipe_cfg, stage_cfg_path=sc)
        with mock.patch.object(sys, "argv", ["p3_wf.py", "--debug",
                                             "--config", "user_data/configs/config_futures_cn.json"]):
            st = _stage_guard.stage_receipt_guard("wf")
        self.assertEqual(st, "skipped")

    def test_P2aprime_两token形态_覆盖被记录_放行(self):
        # 小尼第 6 轮 P2-a′：两 token 形态（"--config V" 空格）显式覆盖必须被
        # receipt 记录——resolve_stage_cfg 与 _extract_cli_value 同逻辑双形态提取
        fxt = Path(__file__).resolve().parent / "fixtures"
        pipe_cfg = fxt / "_p22_dryrun.json"
        cfg = json.loads(pipe_cfg.read_text(encoding="utf-8"))
        explicit = "user_data/configs/config_binance_repro.json"
        sc = pipeline_run.resolve_stage_cfg("wf", cfg, ["--config", explicit], pipe_cfg)
        self.assertEqual(sc, (pipeline_run.REPO / explicit).resolve())
        pipeline_run.write_receipt("wf", "passed", [], cfg_path=pipe_cfg, stage_cfg_path=sc)
        with mock.patch.object(sys, "argv", ["p3_wf.py", "--config", explicit]):
            st = _stage_guard.stage_receipt_guard("wf")
        self.assertEqual(st, "passed")

    def test_P2aprime_两token形态_换配置仍必炸(self):
        # 两 token 形态换别的 cfg → guard 仍 exit 2（绑定不松）
        fxt = Path(__file__).resolve().parent / "fixtures"
        pipe_cfg = fxt / "_p22_dryrun.json"
        cfg = json.loads(pipe_cfg.read_text(encoding="utf-8"))
        explicit = "user_data/configs/config_binance_repro.json"
        sc = pipeline_run.resolve_stage_cfg("wf", cfg, ["--config", explicit], pipe_cfg)
        pipeline_run.write_receipt("wf", "passed", [], cfg_path=pipe_cfg, stage_cfg_path=sc)
        with mock.patch.object(sys, "argv", ["p3_wf.py", "--config",
                                             "user_data/configs/other.json"]):
            with self.assertRaises(SystemExit) as cm:
                _stage_guard.stage_receipt_guard("wf")
        self.assertEqual(cm.exception.code, 2)


if __name__ == "__main__":
    unittest.main()

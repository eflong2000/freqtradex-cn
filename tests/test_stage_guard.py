"""guard 残余①② 持久测试：prev 全链逐跳校验 + receipt 绑定调用配置

龙哥 12-28 裁（小尼第 2 轮复验 guard 残余）：
  ① prev 只验一跳 → while prev 循环核到链首（IETF 全链，broken_at 报告；防环）
  ② receipt 不绑定调用参数 → 本次实际 --config 与 receipt.config_path 不一致 exit 2
运行：.venv/Scripts/python.exe -m unittest discover -s tests -v
"""
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "pipeline"))
import _stage_guard  # noqa: E402


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _write_receipt(d: Path, name: str, content: dict) -> Path:
    p = d / name
    p.write_text(json.dumps(content), encoding="utf-8")
    return p


class TestPrevChain(unittest.TestCase):
    """① guard 残余：prev 逐跳核到链首——断中链/环/记录残缺必炸（broken_at 报告）。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.patch = mock.patch.object(_stage_guard, "PIPELINE_OUT",
                                       Path(self.tmp.name))
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def _chain(self, n=3):
        """构造 n 跳链（receipt0 无 prev=链首 … receipt_n 是链尾），返回尾部 receipt。"""
        prev_name, prev_sha = None, None
        for i in range(n):
            name = f"preflight_receipt_link_{i}.json"
            content = {"stage": "wf", "status": "passed"}
            if prev_name:
                content["prev_receipt"] = prev_name
                content["prev_receipt_sha256"] = prev_sha
            p = _write_receipt(Path(self.tmp.name), name, content)
            prev_name, prev_sha = name, _sha(p)
        return prev_name

    def test_完整链_返回跳数(self):
        self._chain(3)
        tail = json.loads((Path(self.tmp.name) / "preflight_receipt_link_2.json")
                          .read_text(encoding="utf-8"))
        hops = _stage_guard._verify_prev_chain(tail)
        self.assertEqual(hops, 2)  # 2 跳至链首（link_2 → link_1 → link_0）

    def test_断中链_必炸broken_at报告(self):
        # 3 跳链，篡改中间 receipt（link_0）的 SHA 记录——link_1 的 prev_sha 指向旧值
        self._chain(3)
        # 重写 link_0 内容（改 stage），link_1 记录的 prev_sha 不再匹配
        p0 = Path(self.tmp.name) / "preflight_receipt_link_0.json"
        d0 = json.loads(p0.read_text(encoding="utf-8"))
        d0["stage"] = "repro"
        p0.write_text(json.dumps(d0), encoding="utf-8")
        tail = json.loads((Path(self.tmp.name) / "preflight_receipt_link_2.json")
                          .read_text(encoding="utf-8"))
        with self.assertRaises(SystemExit) as cm:
            _stage_guard._verify_prev_chain(tail)
        self.assertEqual(cm.exception.code, 2)

    def test_prev文件缺失_必炸(self):
        self._chain(2)
        (Path(self.tmp.name) / "preflight_receipt_link_0.json").unlink()
        tail = json.loads((Path(self.tmp.name) / "preflight_receipt_link_1.json")
                          .read_text(encoding="utf-8"))
        with self.assertRaises(SystemExit) as cm:
            _stage_guard._verify_prev_chain(tail)
        self.assertEqual(cm.exception.code, 2)

    def test_环_必炸(self):
        # 构造 A→B→A 环：真实 SHA 自引用不可静态闭合，mock _sha256 固定值走真环路径
        a = _write_receipt(Path(self.tmp.name), "preflight_receipt_A.json",
                           {"stage": "wf", "status": "passed",
                            "prev_receipt": "preflight_receipt_B.json",
                            "prev_receipt_sha256": "fixed"})
        _write_receipt(Path(self.tmp.name), "preflight_receipt_B.json",
                       {"stage": "wf", "status": "passed",
                        "prev_receipt": "preflight_receipt_A.json",
                        "prev_receipt_sha256": "fixed"})
        with mock.patch.object(_stage_guard, "_sha256", return_value="fixed"):
            with self.assertRaises(SystemExit) as cm:
                _stage_guard._verify_prev_chain(
                    json.loads(a.read_text(encoding="utf-8")))
        self.assertEqual(cm.exception.code, 2)

    def test_链首有sha无名_必炸(self):
        content = {"stage": "wf", "status": "passed", "prev_receipt_sha256": "deadbeef"}
        with self.assertRaises(SystemExit) as cm:
            _stage_guard._verify_prev_chain(content)
        self.assertEqual(cm.exception.code, 2)


class TestExtractCliValue(unittest.TestCase):
    """--config 提取（--config V / --config=V 两形态）。"""

    def test_空格形态(self):
        self.assertEqual(_stage_guard._extract_cli_value(
            ["--config", "a.json", "--debug"], "--config"), "a.json")

    def test_等号形态(self):
        self.assertEqual(_stage_guard._extract_cli_value(
            ["--config=a.json"], "--config"), "a.json")

    def test_缺失(self):
        self.assertIsNone(_stage_guard._extract_cli_value(["--debug"], "--config"))


class TestGuardBindConfig(unittest.TestCase):
    """② guard 残余 + 小尼第 4 轮阻断 1 修正：receipt 绑定本 stage 实际回测配置。

    真实参数模型：receipt.config_path=pipeline 配置（preflight 对象）、
    receipt.stage_config_path=freqtrade 回测配置（stage 实际 --config，两者不同文件）。
    测试盲区教训：初版 45/69 测试用同一临时 cfg 同时充当两者——全绿盲区，真实
    pipeline 注入下四阶段全 exit 2。本类用例全部用双配置模型。
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = Path(self.tmp.name) / "out"
        self.out.mkdir()
        self.patch = mock.patch.object(_stage_guard, "PIPELINE_OUT", self.out)
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def _make_receipt(self, pipe_cfg: Path, stage_cfg: Path) -> None:
        _write_receipt(self.out, "preflight_receipt_t.json", {
            "stage": "wf", "status": "passed",
            "config_path": str(pipe_cfg),
            "config_sha256": _sha(pipe_cfg),
            "stage_config_path": str(stage_cfg),
            "stage_config_sha256": _sha(stage_cfg),
        })

    def test_双配置模型_config一致_放行(self):
        # 阻断 1 回归：pipeline 配置 ≠ stage 配置（真实模型），argv --config=stage 配置 → 放行
        pipe = Path(self.tmp.name) / "pipeline_cfg.json"
        stage = Path(self.tmp.name) / "freqtrade_cfg.json"
        pipe.write_text('{"wf": {"config": "user_data/configs/x.json"}}', encoding="utf-8")
        stage.write_text('{"dry_run": true}', encoding="utf-8")
        self._make_receipt(pipe, stage)
        with mock.patch.object(sys, "argv", ["p3_wf.py", "--config", str(stage)]):
            st = _stage_guard.stage_receipt_guard("wf")
        self.assertEqual(st, "passed")

    def test_config不同文件_必炸(self):
        pipe = Path(self.tmp.name) / "pipeline_cfg.json"
        stage_a = Path(self.tmp.name) / "stage_a.json"
        stage_b = Path(self.tmp.name) / "stage_b.json"
        pipe.write_text("{}", encoding="utf-8")
        stage_a.write_text("{}", encoding="utf-8")
        stage_b.write_text("{}", encoding="utf-8")
        self._make_receipt(pipe, stage_a)
        with mock.patch.object(sys, "argv", ["p3_wf.py", "--config", str(stage_b)]):
            with self.assertRaises(SystemExit) as cm:
                _stage_guard.stage_receipt_guard("wf")
        self.assertEqual(cm.exception.code, 2)

    def test_config内容漂移_必炸(self):
        pipe = Path(self.tmp.name) / "pipeline_cfg.json"
        stage = Path(self.tmp.name) / "stage.json"
        pipe.write_text("{}", encoding="utf-8")
        stage.write_text("{}", encoding="utf-8")
        self._make_receipt(pipe, stage)
        stage.write_text('{"changed": true}', encoding="utf-8")  # 记录 SHA 后内容漂移
        with mock.patch.object(sys, "argv", ["p3_wf.py", "--config", str(stage)]):
            with self.assertRaises(SystemExit) as cm:
                _stage_guard.stage_receipt_guard("wf")
        self.assertEqual(cm.exception.code, 2)

    def test_未传config但有default_按缺省比对(self):
        pipe = Path(self.tmp.name) / "pipeline_cfg.json"
        stage = Path(self.tmp.name) / "stage.json"
        pipe.write_text("{}", encoding="utf-8")
        stage.write_text("{}", encoding="utf-8")
        self._make_receipt(pipe, stage)
        with mock.patch.object(sys, "argv", ["p3_wf.py"]):
            st = _stage_guard.stage_receipt_guard("wf", default_config=str(stage))
        self.assertEqual(st, "passed")

    def test_receipt无stage_config字段_必炸(self):
        # 旧格式凭据（只有 config_path/pipeline 配置）不算凭据——fail-closed
        pipe = Path(self.tmp.name) / "pipeline_cfg.json"
        pipe.write_text("{}", encoding="utf-8")
        _write_receipt(self.out, "preflight_receipt_t.json", {
            "stage": "wf", "status": "passed",
            "config_path": str(pipe), "config_sha256": _sha(pipe),
        })
        with mock.patch.object(sys, "argv", ["p3_wf.py", "--config", str(pipe)]):
            with self.assertRaises(SystemExit) as cm:
                _stage_guard.stage_receipt_guard("wf")
        self.assertEqual(cm.exception.code, 2)

    def test_stage_config文件缺失_必炸(self):
        # 已移走的 dryrun 场景：receipt 记的 stage_config 文件不存在 → guard exit 2。
        # 手工写 receipt（stage_config_sha256 假值——文件不存在无法算真 SHA）
        pipe = Path(self.tmp.name) / "pipeline_cfg.json"
        stage = Path(self.tmp.name) / "stage_gone.json"
        pipe.write_text("{}", encoding="utf-8")
        _write_receipt(self.out, "preflight_receipt_t.json", {
            "stage": "wf", "status": "passed",
            "config_path": str(pipe), "config_sha256": _sha(pipe),
            "stage_config_path": str(stage), "stage_config_sha256": "deadbeef",
        })
        with mock.patch.object(sys, "argv", ["p3_wf.py", "--config", str(stage)]):
            with self.assertRaises(SystemExit) as cm:
                _stage_guard.stage_receipt_guard("wf")
        self.assertEqual(cm.exception.code, 2)


class TestFixtureChain(unittest.TestCase):
    """阻断 2 修复锁：fixtures 里完整 dryrun 5 链逐跳 SHA 一致（生产链止于 044041）。

    小尼第 4 轮阻断 2：生产 pipeline_out 曾缺 081526 致链断（broken_at=第3跳）。
    3 张 dryrun shadow receipt 迁入 fixtures 后，fixtures 5 链（044041→081526→
    082222→082259→082505）逐跳可验证——生产链健康测试不依赖生产状态文件。
    """

    def test_fixtures五链完整(self):
        fxt = Path(__file__).resolve().parent / "fixtures"
        tail = json.loads((fxt / "preflight_receipt_20261228_082505_401486.json")
                          .read_text(encoding="utf-8"))
        with mock.patch.object(_stage_guard, "PIPELINE_OUT", fxt):
            hops = _stage_guard._verify_prev_chain(tail)
        self.assertEqual(hops, 4)  # 082505→082259→082222→081526→044041 = 4 跳

    def test_fixtures链首无prev(self):
        fxt = Path(__file__).resolve().parent / "fixtures"
        head = json.loads((fxt / "preflight_receipt_20261228_044041.json")
                          .read_text(encoding="utf-8"))
        with mock.patch.object(_stage_guard, "PIPELINE_OUT", fxt):
            hops = _stage_guard._verify_prev_chain(head)
        self.assertEqual(hops, 0)


if __name__ == "__main__":
    unittest.main()

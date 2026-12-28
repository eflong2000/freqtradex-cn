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
    """② guard 残余：receipt 绑定本次调用配置——--config 不一致必炸 exit 2。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = Path(self.tmp.name) / "out"
        self.out.mkdir()
        self.patch = mock.patch.object(_stage_guard, "PIPELINE_OUT", self.out)
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def _make_receipt(self, cfg_path: Path) -> None:
        _write_receipt(self.out, "preflight_receipt_t.json", {
            "stage": "wf", "status": "passed",
            "config_path": str(cfg_path),
            "config_sha256": _sha(cfg_path),
        })

    def test_config一致_放行(self):
        cfg = Path(self.tmp.name) / "config.json"
        cfg.write_text("{}", encoding="utf-8")
        self._make_receipt(cfg)
        with mock.patch.object(sys, "argv", ["p3_wf.py", "--config", str(cfg)]):
            st = _stage_guard.stage_receipt_guard("wf")
        self.assertEqual(st, "passed")

    def test_config不同文件_必炸(self):
        cfg_a = Path(self.tmp.name) / "config_a.json"
        cfg_b = Path(self.tmp.name) / "config_b.json"
        cfg_a.write_text("{}", encoding="utf-8")
        cfg_b.write_text("{}", encoding="utf-8")
        self._make_receipt(cfg_a)
        with mock.patch.object(sys, "argv", ["p3_wf.py", "--config", str(cfg_b)]):
            with self.assertRaises(SystemExit) as cm:
                _stage_guard.stage_receipt_guard("wf")
        self.assertEqual(cm.exception.code, 2)

    def test_config内容漂移_必炸(self):
        cfg = Path(self.tmp.name) / "config.json"
        cfg.write_text("{}", encoding="utf-8")
        self._make_receipt(cfg)
        cfg.write_text('{"changed": true}', encoding="utf-8")  # 记录 SHA 后内容漂移
        with mock.patch.object(sys, "argv", ["p3_wf.py", "--config", str(cfg)]):
            # 内容漂移同时触发 ③ 自洽检查与 ④ 绑定检查——任一都须 exit 2（fail-closed）
            with self.assertRaises(SystemExit) as cm:
                _stage_guard.stage_receipt_guard("wf")
        self.assertEqual(cm.exception.code, 2)

    def test_未传config但有default_按缺省比对(self):
        cfg = Path(self.tmp.name) / "config.json"
        cfg.write_text("{}", encoding="utf-8")
        self._make_receipt(cfg)
        with mock.patch.object(sys, "argv", ["p3_wf.py"]):
            st = _stage_guard.stage_receipt_guard("wf", default_config=str(cfg))
        self.assertEqual(st, "passed")


if __name__ == "__main__":
    unittest.main()

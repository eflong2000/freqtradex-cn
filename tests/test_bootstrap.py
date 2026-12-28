"""C 批剩余：bootstrap 退化断言持久测试（能失败自检测试集）

「能失败」：每一条判据必须配「荒谬输入必须拒」的反例——退化检出必须实测能炸：
常量数组（无变异）→ 重采样唯一值=1 → is_degraded=True；块长=段长 → 每次重采样=
原段本身 → 同样退化。这是 P1-2 小尼复核修复（块长必须<段长）的持久防回归。
运行：.venv/Scripts/python.exe -m unittest discover -s tests -v
"""
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "pipeline"))
from _bootstrap import block_bootstrap_means, is_degraded  # noqa: E402


class TestIsDegraded(unittest.TestCase):
    """is_degraded：唯一值=1 → True（退化检出）；有变异 → False。"""

    def test_常量数组_退化检出(self):
        # 数据无变异：所有重采样均值恒等 → 唯一值=1 → 必检出（能失败）
        rng = np.random.default_rng(42)
        means = block_bootstrap_means(np.full(8, 0.5), 4, rng)
        self.assertTrue(is_degraded(means), "常量数组必须检出退化")

    def test_正常变异_不退化(self):
        rng = np.random.default_rng(42)
        means = block_bootstrap_means(np.arange(12, dtype=float), 4, rng)
        self.assertFalse(is_degraded(means))

    def test_两值交替数组_块长4必退化(self):
        # 数学必然：两值交替数组（0.1/-0.2 交替）任意连续 4 位置块恰=2正2负，
        # 块和恒 -0.2 → 3 块重采样 mean 恒等 → 唯一值=1。这不是误炸，是真实退化
        # （重采样确实不产生变异，CI=点估计）——退化自检必须检出，防未来误判「误炸」
        rng = np.random.default_rng(42)
        pcts = np.array([0.1, -0.2] * 6)
        means = block_bootstrap_means(pcts, 4, rng)
        self.assertTrue(is_degraded(means), "两值交替+块长4：重采样无变异，必须检出退化")


class TestBlockBootstrap(unittest.TestCase):
    """block_bootstrap_means：形态与索引边界。"""

    def test_返回B个均值(self):
        rng = np.random.default_rng(42)
        means = block_bootstrap_means(np.arange(8, dtype=float), 4, rng, B=100)
        self.assertEqual(len(means), 100)
        self.assertTrue(all(isinstance(v, float) for v in means))

    def test_块长等于段长_恒重采样原段(self):
        # P1-2 修复的退化形态：块长=段长 → 唯一可行起点=0 → 每次重采样=原段本身
        rng = np.random.default_rng(42)
        pcts = np.array([0.5, -0.1, 0.2, -0.3])
        means = block_bootstrap_means(pcts, 4, rng)  # blk == n
        self.assertTrue(is_degraded(means), "块长=段长必退化（每次=原段）")

    def test_确定性_seed固定可复现(self):
        pcts = np.arange(12, dtype=float)
        m1 = block_bootstrap_means(pcts, 4, np.random.default_rng(7))
        m2 = block_bootstrap_means(pcts, 4, np.random.default_rng(7))
        self.assertEqual(m1, m2)


if __name__ == "__main__":
    unittest.main()

"""C 批剩余：bootstrap 退化断言纯函数（p3_wf 的块长敏感性/分段 bootstrap 退化自检抽离）

龙哥 12-27 裁示硬要求：bootstrap 重采样「唯一值=1」= 退化形态（数据无变异或块长≥段长），
CI 退化为点估计不是置信区间 → 必须 exit 2，不许静默输出假 CI。
2026-12-28 P1-2 小尼复核修复：分段 bootstrap 块长必须 < 段长（原实现 m=4 时块长恒 4，
rng.integers(0, m-3=1) 恒取 0 → 每次重采样=原段本身 → CI 退化为点估计）。

抽纯函数的目的：退化断言可持久测试（C 批「能失败自检测试集」的 bootstrap 退化项）——
原实现内联在 main 流里无法注入常量数组验证「能失败」。
"""
import numpy as np


def block_bootstrap_means(pcts: np.ndarray, blk: int, rng, B: int = 2000) -> list:
    """块 bootstrap 重采样 B 次返回每次均值（块内保持时序依赖）。

    pcts: 折收益率数组；blk: 块长（必须 ≤ len(pcts)）；rng: numpy Generator（可固定 seed）。
    索引构造与小尼 P1-2 修复后口径一致：n_blk 个随机块起点 + 块内偏移，ravel 后截断到 n。
    """
    n = len(pcts)
    n_blk = int(np.ceil(n / blk))
    means = []
    for _ in range(B):
        idx = np.concatenate([rng.integers(0, n - blk + 1, n_blk)[:, None]
                              + np.arange(blk)[None, :]]).ravel()[:n]
        means.append(float(pcts[idx].mean()))
    return means


def is_degraded(means: list) -> bool:
    """退化判据：重采样均值唯一值=1（CI=点估计，非置信区间）→ True（须 exit 2）。"""
    return len(set(round(float(v), 6) for v in means)) == 1

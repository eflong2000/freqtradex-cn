"""B-09 剩余项：每 run 唯一产物前缀 + 目录内恰 1 zip 定位（旧 zip 拒读的结构化实现）

小尼第 3 轮复验 §2 已落地项点名：
  - B-09 验收基线「旧 zip 拒读或须显式指定」未做；
  - 小尼建议「--backtest-directory 每 run 独立目录更稳（非阻断）」。
  实测 freqtrade 2026.11 语义（2026-12-29）：--backtest-directory 不是子目录，
  而是**产物文件名前缀**——`--backtest-directory <prefix>` 生成
  `<prefix>-<UTCts>.zip` 仍落默认 backtest_results 目录（探针实证：
  `_probe_btdir-2026-12-28_17-22-06.zip`，UTC 时间戳）。

结构解：每 run 用唯一前缀（stage + 本地微秒时间戳）→ 产物文件名全局唯一 →
  glob `{prefix}-*.zip` 恰 1 个 = 本次产物，与历史/他 run 旧 zip 天然区分——
  旧 zip 拒读落地为「定位时按本次前缀精确匹配」，不再依赖 before/after 集合差
  （集合差依赖回测前目录无并发写入的时序假设，前缀法无此假设）。
"""
import sys
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
BT_DIR = REPO / "user_data" / "backtest_results"

_counter = 0  # 进程内自增计数：Windows datetime 微秒精度不足（连续调用同 tick），双保险保唯一


def make_run_prefix(stage: str) -> str:
    """本次 run 的唯一产物前缀（stage + 本地微秒时间戳 + 进程内自增计数）。"""
    global _counter
    _counter += 1
    return f"run_{stage}_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}_{_counter:03d}"


def backtest_dir_arg(prefix: str) -> str:
    """--backtest-directory 实参（带目录路径，相对 REPO）。

    freqtrade 2026.11 语义（探针实证）：把实参当「相对 cwd 的路径前缀」——
    dirname 决定落位目录、basename 作文件名前缀。传纯 basename 会落 cwd 根目录
    （探针实测 run_wf_xxx.zip 落到仓库根），必须带目录。
    """
    return (BT_DIR / prefix).relative_to(REPO).as_posix()


def locate_zip(prefix: str) -> Path:
    """按本次前缀定位产物 zip——恰 1 个放行，0/多 fail-closed（旧 zip 拒读）。

    文件名形态：<prefix>-<UTCts>.zip（freqtrade 2026.11 实证）。
    """
    zips = sorted(BT_DIR.glob(f"{prefix}-*.zip"))
    if len(zips) == 0:
        print(f"[run] 产物定位失败：前缀 {prefix} 无 zip（回测未产出？）→ fail-closed")
        sys.exit(1)
    if len(zips) > 1:
        print(f"[run] 产物定位失败：前缀 {prefix} 匹配 {len(zips)} 个 zip"
              f"（{sorted(p.name for p in zips)}）——恰 1 个才放行（旧 zip 拒读）")
        sys.exit(1)
    return zips[0]

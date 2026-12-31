# -*- coding: utf-8 -*-
"""回测产物软删除工具（龙哥 01-01 立：复审前不删过程数据，删除一律先归档）

用法：
  .venv/Scripts/python.exe scripts/backtest_archive.py <glob1> [glob2 ...]
  例：scripts/backtest_archive.py "v9_arma-*.zip" "v9_arma-*.meta.json"

行为：
  - 匹配文件 mv 到 user_data/backtest_results/_archive/<YYYYMMDD_HHMMSS>/
    （软删除；原目录里 glob 不再命中，但文件仍在盘上可审计/可复原）
  - 匹配不到任何文件时 exit 0 并打印提示（不报错）
  - 绝不 rm——真正的删除只发生在 backtest_archive_prune.py（--days 阈值）
"""
import sys
import shutil
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "user_data" / "backtest_results"
ARCHIVE = RESULTS / "_archive"


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    dest = ARCHIVE / stamp
    moved = []
    for pat in sys.argv[1:]:
        hits = sorted(RESULTS.glob(pat))
        for p in hits:
            dest.mkdir(parents=True, exist_ok=True)
            shutil.move(str(p), str(dest / p.name))
            moved.append(f"{p.name} -> _archive/{stamp}/{p.name}")
    if moved:
        print(f"归档 {len(moved)} 个文件（未删除，见 {dest}）：")
        for m in moved:
            print("  " + m)
    else:
        print("无匹配文件，未动任何产物")
    return 0


if __name__ == "__main__":
    sys.exit(main())

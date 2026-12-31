# -*- coding: utf-8 -*-
"""回测归档定期清除（真删除唯一入口——龙哥 01-01 立：先归档，定期清）

用法：
  .venv/Scripts/python.exe scripts/backtest_archive_prune.py --days 30 [--dry-run]

行为：
  - 删除 _archive/ 下 mtime 早于 --days 天的归档目录（按目录整体删）
  - 默认 --dry-run：只列出将删目录，加 --commit 才真删
  - 复审窗口保护：<14 天的归档拒绝删除（保底，无论 --days 传什么）
"""
import argparse
import shutil
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / "user_data" / "backtest_results" / "_archive"
MIN_DAYS = 14  # 复审窗口保底


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=30)
    ap.add_argument("--dry-run", action="store_true", default=True)
    ap.add_argument("--commit", action="store_true", default=False)
    a = ap.parse_args()
    if a.commit:
        a.dry_run = False
    days = max(a.days, MIN_DAYS)
    if a.days < MIN_DAYS:
        print(f"[保底] --days={a.days} < {MIN_DAYS}，按 {MIN_DAYS} 执行（复审窗口保护）")
    if not ARCHIVE.exists():
        print("无归档目录，无可清")
        return 0
    cutoff = time.time() - days * 86400
    victims = [d for d in ARCHIVE.iterdir()
               if d.is_dir() and d.stat().st_mtime < cutoff]
    if not victims:
        print(f"无超过 {days} 天的归档")
        return 0
    for d in sorted(victims):
        print(f"{'[DRY-RUN] ' if a.dry_run else '[删除] '}{d.name}")
        if not a.dry_run:
            shutil.rmtree(d)
    print(f"共 {len(victims)} 个归档目录{'（未真删，--commit 才删）' if a.dry_run else '已删除'}")
    return 0


if __name__ == "__main__":
    exit(main())

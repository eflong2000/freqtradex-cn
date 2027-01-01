# -*- coding: utf-8 -*-
"""K4 A0 完成即停监控：龙哥补裁「A0 基线先独立复算+小尼确认后 A1 才开跑」——
run_k4.sh 是 A0→A1 自动串行，本监控在 A0 zip 落盘后立即停掉跑批链，防 A1 抢跑。
每 30s 查一次；A0 zip 出现 → 杀 run_k4 bash + A1/后续 freqtrade 进程 → 退出。
"""
import subprocess
import sys
import time
from pathlib import Path

RESULTS = Path("user_data/backtest_results")
DONE = False
for i in range(360):  # 最长 3h
    a0_zip = list(RESULTS.glob("k4_A0-*.zip")) or list(RESULTS.glob("k4_A0/*.zip"))
    a1_log = Path(RESULTS / "k4_A1.log").exists()
    if a0_zip:
        print(f"[monitor] A0 zip 已落盘（{a0_zip[-1].name}），执行停跑："
              f"{'A1 已启动，一并杀' if a1_log else 'A1 未启动，杀跑批链'}")
        # 杀 run_k4.sh 的 bash（防它继续启动后续臂）
        subprocess.run(
            ["wmic", "process", "where",
             "CommandLine like '%run_k4.sh%' and Name='bash.exe'", "delete"],
            capture_output=True)
        if a1_log:
            # A1 已抢跑：只杀 A1 的 freqtrade（A0 收尾进程不受影响）
            subprocess.run(
                ["wmic", "process", "where",
                 "CommandLine like '%ChanSmartMoneyK4A1%'", "delete"],
                capture_output=True)
        print("[monitor] 停跑完成")
        DONE = True
        break
    if i % 6 == 0:
        print(f"[monitor] {time.strftime('%H:%M:%S')} A0 未完成，继续等（已 {i*30}s）")
    time.sleep(30)
sys.exit(0 if DONE else 2)

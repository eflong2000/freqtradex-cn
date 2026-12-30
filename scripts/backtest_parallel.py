# -*- coding: utf-8 -*-
"""并行回测脚本：按品种拆任务，多进程并行跑 freqtrade backtesting。

为什么按品种并行（2026-12-30 语义评估）：
  - freqtrade backtesting 单次运行是串行逐 bar 循环（引擎无并行参数）；
  - 本策略瓶颈在 populate_indicators（缠论结构逐行计算，本质串行，GPU 无用——
    freqtrade 无 CUDA 路径，且分型/笔确认依赖后续K线）；
  - 多核唯一干净切分维度 = 品种（pair 间无状态共享，zip 独立落盘）。

用法：
  .venv/Scripts/python.exe scripts/backtest_parallel.py \
      --config user_data/configs/config_futures_cn.json \
      --strategy ChanSmartMoneyStrategyCN \
      --timerange 20250101-20261225 \
      --jobs 8 [--pairs XRP/USDT:USDT BTC/USDT:USDT]

预期：10 品种 2 年窗口从单进程 ~80min 压到 ~15min（受最慢品种约束）。
输出：每品种独立 zip 于 backtest_results/，末尾汇总各品种结果行。
"""
import argparse
import json
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PY = str(REPO / ".venv" / "Scripts" / "python.exe")

# 伪装 pair 清单（与 ChanSmartMoneyStrategyCN.PAIR2SYM 镜像，改动须同步）
ALL_PAIRS = ["BTC/USDT:USDT", "ETH/USDT:USDT", "SOL/USDT:USDT", "BNB/USDT:USDT",
             "XRP/USDT:USDT", "DOGE/USDT:USDT", "ADA/USDT:USDT", "AVAX/USDT:USDT",
             "LINK/USDT:USDT", "LTC/USDT:USDT"]


def run_one(pair: str, args) -> tuple[str, dict]:
    """跑单个品种回测，返回 (pair, 结果摘要)"""
    tag = pair.split("/")[0].lower()
    bt_dir = Path(REPO / "user_data" / "backtest_results")
    # --backtest-directory 实测语义 = 文件名前缀（平铺，非子目录）——
    # 前缀含唯一时间戳 ⇒ 跑完 glob 恰 1 个 zip（p3_repro 前缀定位法）
    prefix = f"par_{tag}_{int(time.time())}"
    cmd = [PY, "-m", "freqtrade", "backtesting",
           "--config", args.config, "--strategy", args.strategy,
           "--timerange", args.timerange, "--cache", "none",
           "--timeframe", args.timeframe, "--pairs", pair,
           "--backtest-directory", str(bt_dir / prefix)]
    t0 = time.time()
    r = subprocess.run(cmd, cwd=REPO, capture_output=True, text=True, timeout=7200)
    el = time.time() - t0
    # 定位本品种 zip（唯一时间戳前缀 ⇒ 恰 1 个）
    zip_path = None
    matches = sorted(bt_dir.glob(f"{prefix}-*.zip"))
    if matches:
        zip_path = matches[-1]
    summary = {"rc": r.returncode, "elapsed_min": round(el / 60, 1), "zip": str(zip_path)}
    if r.returncode != 0 or zip_path is None:
        summary["err"] = (r.stderr or r.stdout or "")[-800:]
        print(f"[FAIL] {pair} rc={r.returncode} {el/60:.1f}min")
        return pair, summary
    # 提取结果行
    try:
        with zipfile_open(zip_path) as z:
            main = [n for n in z.namelist() if n.endswith(".json") and "_config" not in n][0]
            d = json.loads(z.read(main))
        s = d["strategy"][args.strategy]
        summary["trades"] = len(s.get("trades", []))
        summary["profit_total"] = round(s.get("profit_total", 0.0), 2)
        summary["winrate"] = s.get("winrate", 0.0)
        print(f"[OK] {pair}: {summary['trades']}笔 净{summary['profit_total']} "
              f"胜率{summary['winrate']} ({el/60:.1f}min) -> {zip_path.name}")
    except Exception as e:
        summary["err"] = f"结果解析失败: {e}"
        print(f"[WARN] {pair}: zip 结果解析失败 {e}")
    return pair, summary


def zipfile_open(path):
    import zipfile
    return zipfile.ZipFile(path)


def main():
    ap = argparse.ArgumentParser(description="按品种并行回测")
    ap.add_argument("--config", required=True)
    ap.add_argument("--strategy", required=True)
    ap.add_argument("--timerange", required=True)
    ap.add_argument("--timeframe", default="5m")
    ap.add_argument("--jobs", type=int, default=8, help="并行进程数（默认8=本机核数）")
    ap.add_argument("--pairs", nargs="+", default=None, help="指定品种子集（缺省=全10）")
    args = ap.parse_args()

    pairs = args.pairs or ALL_PAIRS
    print(f"[并行回测] {len(pairs)} 品种 × jobs={args.jobs}  timerange={args.timerange}")
    t0 = time.time()
    results = {}
    with ThreadPoolExecutor(max_workers=args.jobs) as ex:
        futs = {ex.submit(run_one, p, args): p for p in pairs}
        for fut in as_completed(futs):
            pair, summary = fut.result()
            results[pair] = summary

    # 汇总表（P2-2 修正：各品种独立钱包，profit_total 不可相加——
    # 只列示各品种独立结果；总笔数仅作机制冒烟指标，非组合经济结论）
    print("\n===== 并行回测汇总（各品种独立 100k 钱包，互不合并）=====")
    total_trades = 0
    ok_n = 0
    for p, s in results.items():
        if "trades" in s:
            total_trades += s["trades"]
            ok_n += 1
            print(f"{p:18s} {s['trades']:>4}笔  净{s['profit_total']:>10.2f}  "
                  f"胜率{s['winrate']}  {s['elapsed_min']}min")
        else:
            print(f"{p:18s} FAIL rc={s.get('rc')} {s.get('err', '')[:120]}")
    print(f"\n完成 {ok_n}/{len(pairs)} 品种 / 有交易合计 {total_trades} 笔（独立钱包"
          f"冒烟，非组合口径）/ 墙钟 {round((time.time()-t0)/60, 1)} min")
    print("注：各品种 zip 独立落盘 backtest_results/（par_<品种>_<ts>.zip）；"
          "组合口径（同 wallet/max_open_trades）需单跑全品种回测；"
          "精确成本口径用 scripts/cn_cost_restate.py 逐笔重算")
    return 0 if all(s.get("rc") == 0 for s in results.values()) else 1


if __name__ == "__main__":
    sys.exit(main())

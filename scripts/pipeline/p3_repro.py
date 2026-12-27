"""P3-1 复现基线（repro）：enc 基线自动回测 + 逐位比对预注册基准

预注册基准（2026-12-27 本地逐位复现核对）：
  ChanSmartMoneyStrategy 原版（一字未改）+ 小尼 Binance 40 文件 + freqtrade 2026.11
  = 205 笔 / +78.78% / 胜率 55.6%（收官数字逐位一致）

比对判定：三项全等（笔数相等、pct 差 <0.05、胜率差 <0.1）→ PASS；否则 FAIL。
此阶段的意义：任何后续改动前先证明基线可复现（流水线可信度的第 0 层）。

参数来源（2026-12-28 首核 A1：argparse 化，缺省值=原硬编码；
由 pipeline_run.py 从 pipeline 配置 repro 块注入，单一来源驱动）。

用法：
  .venv/Scripts/python.exe scripts/pipeline/p3_repro.py \\
    [--config ...] [--strategy ...] [--timerange ...] [--baseline-trades N ...]
"""
import argparse
import json
import subprocess
import sys
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PY = REPO / ".venv" / "Scripts" / "python.exe"

from _stage_guard import add_guard_args, stage_receipt_guard  # noqa: E402
# 缺省值 = 原硬编码（A1 前版本逐位一致），显式参数/配置可覆盖
CFG = REPO / "user_data" / "configs" / "config_binance_repro.json"
STRATEGY = "ChanSmartMoneyStrategy"
TIMERANGE = "20240301-20260920"
BASELINE = {"trades": 205, "pct": 78.78, "winrate": 55.6}


def run_backtest(config: str, strategy: str, timerange: str) -> Path:
    cmd = [str(PY), "-m", "freqtrade", "backtesting",
           "--config", config, "--strategy", strategy,
           "--timerange", timerange, "--cache", "none",
           "--timeframe", "1h", "--timeframe-detail", "5m"]
    print(f"[repro] 跑基线回测: strategy={strategy} timerange={timerange} config={Path(config).name}")
    r = subprocess.run(cmd, cwd=REPO, capture_output=True, text=True, timeout=3600)
    if r.returncode != 0:
        print(f"[repro] 回测失败 exit={r.returncode}")
        print(r.stdout[-2000:])
        print(r.stderr[-2000:])
        sys.exit(1)
    zips = sorted((REPO / "user_data" / "backtest_results").glob("backtest-result-*.zip"),
                  key=lambda p: p.stat().st_mtime)
    return zips[-1]


def compare(zip_path: Path, strategy: str, baseline: dict) -> int:
    with zipfile.ZipFile(zip_path) as z:
        jf = [n for n in z.namelist() if n.endswith(".json")][0]
        d = json.loads(z.read(jf))
    s = d["strategy"][strategy]
    trades = len(s["trades"]) if isinstance(s["trades"], list) else s["trades"]
    pct = s["profit_total_abs"] / s["starting_balance"] * 100
    wr = s["winrate"] * 100

    ok_t = trades == baseline["trades"]
    ok_p = abs(pct - baseline["pct"]) < 0.05
    ok_w = abs(wr - baseline["winrate"]) < 0.1
    print(f"[repro] 实测: {trades} 笔 / {pct:.2f}% / 胜率 {wr:.1f}%")
    print(f"[repro] 基准: {baseline['trades']} 笔 / {baseline['pct']}% / 胜率 {baseline['winrate']}%")
    print(f"[repro] 比对: 笔数 {'PASS' if ok_t else 'FAIL'} / pct {'PASS' if ok_p else 'FAIL'} / 胜率 {'PASS' if ok_w else 'FAIL'}")
    if ok_t and ok_p and ok_w:
        print("[repro] 基线复现 PASS——流水线第 0 层可信")
        return 0
    print("[repro] 基线复现 FAIL——停止后续阶段，排查环境/数据/策略漂移")
    return 3


def main() -> int:
    # A4 stage 校验头（fail-closed）：绕过 preflight 直跑 → exit 2
    stage_receipt_guard()
    ap = argparse.ArgumentParser()
    add_guard_args(ap)
    ap.add_argument("--config", default=str(CFG), help="repro 回测配置（缺省=原硬编码值）")
    ap.add_argument("--strategy", default=STRATEGY, help="上游基线策略类名（缺省=原硬编码值）")
    ap.add_argument("--timerange", default=TIMERANGE, help="YYYYMMDD-YYYYMMDD（缺省=原硬编码值）")
    ap.add_argument("--baseline-trades", type=int, default=BASELINE["trades"])
    ap.add_argument("--baseline-pct", type=float, default=BASELINE["pct"])
    ap.add_argument("--baseline-winrate", type=float, default=BASELINE["winrate"])
    args = ap.parse_args()

    baseline = {"trades": args.baseline_trades, "pct": args.baseline_pct,
                "winrate": args.baseline_winrate}
    z = run_backtest(args.config, args.strategy, args.timerange)
    return compare(z, args.strategy, baseline)


if __name__ == "__main__":
    sys.exit(main())

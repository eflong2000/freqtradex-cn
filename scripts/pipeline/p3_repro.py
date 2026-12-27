"""P3-1 复现基线（repro）：enc 基线自动回测 + 逐位比对预注册基准

预注册基准（2026-12-27 本地逐位复现核对）：
  ChanSmartMoneyStrategy 原版（一字未改）+ 小尼 Binance 40 文件 + freqtrade 2026.11
  = 205 笔 / +78.78% / 胜率 55.6%（收官数字逐位一致）

比对判定：三项全等（笔数相等、pct 差 <0.05、胜率差 <0.1）→ PASS；否则 FAIL。
此阶段的意义：任何后续改动前先证明基线可复现（流水线可信度的第 0 层）。
"""
import json
import subprocess
import sys
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PY = REPO / ".venv" / "Scripts" / "python.exe"
CFG = REPO / "user_data" / "configs" / "config_binance_repro.json"
BASELINE = {"trades": 205, "pct": 78.78, "winrate": 55.6}
STRATEGY = "ChanSmartMoneyStrategy"


def run_backtest() -> Path:
    cmd = [str(PY), "-m", "freqtrade", "backtesting",
           "--config", str(CFG), "--strategy", STRATEGY,
           "--timerange", "20240301-20260920", "--cache", "none",
           "--timeframe", "1h", "--timeframe-detail", "5m"]
    print(f"[repro] 跑基线回测: {' '.join(cmd[-6:])}")
    r = subprocess.run(cmd, cwd=REPO, capture_output=True, text=True, timeout=3600)
    if r.returncode != 0:
        print(f"[repro] 回测失败 exit={r.returncode}")
        print(r.stdout[-2000:])
        print(r.stderr[-2000:])
        sys.exit(1)
    # 找最新结果
    zips = sorted((REPO / "user_data" / "backtest_results").glob("backtest-result-*.zip"),
                  key=lambda p: p.stat().st_mtime)
    return zips[-1]


def compare(zip_path: Path) -> int:
    with zipfile.ZipFile(zip_path) as z:
        jf = [n for n in z.namelist() if n.endswith(".json")][0]
        d = json.loads(z.read(jf))
    s = d["strategy"][STRATEGY]
    trades = len(s["trades"]) if isinstance(s["trades"], list) else s["trades"]
    pct = s["profit_total_abs"] / s["starting_balance"] * 100
    wr = s["winrate"] * 100

    ok_t = trades == BASELINE["trades"]
    ok_p = abs(pct - BASELINE["pct"]) < 0.05
    ok_w = abs(wr - BASELINE["winrate"]) < 0.1
    print(f"[repro] 实测: {trades} 笔 / {pct:.2f}% / 胜率 {wr:.1f}%")
    print(f"[repro] 基准: {BASELINE['trades']} 笔 / {BASELINE['pct']}% / 胜率 {BASELINE['winrate']}%")
    print(f"[repro] 比对: 笔数 {'PASS' if ok_t else 'FAIL'} / pct {'PASS' if ok_p else 'FAIL'} / 胜率 {'PASS' if ok_w else 'FAIL'}")
    if ok_t and ok_p and ok_w:
        print("[repro] 基线复现 PASS——流水线第 0 层可信")
        return 0
    print("[repro] 基线复现 FAIL——停止后续阶段，排查环境/数据/策略漂移")
    return 3


if __name__ == "__main__":
    z = run_backtest()
    sys.exit(compare(z))

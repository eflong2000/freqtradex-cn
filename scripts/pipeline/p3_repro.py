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
from _evidence import collect as collect_evidence  # noqa: E402
# 缺省值 = 原硬编码（A1 前版本逐位一致），显式参数/配置可覆盖
CFG = REPO / "user_data" / "configs" / "config_binance_repro.json"
STRATEGY = "ChanSmartMoneyStrategy"
TIMERANGE = "20240301-20260920"
BASELINE = {"trades": 205, "pct": 78.78, "winrate": 55.6}


def run_backtest(config: str, strategy: str, timerange: str) -> Path:
    # P1-3/B-09 去 mtime：before/after diff 定位本次产物（--export-filename 不控制主 zip 名）
    bt_dir = REPO / "user_data" / "backtest_results"
    before = {p.name for p in bt_dir.glob("backtest-result-*.zip")}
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
    after = {p.name for p in bt_dir.glob("backtest-result-*.zip")}
    new = after - before
    if len(new) != 1:
        print(f"[repro] 本次回测产物定位失败：新增 {len(new)} 个 zip（期望恰 1）")
        sys.exit(1)
    return bt_dir / new.pop()


def compare(zip_path: Path, strategy: str, baseline: dict) -> int:
    with zipfile.ZipFile(zip_path) as z:
        jf = [n for n in z.namelist() if n.endswith(".json")][0]
        d = json.loads(z.read(jf))
    s = d["strategy"][strategy]
    trades = s["trades"] if isinstance(s["trades"], list) else s["trades"]
    pct = s["profit_total_abs"] / s["starting_balance"] * 100
    wr = s["winrate"] * 100

    ok_t = trades == baseline["trades"] if isinstance(trades, int) else len(trades) == baseline["trades"]
    ok_p = abs(pct - baseline["pct"]) < 0.05
    ok_w = abs(wr - baseline["winrate"]) < 0.1
    print(f"[repro] 实测: {trades if isinstance(trades, int) else len(trades)} 笔 / {pct:.2f}% / 胜率 {wr:.1f}%")
    print(f"[repro] 基准: {baseline['trades']} 笔 / {baseline['pct']}% / 胜率 {baseline['winrate']}%")
    print(f"[repro] 比对: 笔数 {'PASS' if ok_t else 'FAIL'} / pct {'PASS' if ok_p else 'FAIL'} / 胜率 {'PASS' if ok_w else 'FAIL'}")

    # B-09 trade-level 校验（码哥 P2，小尼 P2-1 补全）：汇总三项全等 ≠ 明细一致
    # ①明细全量字段完整（非前 5 笔抽查）②先判 NaN 再算 Σ ③Σprofit_abs 与
    # profit_total_abs 自洽 ④trades 非 list（摘要形态）fail-closed 不 skip
    import math
    ok_trade = True
    if not isinstance(trades, list):
        print(f"[repro] trade-level ❌ trades 非明细列表（type={type(trades).__name__}）"
              f"——无法逐笔校验，fail-closed → FAIL")
        ok_trade = False
    elif not trades:
        print("[repro] trade-level ❌ 明细为空列表（0 笔）→ FAIL")
        ok_trade = False
    else:
        required = ("pair", "open_date", "profit_abs", "profit_ratio", "is_short")
        miss = sorted({k for t in trades for k in required if k not in t})
        if miss:
            print(f"[repro] trade-level ❌ 明细缺字段: {miss}（全量 {len(trades)} 笔扫描）")
            ok_trade = False
        elif len(trades) != baseline["trades"]:
            print(f"[repro] trade-level ❌ 明细笔数 {len(trades)} ≠ 基准 {baseline['trades']}")
            ok_trade = False
        else:
            # 先判 NaN（NaN 会污染 Σ，NaN 与任何数比较均 False，必须先排除）
            nan_cnt = sum(1 for t in trades if math.isnan(float(t["profit_abs"])))
            if nan_cnt:
                print(f"[repro] trade-level ❌ profit_abs NaN {nan_cnt} 笔 → FAIL")
                ok_trade = False
            else:
                tot = sum(t["profit_abs"] for t in trades)
                drift = abs(tot - s["profit_total_abs"])
                if drift > 1e-6:
                    print(f"[repro] trade-level ❌ Σprofit_abs {tot:.6f} ≠ profit_total_abs "
                          f"{s['profit_total_abs']:.6f}（差 {drift:.2e} > 1e-6，明细与汇总不自洽）")
                    ok_trade = False
                else:
                    print(f"[repro] trade-level ✅ {len(trades)} 笔明细：全量字段完整 + "
                          f"零 NaN + Σprofit_abs 自洽（漂移 {drift:.2e}）")

    if ok_t and ok_p and ok_w and ok_trade:
        print("[repro] 基线复现 PASS——流水线第 0 层可信")
        return 0
    print("[repro] 基线复现 FAIL——停止后续阶段，排查环境/数据/策略漂移")
    return 3


def main() -> int:
    # A4 stage 校验头（fail-closed 真读 receipt）：缺 passed receipt 即拒绝，绕过 preflight 直跑 → exit 2
    preflight_status = stage_receipt_guard("repro")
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
    if preflight_status != "passed":
        print(f"\033[91m[⚠️ 标红] preflight={preflight_status}——本阶段结果不构成准入验证凭据\033[0m")
    z = run_backtest(args.config, args.strategy, args.timerange)
    rc = compare(z, args.strategy, baseline)
    # P1-3/B-09：repro 落 manifest（evidence 元数据 + 比对结果，与 wf/ablation/shadow 同构）
    import json as _json
    mf = REPO / "user_data" / "pipeline_out" / f"repro_{args.timerange}.json"
    mf.parent.mkdir(parents=True, exist_ok=True)
    mf.write_text(_json.dumps({
        "strategy": args.strategy, "config": args.config, "timerange": args.timerange,
        "baseline": baseline, "rc": rc, "preflight_status": preflight_status,
        "evidence": collect_evidence(
            PY,
            ["python", "-m", "freqtrade", "backtesting", "--config", args.config,
             "--strategy", args.strategy, "--timerange", args.timerange],
            args.config,
            str(REPO / "user_data" / "strategies" / f"{args.strategy}.py"),
        ),
    }, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(f"[repro] manifest: {mf}")
    return rc


if __name__ == "__main__":
    sys.exit(main())

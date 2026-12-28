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
from _readback import verify_timerange_readback  # noqa: E402
from _trade_checks import check_trade_level  # noqa: E402
# 缺省值 = 原硬编码（A1 前版本逐位一致），显式参数/配置可覆盖
CFG = REPO / "user_data" / "configs" / "config_binance_repro.json"
STRATEGY = "ChanSmartMoneyStrategy"
TIMERANGE = "20240301-20260920"
BASELINE = {"trades": 205, "pct": 78.78, "winrate": 55.6}


def run_backtest(config: str, strategy: str, timerange: str) -> tuple[Path, list]:
    """返回 (产物 zip, 实际 argv)——P1-D：command 记实际 argv（非占位符）。"""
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
    return bt_dir / new.pop(), cmd


def compare(zip_path: Path, strategy: str, timerange: str, baseline: dict) -> int:
    with zipfile.ZipFile(zip_path) as z:
        jf = [n for n in z.namelist() if n.endswith(".json")][0]
        d = json.loads(z.read(jf))
    # P1-A 读回验证：嵌套路径读回 timerange（改 timerange 必炸）
    verify_timerange_readback(d, strategy, timerange)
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

    # B-09/P2-1 trade-level 三查（纯函数抽至 _trade_checks，持久测试可注入构造数据）：
    # 汇总三项全等 ≠ 明细一致——①明细全量字段完整 ②先判 NaN 再算 Σ ③Σprofit_abs 自洽
    # ④trades 非 list/空列表 fail-closed 不 skip
    ok_trade, trade_msgs = check_trade_level(trades, baseline["trades"], s["profit_total_abs"])
    for m in trade_msgs:
        print(f"[repro] trade-level {m}")

    if ok_t and ok_p and ok_w and ok_trade:
        print("[repro] 基线复现 PASS——流水线第 0 层可信")
        return 0
    print("[repro] 基线复现 FAIL——停止后续阶段，排查环境/数据/策略漂移")
    return 3


def main() -> int:
    # A4 stage 校验头（fail-closed 真读 receipt）：缺 passed receipt 即拒绝，绕过 preflight 直跑 → exit 2
    # default_config：repro --config 缺省值=CFG，guard 残余②绑定本次调用配置（未显式传参时按缺省比对）
    preflight_status = stage_receipt_guard("repro", default_config=str(CFG))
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
    z, cmd = run_backtest(args.config, args.strategy, args.timerange)
    rc = compare(z, args.strategy, args.timerange, baseline)
    # P1-3/B-09：repro 落 manifest（evidence 元数据 + 比对结果，与 wf/ablation/shadow 同构）
    import json as _json
    mf = REPO / "user_data" / "pipeline_out" / f"repro_{args.timerange}.json"
    mf.parent.mkdir(parents=True, exist_ok=True)
    # P1-D seed 处置：freqtrade backtesting 无 CLI --seed，config 未设 internals.seed；
    # 已核验策略源码无随机组件（random/np.random 零命中）→ seed 不影响结论，显式说明
    _seed_note = ("未显式指定（freqtrade backtesting 无 CLI --seed，config 未设 internals.seed）；"
                  "已核验策略源码无随机组件（random/np.random 零命中），seed 不影响回测结论")
    # P1-D data hash：repro 基线数据目录（freqtrade 默认 user_data/data/binance，现货）
    # 无换月机制故无 roll_exclusion_manifest——data hash 不适用，显式说明（fail-closed 要求配 note）
    _data_note = ("repro 基线数据目录为 freqtrade 默认现货目录（binance），"
                  "无换月机制故无 roll_exclusion_manifest 文件，data_manifest_sha256 不适用")
    mf.write_text(_json.dumps({
        "strategy": args.strategy, "config": args.config, "timerange": args.timerange,
        "baseline": baseline, "rc": rc, "preflight_status": preflight_status,
        "evidence": collect_evidence(
            PY,
            [cmd],  # P1-D：实际 argv（非占位符）
            args.config,
            [str(REPO / "user_data" / "strategies" / f"{args.strategy}.py")],
            seed_note=_seed_note, data_note=_data_note,
            expect_strategy_count=1,
        ),
    }, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(f"[repro] manifest: {mf}")
    return rc


if __name__ == "__main__":
    sys.exit(main())

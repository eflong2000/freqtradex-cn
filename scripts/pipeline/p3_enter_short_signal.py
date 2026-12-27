"""P3 签批容差直接证据·条件①（2026-12-28 首核·挂账③）：enter_short 信号列逐位一致

背景（12-27 签退裁）：条件②（关闭资金约束对照）已跑——nofunds 下两档与有限资金版
逐位相同，空头仍 139 vs 141 ⇒ 资金约束非差异机制（12-27 注释机制假设证伪）。
本脚本实现条件①：--export signals 导出两档信号列，比对 enter_short 逐位。

用法：
  .venv/Scripts/python.exe scripts/pipeline/p3_enter_short_signal.py \
    --datadir user_data/data/zw24 --config user_data/configs/config_futures_cn.json \
    --timerange 20200102-20261225
"""
import argparse
import subprocess
import sys
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PY = REPO / ".venv" / "Scripts" / "python.exe"
GEN_DIR = REPO / "user_data" / "_gen_strategies"

from p3_ablation import gen_variant  # noqa: E402


def run_backtest_export_signals(strategy: str, datadir: str, config: str, timerange: str,
                                export_dir: Path) -> int:
    """回测并导出信号（--export signals，含 enter_long/enter_short 列）。"""
    export_dir.mkdir(parents=True, exist_ok=True)
    r = subprocess.run(
        [str(PY), "-m", "freqtrade", "backtesting",
         "--config", config, "--strategy", strategy,
         "--strategy-path", str(GEN_DIR),
         "--timerange", timerange, "--cache", "none",
         "--timeframe", "1h", "--timeframe-detail", "5m",
         "--datadir", datadir, "--export", "signals", "--export-filename", str(export_dir)],
        cwd=REPO, capture_output=True, text=True, timeout=7200,
    )
    if r.returncode != 0:
        print(f"[signal] 回测失败 {strategy}: {r.stderr[-800:]}")
        return r.returncode
    return 0


def load_signals(export_dir: Path) -> dict:
    """从导出的 backtest zip 内读 signals.pkl（joblib 格式，{strategy: {pair: df}}）。

    注意：freqtrade 的 --export signals 把 signals 存进 zip 内的 *_signals.pkl entry，
    不是文件系统单独文件（2026-12-28 首核实探确认）。
    """
    import io
    import joblib
    zpath = sorted(export_dir.glob("*.zip"))[-1]
    with zipfile.ZipFile(zpath) as z:
        entry = [n for n in z.namelist() if n.endswith("_signals.pkl")][0]
        buf = io.BytesIO(z.read(entry))
        sig = joblib.load(buf)
    strat = list(sig.keys())[0]
    return sig[strat]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--datadir", required=True)
    ap.add_argument("--config", required=True)
    ap.add_argument("--timerange", required=True)
    args = ap.parse_args()

    sigs = {}
    for preset in ("base", "ml_gate"):
        cls = gen_variant(preset)
        edir = REPO / "user_data" / "_export_signals" / f"{preset}_{args.timerange}"
        print(f"[signal] {preset} ({cls}) 回测+信号导出中...")
        rc = run_backtest_export_signals(cls, args.datadir, args.config, args.timerange, edir)
        if rc != 0:
            return rc
        sigs[preset] = load_signals(edir)
        print(f"[signal] {preset}: {len(sigs[preset])} 品种信号已导出")

    base, mg = sigs["base"], sigs["ml_gate"]
    # 逐位比对 enter_short 列（每 pair 逐 bar）
    pairs = sorted(set(base) & set(mg))
    mismatches = []
    for pair in pairs:
        b = base[pair]
        m = mg[pair]
        # 对齐 index（date 列）
        bd = b.set_index("date")["enter_short"]
        md = m.set_index("date")["enter_short"]
        common = bd.index.intersection(md.index)
        diff = (bd.loc[common] != md.loc[common])
        if diff.any():
            for dt in common[diff]:
                mismatches.append((pair, str(dt)[:16], int(bd.loc[dt]), int(md.loc[dt])))
        if len(bd) != len(md) or not bd.index.equals(md.index):
            print(f"[signal] ⚠️ {pair} 信号框长度/索引不一致: base {len(bd)} vs ml_gate {len(md)}")
    print(f"\n[signal] enter_short 逐位比对（{len(pairs)} 品种）:")
    if not mismatches:
        print("  ✅ 逐位一致：两档 enter_short 信号列完全相同")
        print("  ⇒ 「门控只作用多头」直接证据成立（条件①满足）——空头成交差异在引擎处理层")
        status = "identical"
    else:
        print(f"  ❌ 逐位不一致：{len(mismatches)} 个 bar 信号不同（前 10 条）:")
        for mrow in mismatches[:10]:
            print(f"    {mrow[0]} {mrow[1]} base={mrow[2]} ml_gate={mrow[3]}")
        print("  ⇒ 信号层存在差异，深挖门控对空头信号的间接影响路径")
        status = "divergent"

    # 落档
    import json
    mf = REPO / "user_data" / "pipeline_out" / f"enter_short_signal_{args.timerange}.json"
    mf.parent.mkdir(parents=True, exist_ok=True)
    mf.write_text(json.dumps({
        "experiment": "enter_short 信号列逐位比对（--export signals）",
        "datadir": args.datadir, "timerange": args.timerange, "config": args.config,
        "status": status, "n_pairs": len(pairs), "n_mismatch_bars": len(mismatches),
        "mismatches_head": mismatches[:50],
    }, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(f"[signal] manifest: {mf}")
    return 0 if status == "identical" else 2


if __name__ == "__main__":
    sys.exit(main())

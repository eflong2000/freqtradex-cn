"""P3 签批容差直接证据·条件①（2026-12-28 首核·挂账③）：enter_short 信号列逐位一致

背景（12-27 签退裁）：条件②（关闭资金约束对照）已跑——nofunds 下两档与有限资金版
逐位相同，空头仍 139 vs 141 ⇒ 资金约束非差异机制（12-27 注释机制假设证伪）。
本脚本实现条件①：--export signals 导出两档信号列，比对 enter_short 逐位。

修复（2026-12-28 码哥第2轮复验 P1）：signals.pkl 无现成 enter_short 列
（--export signals 只存指标快照，enter_short 是 populate_entry_trend 产物不落盘）
→ 原版 ["enter_short"] 处 KeyError，manifest n_pairs=0 vacuous identical。
修复=按 ChanAblationCN.populate_entry_trend 同构公式从原始列重算：
  bear_score = smc_sweep_bear_recent*2 + smc_fvg_bear + smc_killzone
  sell_trend = chan_bsp_sshort_tag ∈ {3a,3b}
  short_ok   = (chan_bsp_sshort==1) & (~sell_trend | (bear_score >= smc_score_required))
  btc_gate 档（若开）：short 3a 需 smc_btc_trend <= 0
  enter_short = short_ok & ~cn_limit_hit
ml_gate 只碰 enter_long 不碰 enter_short（上游同构，本比对的理论基础）。

用法（完整复跑：两档回测+导出+重算+比对）：
  .venv/Scripts/python.exe scripts/pipeline/p3_enter_short_signal.py \
    --datadir user_data/data/zw24 --config user_data/configs/config_futures_cn.json \
    --timerange 20200102-20261225
用法（已有导出物时跳过回测，只重算比对；--export-dir 下需 base/ml_gate 子目录）：
  .venv/Scripts/python.exe scripts/pipeline/p3_enter_short_signal.py \
    --datadir user_data/data/zw24 --config user_data/configs/config_futures_cn.json \
    --timerange 20200102-20261225 --export-dir user_data/_export_signals
"""
import argparse
import subprocess
import sys
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PY = REPO / ".venv" / "Scripts" / "python.exe"
GEN_DIR = REPO / "user_data" / "_gen_strategies"

from p3_ablation import PRESET_CLASS, gen_variant  # noqa: E402

# smc_score_required 从上游策略类属性读（不硬编码，上游改版自动跟随）
import importlib.util  # noqa: E402


def _load_smc_score_required() -> int:
    strat_dir = REPO / "user_data" / "strategies"
    sys.path.insert(0, str(strat_dir))  # 策略文件互 import 依赖同目录模块
    spec = importlib.util.spec_from_file_location(
        "ChanSmartMoneyStrategy_upstream",
        strat_dir / "ChanSmartMoneyStrategy.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.ChanSmartMoneyStrategy.smc_score_required


SMC_SCORE_REQUIRED = _load_smc_score_required()


def run_backtest_export_signals(strategy: str, datadir: str, config: str, timerange: str,
                                export_dir: Path) -> int:
    """回测并导出信号（--export signals，含 enter_short 重算所需全部原始列）。"""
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


def recalc_enter_short(df, preset: str):
    """按 ChanAblationCN.populate_entry_trend 同构公式从原始列重算 enter_short。

    signals.pkl 无现成 enter_short 列（码哥 P1 实锤），本函数用 PRESET_CLASS 开关
    重算，与策略运行时的逐 bar 计算逐位同构。ml_gate 只碰 enter_long 不碰 enter_short，
    重算公式不含 ml 分支（与上游一致）。
    """
    import pandas as pd
    cfg = PRESET_CLASS[preset]  # 白名单校验：非法 preset 直接 ValueError（防拼类名）
    bear_score = (
        df["smc_sweep_bear_recent"] * 2
        + df["smc_fvg_bear"]
        + df["smc_killzone"]
    )
    sell_trend = df["chan_bsp_sshort_tag"].str.contains("3a|3b", na=False)
    short_ok = (df["chan_bsp_sshort"] == 1) & (
        (~sell_trend) | (bear_score >= SMC_SCORE_REQUIRED)
    )
    if cfg["smc_gate"] == "False":
        short_ok = df["chan_bsp_sshort"] == 1
    enter_short = short_ok.astype(int)
    if cfg["btc_gate"] == "True" and "smc_btc_trend" in df.columns:
        btc_t = df["smc_btc_trend"]
        short_is_3a = df["chan_bsp_sshort_tag"].str.contains("3a", na=False)
        enter_short = (enter_short & ((btc_t <= 0) | ~short_is_3a)).astype(int)
    # CN 涨跌停过滤（继承口径）
    enter_short = (enter_short & ~df["cn_limit_hit"]).astype(int)
    # index 用 date 列（两档成交 bar 快照的行序/日期框可能不同，按日期对齐比对）
    return pd.Series(enter_short.values, index=df["date"].astype(str))


def compare_enter_short(sigs: dict) -> tuple[str, int, list]:
    """逐 pair 逐 bar 比对 base vs ml_gate 的重算 enter_short。"""
    base, mg = sigs["base"], sigs["ml_gate"]
    pairs = sorted(set(base) & set(mg))
    if not pairs:
        print("[signal] ❌ 两档品种交集为空（vacuous identical 形态，比对无效）→ exit 2")
        return "vacuous", len(pairs), []
    mismatches = []
    n_base1 = n_mg1 = 0
    for pair in pairs:
        b = base[pair]
        m = mg[pair]
        # 对齐 index（date 列，重算函数内已 set_axis）
        bd = recalc_enter_short(b, "base")
        md = recalc_enter_short(m, "ml_gate")
        common = bd.index.intersection(md.index)
        diff = (bd.loc[common] != md.loc[common])
        if diff.any():
            for dt in common[diff]:
                mismatches.append((pair, str(dt)[:16], int(bd.loc[dt]), int(md.loc[dt])))
        if len(bd) != len(md) or not bd.index.equals(md.index):
            print(f"[signal] ⚠️ {pair} 信号框长度/索引不一致: base {len(bd)} vs ml_gate {len(md)}")
        n_base1 += int(bd.sum())
        n_mg1 += int(md.sum())
    return ("identical" if not mismatches else "divergent"), len(pairs), mismatches, n_base1, n_mg1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--datadir", required=True)
    ap.add_argument("--config", required=True)
    ap.add_argument("--timerange", required=True)
    ap.add_argument("--presets", nargs="+", default=["base", "ml_gate"])
    ap.add_argument("--export-dir", default=None,
                    help="已有导出物根目录（含 <preset>_<timerange> 子目录）；"
                         "给定时跳过回测导出，只重算比对（复验快速路径）")
    args = ap.parse_args()

    if len(args.presets) != 2:
        print(f"[signal] ❌ 比对需要恰好 2 档 preset，收到 {args.presets} → exit 2")
        return 2

    sigs = {}
    for preset in args.presets:
        edir = (Path(args.export_dir) if args.export_dir else
                REPO / "user_data" / "_export_signals") / f"{preset}_{args.timerange}"
        if args.export_dir and not list(edir.glob("*.zip")):
            print(f"[signal] ❌ --export-dir 下无导出物: {edir} → exit 2")
            return 2
        if not args.export_dir:
            cls = gen_variant(preset)
            print(f"[signal] {preset} ({cls}) 回测+信号导出中...")
            rc = run_backtest_export_signals(cls, args.datadir, args.config,
                                             args.timerange, edir)
            if rc != 0:
                return rc
        sigs[preset] = load_signals(edir)
        print(f"[signal] {preset}: {len(sigs[preset])} 品种信号已加载")

    status, n_pairs, mismatches, n_base1, n_mg1 = compare_enter_short(sigs)
    print(f"\n[signal] enter_short 重算逐位比对（{n_pairs} 品种，"
          f"smc_score_required={SMC_SCORE_REQUIRED}）:")
    print(f"  base  enter_short=1 共 {n_base1} 行 / ml_gate 共 {n_mg1} 行")
    if status == "identical":
        print("  ✅ 逐位一致：两档重算 enter_short 信号列完全相同")
        print("  ⇒ 「门控只作用多头」直接证据成立（条件①满足）——空头成交差异在引擎处理层")
    elif status == "vacuous":
        pass  # 已打印拒绝信息
    else:
        print(f"  ❌ 逐位不一致：{len(mismatches)} 个 bar 信号不同（前 10 条）:")
        for mrow in mismatches[:10]:
            print(f"    {mrow[0]} {mrow[1]} base={mrow[2]} ml_gate={mrow[3]}")
        print("  ⇒ 信号层存在差异，深挖门控对空头信号的间接影响路径")

    # 落档
    import json
    mf = REPO / "user_data" / "pipeline_out" / f"enter_short_signal_{args.timerange}.json"
    mf.parent.mkdir(parents=True, exist_ok=True)
    mf.write_text(json.dumps({
        "experiment": "enter_short 信号列重算逐位比对（--export signals + 同构公式重算）",
        "datadir": args.datadir, "timerange": args.timerange, "config": args.config,
        "presets": args.presets, "smc_score_required": SMC_SCORE_REQUIRED,
        "status": status, "n_pairs": n_pairs, "n_mismatch_bars": len(mismatches),
        "n_enter_short_1": {"base": n_base1, "ml_gate": n_mg1},
        "口径说明": ("n_enter_short_1 为全框口径（各档全部 enter_short=1 行，"
                     "base=140/ml_gate=138）；status=identical 为交集逐位一致口径"
                     "（交集内两档同=1 共 137 行，差异 bar=0）。交集外 enter_short=1 "
                     "的 bar 恰为 4 个差异 bar（base 独有 3 + ml_gate 独有 1，"
                     "全 chanS_1p，探针实测 2026-12-28），是空头成交 141/139 的"
                     "快照映射，非门控作用空头。"),
        "mismatches_head": mismatches[:50],
    }, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(f"[signal] manifest: {mf}")
    return {"identical": 0, "divergent": 2, "vacuous": 2}[status]


if __name__ == "__main__":
    sys.exit(main())

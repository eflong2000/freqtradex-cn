"""P3 签批容差直接证据（2026-12-28 首核 · 挂账③）：关闭资金约束对照——enter_short 逐位一致

背景（龙哥 12-27 签退裁）：ml_gate 自检「空头==base」在有限资金下不可达
（空头 139 vs 141 差 2 笔），容差只作防回归烟测，不作「门控只作用多头」证明。
签批两条件之一须补直接证据：
  ① enter_short 信号列逐位一致（需 hook 导出信号列，本脚本不做）
  ② 关闭资金/槽位约束的对照回测（本脚本：unlimited_stake_amount=true 消除资金约束）

原理：ml_gate 只改 enter_long（ChanAblationCN.populate_entry_trend 代码层已确认，
enter_short 生成路径不受 ml_gate 影响）。资金约束关闭后，base 与 ml_gate 的空头
成交应逐位一致——一致即「门控只作用多头」的直接证据；不一致则如实报告差异明细。

用法：
  .venv/Scripts/python.exe scripts/pipeline/p3_enter_short_evidence.py \\
    --datadir user_data/data/zw24 --config user_data/configs/config_futures_cn_nofunds.json \\
    --timerange 20200102-20261225
"""
import argparse
import json
import subprocess
import sys
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PY = REPO / ".venv" / "Scripts" / "python.exe"
GEN_DIR = REPO / "user_data" / "_gen_strategies"

from p3_ablation import gen_variant  # noqa: E402  复用白名单+变体生成（同消融口径）
from _backtest_run import make_run_prefix, locate_zip, backtest_dir_arg  # noqa: E402


def run_backtest_export(strategy: str, datadir: str, config: str, timerange: str) -> dict:
    """回测并导出逐笔明细（含空头逐笔关键字段，供逐位比对）。"""
    # B-09 剩余项同族修复：旧 mtime 取最新 zip 尾巴 → 每 run 唯一前缀定位恰 1 zip
    prefix = make_run_prefix("enter_short")
    r = subprocess.run(
        [str(PY), "-m", "freqtrade", "backtesting",
         "--config", config, "--strategy", strategy,
         "--strategy-path", str(GEN_DIR),
         "--timerange", timerange, "--cache", "none",
         "--timeframe", "1h", "--timeframe-detail", "5m",
         "--datadir", datadir,
         "--backtest-directory", backtest_dir_arg(prefix)],
        cwd=REPO, capture_output=True, text=True, timeout=7200,
    )
    if r.returncode != 0:
        raise RuntimeError(f"回测失败 {strategy}: {r.stderr[-800:]}")
    out_zip = locate_zip(prefix)
    with zipfile.ZipFile(out_zip) as z:
        jf = [n for n in z.namelist() if n.endswith(".json")][0]
        d = json.loads(z.read(jf))
    s = d["strategy"][strategy]
    trades = s["trades"] if isinstance(s["trades"], list) else []
    shorts = sorted(
        [{"open_date": str(t["open_date"])[:19], "pair": t["pair"],
          "profit_abs": round(float(t["profit_abs"]), 8)}
         for t in trades if t.get("is_short") is True],
        key=lambda x: (x["open_date"], x["pair"]),
    )
    longs = [t for t in trades if t.get("is_short") is False]
    return {
        "trades": len(trades),
        "n_long": len(longs),
        "n_short": len(shorts),
        "pct": s["profit_total_abs"] / s["starting_balance"] * 100,
        "short_seq": shorts,  # 排序后的空头逐笔序列（open_date, pair, profit_abs）
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--datadir", required=True)
    ap.add_argument("--config", required=True, help="必须是无资金约束变体（unlimited_stake_amount=true）")
    ap.add_argument("--timerange", required=True)
    args = ap.parse_args()

    # 前置断言：config 必须是无资金约束变体，否则对照无效
    cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))
    if not cfg.get("unlimited_stake_amount"):
        print("[evidence] ❌ 配置未开 unlimited_stake_amount=true——资金约束未关闭，对照无效 → exit 2")
        return 2

    print(f"[evidence] 对照实验：unlimited_stake_amount=true | {args.datadir} | {args.timerange}")
    results = {}
    for preset in ("base", "ml_gate"):
        cls = gen_variant(preset)
        print(f"[evidence] {preset} ({cls}) 回测中...")
        results[preset] = run_backtest_export(cls, args.datadir, args.config, args.timerange)
        r = results[preset]
        print(f"[evidence] {preset}: {r['trades']}笔（多{r['n_long']}/空{r['n_short']}）{r['pct']:+.2f}%")

    base, mg = results["base"], results["ml_gate"]
    sb, sm = base["short_seq"], mg["short_seq"]

    # 逐位比对（同条件排序后逐笔比对 open_date+pair+profit_abs）
    identical = sb == sm
    detail = ""
    if not identical:
        nb, nm = len(sb), len(sm)
        detail = f"空头笔数 {nb} vs {nm}"
        if nb == nm:
            diffs = [(i, sb[i], sm[i]) for i in range(nb) if sb[i] != sm[i]]
            detail += f"，同笔数下 {len(diffs)} 笔字段差异（首3: {diffs[:3]}）"

    print(f"\n[evidence] 空头逐位比对（排序: open_date, pair）:")
    print(f"  base   空头 {base['n_short']} 笔 | ml_gate 空头 {mg['n_short']} 笔")
    if identical:
        print(f"  ✅ 逐位一致（含 profit_abs）：关闭资金约束后 base/ml_gate 空头成交完全相同")
        print(f"  ⇒ 「门控只作用多头」直接证据成立（签批两条件之②满足）")
        status = "identical"
    else:
        print(f"  ❌ 逐位不一致：{detail}")
        print(f"  ⇒ 直接证据不成立，如实报告（不作「门控只作用多头」宣称）")
        status = "divergent"

    # 落档 manifest
    mf = REPO / "user_data" / "pipeline_out" / f"enter_short_evidence_{args.timerange}.json"
    mf.parent.mkdir(parents=True, exist_ok=True)
    mf.write_text(json.dumps({
        "experiment": "关闭资金约束对照（unlimited_stake_amount=true）",
        "datadir": args.datadir, "timerange": args.timerange, "config": args.config,
        "status": status,
        "base": {k: v for k, v in base.items() if k != "short_seq"},
        "ml_gate": {k: v for k, v in mg.items() if k != "short_seq"},
        "short_identical": identical,
        "short_base_seq": sb, "short_ml_gate_seq": sm,
    }, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(f"[evidence] manifest: {mf}")
    return 0 if identical else 2


if __name__ == "__main__":
    sys.exit(main())

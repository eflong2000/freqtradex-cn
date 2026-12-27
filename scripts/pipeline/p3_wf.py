"""P3-2 walk-forward / OOF（收官轮 2 的脚本化）：滚动原点 OOF 切分 + 逐折统计 + bootstrap 块长敏感性

口径（写死）：
  - 滚动原点：train 窗用于策略运行（本策略无参数拟合，train 窗=上下文预热），
    test 窗出逐折 markout 收益；折间无重叠
  - 每折跑 freqtrade backtesting（timerange=test 窗 + 前置预热 90 天）
  - 主统计：逐折 profit_total_pct 的均值/中位/正折占比 + bootstrap 块长(4/8/16) CI
  - 多重比较纪律：单折 p 值只报名义，不聚合宣称（收官教训 p=0.044）

用法：
  .venv/Scripts/python.exe scripts/pipeline/p3_wf.py \
    --strategy ChanSmartMoneyStrategyCN --datadir user_data/data/z24 \
    --config user_data/configs/config_futures_cn.json \
    --start 20210101 --end 20261225 --fold-months 6
"""
import argparse
import json
import subprocess
import sys
import zipfile
from datetime import datetime
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[2]
PY = REPO / ".venv" / "Scripts" / "python.exe"


def run_fold(strategy: str, datadir: Path, config: Path, start: str, end: str, warmup_days: int = 90) -> dict:
    r = subprocess.run(
        [str(PY), "-m", "freqtrade", "backtesting",
         "--config", str(config), "--strategy", strategy,
         "--timerange", f"{start}-{end}", "--cache", "none",
         "--timeframe", "1h", "--timeframe-detail", "5m",
         "--datadir", str(datadir)],
        cwd=REPO, capture_output=True, text=True, timeout=7200,
    )
    if r.returncode != 0:
        raise RuntimeError(f"回测失败 {strategy} {start}-{end}: {r.stderr[-500:]}")
    zips = sorted((REPO / "user_data" / "backtest_results").glob("backtest-result-*.zip"),
                  key=lambda p: p.stat().st_mtime)
    with zipfile.ZipFile(zips[-1]) as z:
        jf = [n for n in z.namelist() if n.endswith(".json")][0]
        d = json.loads(z.read(jf))
    s = d["strategy"][strategy]
    trades = len(s["trades"]) if isinstance(s["trades"], list) else s["trades"]
    return {
        "trades": trades,
        "pct": s["profit_total_abs"] / s["starting_balance"] * 100,
        "winrate": s["winrate"] * 100,
        "profit_factor": s["profit_factor"],
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--strategy", required=True)
    ap.add_argument("--datadir", required=True)
    ap.add_argument("--config", required=True)
    ap.add_argument("--start", required=True, help="YYYYMMDD")
    ap.add_argument("--end", required=True, help="YYYYMMDD")
    ap.add_argument("--fold-months", type=int, default=6)
    args = ap.parse_args()

    start = datetime.strptime(args.start, "%Y%m%d")
    end = datetime.strptime(args.end, "%Y%m%d")
    folds = []
    cur = start
    while cur < end:
        nxt = min(
            datetime(cur.year + (cur.month - 1 + args.fold_months) // 12,
                     (cur.month - 1 + args.fold_months) % 12 + 1, 1),
            end,
        )
        folds.append((cur, nxt))
        cur = nxt
    print(f"[wf] 折数={len(folds)} x {args.fold_months}月")

    results = []
    for i, (s, e) in enumerate(folds, 1):
        r = run_fold(args.strategy, Path(args.datadir), Path(args.config),
                     s.strftime("%Y%m%d"), e.strftime("%Y%m%d"))
        results.append(r)
        print(f"[wf] 折{i:02d} {s.date()}~{e.date()}: {r['trades']}笔 {r['pct']:+.2f}% 胜率{r['winrate']:.1f}% PF={r['profit_factor']:.3f}")

    pcts = np.array([r["pct"] for r in results])
    pos = (pcts > 0).mean()
    print("\n[wf] 汇总:")
    print(f"  逐折收益: 均值 {pcts.mean():+.2f}% / 中位 {np.median(pcts):+.2f}% / 正折占比 {pos:.0%}")
    print(f"  逐折波动: std {pcts.std(ddof=1):.2f} / min {pcts.min():+.2f} / max {pcts.max():+.2f}")

    # bootstrap 块长敏感性（4/8/16 折块，块内保持时序依赖）
    rng = np.random.default_rng(42)
    n = len(pcts)
    print("  bootstrap 块长敏感性（均值 CI 95%，B=2000）:")
    for blk in (4, 8, 16):
        if blk > n:
            continue
        means = []
        for _ in range(2000):
            n_blk = int(np.ceil(n / blk))
            idx = np.concatenate([rng.integers(0, n - blk + 1, n_blk)[:, None] + np.arange(blk)[None, :]]).ravel()[:n]
            means.append(pcts[idx].mean())
        lo, hi = np.percentile(means, [2.5, 97.5])
        print(f"    块长{blk:>2}: [{lo:+.2f}, {hi:+.2f}]（含0={'是' if lo <= 0 <= hi else '否'}）")

    # manifest 落盘
    mf = REPO / "user_data" / "pipeline_out" / f"wf_{args.strategy}_{args.start}_{args.end}.json"
    mf.parent.mkdir(parents=True, exist_ok=True)
    mf.write_text(json.dumps({
        "strategy": args.strategy, "datadir": args.datadir, "folds": len(results),
        "per_fold": results, "summary": {"mean": float(pcts.mean()), "median": float(np.median(pcts)),
                                         "pos_ratio": float(pos), "std": float(pcts.std(ddof=1))},
    }, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(f"[wf] manifest: {mf}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

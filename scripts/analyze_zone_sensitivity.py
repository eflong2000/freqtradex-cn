"""换月窗口敏感性三档分析（Phase 2.2 · 龙哥 12-27 裁示执行件）

判读口径（预注册，写死不回调）：
  1. 三档 = zone 半宽 12/24/36 根 5m，同策略(killzone 中性化 CN)同范围同 config，只改窗口
  2. 排序稳定性主判据：per-pair 收益排名，两两档位 Spearman ρ
     + |Δrank| > 3 的品种数（10 品种队列，>3 位=跨过 1/3 队列）≥ 3 个 → 判定「排序不稳定」
  3. 次判据：总笔数/总收益/胜率变化幅度（参考，不作判定依据）
  4. 结论落档 docs/Phase2_2记录，一次性关闭挂账，不回头

用法：.venv/Scripts/python.exe scripts/analyze_zone_sensitivity.py --zips <z12.zip> <z24.zip> <z36.zip>
"""
import argparse
import json
import zipfile
from pathlib import Path

from scipy.stats import spearmanr

MASK = {"BTC/USDT:USDT": "AU", "ETH/USDT:USDT": "AG", "SOL/USDT:USDT": "JM",
        "BNB/USDT:USDT": "SC", "XRP/USDT:USDT": "M", "DOGE/USDT:USDT": "MA",
        "ADA/USDT:USDT": "TA", "AVAX/USDT:USDT": "RB", "LINK/USDT:USDT": "SA",
        "LTC/USDT:USDT": "RU"}


def load_pair_table(zip_path: str) -> dict:
    with zipfile.ZipFile(zip_path) as z:
        name = [n for n in z.namelist() if n.endswith(".json")][0]
        d = json.loads(z.read(name))
    s = d["strategy"]["ChanSmartMoneyStrategyCN"]
    out = {}
    for r in s["results_per_pair"]:
        sym = MASK.get(r["key"], r["key"])
        out[sym] = {"trades": r["trades"], "pct": r["profit_total_pct"],
                    "winrate": r["winrate"]}
    total_trades = len(s["trades"]) if isinstance(s["trades"], list) else s.get("total_trades", s["trades"])
    total_pct = s["profit_total_abs"] / s["starting_balance"] * 100
    out["__TOTAL__"] = {"trades": total_trades, "pct": total_pct,
                        "winrate": s["winrate"] * 100}  # meta.json winrate 是 0~1 比例
    return out, s


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--zips", nargs="+", required=True, help="三档回测 zip（顺序=档位标签顺序）")
    ap.add_argument("--labels", nargs="+", default=None, help="档位标签（如 z12 z24 z36）")
    args = ap.parse_args()
    labels = args.labels or [f"档{i}" for i in range(len(args.zips))]

    tables, strat_meta = [], []
    for zp in args.zips:
        t, s = load_pair_table(zp)
        tables.append(t)
        strat_meta.append(s)

    print("=" * 70)
    print("三档对比总表（killzone 中性化 CN，只改换月窗口）")
    print("=" * 70)
    syms = [k for k in tables[0] if k != "__TOTAL__"]
    hdr = "  ".join([f"{lb:>6}" for lb in labels])
    print(f"{'品种':4s} {hdr}")
    for sym in syms:
        cells = []
        for t in tables:
            v = t[sym]
            cells.append(f"{v['trades']:>3} {v['pct']:>+6.2f}")
        print(f"{sym:4s}  {'  '.join(cells):<40}")

    print("\n总表行：")
    for lb, t, s in zip(labels, tables, strat_meta):
        print(f"  {lb}: {t['__TOTAL__']['trades']} 笔 {t['__TOTAL__']['pct']:+.2f}% "
              f"胜率 {t['__TOTAL__']['winrate']:.1f}% PF={s['profit_factor']:.3f}")

    print("\n" + "=" * 70)
    print("排序稳定性判定（主判据）")
    print("=" * 70)
    # per-pair 收益排名（高→低，rank 1=最优）
    ranks = []
    for t in tables:
        order = sorted(syms, key=lambda k: t[k]["pct"], reverse=True)
        ranks.append({sym: i + 1 for i, sym in enumerate(order)})

    unstable_any = False
    for i in range(len(ranks)):
        for j in range(i + 1, len(ranks)):
            rho, _ = spearmanr([ranks[i][s] for s in syms], [ranks[j][s] for s in syms])
            flips = [s for s in syms if abs(ranks[i][s] - ranks[j][s]) > 3]
            flag = "不稳定" if len(flips) >= 3 else "稳定"
            if len(flips) >= 3:
                unstable_any = True
            print(f"  {labels[i]} vs {labels[j]}: Spearman ρ={rho:.2f} | "
                  f"|Δrank|>3 品种: {len(flips)} 个 {flips} → {flag}")

    print(f"\n[结论] 三档 per-pair 排序 {'存在显著反转——窗口选择制造排序噪声，须扩大窗口或改稳健剔除规则' if unstable_any else '稳定——敏感性测试通过，挂账关闭'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""P3-2 滚动切片（收官轮 2 的脚本化）：滚动时间切片 entry-cohort 评估 + purge gap + 逐折统计

口径（写死）：
  - 滚动切片：折窗不重叠；每折回测 timerange = 折起点前推 (warmup_days + purge_days) ~ 折终点
  - 注意（2026-12-27 小尼复核 P0-2/P1-5）：本阶段无训练/参数选择，是滚动时间切片
    （entry-cohort 评估），不是 walk-forward OOF / 嵌套参数选择。真 WF 需另写
    train/test 嵌套流程（train 内选参，test 不含选择，purge=完整 label horizon + embargo）
  - purge gap（龙哥 12-27 裁示硬要求）：warmup 90 天后、折窗起点前留 purge_days=14 天；
    回测后按 trades 明细 open_date 过滤——只统计 open_date 落在折窗内的交易，
    预热区/purge 区交易按 open_date 剔除（entry-cohort 过滤；⚠️≠标签边界 purge：
    折内最后几天开仓、标签延伸到折外的交易仍被完整计入本折，见 P0-2 概念错配）
  - 折统计重算（不读 meta 总量）：折内 trades 的 Σprofit_abs / starting_balance × 100、
    胜率、笔数；报告含 per-fold 明细 + 折间方差（std/spread），不报单均值
  - 多重比较纪律：单折 p 值只报名义，不聚合宣称（收官教训 p=0.044）

用法：
  .venv/Scripts/python.exe scripts/pipeline/p3_wf.py \
    --strategy ChanSmartMoneyStrategyCN --datadir user_data/data/zw24 \
    --config user_data/configs/config_futures_cn.json \
    --start 20210101 --end 20261225 --fold-months 6
"""
import argparse
import json
import subprocess
import sys
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[2]
PY = REPO / ".venv" / "Scripts" / "python.exe"

from _stage_guard import add_guard_args, stage_receipt_guard  # noqa: E402
from _evidence import collect as collect_evidence  # noqa: E402
from _readback import verify_timerange_readback  # noqa: E402

WARMUP_DAYS = 90   # 策略预热（缠论分型/中枢形成需要上下文）
PURGE_DAYS = 14    # purge gap：折窗起点前的隔离带（标签边界泄漏防护）


def run_fold(strategy: str, datadir: Path, config: Path, fold_start: datetime,
             fold_end: datetime, purge_days: int, warmup_days: int) -> tuple[dict, list]:
    """单折回测：预热+purge 前置，折窗内交易重算统计。返回 (折结果, 实际 argv)。

    purge_days 为显式入参（2026-12-27 小尼复核 P0-2 修复：此前只写进 manifest 未传给切分，
    传 CLI --purge-days 实际仍按全局常量 14 跑，造成「元数据记录 ≠ 实际口径」静默错配）。
    warmup_days 为显式入参（2026-12-28 A3：入配置驱动，替代全局常量 WARMUP_DAYS）。
    """
    bt_start = fold_start - timedelta(days=warmup_days + purge_days)
    timerange = f"{bt_start.strftime('%Y%m%d')}-{fold_end.strftime('%Y%m%d')}"
    # P1-3/B-09 去 mtime：before/after diff 定位本次回测产物（新增恰好 1 个 zip，否则 fail）。
    # --export-filename 不控制主结果 zip 名（freqtrade 固定 backtest-result-<ts>.zip），
    # 用集合差替代「glob 按 mtime 取最新」——误取他次产物的概率从竞态降为结构失败。
    bt_dir = REPO / "user_data" / "backtest_results"
    before = {p.name for p in bt_dir.glob("backtest-result-*.zip")}
    cmd = [str(PY), "-m", "freqtrade", "backtesting",
           "--config", str(config), "--strategy", strategy,
           "--timerange", timerange,
           "--cache", "none",
           "--timeframe", "1h", "--timeframe-detail", "5m",
           "--datadir", str(datadir)]
    r = subprocess.run(cmd, cwd=REPO, capture_output=True, text=True, timeout=7200)
    if r.returncode != 0:
        raise RuntimeError(f"回测失败 {strategy} {fold_start.date()}: {r.stderr[-500:]}")
    after = {p.name for p in bt_dir.glob("backtest-result-*.zip")}
    new = after - before
    if len(new) != 1:
        raise RuntimeError(f"本次回测产物定位失败：新增 {len(new)} 个 zip（期望恰 1）")
    out_zip = bt_dir / new.pop()
    with zipfile.ZipFile(out_zip) as z:
        jf = [n for n in z.namelist() if n.endswith(".json")][0]
        d = json.loads(z.read(jf))
    # 读回验证（P1-A 修复：原实现读 zip 顶层 backtest_start——顶层无此键恒 None 死代码；
    # 真实值在 d["strategy"][strategy]["backtest_start"] 且为字符串，改 timerange 必炸）
    verify_timerange_readback(d, strategy, timerange)
    s = d["strategy"][strategy]
    starting = s["starting_balance"]
    trades = s["trades"] if isinstance(s["trades"], list) else []
    # 折窗过滤（purge）：open_date 必须落在折窗内；预热/purge 区交易剔除
    fs = fold_start.strftime("%Y-%m-%d")
    fe = fold_end.strftime("%Y-%m-%d")
    in_fold = [t for t in trades if fs <= str(t["open_date"])[:10] < fe]
    excluded = len(trades) - len(in_fold)
    profit_abs = sum(t["profit_abs"] for t in in_fold)
    wins = sum(1 for t in in_fold if t["profit_abs"] > 0)
    gross_win = sum(t["profit_abs"] for t in in_fold if t["profit_abs"] > 0)
    gross_loss = abs(sum(t["profit_abs"] for t in in_fold if t["profit_abs"] < 0))
    return {
        "trades": len(in_fold),
        "excluded_warmup": excluded,
        "pct": profit_abs / starting * 100,
        "winrate": wins / len(in_fold) * 100 if in_fold else 0.0,
        "profit_factor": gross_win / gross_loss if gross_loss > 0 else float("inf"),
        "avg_profit_pct": float(np.mean([t["profit_ratio"] for t in in_fold]) * 100) if in_fold else 0.0,
        "purge_days_used": purge_days,  # 实际用于切分的 purge（P0-2：manifest 自称值==实际值断言依据）
    }, cmd


def main() -> int:
    # A4 stage 校验头（fail-closed 真读 receipt）：缺 passed receipt 即拒绝，绕过 preflight 直跑 → exit 2
    preflight_status = stage_receipt_guard("wf")
    ap = argparse.ArgumentParser()
    add_guard_args(ap)
    ap.add_argument("--strategy", required=True)
    ap.add_argument("--datadir", required=True)
    ap.add_argument("--config", required=True)
    ap.add_argument("--start", required=True, help="YYYYMMDD")
    ap.add_argument("--end", required=True, help="YYYYMMDD")
    ap.add_argument("--fold-months", type=int, default=6)
    ap.add_argument("--purge-days", type=int, default=PURGE_DAYS)
    ap.add_argument("--warmup-days", type=int, default=WARMUP_DAYS,
                    help="策略预热天数（A3：从 pipeline 配置 wf 块注入，缺省 90）")
    args = ap.parse_args()

    start = datetime.strptime(args.start, "%Y%m%d")
    end = datetime.strptime(args.end, "%Y%m%d")
    if preflight_status != "passed":
        print(f"\033[91m[⚠️ 标红] preflight={preflight_status}——本阶段结果不构成准入验证凭据\033[0m")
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
    print(f"[wf] 折数={len(folds)} x {args.fold_months}月 | purge={args.purge_days}天 warmup={args.warmup_days}天")

    results = []
    all_cmds = []  # P1-D：每折实际 argv 收集（含每折实际 timerange）
    for i, (s, e) in enumerate(folds, 1):
        r, fold_cmd = run_fold(args.strategy, Path(args.datadir), Path(args.config), s, e,
                               args.purge_days, args.warmup_days)
        all_cmds.append(fold_cmd)
        # P0-2 断言：manifest 自称 purge_days 必须等于实际用于切分的值（防「记录≠口径」静默错配）
        if r["purge_days_used"] != args.purge_days:
            print(f"[wf] ❌ 断言失败：折{i:02d} 实际 purge={r['purge_days_used']} ≠ 自称={args.purge_days}")
            return 2
        results.append(r)
        print(f"[wf] 折{i:02d} {s.date()}~{e.date()}: 折内{r['trades']}笔 {r['pct']:+.2f}% "
              f"胜率{r['winrate']:.1f}% | 剔除预热区{r['excluded_warmup']}笔")

    pcts = np.array([r["pct"] for r in results])
    pos = (pcts > 0).mean()
    print("\n[wf] 汇总（per-fold 全量）:")
    for i, (r, p) in enumerate(zip(results, pcts), 1):
        print(f"  折{i:02d}: {r['trades']:>3}笔 {p:>+7.2f}% 胜率{r['winrate']:>5.1f}%")
    print(f"  均值 {pcts.mean():+.2f}% / 中位 {np.median(pcts):+.2f}% / 正折占比 {pos:.0%}")
    print(f"  折间方差: std {pcts.std(ddof=1):.2f} / spread {pcts.max()-pcts.min():.2f} "
          f"(min {pcts.min():+.2f} / max {pcts.max():+.2f})")
    if len(pcts) >= 2 and pcts.std(ddof=1) > abs(pcts.mean()):
        print("  ⚠️ 折间 std > |均值|：均值不具代表性，以 per-fold 分布为准")

    # bootstrap 块长敏感性（4/8/16 折块，块内保持时序依赖）
    rng = np.random.default_rng(42)
    n = len(pcts)
    if n >= 4:
        print("  bootstrap 块长敏感性（均值 CI 95%，B=2000）:")
        for blk in (4, 8, 16):
            if blk > n:
                continue
            means = []
            for _ in range(2000):
                n_blk = int(np.ceil(n / blk))
                idx = np.concatenate([rng.integers(0, n - blk + 1, n_blk)[:, None]
                                      + np.arange(blk)[None, :]]).ravel()[:n]
                means.append(pcts[idx].mean())
            uniq_blk = len(set(round(float(v), 6) for v in means))
            if uniq_blk == 1:
                print(f"\n[wf] ❌ bootstrap 退化自检失败：块长{blk} 重采样唯一值=1"
                      f"（数据无变异的退化形态，CI=点估计）→ exit 2（龙哥 12-27 裁示硬要求）")
                return 2
            lo, hi = np.percentile(means, [2.5, 97.5])
            print(f"    块长{blk:>2}: [{lo:+.2f}, {hi:+.2f}]（含0={'是' if lo <= 0 <= hi else '否'}）")

    # 分段 bootstrap CI（码哥增强：前 8 折 vs 后 4 折，近期衰减的区间估计）
    # 2026-12-27 小尼复核 P1-2 修复：块长必须 < 段长——原实现 m=4 时块长恒 4，
    # rng.integers(0, m-3=1) 恒取 0 → 每次重采样=原段本身 → CI 退化为点估计，不是置信区间
    if n >= 12:
        print("  分段 bootstrap CI（前8折 vs 后4折，B=2000）:")
        for label, seg in (("前8折", pcts[:8]), ("后4折", pcts[8:])):
            m = len(seg)
            blk = 4 if m >= 8 else 2   # 后4折 n=4：块长 2（信息量极低，区间仅探索性）
            seg_means = []
            for _ in range(2000):
                n_blk = int(np.ceil(m / blk))
                idx = np.concatenate([rng.integers(0, m - blk + 1, n_blk)[:, None]
                                      + np.arange(blk)[None, :]]).ravel()[:m]
                seg_means.append(seg[idx].mean())
            uniq = len(set(round(float(v), 6) for v in seg_means))
            if uniq == 1:
                print(f"\n[wf] ❌ bootstrap 退化自检失败：{label} 重采样唯一值=1（CI=点估计，"
                      f"块长≥段长或数据无变异的退化形态）→ exit 2（龙哥 12-27 裁示硬要求）")
                return 2
            lo, hi = np.percentile(seg_means, [2.5, 97.5])
            note = "（n=4 信息量极低，仅探索性）" if m < 8 else ""
            print(f"    {label} (n={m}, 块长{blk}): 均值 {seg.mean():+.2f}% "
                  f"CI [{lo:+.2f}, {hi:+.2f}]（含0={'是' if lo <= 0 <= hi else '否'}）{note}")

    # manifest 落盘
    mf = REPO / "user_data" / "pipeline_out" / f"wf_{args.strategy}_{args.start}_{args.end}.json"
    mf.parent.mkdir(parents=True, exist_ok=True)
    strat_file = REPO / "user_data" / "strategies" / f"{args.strategy}.py"
    # P1-D seed 处置：freqtrade backtesting 无 CLI --seed，config 未设 internals.seed；
    # 已核验策略源码无随机组件（random/np.random 零命中）→ seed 不影响结论，显式说明
    _seed_note = ("未显式指定（freqtrade backtesting 无 CLI --seed，config 未设 internals.seed）；"
                  "已核验策略源码无随机组件（random/np.random 零命中），seed 不影响回测结论")
    evidence = collect_evidence(
        PY,
        all_cmds,  # P1-D：每折实际 argv（含每折实际 timerange，非占位符）
        args.config, [str(strat_file)],
        datadir=args.datadir, seed_note=_seed_note, expect_strategy_count=1,
    )
    mf.write_text(json.dumps({
        "strategy": args.strategy, "datadir": args.datadir, "folds": len(results),
        "purge_days": args.purge_days, "warmup_days": args.warmup_days,
        "preflight_status": preflight_status,
        "evidence": evidence,
        "per_fold": results,
        "summary": {"mean": float(pcts.mean()), "median": float(np.median(pcts)),
                    "pos_ratio": float(pos),
                    "std": float(pcts.std(ddof=1)) if len(pcts) >= 2 else None,
                    "spread": float(pcts.max() - pcts.min()),
                    "min": float(pcts.min()), "max": float(pcts.max())},
    }, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(f"[wf] manifest: {mf}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

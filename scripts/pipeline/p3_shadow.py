"""P3-4 影子+邻域（收官轮 4 的脚本化）：闸门参数邻域 5 变体 + 影子基准对照

口径（写死）：
  - 邻域变体：smc_score_required ∈ {1,2,3,4,5}（默认 2），同数据同范围，只改阈值
  - 判据：per-pair 排序随阈值的稳定性（同换月敏感性口径：|Δrank|>3 品种 ≥3 → 不稳定）
  - 影子基准：买入持有（10 品种等权，无交易成本口径声明）——回测器外独立计算，
    用数据目录 1h close 计算 buy-hold 收益作「什么都不做」的影子对照

用法：
  .venv/Scripts/python.exe scripts/pipeline/p3_shadow.py \
    --datadir user_data/data/z24 --config user_data/configs/config_futures_cn.json \
    --timerange 20200102-20261225
"""
import argparse
import json
import subprocess
import sys
import zipfile
from pathlib import Path

import pandas as pd
from scipy.stats import spearmanr

REPO = Path(__file__).resolve().parents[2]
PY = REPO / ".venv" / "Scripts" / "python.exe"

from _stage_guard import add_guard_args, stage_receipt_guard  # noqa: E402
from _evidence import collect as collect_evidence  # noqa: E402
from _readback import verify_timerange_readback  # noqa: E402
# 变体生成目录独立于生产策略目录（码哥 P2-3）
GEN_DIR = REPO / "user_data" / "_gen_strategies"
MASK = {"BTC/USDT:USDT": "AU", "ETH/USDT:USDT": "AG", "SOL/USDT:USDT": "JM",
        "BNB/USDT:USDT": "SC", "XRP/USDT:USDT": "M", "DOGE/USDT:USDT": "MA",
        "ADA/USDT:USDT": "TA", "AVAX/USDT:USDT": "RB", "LINK/USDT:USDT": "SA",
        "LTC/USDT:USDT": "RU"}


def run_threshold(score: int, datadir: str, config: str, timerange: str) -> tuple[dict, list]:
    """返回 (档结果, 实际 argv)——P1-D：command 记实际 argv。"""
    cls = f"ChanShadow_{score}"
    GEN_DIR.mkdir(parents=True, exist_ok=True)
    prod_dir = str(REPO / "user_data" / "strategies").replace("\\", "\\\\")
    (GEN_DIR / f"{cls}.py").write_text(
        "'''邻域变体 smc_score_required=" + str(score) + "（p3_shadow.py 自动生成，勿手改）'''\n"
        "import sys\n"
        "sys.path.insert(0, r'" + prod_dir + "')\n"
        "from ChanAblationCN import ChanAblationCN\n\n\n"
        "class " + cls + "(ChanAblationCN):\n"
        "    smc_score_required = " + str(score) + "\n",
        encoding="utf-8")
    # P1-3/B-09 去 mtime：before/after diff 定位本次产物（--export-filename 不控制主 zip 名）
    bt_dir = REPO / "user_data" / "backtest_results"
    before = {p.name for p in bt_dir.glob("backtest-result-*.zip")}
    cmd = [str(PY), "-m", "freqtrade", "backtesting",
           "--config", config, "--strategy", cls,
           "--strategy-path", str(GEN_DIR),
           "--timerange", timerange, "--cache", "none",
           "--timeframe", "1h", "--timeframe-detail", "5m",
           "--datadir", datadir]
    r = subprocess.run(cmd, cwd=REPO, capture_output=True, text=True, timeout=7200)
    if r.returncode != 0:
        raise RuntimeError(f"回测失败 {cls}: {r.stderr[-800:]}")
    after = {p.name for p in bt_dir.glob("backtest-result-*.zip")}
    new = after - before
    if len(new) != 1:
        raise RuntimeError(f"本次回测产物定位失败：新增 {len(new)} 个 zip（期望恰 1）")
    out_zip = bt_dir / new.pop()
    with zipfile.ZipFile(out_zip) as z:
        jf = [n for n in z.namelist() if n.endswith(".json")][0]
        d = json.loads(z.read(jf))
    # P1-A 读回验证：嵌套路径读回 timerange（改 timerange 必炸）
    verify_timerange_readback(d, cls, timerange)
    s = d["strategy"][cls]
    return {
        "trades": len(s["trades"]) if isinstance(s["trades"], list) else s["trades"],
        "pct": s["profit_total_abs"] / s["starting_balance"] * 100,
        "winrate": s["winrate"] * 100,
        "per_pair": {MASK.get(r2["key"], r2["key"]): r2["profit_total_pct"]
                     for r2 in s["results_per_pair"]},
    }, cmd


def buy_hold(datadir: str, timerange: str) -> dict:
    """10 品种 1h close 等权买入持有影子基准（无成本，仅作方向对照）"""
    s_, e_ = timerange.split("-")
    start = pd.Timestamp(s_).tz_localize("UTC")
    end = pd.Timestamp(e_).tz_localize("UTC")
    pcts = {}
    for mask_pair, sym in MASK.items():
        f = Path(datadir) / "futures" / f"{mask_pair.replace('/', '_').replace(':', '_')}-1h-futures.feather"
        if not f.exists():
            continue
        df = pd.read_feather(f)
        seg = df[(df["date"] >= start) & (df["date"] <= end)]
        if len(seg) > 2:
            pcts[sym] = (seg["close"].iloc[-1] / seg["close"].iloc[0] - 1) * 100
    return pcts


def main() -> int:
    # A4 stage 校验头（fail-closed 真读 receipt）：缺 passed receipt 即拒绝，绕过 preflight 直跑 → exit 2
    preflight_status = stage_receipt_guard("shadow")
    ap = argparse.ArgumentParser()
    add_guard_args(ap)
    ap.add_argument("--datadir", required=True)
    ap.add_argument("--config", required=True)
    ap.add_argument("--timerange", required=True)
    args = ap.parse_args()

    results = {}
    all_cmds = []  # P1-D：每档实际 argv 收集
    for score in (1, 2, 3, 4, 5):
        print(f"[shadow] smc_score_required={score} 回测中...")
        results[score], score_cmd = run_threshold(score, args.datadir, args.config, args.timerange)
        all_cmds.append(score_cmd)
        r = results[score]
        print(f"[shadow] {score}: {r['trades']}笔 {r['pct']:+.2f}% 胜率{r['winrate']:.1f}%")

    print("\n[shadow] 邻域稳定性（per-pair 排序，|Δrank|>3 品种数）:")
    syms = list(MASK.values())
    ranks = {}
    for score, r in results.items():
        order = sorted(syms, key=lambda k: r["per_pair"].get(k, -9e9), reverse=True)
        ranks[score] = {sym: i + 1 for i, sym in enumerate(order)}
    unstable = False
    for a in (1, 2, 3, 4, 5):
        for b in range(a + 1, 6):
            rho, _ = spearmanr([ranks[a][s] for s in syms], [ranks[b][s] for s in syms])
            flips = [s for s in syms if abs(ranks[a][s] - ranks[b][s]) > 3]
            if len(flips) >= 3:
                unstable = True
            print(f"  {a} vs {b}: ρ={rho:.2f} flips={len(flips)}")
    print(f"[shadow] 邻域排序 {'不稳定（阈值在制造排序噪声）' if unstable else '稳定'}")

    bh = buy_hold(args.datadir, args.timerange)
    print("\n[shadow] 影子基准（buy-hold 无成本，等权）:")
    for sym, p in sorted(bh.items(), key=lambda x: -x[1]):
        print(f"  {sym:4s} {p:+8.2f}%")
    if bh:
        print(f"  等权均值: {sum(bh.values())/len(bh):+.2f}%")

    mf = REPO / "user_data" / "pipeline_out" / f"shadow_{args.timerange}.json"
    mf.parent.mkdir(parents=True, exist_ok=True)
    # P1-C：记实际跑的五个变体策略文件 SHA 列表（ChanShadow_1..5.py，
    # 非 ProbeAblation.py 占位）；P1-D：seed 处置显式说明
    _seed_note = ("未显式指定（freqtrade backtesting 无 CLI --seed，config 未设 internals.seed）；"
                  "已核验策略源码无随机组件（random/np.random 零命中），seed 不影响回测结论")
    strat_files = [str(GEN_DIR / f"ChanShadow_{sc}.py") for sc in (1, 2, 3, 4, 5)]
    evidence = collect_evidence(
        PY,
        all_cmds,  # P1-D：每档实际 argv（非占位符）
        args.config, strat_files,
        datadir=args.datadir, seed_note=_seed_note,
        expect_strategy_count=5,  # P1-C：五变体一个不能少
    )
    mf.write_text(json.dumps({"results": results, "buy_hold": bh, "unstable": unstable,
                              "preflight_status": preflight_status,
                              "evidence": evidence},
                             ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    if preflight_status != "passed":
        print(f"\033[91m[⚠️ 标红] preflight={preflight_status}——本阶段结果不构成准入验证凭据\033[0m")
    print(f"[shadow] manifest: {mf}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

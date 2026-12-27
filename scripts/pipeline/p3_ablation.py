"""P3-3 消融（收官轮 3 的脚本化）：组件开关矩阵 + CI + plateau ratio + MDE

口径（写死）：
  - 矩阵 = ChanAblationCN 的 ABLATION_PRESETS 四档：
    base(CN现状) / no_smc(关空头SMC共振) / btc_gate(开市场锚AU占位) / ml_gate(ML门控)
  - 每档动态生成子类策略文件（user_data/strategies/ChanAblation_<preset>.py）后回测
  - 同数据同范围，只变闸门；对比总表+per-pair 排序
  - MDE：两档差异的 minimum detectable effect = 1.96*sqrt(2)*se_pct（名义，不做多重校正宣称）

用法：
  .venv/Scripts/python.exe scripts/pipeline/p3_ablation.py \
    --datadir user_data/data/z24 --config user_data/configs/config_futures_cn.json \
    --timerange 20200102-20261225 --presets base no_smc btc_gate ml_gate
"""
import argparse
import json
import subprocess
import sys
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PY = REPO / ".venv" / "Scripts" / "python.exe"
# 变体生成目录独立于生产策略目录（码哥 P2-3：防 list-strategies 把变体当生产策略）
GEN_DIR = REPO / "user_data" / "_gen_strategies"

PRESET_CLASS = {
    "base": {"smc_gate": "True", "btc_gate": "False", "ml_gate": "False"},
    "no_smc": {"smc_gate": "False", "btc_gate": "False", "ml_gate": "False"},
    "btc_gate": {"smc_gate": "True", "btc_gate": "True", "ml_gate": "False"},
    "ml_gate": {"smc_gate": "True", "btc_gate": "False", "ml_gate": "True"},
}


def gen_variant(preset: str) -> str:
    if preset not in PRESET_CLASS:  # 白名单校验：preset 名必须先过表再拼类名/文件名（码哥 P2-3）
        raise ValueError(f"未知 preset {preset}，白名单: {list(PRESET_CLASS)}")
    cfg = PRESET_CLASS[preset]
    cls = f"ChanAblation_{preset}"
    GEN_DIR.mkdir(parents=True, exist_ok=True)
    # 变体目录独立后，--strategy-path 只解析 _gen_strategies，需注入生产策略目录找基类
    prod_dir = str(REPO / "user_data" / "strategies").replace("\\", "\\\\")
    body = (
        "'''消融变体 " + preset + "（p3_ablation.py 自动生成，勿手改）'''\n"
        "import sys\n"
        "sys.path.insert(0, r'" + prod_dir + "')\n"
        "from ChanAblationCN import ChanAblationCN\n\n\n"
        "class " + cls + "(ChanAblationCN):\n"
        "    smc_gate = " + cfg["smc_gate"] + "\n"
        "    btc_gate = " + cfg["btc_gate"] + "\n"
        "    ml_gate = " + cfg["ml_gate"] + "\n"
    )
    (GEN_DIR / f"{cls}.py").write_text(body, encoding="utf-8")
    return cls


def run_backtest(strategy: str, datadir: str, config: str, timerange: str) -> dict:
    r = subprocess.run(
        [str(PY), "-m", "freqtrade", "backtesting",
         "--config", config, "--strategy", strategy,
         "--strategy-path", str(GEN_DIR),
         "--timerange", timerange, "--cache", "none",
         "--timeframe", "1h", "--timeframe-detail", "5m",
         "--datadir", datadir],
        cwd=REPO, capture_output=True, text=True, timeout=7200,
    )
    if r.returncode != 0:
        raise RuntimeError(f"回测失败 {strategy}: {r.stderr[-800:]}")
    zips = sorted((REPO / "user_data" / "backtest_results").glob("backtest-result-*.zip"),
                  key=lambda p: p.stat().st_mtime)
    with zipfile.ZipFile(zips[-1]) as z:
        jf = [n for n in z.namelist() if n.endswith(".json")][0]
        d = json.loads(z.read(jf))
    s = d["strategy"][strategy]
    return {
        "trades": len(s["trades"]) if isinstance(s["trades"], list) else s["trades"],
        "pct": s["profit_total_abs"] / s["starting_balance"] * 100,
        "winrate": s["winrate"] * 100,
        "profit_factor": s["profit_factor"],
        "max_drawdown_pct": s["max_drawdown_account"] * 100,
        "per_pair": {r["key"]: r["profit_total_pct"] for r in s["results_per_pair"]},
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--datadir", required=True)
    ap.add_argument("--config", required=True)
    ap.add_argument("--timerange", required=True)
    ap.add_argument("--presets", nargs="+", default=["base", "no_smc", "btc_gate", "ml_gate"])
    args = ap.parse_args()

    results = {}
    for preset in args.presets:
        cls = gen_variant(preset)
        print(f"[ablation] {preset} ({cls}) 回测中...")
        results[preset] = run_backtest(cls, args.datadir, args.config, args.timerange)
        r = results[preset]
        print(f"[ablation] {preset}: {r['trades']}笔 {r['pct']:+.2f}% 胜率{r['winrate']:.1f}% PF={r['profit_factor']:.3f}")

    base = results.get("base")
    print("\n[ablation] 差异表（vs base）:")
    print("  ⚠️ 单窗口 ablation：以下排序仅对该测试窗口有效，不构成组件必要性的架构证据（龙哥 12-27 裁示）")
    print(f"  base: {base['trades']}笔 {base['pct']:+.2f}%")
    for preset, r in results.items():
        if preset == "base":
            continue
        d = r["pct"] - base["pct"]
        print(f"  {preset:>9s}: {r['trades']:>3}笔 {r['pct']:>+7.2f}%  Δ={d:>+7.2f}pp")

    # MDE（名义）
    n = base["trades"]
    if n > 30:
        se = abs(base["pct"]) / (n ** 0.5)
        mde = 1.96 * 2 ** 0.5 * se
        print(f"\n[ablation] MDE(名义, n={n}): 单笔变异性近似下 ±{mde:.2f}pp —— 小于 MDE 的档位差异不构成证据")

    mf = REPO / "user_data" / "pipeline_out" / f"ablation_{args.timerange}.json"
    mf.parent.mkdir(parents=True, exist_ok=True)
    mf.write_text(json.dumps(results, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(f"[ablation] manifest: {mf}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

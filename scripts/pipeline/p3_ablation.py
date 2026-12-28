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

import numpy as np

REPO = Path(__file__).resolve().parents[2]
PY = REPO / ".venv" / "Scripts" / "python.exe"

from _stage_guard import add_guard_args, stage_receipt_guard  # noqa: E402
from _evidence import collect as collect_evidence  # noqa: E402
from _readback import verify_timerange_readback  # noqa: E402
# 变体生成目录独立于生产策略目录（码哥 P2-3：防 list-strategies 把变体当生产策略）
GEN_DIR = REPO / "user_data" / "_gen_strategies"

PRESET_CLASS = {
    # enable_ml_gate 决定 populate_indicators 是否调 _add_ml_proba（上游 L110-111 默认关=ml_proba 恒 0）
    # ml_gate 档必须同时开 enable_ml_gate，否则门控把全部多头清零（2026-12-27 小尼复核 P0-1 无效档根因）
    "base": {"smc_gate": "True", "btc_gate": "False", "ml_gate": "False", "enable_ml_gate": "False"},
    "no_smc": {"smc_gate": "False", "btc_gate": "False", "ml_gate": "False", "enable_ml_gate": "False"},
    "btc_gate": {"smc_gate": "True", "btc_gate": "True", "ml_gate": "False", "enable_ml_gate": "False"},
    "ml_gate": {"smc_gate": "True", "btc_gate": "False", "ml_gate": "True", "enable_ml_gate": "True"},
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
        "    enable_ml_gate = " + cfg["enable_ml_gate"] + "\n"
    )
    (GEN_DIR / f"{cls}.py").write_text(body, encoding="utf-8")
    return cls


def run_backtest(strategy: str, datadir: str, config: str, timerange: str) -> tuple[dict, list]:
    """返回 (档结果, 实际 argv)——P1-D：command 记实际 argv。"""
    # P1-3/B-09 去 mtime：before/after diff 定位本次产物（--export-filename 不控制主 zip 名）
    bt_dir = REPO / "user_data" / "backtest_results"
    before = {p.name for p in bt_dir.glob("backtest-result-*.zip")}
    cmd = [str(PY), "-m", "freqtrade", "backtesting",
           "--config", config, "--strategy", strategy,
           "--strategy-path", str(GEN_DIR),
           "--timerange", timerange, "--cache", "none",
           "--timeframe", "1h", "--timeframe-detail", "5m",
           "--datadir", datadir]
    r = subprocess.run(cmd, cwd=REPO, capture_output=True, text=True, timeout=7200)
    if r.returncode != 0:
        raise RuntimeError(f"回测失败 {strategy}: {r.stderr[-800:]}")
    after = {p.name for p in bt_dir.glob("backtest-result-*.zip")}
    new = after - before
    if len(new) != 1:
        raise RuntimeError(f"本次回测产物定位失败：新增 {len(new)} 个 zip（期望恰 1）")
    out_zip = bt_dir / new.pop()
    with zipfile.ZipFile(out_zip) as z:
        jf = [n for n in z.namelist() if n.endswith(".json")][0]
        d = json.loads(z.read(jf))
    # P1-A 读回验证：嵌套路径读回 timerange（改 timerange 必炸）
    verify_timerange_readback(d, strategy, timerange)
    s = d["strategy"][strategy]
    trades = s["trades"] if isinstance(s["trades"], list) else []
    n_long = sum(1 for t in trades if t.get("is_short") is False)
    n_short = sum(1 for t in trades if t.get("is_short") is True)
    # 逐笔收益贡献（pp，相对 starting_balance），供 Welch t / 离散度统计（P1-1 修复用）
    trade_pcts = [t["profit_abs"] / s["starting_balance"] * 100 for t in trades]
    return {
        "trades": len(trades),
        "n_long": n_long,
        "n_short": n_short,
        "pct": s["profit_total_abs"] / s["starting_balance"] * 100,
        "winrate": s["winrate"] * 100,
        "profit_factor": s["profit_factor"],
        "max_drawdown_pct": s["max_drawdown_account"] * 100,
        "per_pair": {r["key"]: r["profit_total_pct"] for r in s["results_per_pair"]},
        "trade_pcts": trade_pcts,
    }, cmd


def main() -> int:
    # A4 stage 校验头（fail-closed 真读 receipt）：缺 passed receipt 即拒绝，绕过 preflight 直跑 → exit 2
    preflight_status = stage_receipt_guard("ablation")
    ap = argparse.ArgumentParser()
    add_guard_args(ap)
    ap.add_argument("--datadir", required=True)
    ap.add_argument("--config", required=True)
    ap.add_argument("--timerange", required=True)
    ap.add_argument("--presets", nargs="+", default=["base", "no_smc", "btc_gate", "ml_gate"])
    args = ap.parse_args()

    results = {}
    all_cmds = []  # P1-D：每档实际 argv 收集
    for preset in args.presets:
        cls = gen_variant(preset)
        print(f"[ablation] {preset} ({cls}) 回测中...")
        results[preset], preset_cmd = run_backtest(cls, args.datadir, args.config, args.timerange)
        all_cmds.append(preset_cmd)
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

    # 两样本 Welch t（逐笔离散度，2026-12-27 替换原错误 MDE——原式把总收益绝对值当标准误，量纲错）
    # 注：逐笔 iid 假设过于乐观（同时最多 3 仓、同品种/跨品种收益相关）；多档未做多重比较校正，
    # 只报名义对照，不作显著性宣称（小尼 P1-1：正确做法=按日/周账户 PnL 块 bootstrap 或 SPA，随后批）
    if base["trade_pcts"]:
        print("\n[ablation] 逐笔离散度两样本 Welch t（vs base，名义对照）:")
        bp = np.asarray(base["trade_pcts"])
        for preset, r in results.items():
            if preset == "base":
                continue
            tp = np.asarray(r["trade_pcts"])
            m1, m2 = bp.mean(), tp.mean()
            v1, v2 = bp.var(ddof=1), tp.var(ddof=1)
            n1, n2 = len(bp), len(tp)
            se = (v1 / n1 + v2 / n2) ** 0.5
            t = (m1 - m2) / se if se > 0 else 0.0
            df = (v1 / n1 + v2 / n2) ** 2 / ((v1 / n1) ** 2 / (n1 - 1) + (v2 / n2) ** 2 / (n2 - 1))
            print(f"  {preset:>9s}: 单笔均值差 {m1 - m2:+.4f}pp  Welch t={t:+.2f} (df={df:.0f})")

    # ml_gate 档自检（P0-1 防再犯：ML 门控只作用多头）
    # 判据：①多头>0（否则=门控全灭，旧 bug 形态）②多头<base 多头（门控真在筛）
    # ③空头差异在容差内——本判据仅是「防回归烟测」，不是「门控只作用多头」的证明；
    #   证明由 docs/容差直接证据_enter_short信号比对_20261228.md 承担（2026-12-28 首核）：
    #   条件①成立——enter_short 信号列两档逐位一致（定向探针实锤 4 个差异 bar 全同）；
    #   条件②证伪——unlimited_stake_amount=true 下两档与有限资金版逐位相同，资金约束
    #   从未限制交易集（12-27「权益回落资金容量收紧」机制表述已撤回）。
    #   成交差异 2 笔（空头 139 vs 141）=引擎层跨品种状态传导（订单/权益时序漂移），
    #   非门控直接作用于空头信号；单品种隔离实验实锤依赖跨品种全局状态。
    #   容差 max(3, 5%) 无独立依据，仅作回归烟测阈值，不作证明。
    if "ml_gate" in results and base["n_long"] > 0:
        mg = results["ml_gate"]
        if mg["n_long"] <= 0:
            print("\n[ablation] ❌ 自检失败：ml_gate 档多头数=0（门控未生效？enable_ml_gate 未开或模型缺失）→ exit 2")
            return 2
        if mg["n_long"] >= base["n_long"]:
            print(f"\n[ablation] ❌ 自检失败：ml_gate 多头 {mg['n_long']} ≥ base 多头 {base['n_long']}（门控未在筛）→ exit 2")
            return 2
        d_short = abs(mg["n_short"] - base["n_short"])
        tol = max(3, int(0.05 * base["n_short"]))
        if d_short > tol:
            print(f"\n[ablation] ❌ 自检失败：ml_gate 空头差 {d_short} > 容差 {tol}（疑似代码级异常影响空头）→ exit 2")
            return 2
        print(f"\n[ablation] ✅ ml_gate 自检通过（烟测级）：多头 {mg['n_long']}（base {base['n_long']}，筛掉 "
              f"{base['n_long'] - mg['n_long']} 笔）、空头 {mg['n_short']} vs base {base['n_short']}"
              f"（差 {d_short} ≤ 容差 {tol}，机制路径未直接验证，见注释）")

    mf = REPO / "user_data" / "pipeline_out" / f"ablation_{args.timerange}.json"
    mf.parent.mkdir(parents=True, exist_ok=True)
    # manifest 只存聚合值（trade_pcts 逐笔明细不入库，避免冗余）
    manifest_results = {
        k: {kk: vv for kk, vv in v.items() if kk != "trade_pcts"}
        for k, v in results.items()
    }
    # invalidated_ml_gate 字面字段（龙哥 12-28 裁当日清：旧 ml_gate 无效档作废事实入档）
    manifest_results["invalidated_ml_gate"] = {
        "trades": 141, "n_long": 0,
        "note": "2026-12-27 旧 ml_gate 无效档（enable_ml_gate 未开致 0 多头，P0-1）已作废，数字不再引用",
    }
    manifest_results["preflight_status"] = preflight_status
    # P1-C：记实际跑的全部变体策略文件 SHA 列表（各 preset 的 ChanAblation_<preset>.py，
    # 非只记 base）；P1-D：seed 处置显式说明（策略无随机组件）
    _seed_note = ("未显式指定（freqtrade backtesting 无 CLI --seed，config 未设 internals.seed）；"
                  "已核验策略源码无随机组件（random/np.random 零命中），seed 不影响回测结论")
    strat_files = [str(GEN_DIR / f"ChanAblation_{p}.py") for p in args.presets]
    manifest_results["evidence"] = collect_evidence(
        PY,
        all_cmds,  # P1-D：每档实际 argv（非占位符）
        args.config, strat_files,
        datadir=args.datadir, seed_note=_seed_note,
        expect_strategy_count=len(args.presets),  # P1-C：长度不匹配即 fail
    )
    mf.write_text(json.dumps(manifest_results, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    if preflight_status != "passed":
        print(f"\033[91m[⚠️ 标红] preflight={preflight_status}——本阶段结果不构成准入验证凭据\033[0m")
    print(f"[ablation] manifest: {mf}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

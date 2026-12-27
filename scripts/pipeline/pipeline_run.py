"""Phase 3 验证流水线入口 + pre-flight 硬闸（龙哥 12-27 裁示：适配层残留未关闭→拒绝执行）

用法：
  .venv/Scripts/python.exe scripts/pipeline/pipeline_run.py --stage repro|wf|ablation|shadow|regime [--config ...]

pre-flight 四查（任一不通过 exit 2，绝不放行）：
  1. killzone 中性化/禁用：CN 策略 killzone_hours == ()（或国内时段定义已落）
  2. 换月窗口敏感性已关闭：Phase2_2 记录含关闭结论标记
  3. 数据 manifest 在位：roll_exclusion_manifest_{5m,60m}.json
  4. 元数据闭合（阻塞级）：label_horizon 已定义 + purge≥label_horizon-1 + embargo 已配置
"""
import argparse
import os
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
STRAT_CN = REPO / "user_data" / "strategies" / "ChanSmartMoneyStrategyCN.py"
PHASE22 = REPO / "docs" / "Phase2_2记录_20261227.md"
DATA_DIR = REPO / "user_data" / "data" / "binanceusdm" / "futures"

# 预注册基准数字（enc 基线，2026-12-27 逐位复现核对）：205 笔 / +78.78% / 胜率 55.6%
REPRO_BASELINE = {"trades": 205, "pct": 78.78, "winrate": 55.6}


def check_killzone() -> tuple[bool, str]:
    txt = STRAT_CN.read_text(encoding="utf-8")
    # 只匹配类体内真实赋值行（行首 4 空格缩进），docstring 注释里引用上游值不算
    m = re.search(r"^    killzone_hours\s*=\s*(\([^)]*\))", txt, re.MULTILINE)
    if not m:
        return False, f"CN 策略无 killzone_hours 声明：{STRAT_CN}"
    val = m.group(1)
    if val == "()":
        return True, "killzone_hours = ()（临时禁用，错位闸门已中性化）"
    return False, f"killzone_hours = {val}（未中性化/未禁用，拒绝执行）"


def check_zone_sensitivity() -> tuple[bool, str]:
    txt = PHASE22.read_text(encoding="utf-8")
    if "挂账关闭" in txt and "敏感性测试通过" in txt:
        return True, "换月窗口敏感性三档通过（排序稳定），挂账已关闭"
    return False, "Phase2_2 记录未见敏感性关闭结论（12/24/36 三档未收口），拒绝执行"


def check_data_manifest(datadir: str | None) -> tuple[bool, str]:
    """校验本次实跑数据目录的换月剔除 manifest（存在+JSON 可解析+per_symbol 非空）。"""
    if not datadir:
        return False, "未指定 --datadir，无法校验数据 manifest（--skip-preflight 或补 --datadir）"
    dd = Path(datadir)
    missing = [f for f in ("roll_exclusion_manifest_5m.json", "roll_exclusion_manifest_60m.json")
               if not (dd / "futures" / f).exists()]
    if missing:
        return False, f"数据目录 {dd} 缺 manifest: {missing}"
    try:
        import json as _json
        for f in ("roll_exclusion_manifest_5m.json", "roll_exclusion_manifest_60m.json"):
            d = _json.loads((dd / "futures" / f).read_text(encoding="utf-8"))
            per = d.get("per_symbol", {})
            if not per:
                return False, f"{f} 内容空（per_symbol 为空，疑陈旧/空 manifest）"
    except Exception as e:  # noqa: BLE001
        return False, f"manifest 解析失败: {e}"
    return True, f"数据目录 {dd.name} manifest 在位且内容有效"


def check_metadata_closed() -> tuple[bool, str]:
    """第 4 查（阻塞级·龙哥 12-27 裁）：元数据闭合检查。
    label_horizon 已定义 + purge≥label_horizon-1 + 显式 embargo 配置，三者齐才放行。
    当前缠论线：label_horizon=17.7 天（P95 实测）但 purge=14 天不足 + embargo 缺失 ⇒ 未闭合。
    新候选进入流水线前必须闭合本检查项（pipeline_config 的 metadata 块提供依据）。"""
    label_horizon_defined = False   # 缠论线已实测 17.7 天，但 purge/embargo 未闭合
    purge_sufficient = False        # purge=14 < 16.7
    embargo_configured = False      # 显式 embargo 机制缺失
    if not (label_horizon_defined and purge_sufficient and embargo_configured):
        return False, ("元数据未闭合（label_horizon=17.7 天已定义，但 purge=14<label_horizon-1 "
                       "且 embargo 未配置）——新候选进入前必须闭合，见 docs/Phase3_首次实跑记录 §2")
    return True, "元数据闭合（label_horizon+purge 宽度+embargo 齐）"


def preflight(datadir: str | None = None) -> int:
    checks = [check_killzone(), check_zone_sensitivity(), check_data_manifest(datadir),
              check_metadata_closed()]
    all_ok = True
    for i, (ok, msg) in enumerate(checks, 1):
        print(f"[preflight {i}/4] {'PASS' if ok else 'FAIL'} - {msg}")
        all_ok = all_ok and ok
    if not all_ok:
        print("[preflight] 拒绝执行：适配层残留未关闭，先修口径再固化管道（龙哥 12-27 裁）")
        return 2
    print("[preflight] 全部通过，流水线准入")
    return 0


def run_stage(stage: str, args) -> int:
    stages = {
        "repro": "p3_repro",
        "wf": "p3_wf",
        "ablation": "p3_ablation",
        "shadow": "p3_shadow",
        "regime": "p3_regime",
    }
    mod = stages.get(stage)
    if not mod:
        print(f"[error] 未知阶段 {stage}，可选: {list(stages)}")
        return 1
    script = Path(__file__).parent / f"{mod}.py"
    if not script.exists():
        print(f"[error] 阶段脚本未实现: {script.name}")
        return 1
    extra = args.pass_args or []
    if args.datadir and "--datadir" not in extra:
        extra = ["--datadir", args.datadir] + list(extra)
    import subprocess
    py = REPO / ".venv" / "Scripts" / "python.exe"
    return subprocess.call([str(py), str(script)] + list(extra))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", required=True, help="repro|wf|ablation|shadow|regime")
    ap.add_argument("--datadir", default=None, help="本次实跑数据目录（pre-flight manifest 校验对象）")
    ap.add_argument("--skip-preflight", action="store_true", help="危险开关：跳过 pre-flight（仅调试用）")
    ap.add_argument("pass_args", nargs="*", help="透传给阶段脚本的参数")
    args = ap.parse_args()

    if not args.skip_preflight:
        rc = preflight(args.datadir)
        if rc != 0:
            return rc
        os.environ["PIPELINE_PREFLIGHT"] = "passed"
    else:
        os.environ["PIPELINE_PREFLIGHT"] = "skipped"
    return run_stage(args.stage, args)


if __name__ == "__main__":
    sys.exit(main())

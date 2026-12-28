"""Phase 3 验证流水线入口 + pre-flight 硬闸（龙哥 12-27 裁示：适配层残留未关闭→拒绝执行）

用法：
  .venv/Scripts/python.exe scripts/pipeline/pipeline_run.py --stage repro|wf|ablation|shadow|regime \\
    --pipeline-config user_data/pipeline_configs/ChanSmartMoneyStrategyCN.json [--datadir ...]

pre-flight 四查（任一不通过 exit 2，绝不放行）：
  1. killzone 中性化/禁用：CN 策略 killzone_hours == ()（或国内时段定义已落）
  2. 换月窗口敏感性已关闭：Phase2_2 记录含关闭结论标记
  3. 数据 manifest 在位：roll_exclusion_manifest_{5m,60m}.json
  4. 元数据闭合（阻塞级）：从 --pipeline-config 的 metadata 块读实数——
     label_horizon_days 已定义 + purge_days ≥ label_horizon_days-1 + embargo_configured=true
     （2026-12-28 首核：第 4 查从候选配置读实数，不再硬编码 False）

--skip-preflight 仅允许显式搭配 --debug（裁示 12-27 硬要求）；
preflight 结果（passed/failed/skipped 三态）一律落 receipt JSON，stage 结束后补写阶段结果。
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
STRAT_CN = REPO / "user_data" / "strategies" / "ChanSmartMoneyStrategyCN.py"
PHASE22 = REPO / "docs" / "Phase2_2记录_20261227.md"
DATA_DIR = REPO / "user_data" / "data" / "binanceusdm" / "futures"
PIPELINE_OUT = REPO / "user_data" / "pipeline_out"


def load_pipeline_config(path: str) -> dict:
    """加载 --pipeline-config JSON（rapidjson，与 freqtradex config 体系一致：注释/尾逗号允许）。"""
    import rapidjson
    p = Path(path)
    if not p.exists():
        print(f"[error] pipeline 配置不存在: {p}")
        sys.exit(2)
    try:
        with p.open(encoding="utf-8") as f:
            return rapidjson.load(f, parse_mode=rapidjson.PM_COMMENTS | rapidjson.PM_TRAILING_COMMAS)
    except Exception as e:  # noqa: BLE001
        print(f"[error] pipeline 配置解析失败: {e}")
        sys.exit(2)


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


def check_metadata_closed(cfg: dict | None) -> tuple[bool, str]:
    """第 4 查（阻塞级·龙哥 12-27 裁，2026-12-28 首核改实数读取）：元数据闭合检查。

    单一来源（P1-1 小尼复验 + 龙哥裁「硬闸放行值 == 实跑值」）：purge 只读
    cfg["wf"]["purge_days"]——wf 注入实跑真正用的字段，不再读 metadata.purge_days
    （两处分开读=放行值与实跑值可漂移，违反裁示）。
    判据：label_horizon 已定义（实数）+ purge 为整数 + purge ≥ ceil(label_horizon−1)
    + 显式 embargo 配置。ceil 口径（小尼复验 P1-1）：基线写的是
    purge_days >= ceil(label_horizon_p95 − 1)，purge 允许 float 会让 16.7 过线
    （ceil(17.7−1)=17），必须按 ceil 且整数。
    当前缠论线：label_horizon=17.7 天（P95 实测）但 purge=14 天不足 + embargo 缺失 ⇒ 未闭合。"""
    import math
    if not cfg:
        return False, ("第 4 查需 --pipeline-config 提供 metadata 实数块"
                       "（label_horizon_days/embargo_configured）与 wf.purge_days（单一来源）")
    md = cfg.get("metadata") or {}
    wf = cfg.get("wf") or {}
    lh = md.get("label_horizon_days")
    purge = wf.get("purge_days")
    emb = md.get("embargo_configured")
    if not isinstance(lh, (int, float)):
        return False, f"metadata.label_horizon_days 非实数: {lh!r}（label_horizon 未定义，闭合前置）"
    if not isinstance(purge, int) or isinstance(purge, bool):
        return False, f"wf.purge_days 非整数: {purge!r}（purge 单一来源=wf 块；必须整数，不允许 float 过线）"
    need = math.ceil(lh - 1)
    if purge < need:
        return False, (f"元数据未闭合：wf.purge_days={purge} < ceil(label_horizon-1)={need} 天"
                       f"（label_horizon={lh} 天 P95 实测）且 embargo_configured={emb}——"
                       f"新候选进入前必须闭合，见 docs/Phase3_首次实跑记录 §2")
    if emb is not True:
        return False, f"元数据未闭合：embargo_configured={emb}（显式 embargo 机制缺失）"
    return True, f"元数据闭合（label_horizon={lh} 天 + wf.purge_days={purge} ≥ {need} + embargo 已配置）"


def preflight(datadir: str | None = None, cfg: dict | None = None) -> tuple[int, list]:
    checks = [
        ("killzone_neutralized", *check_killzone()),
        ("zone_sensitivity_closed", *check_zone_sensitivity()),
        ("data_manifest", *check_data_manifest(datadir)),
        ("metadata_closed", *check_metadata_closed(cfg)),
    ]
    all_ok = True
    for i, (name, ok, msg) in enumerate(checks, 1):
        print(f"[preflight {i}/4] {'PASS' if ok else 'FAIL'} - {msg}")
        all_ok = all_ok and ok
    return (0 if all_ok else 2), checks


def sha256_file(path: Path) -> str:
    """文件字节 SHA256（二进制读，SHA 铁律：禁用文本模式——LF/CRLF 行尾换算会造假 SHA）。"""
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def latest_receipt() -> Path | None:
    """最新已存在的 preflight receipt（链式哈希的前驱锚点）。"""
    rs = sorted(PIPELINE_OUT.glob("preflight_receipt_*.json"),
                key=lambda p: p.stat().st_mtime)
    return rs[-1] if rs else None


def write_receipt(stage: str, status: str, checks: list, note: str = "",
                  cfg_path: Path | None = None,
                  stage_cfg_path: Path | None = None) -> Path:
    """落盘 preflight receipt（passed/failed/skipped 三态都有凭据，防「静默跳过」）。

    A2（2026-12-28 龙哥裁）：receipt 带 config_sha256 + config_path（pipeline 配置摘要），
    供 stage 校验头与 A4 链式哈希做漂移定位锚点。
    小尼第 4 轮复验阻断 1（2026-12-29）：receipt.config_path=pipeline 配置，而 stage 实际
    用的 --config=freqtrade 回测配置（build_stage_extra 注入）——两者不是同一文件，guard
    直接比对路径必 exit 2。修：receipt 增记 stage_config_path/stage_config_sha256
    （该 stage 实际回测配置的绝对路径+字节 SHA），guard 绑定校验用这对字段。"""
    PIPELINE_OUT.mkdir(parents=True, exist_ok=True)
    # 时间戳带微秒（%f）：同秒连写两 receipt 文件名不再相同——秒级时间戳同名覆盖会
    # 使 prev 指向自己、链断（码哥 A4 复验 P2，龙哥 12-28 裁当日修）
    ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    f = PIPELINE_OUT / f"preflight_receipt_{ts}.json"
    doc = {
        "stage": stage,
        "status": status,           # passed | failed | skipped
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "checks": [{"name": n, "ok": ok, "msg": m} for (n, ok, m) in checks],
        "note": note,
        "stage_rc": None,
        "stage_done_at": None,
    }
    if cfg_path is not None:
        doc["config_path"] = str(cfg_path)
        doc["config_sha256"] = sha256_file(cfg_path)
    if stage_cfg_path is not None:
        doc["stage_config_path"] = str(stage_cfg_path)
        doc["stage_config_sha256"] = sha256_file(stage_cfg_path)
    # A4 链式哈希（IETF Stage Receipts 参照，龙哥 12-28 裁预登记第 2 项）：
    # 每 stage receipt 带前一 receipt 摘要——跨 stage 漂移在第一个分叉点离线定位
    prev = latest_receipt()
    if prev is not None:
        doc["prev_receipt_sha256"] = sha256_file(prev)
        doc["prev_receipt"] = prev.name
    f.write_text(json.dumps(doc, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return f


def finalize_receipt(receipt: Path | None, stage_rc: int) -> None:
    """stage 结束后补写阶段结果（receipt 存在性=阶段验证凭据，防 receipt 静默缺失）。"""
    if receipt is None or not receipt.exists():
        print(f"[error] receipt 缺失: {receipt}（preflight/skip 未落 receipt，阶段结果不可追溯）→ exit 2")
        sys.exit(2)
    d = json.loads(receipt.read_text(encoding="utf-8"))
    d["stage_rc"] = stage_rc
    d["stage_done_at"] = datetime.now().isoformat(timespec="seconds")
    receipt.write_text(json.dumps(d, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(f"[receipt] {receipt}")


def build_stage_extra(stage: str, cfg: dict | None, pass_args: list[str] | None,
                      datadir: str | None = None, debug: bool = False) -> list[str]:
    """阶段参数组装（A1 repro / A3 wf+ablation+shadow · 2026-12-28）——C 批抽纯函数可持久测试。

    规则：CLI 显式（pass_args）优先，pipeline 配置对应块补缺省——显式优于隐式，
    不破坏调试能力。datadir/debug 全局注入在最前（subprocess argv 顺序）。
    """
    extra = list(pass_args or [])

    def _inject(flag: str, value) -> None:
        """flag 未被显式给出（--flag 或 --flag=x）时注入 --flag=value。"""
        if flag in extra or any(a.startswith(flag + "=") for a in extra):
            return
        extra.append(f"{flag}={value}")

    if cfg:
        if stage == "repro" and cfg.get("repro"):
            rep = cfg["repro"]
            for flag, key in (("--config", "config"), ("--strategy", "strategy"),
                              ("--timerange", "timerange")):
                if key in rep:
                    _inject(flag, rep[key])
            bl = rep.get("baseline") or {}
            for flag, key in (("--baseline-trades", "trades"), ("--baseline-pct", "pct"),
                              ("--baseline-winrate", "winrate")):
                if key in bl:
                    _inject(flag, bl[key])
        elif stage == "wf" and cfg.get("wf"):
            wf = cfg["wf"]
            if cfg.get("strategy"):
                _inject("--strategy", cfg["strategy"])
            for flag, key in (("--config", "config"), ("--start", "start"),
                              ("--end", "end"), ("--fold-months", "fold_months"),
                              ("--purge-days", "purge_days"), ("--warmup-days", "warmup_days")):
                if key in wf:
                    _inject(flag, wf[key])
        elif stage == "ablation" and cfg.get("ablation"):
            abl = cfg["ablation"]
            for flag, key in (("--config", "config"),):
                if key in abl:
                    _inject(flag, abl[key])
            if cfg.get("timerange"):
                _inject("--timerange", cfg["timerange"])
            if abl.get("presets"):
                # nargs="+" 参数不能合并成单个 --presets=x（argparse 会把含空格字符串当单值），拆开注入
                if "--presets" not in extra:
                    extra.extend(["--presets"] + [str(p) for p in abl["presets"]])
        elif stage == "shadow" and cfg.get("shadow"):
            sh = cfg["shadow"]
            for flag, key in (("--config", "config"),):
                if key in sh:
                    _inject(flag, sh[key])
            if cfg.get("timerange"):
                _inject("--timerange", cfg["timerange"])
        # regime 无配置注入分支（有意）：--zip 是上一阶段产物路径，产物非配置项，保持 CLI
        # （方案 §5 边界自认；B-08 复核确认不在 A 范围）
    if datadir and "--datadir" not in extra:
        extra = ["--datadir", datadir] + list(extra)
    # A4：pipeline_run --debug 透传给 stage（stage 校验头的 --no-receipt-check 依赖它）
    if debug and "--debug" not in extra:
        extra = ["--debug"] + list(extra)
    return extra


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
    extra = build_stage_extra(stage, getattr(args, "_cfg", None), args.pass_args,
                              datadir=args.datadir, debug=getattr(args, "debug", False))
    py = REPO / ".venv" / "Scripts" / "python.exe"
    return subprocess.call([str(py), str(script)] + list(extra))


def resolve_stage_cfg(stage: str, cfg: dict | None, pass_args: list[str] | None,
                      cfg_path: Path | None) -> Path | None:
    """本 stage 实际生效配置的绝对路径（receipt stage_config 记录对象）。

    阻断 1 修复（小尼第 4 轮）+ P2-a/b/c 修正（小尼第 5 轮）：
    - 用 pass_args（实际生效 extra——P2-a：显式 --config 覆盖必须被记录，否则 guard 误杀）
    - regime 无独立回测配置（--zip 产物路径，方案 §5 边界）——绑定对象=pipeline
      配置本身（P2-c：regime 唯一有的配置）
    返回 None 仅当无任何配置可绑定（如 cfg=None 且 stage 无 --config）。
    """
    extra = build_stage_extra(stage, cfg, pass_args)
    # 两 token 形态兼容（小尼第 6 轮 P2-a′）："--config V" 与 "--config=V" 同逻辑提取
    # （与 _stage_guard._extract_cli_value 同款；仅此一处需要，不跨模块耦合）
    sc = None
    for i, a in enumerate(extra):
        if a == "--config" and i + 1 < len(extra):
            sc = extra[i + 1]
            break
        if a.startswith("--config="):
            sc = a[len("--config="):]
            break
    if sc:
        sp = Path(sc)
        return (sp if sp.is_absolute() else (REPO / sp)).resolve()
    if stage == "regime" and cfg_path is not None:
        return cfg_path.resolve()
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", required=True, help="repro|wf|ablation|shadow|regime")
    ap.add_argument("--datadir", default=None, help="本次实跑数据目录（pre-flight manifest 校验对象）")
    ap.add_argument("--pipeline-config", default=None, help="pipeline 配置 JSON（第 4 查 metadata 实数来源）")
    ap.add_argument("--debug", action="store_true", help="调试模式：--skip-preflight 的唯一合法搭配")
    ap.add_argument("--skip-preflight", action="store_true", help="危险开关：跳过 pre-flight（仅 --debug 下允许）")
    ap.add_argument("pass_args", nargs="*", help="透传给阶段脚本的参数")
    args = ap.parse_args()

    # --skip-preflight 仅显式 --debug（龙哥 12-27 裁示：禁止静默跳过硬闸）
    if args.skip_preflight and not args.debug:
        print("[error] --skip-preflight 仅允许显式搭配 --debug（龙哥 12-27 裁示）→ exit 2")
        return 2

    cfg = load_pipeline_config(args.pipeline_config) if args.pipeline_config else None
    args._cfg = cfg  # run_stage 的 repro 参数注入用
    cfg_path = Path(args.pipeline_config).resolve() if args.pipeline_config else None

    # 模板承诺用法：--datadir 未给时从 --pipeline-config 读取
    if args.datadir is None and cfg and cfg.get("datadir"):
        args.datadir = cfg["datadir"]
        print(f"[info] --datadir 从 --pipeline-config 读取: {args.datadir}")

    # 阻断 1 修复（小尼第 4 轮）+ P2-a/b/c 修正（小尼第 5 轮）：
    # receipt 增记本 stage 实际生效配置（resolve_stage_cfg）——guard 绑定校验的对象，
    # 不是 pipeline 配置本身（config_path）。passed 与 skipped 分支同记（P2-b）。
    if not args.skip_preflight:
        rc, checks = preflight(args.datadir, cfg)
        if rc != 0:
            receipt = write_receipt(args.stage, "failed", checks, cfg_path=cfg_path)
            print(f"[preflight] 拒绝执行：适配层残留未关闭，先修口径再固化管道（龙哥 12-27 裁）")
            print(f"[receipt] {receipt}")
            return rc
        os.environ["PIPELINE_PREFLIGHT"] = "passed"
        receipt = write_receipt(args.stage, "passed", checks, cfg_path=cfg_path,
                                stage_cfg_path=resolve_stage_cfg(
                                    args.stage, cfg, args.pass_args, cfg_path))
        print("[preflight] 全部通过，流水线准入")
    else:
        os.environ["PIPELINE_PREFLIGHT"] = "skipped"
        receipt = write_receipt(args.stage, "skipped", [], "--skip-preflight --debug（显式调试）",
                                cfg_path=cfg_path,
                                stage_cfg_path=resolve_stage_cfg(
                                    args.stage, cfg, args.pass_args, cfg_path))
        print(f"[preflight] 跳过（--debug 显式）")

    # A2：stage 校验头注入——期望 config_sha256 经环境变量传给阶段脚本（wf 先行）
    if cfg_path is not None:
        os.environ["PIPELINE_CONFIG_PATH"] = str(cfg_path)
        os.environ["PIPELINE_CONFIG_SHA256"] = sha256_file(cfg_path)

    rc = run_stage(args.stage, args)
    finalize_receipt(receipt, rc)
    return rc


if __name__ == "__main__":
    sys.exit(main())

"""A4/A2 升级：stage receipt 校验头（fail-closed，真读 receipt）公共模块——五 stage 共用。

龙哥 12-28 裁 + 小尼第 2 轮复验 P1-2：
  - A2/A4 版只验环境变量（PIPELINE_PREFLIGHT/PIPELINE_CONFIG_*）——env 可伪造，
    「有 env 即通过」不是硬闸，是软校验换壳。
  - fail-closed 正解（龙哥裁原文）：「缺 passed receipt 即拒绝」——必须真读最新
    preflight receipt 文件：stage 名匹配 + status==passed（skipped 仅显式 --debug）
    + config_sha256 与 receipt.config_path 文件重算一致 + prev 链完整。
  - 各 stage 把 preflight_status 写入 manifest；skipped 报告标红。

龙哥 12-28 裁 guard 残余（小尼第 2 轮复验两条）：
  ① prev 只验一跳 → while prev 循环核到链首（IETF 全链，broken_at 报告断点；防环）
  ② receipt 不绑定调用参数 → 最低要求：本次实际传入 --config（argv 提取，
     缺省回退 default_config）的绝对路径 == receipt.config_path 且重算 SHA 一致，
     不一致 exit 2（防 receipt 跨配置复用）。

接入方式（各 stage 脚本 main() 开头）：
  from _stage_guard import add_guard_args, stage_receipt_guard
  ...
  preflight_status = stage_receipt_guard("wf", default_config=CFG)   # argparse 之前先过校验头
  ap = argparse.ArgumentParser()
  add_guard_args(ap)
  ...
  # manifest 落盘加 "preflight_status": preflight_status
"""
import hashlib
import json
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PIPELINE_OUT = REPO / "user_data" / "pipeline_out"


def add_guard_args(ap) -> None:
    ap.add_argument("--debug", action="store_true",
                    help="调试模式：--no-receipt-check 与 skipped receipt 的唯一合法搭配")
    ap.add_argument("--no-receipt-check", action="store_true",
                    help="危险开关：跳过 receipt 校验（仅 --debug 下允许；独立直跑调试用）")


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _extract_cli_value(argv: list, flag: str) -> str | None:
    """从 argv 提取 --flag 的值（支持 "--flag V" 与 "--flag=V" 两形态）。"""
    for i, a in enumerate(argv):
        if a == flag and i + 1 < len(argv):
            return argv[i + 1]
        if a.startswith(flag + "="):
            return a[len(flag) + 1:]
    return None


def _verify_prev_chain(latest: dict, hops: int = 0, visited: set | None = None) -> int:
    """① guard 残余修复：prev 逐跳核到链首（IETF 全链），broken_at 报告断点；防环。

    返回链长（跳数）。断链/环/SHA 不一致 → exit 2。
    """
    visited = visited if visited is not None else set()
    prev_name = latest.get("prev_receipt")
    prev_sha = latest.get("prev_receipt_sha256")
    if not prev_name:
        # 链首：无 prev 引用（有 sha 无名视为非法记录，防半截链）
        if prev_sha:
            print(f"[guard] 链首 receipt 有 prev_receipt_sha256 但无 prev_receipt "
                  f"（记录残缺）→ exit 2（broken_at=第{hops}跳记录层）")
            sys.exit(2)
        return hops
    if prev_name in visited:
        print(f"[guard] prev 链存在环：{prev_name} 重复出现 → exit 2（broken_at=第{hops + 1}跳）")
        sys.exit(2)
    visited.add(prev_name)
    prev_path = PIPELINE_OUT / prev_name
    if not prev_path.exists():
        print(f"[guard] prev 链断：{prev_name} 文件缺失 → exit 2（broken_at=第{hops + 1}跳）")
        sys.exit(2)
    if not prev_sha:
        print(f"[guard] prev 链断：{prev_name} 无 SHA 记录 → exit 2（broken_at=第{hops + 1}跳）")
        sys.exit(2)
    if _sha256(prev_path) != prev_sha:
        print(f"[guard] prev 链断：{prev_name} SHA 与链记录不一致 → exit 2（broken_at=第{hops + 1}跳）")
        sys.exit(2)
    try:
        parent = json.loads(prev_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        print(f"[guard] prev 链断：{prev_name} 不可读/非法 JSON（{e}）→ exit 2（broken_at=第{hops + 1}跳）")
        sys.exit(2)
    return _verify_prev_chain(parent, hops + 1, visited)


def stage_receipt_guard(stage_name: str, default_config: str | None = None) -> str:
    """真读最新 preflight receipt 校验；返回 preflight_status（passed/skipped），失败 exit 2。"""
    argv = sys.argv[1:]
    debug = "--debug" in argv
    no_check = "--no-receipt-check" in argv
    if no_check and not debug:
        print("[guard] --no-receipt-check 仅允许显式搭配 --debug（同 --skip-preflight 纪律）→ exit 2")
        sys.exit(2)
    if no_check:
        print("[guard] --no-receipt-check --debug：显式跳过 receipt 校验（独立直跑调试路径）")
        return "skipped"

    # 真读 receipt（P1-2）：凭据=写盘的 receipt 文件，env 只是定位/交叉，不单独构成放行
    rs = sorted(PIPELINE_OUT.glob("preflight_receipt_*.json"),
                key=lambda p: p.stat().st_mtime)
    if not rs:
        print("[guard] 无 preflight receipt 文件 → exit 2（A4 fail-closed：缺 passed receipt 即拒绝）")
        sys.exit(2)
    try:
        r = json.loads(rs[-1].read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        print(f"[guard] receipt 不可读/非法 JSON: {e} → exit 2")
        sys.exit(2)

    # ① stage 名匹配
    if r.get("stage") != stage_name:
        print(f"[guard] receipt stage={r.get('stage')!r} ≠ 当前 {stage_name} → exit 2"
              "（防拿他阶段 receipt 顶替）")
        sys.exit(2)
    # ② status：passed 放行；skipped 仅 --debug；failed 拒绝
    st = r.get("status")
    if st == "failed":
        print("[guard] receipt status=failed（preflight 未过）→ exit 2")
        sys.exit(2)
    if st == "skipped" and not debug:
        print("[guard] receipt status=skipped 仅允许显式 --debug（--skip-preflight 链路）→ exit 2")
        sys.exit(2)
    if st not in ("passed", "skipped"):
        print(f"[guard] receipt status 非法: {st!r} → exit 2")
        sys.exit(2)

    # ③ config_sha256 自洽：receipt 记录值 == receipt.config_path 文件重算值
    cfg_sha = r.get("config_sha256")
    cfg_path = r.get("config_path")
    if not cfg_sha or not cfg_path:
        print("[guard] receipt 无 config_sha256/config_path（旧格式 receipt 不算凭据）→ exit 2")
        sys.exit(2)
    p = Path(cfg_path)
    if not p.exists():
        print(f"[guard] receipt 配置文件不存在: {cfg_path} → exit 2")
        sys.exit(2)
    actual = _sha256(p)
    if actual != cfg_sha:
        print(f"[guard] receipt config_sha256={cfg_sha[:16]}… ≠ 文件重算 {actual[:16]}… → exit 2")
        sys.exit(2)
    env_sha = os.environ.get("PIPELINE_CONFIG_SHA256")
    if env_sha and env_sha != cfg_sha:
        print(f"[guard] env PIPELINE_CONFIG_SHA256={env_sha[:16]}… ≠ receipt {cfg_sha[:16]}… → exit 2")
        sys.exit(2)

    # ④ receipt 绑定调用参数（② guard 残余修复；小尼第 4 轮阻断 1 修正绑定对象）：
    #    凭据对象 = receipt.stage_config_path/stage_config_sha256（本 stage 实际回测
    #    配置，pipeline_run 写 receipt 时经 build_stage_extra 解析注入——与
    #    receipt.config_path=pipeline 配置不是同一文件）。本次实际 --config（argv 提取；
    #    未传则回退 default_config）必须与之同一文件且重算 SHA 一致——防 receipt
    #    跨配置复用。路径相对 REPO 解析（stage 子进程 argv 注入相对路径，CWD 无关）。
    sc_path = r.get("stage_config_path")
    sc_sha = r.get("stage_config_sha256")
    if not sc_path or not sc_sha:
        print("[guard] receipt 无 stage_config_path/stage_config_sha256"
              "（新凭据必须绑定本 stage 实际回测配置）→ exit 2")
        sys.exit(2)
    sp = Path(sc_path)
    if not sp.exists():
        print(f"[guard] receipt stage_config 不存在: {sc_path} → exit 2")
        sys.exit(2)
    actual_sc = _sha256(sp)
    if actual_sc != sc_sha:
        print(f"[guard] receipt stage_config_sha256={sc_sha[:16]}… ≠ 文件重算 "
              f"{actual_sc[:16]}… → exit 2")
        sys.exit(2)
    actual_cfg = _extract_cli_value(argv, "--config")
    if actual_cfg is None and default_config is not None:
        actual_cfg = default_config
    if actual_cfg is not None:
        ap = Path(actual_cfg)
        ap = ap if ap.is_absolute() else (REPO / ap)
        if ap.resolve() != sp.resolve():
            print(f"[guard] 本次 --config {actual_cfg} ≠ receipt.stage_config_path {sc_path}"
                  f" → exit 2（receipt 不绑定本次调用配置）")
            sys.exit(2)
        if _sha256(ap) != sc_sha:
            print(f"[guard] 本次 --config 重算 SHA ≠ receipt stage_config_sha256 → exit 2"
                  f"（配置内容与 receipt 记录漂移）")
            sys.exit(2)

    # ⑤ prev 全链校验（① guard 残余修复）：逐跳核到链首，broken_at 报告
    hops = _verify_prev_chain(r)
    if hops:
        print(f"[guard] prev 全链校验通过：{hops} 跳至链首")

    print(f"[guard] receipt 校验通过: stage={stage_name} status={st} config_sha={cfg_sha[:16]}…")
    return st

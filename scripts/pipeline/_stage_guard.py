"""A4/A2 升级：stage receipt 校验头（fail-closed，真读 receipt）公共模块——五 stage 共用。

龙哥 12-28 裁 + 小尼第 2 轮复验 P1-2：
  - A2/A4 版只验环境变量（PIPELINE_PREFLIGHT/PIPELINE_CONFIG_*）——env 可伪造，
    「有 env 即通过」不是硬闸，是软校验换壳。
  - fail-closed 正解（龙哥裁原文）：「缺 passed receipt 即拒绝」——必须真读最新
    preflight receipt 文件：stage 名匹配 + status==passed（skipped 仅显式 --debug）
    + config_sha256 与 receipt.config_path 文件重算一致 + prev 链完整。
  - 各 stage 把 preflight_status 写入 manifest；skipped 报告标红。

接入方式（各 stage 脚本 main() 开头）：
  from _stage_guard import add_guard_args, stage_receipt_guard
  ...
  preflight_status = stage_receipt_guard("wf")   # argparse 之前先过校验头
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


def stage_receipt_guard(stage_name: str) -> str:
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

    # ④ prev 链完整（链首可无 prev；有 prev 则文件存在且 SHA 与链记录一致）
    prev_name = r.get("prev_receipt")
    prev_sha = r.get("prev_receipt_sha256")
    if prev_name:
        prev_path = PIPELINE_OUT / prev_name
        if not prev_path.exists():
            print(f"[guard] prev receipt 缺失: {prev_name} → exit 2（链断）")
            sys.exit(2)
        if _sha256(prev_path) != prev_sha:
            print("[guard] prev receipt SHA 与链记录不一致 → exit 2（链断）")
            sys.exit(2)

    print(f"[guard] receipt 校验通过: stage={stage_name} status={st} config_sha={cfg_sha[:16]}…")
    return st

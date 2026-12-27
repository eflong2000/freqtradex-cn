"""A4 stage receipt 校验头（fail-closed）公共模块——五 stage（repro/wf/ablation/shadow/regime）共用。

龙哥 12-28 裁 A4 预登记第 1 项（码哥复验核心缺口）：
  - A2 软校验（PIPELINE_CONFIG_* 缺失即跳过）是过渡形态——缺 receipt 默认放行=漏洞形态，
    PIPELINE_PREFLIGHT 只写不读、stage 可绕过 preflight 直跑。
  - fail-closed：PIPELINE_PREFLIGHT 未注入（=绕过 preflight 直跑）或无有效
    PIPELINE_CONFIG_SHA256 → exit 2 拒绝，不放行。
  - 逃生口 --no-receipt-check 仅显式 --debug 下可用（同 --skip-preflight 纪律，
    保证「跳过也有显式痕迹」）。
  - 与 IETF 链式 receipt 同向：链式校验的前提是缺 receipt 即拒绝，不是缺 receipt 即默认通过。

接入方式（各 stage 脚本 main() 开头）：
  from _stage_guard import add_guard_args, stage_receipt_guard
  ...
  stage_receipt_guard()          # argparse 之前先过校验头
  ap = argparse.ArgumentParser()
  add_guard_args(ap)
"""
import hashlib
import os
import sys


def add_guard_args(ap) -> None:
    ap.add_argument("--debug", action="store_true",
                    help="调试模式：--no-receipt-check 的唯一合法搭配")
    ap.add_argument("--no-receipt-check", action="store_true",
                    help="危险开关：跳过 receipt 校验（仅 --debug 下允许；独立直跑调试用）")


def stage_receipt_guard() -> None:
    argv = sys.argv[1:]
    debug = "--debug" in argv
    no_check = "--no-receipt-check" in argv
    if no_check and not debug:
        print("[guard] --no-receipt-check 仅允许显式搭配 --debug（同 --skip-preflight 纪律）→ exit 2")
        sys.exit(2)
    if no_check:
        print("[guard] --no-receipt-check --debug：显式跳过 receipt 校验（独立直跑调试路径）")
        return
    env = os.environ.get("PIPELINE_PREFLIGHT")
    if env not in ("passed", "skipped"):
        print("[guard] PIPELINE_PREFLIGHT 未注入（绕过 preflight 直跑）→ exit 2"
              "（A4 fail-closed；独立直跑调试请显式 --no-receipt-check --debug）")
        sys.exit(2)
    sha_env = os.environ.get("PIPELINE_CONFIG_SHA256")
    path_env = os.environ.get("PIPELINE_CONFIG_PATH")
    if not sha_env or not path_env:
        print("[guard] PIPELINE_CONFIG_* 未注入 → exit 2（A4 fail-closed）")
        sys.exit(2)
    h = hashlib.sha256()
    try:
        with open(path_env, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
    except OSError as e:
        print(f"[guard] 配置文件不可读: {e} → exit 2")
        sys.exit(2)
    if h.hexdigest() != sha_env:
        print(f"[guard] 配置被篡改：期望 sha256={sha_env[:16]}… 实际={h.hexdigest()[:16]}… → exit 2")
        sys.exit(2)
    print(f"[guard] preflight={env} · stage 配置校验通过 sha256={sha_env[:16]}…")

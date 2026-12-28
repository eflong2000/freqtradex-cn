"""P1-3 / B-09 证据元数据收集公共模块（小尼第 2 轮复验：manifest 无 git SHA/dirty、
策略/配置哈希、版本、seed、实际命令——grep 0 命中）。

四回测阶段（repro/wf/ablation/shadow）manifest 落盘前调用 collect()，
把「跑的是什么代码/配置/命令」与业务结果同档，漂移可离线定位。
"""
import hashlib
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def sha256_file(path) -> str | None:
    p = Path(path)
    if not p.exists():
        return None
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def git_sha() -> str | None:
    r = subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO,
                       capture_output=True, text=True, timeout=30)
    return r.stdout.strip() if r.returncode == 0 else None


def git_dirty() -> bool | None:
    r = subprocess.run(["git", "status", "--porcelain"], cwd=REPO,
                       capture_output=True, text=True, timeout=30)
    return bool(r.stdout.strip()) if r.returncode == 0 else None


def freqtrade_version(py) -> str | None:
    r = subprocess.run([str(py), "-m", "freqtrade", "--version"],
                       cwd=REPO, capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        return None
    # --version 输出多行信息块，首行为版本主体
    return r.stdout.strip().splitlines()[0] if r.stdout.strip() else None


def collect(py, cmd: list, config: str | None, strategy_file: str | None,
            datadir: str | None = None, seed: int | None = None) -> dict:
    """收集本次实跑的证据元数据。cmd=实际执行的 argv（不含 python 路径亦可）。"""
    return {
        "git_sha": git_sha(),
        "git_dirty": git_dirty(),
        "command": " ".join(str(c) for c in cmd),
        "config_sha256": sha256_file(config) if config else None,
        "strategy_sha256": sha256_file(strategy_file) if strategy_file else None,
        "freqtrade_version": freqtrade_version(py),
        "seed": seed,
        "datadir": datadir,
    }

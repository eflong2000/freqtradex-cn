"""P1-3 / B-09 证据元数据收集公共模块（P1-3 四条缺陷修复版）

小尼第 2 轮复验 + 龙哥 12-28 裁（P1-3 四条缺陷）：
  P1-B freqtrade_version 取错行：--version 首行是 OS 行（实测 "Operating System: ..."），
      版本在 "Freqtrade Version:" 行——匹配该行，断言含 freqtrade 且非 OS 行才收，
      否则 None 并 fail-closed（collect 里 raise）。
  P1-C strategy SHA 指错文件：记实际跑的全部策略文件 SHA 列表（相对 REPO 路径键），
      空列表或长度与 expect_strategy_count 不符即 fail（shadow 须 5 变体、ablation 须各 preset）。
  P1-D command 占位符非实际 argv + 无数据哈希：command 记实际 argv 列表（每折/每档一条）；
      data hash 记 datadir 两份换月 manifest 的 SHA256（与 preflight data_manifest 同判据）；
      seed=None 必须配 seed_note（不允许 None 无解释）。

四回测阶段（repro/wf/ablation/shadow）manifest 落盘前调用 collect()，
把「跑的是什么代码/配置/命令/数据」与业务结果同档，漂移可离线定位。
"""
import hashlib
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]

# 数据 manifest 固定名单（与 pipeline_run.py check_data_manifest 同判据）
DATA_MANIFEST_NAMES = ("roll_exclusion_manifest_5m.json", "roll_exclusion_manifest_60m.json")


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
    """P1-B：--version 首行是 OS 行，版本在 "Freqtrade Version:" 行。
    匹配该行；断言含 freqtrade 且非 OS 行才收；否则 None（collect 里 fail-closed）。"""
    r = subprocess.run([str(py), "-m", "freqtrade", "--version"],
                       cwd=REPO, capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        return None
    for line in r.stdout.splitlines():
        if line.startswith("Freqtrade Version:"):
            ver = line.split(":", 1)[1].strip()
            # 断言：版本值含 freqtrade，且本行非 OS 行（OS 行前缀是 Operating System:）
            if ver and "freqtrade" in ver.lower() and "Operating System" not in line:
                return ver
            return None  # 形态不符 → 不收（fail-closed 由 collect 执行）
    return None  # 无 "Freqtrade Version:" 行 → 不收


def strategy_sha_list(strategy_files) -> dict | None:
    """P1-C：实际跑的全部策略文件 SHA 列表（相对 REPO 路径作键）。
    任一文件缺失/不可读 → None（fail）。"""
    out = {}
    for f in strategy_files or []:
        p = Path(f)
        if not p.exists():
            return None
        try:
            rel = p.resolve().relative_to(REPO).as_posix()
        except ValueError:
            rel = str(p)
        s = sha256_file(p)
        if s is None:
            return None
        out[rel] = s
    return out


def data_manifest_shas(datadir) -> dict | None:
    """P1-D：datadir 两份换月 manifest 的 SHA256 清单（{文件名: sha}）。
    缺任一文件 → None（与 preflight data_manifest 同判据）。"""
    dd = Path(datadir) / "futures"
    if not dd.is_dir():
        return None
    out = {}
    for name in DATA_MANIFEST_NAMES:
        s = sha256_file(dd / name)
        if s is None:
            return None
        out[name] = s
    return out


def collect(py, commands, config, strategy_files, datadir=None,
            seed=None, seed_note=None, data_note=None,
            expect_strategy_count=None) -> dict:
    """收集本次实跑的证据元数据（fail-closed：任一证据缺失即 raise RuntimeError）。

    commands: 实际 argv 列表（每折/每档一条完整 argv；单次回测传 [argv]）——P1-D
    strategy_files: 实际跑的全部策略文件路径列表——P1-C
    seed_note: seed=None 时的显式处置说明（策略无随机组件的核验依据）——P1-D
    data_note: datadir 无换月 manifest 时的显式说明（如现货基线数据目录）——P1-D
    expect_strategy_count: 策略文件数的期望值（shadow=5 / ablation=len(presets)）——P1-C
    """
    ver = freqtrade_version(py)
    if ver is None:
        raise RuntimeError(
            "[evidence] freqtrade_version 取行失败（P1-B fail-closed）："
            "--version 输出无 \"Freqtrade Version:\" 行或形态不符")
    strat = strategy_sha_list(strategy_files)
    if not strat:
        raise RuntimeError(
            f"[evidence] strategy SHA 列表为空（P1-C fail-closed）："
            f"strategy_files={list(strategy_files or [])}")
    if expect_strategy_count is not None and len(strat) != expect_strategy_count:
        raise RuntimeError(
            f"[evidence] strategy SHA 列表长度 {len(strat)} ≠ 期望 {expect_strategy_count}"
            f"（P1-C fail-closed：疑似记错文件/漏记变体）")
    if seed is None and not seed_note:
        raise RuntimeError(
            "[evidence] seed=None 且无 seed_note（P1-D fail-closed：不允许 None 无解释）")
    dm = None
    if datadir:
        dm = data_manifest_shas(datadir)
        if dm is None and not data_note:
            raise RuntimeError(
                f"[evidence] datadir={datadir} 无换月 manifest（{DATA_MANIFEST_NAMES}）"
                f"且无 data_note（P1-D fail-closed：数据哈希缺失）")
    return {
        "git_sha": git_sha(),
        "git_dirty": git_dirty(),
        "command": [list(c) for c in commands],  # 实际 argv 列表（P1-D）
        "config_sha256": sha256_file(config) if config else None,
        "strategy_sha256_list": strat,  # 全部实跑策略文件（P1-C）
        "freqtrade_version": ver,
        "seed": {"value": seed, "note": seed_note or "显式固定"},
        "datadir": datadir,
        "data_manifest_sha256": dm,  # 换月 manifest 哈希（P1-D）
        "data_note": data_note,
    }

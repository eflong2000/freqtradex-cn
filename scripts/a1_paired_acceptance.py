# -*- coding: utf-8 -*-
"""A1 双成本配对验收（knife4 §7 横向条款 + 龙哥 01-02 裁「改完即开跑」口径）。

钉死口径：
  - A1 = 前收 ATR 止损（prev_close ± 1.5×prev_ATR(20)，atr20_prev shift(1)），k=1.5 冻结
  - 双成本配对：A1 vs A0-M₁（套一）、A1 vs A0-M₂（套二），不得跨套配对
  - 签收 = 配对差均值 ≥ 0.05R 且 块 bootstrap 95%CI 下界 > 0，两套成本都满足
  - 块数 < 40 不签收；A1 单主臂不需 Holm
  - 签收写两行：机制增量 +0.05R（两套都过）；套二下仍 −0.0194R，不构成经济可行
"""
import json
import sys
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "user_data" / "strategies"))

from a0m_dual_cost import rows_a0m, EXCLUDE  # noqa: E402
from k4_acceptance import load_arm, PAIR2SYM, _beijing_date, _sl_key  # noqa: E402

RESULTS = ROOT / "user_data" / "backtest_results"
RNG = np.random.default_rng(42)
BLOCK_DAYS = 14   # 块 bootstrap：14 日 circular block
N_BOOT = 1000
MIN_BLOCKS = 40
ALPHA = 0.05


def trades_of(zp):
    with zipfile.ZipFile(zp) as z:
        main = [n for n in z.namelist() if n.endswith(".json") and "_config" not in n][0]
        d = json.loads(z.read(main))
    sname = [k for k in d["strategy"] if k.startswith("ChanSmartMoney")][0]
    return d["strategy"][sname]["trades"]


def rowmap(rows):
    """(pair, open_date, is_short) -> (net1, net2, risk)。"""
    out = {}
    for r in rows:
        out[(r["pair"], r["od"], r["is_short"])] = r
    return out


def main():
    # A0 基线（剔 3 封板）+ A1
    a0_zp = sorted(RESULTS.glob("k4_A0-*.zip"))[-1]
    a1_zp = sorted(RESULTS.glob("k4_A1-*.zip"))[-1]
    a0_trades = trades_of(a0_zp)
    a1_trades = trades_of(a1_zp)
    _, a0_fs = load_arm(a0_zp)
    _, a1_fs = load_arm(a1_zp)
    print(f"A0 {a0_zp.name} ({len(a0_trades)}笔), A1 {a1_zp.name} ({len(a1_trades)}笔)")

    # rows_a0m 需要 trades + first_sl；为保留 od/is_short 键，手动构造
    a0_rows = rows_a0m(a0_trades, a0_fs)
    a1_rows = rows_a0m(a1_trades, a1_fs)
    # rows_a0m 未输出 od/is_short，补构造键：改从 trades 并排（同序）
    for r, t in zip(a0_rows, a0_trades):
        r["od"] = str(t["open_date"])
        r["is_short"] = bool(t.get("is_short"))
    for r, t in zip(a1_rows, a1_trades):
        r["od"] = str(t["open_date"])
        r["is_short"] = bool(t.get("is_short"))
    a0map = rowmap([r for r in a0_rows if not r["excluded"]])
    # 小尼 21:23 P1：A1 侧同样剔除 3 笔封板 artifact（A0-M 同口径）——
    # 否则 A1map 与 A1 绝对 expectancy 被 3 笔极端亏损污染
    a1map = rowmap([r for r in a1_rows if not r["excluded"]])

    # 配对：同一 (pair, od, is_short) 两臂都有
    paired = []
    for k, a1r in a1map.items():
        a0r = a0map.get(k)
        if a0r is None or not a0r["risk"] or not a1r["risk"]:
            continue
        r1_a1 = a1r["net1"] / a1r["risk"]
        r2_a1 = a1r["net2"] / a1r["risk"]
        r1_a0 = a0r["net1"] / a0r["risk"]
        r2_a0 = a0r["net2"] / a0r["risk"]
        paired.append({
            "od": pd.to_datetime(a1r["od"]),
            "d1": r1_a1 - r1_a0,   # 套一配对差
            "d2": r2_a1 - r2_a0,   # 套二配对差
        })
    n = len(paired)
    print(f"配对笔数: {n}（A0 剔封板 {len(a0map)} 笔 / A1 {len(a1map)} 笔）")

    # 14 日 circular block 分块（按时间序）
    df = pd.DataFrame(paired).sort_values("od").reset_index(drop=True)
    df["day"] = df["od"].dt.tz_localize(None).dt.date
    days = sorted(df["day"].unique())
    blocks = [days[i:i + BLOCK_DAYS] for i in range(0, len(days), BLOCK_DAYS)]
    if len(days) % BLOCK_DAYS and len(blocks) > 1:
        # circular：尾块拼开头
        blocks[-1] = blocks[-1] + days[:BLOCK_DAYS - len(blocks[-1])]
    n_blocks = len(blocks)
    print(f"块数: {n_blocks}（阈值 {MIN_BLOCKS}）")

    for tag, dcol in (("套一", "d1"), ("套二", "d2")):
        diffs = df[dcol].to_numpy()
        mean_diff = float(np.mean(diffs))
        if n_blocks < MIN_BLOCKS:
            print(f"[{tag}] 块数 {n_blocks} < {MIN_BLOCKS} → 块数不足不签收")
            continue
        # 块 bootstrap（重抽样块，保持块内相关）
        blk_arr = [df.loc[df["day"].isin(b), dcol].to_numpy() for b in blocks]
        blk_arr = [b for b in blk_arr if len(b)]
        boots = []
        for _ in range(N_BOOT):
            idx = RNG.integers(0, len(blk_arr), size=len(blk_arr))
            boots.append(np.mean(np.concatenate([blk_arr[i] for i in idx])))
        boots = np.array(boots)
        lo = float(np.quantile(boots, ALPHA / 2))
        hi = float(np.quantile(boots, 1 - ALPHA / 2))
        ok = mean_diff >= 0.05 and lo > 0
        print(f"[{tag}] 配对差均值 {mean_diff:+.4f}R | 块bootstrap 95%CI "
              f"[{lo:+.4f}, {hi:+.4f}] | {'✅ 过' if ok else '❌ 不过'}")
    # A1 套二下绝对期望（写两行签收口径用）——剔 3 封板 artifact 同口径（小尼 P1）
    a1_r2 = [r["net2"] / r["risk"] for r in a1_rows
             if not r["excluded"] and r["risk"] and r["risk"] > 0]
    exp2 = float(np.mean(a1_r2)) if a1_r2 else float("nan")
    a1_r1 = [r["net1"] / r["risk"] for r in a1_rows
             if not r["excluded"] and r["risk"] and r["risk"] > 0]
    exp1 = float(np.mean(a1_r1)) if a1_r1 else float("nan")
    print(f"\nA1 绝对 expectancy（剔 3 封板 artifact, n={len(a1_r2)}）: "
          f"套一 {exp1:+.4f}R / 套二 {exp2:+.4f}R"
          f"（签收后仍负则不构成经济可行）")

    # A1 独有披露（小尼 P1 口径拆分：真独有 731 + 3 artifact + 1 common-risk 缺失）
    a1_only_clean = [r for r in a1_rows if not r["excluded"]
                     and (r["pair"], r["od"], r["is_short"]) not in a0map]
    n_oc = len(a1_only_clean)
    for tag, key in (("套一", "net1"), ("套二", "net2")):
        rs = [r for r in a1_only_clean if r["risk"] and r["risk"] > 0]
        tot = sum(r[key] for r in rs)
        e = sum(r[key] / r["risk"] for r in rs) / len(rs) if rs else float("nan")
        print(f"  A1 真独有 {n_oc} 笔（剔 3 artifact）: {tag} 净利 {tot:,.2f} "
              f"R均值 {e:+.4f}")
    a1_art = [r for r in a1_rows if r["excluded"]]
    print(f"  3 笔封板 artifact（A1 未剔原值）: 套二净 "
          f"{sum(r['net2'] for r in a1_art):,.2f}")
    print("  1 笔 common-key risk 缺失（SOL 2022-10-24 02:05）单列，不进配对/绝对")


if __name__ == "__main__":
    main()

# -*- coding: utf-8 -*-
"""第四刀 K4 验收总脚本（可复跑 · 口径单一源）

对 k4_{A0,A1,A2,B1,B2,B3} 臂 zip 逐臂计算（七年全样本 20200102-20261225）：
  - 交易数 / CN 净利（compute_cn_cost 口径）
  - expectancy（每笔 R）= mean(每笔 CN 净利 / 每笔初始风险 R)，R = |open−first_sl|×amount
  - PF = Σ正净利 / |Σ负净利|
  - 七年三段分段稳定度：2020-22 / 2023-24 / 2025-26 各段 expectancy 方向，
    与全样本同向的段数 ≥2/3
  - A1 主臂两分支内 AND：分支一 expectancy↑≥0.05R 且 PF 不降；分支二 PF↑≥0.1 且
    expectancy 不降（对 A0 比较）
  - 探索臂观察线：expectancy 提升 ≥0.05R 且交易数削减 ≤30%（纯降频无 expectancy
    提升 → 标注）
  - B1/B2/B3 交易数削减率

运行：.venv/Scripts/python.exe scripts/k4_acceptance.py
"""
import json
import sys
import zipfile
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "user_data" / "strategies"))

from cn_cost import compute_cn_cost  # noqa: E402

ORIGINAL_EQUITY = 1000000.0
RESULTS = ROOT / "user_data" / "backtest_results"
PAIR2SYM = {"BTC/USDT:USDT": "AU", "ETH/USDT:USDT": "AG", "SOL/USDT:USDT": "JM",
            "BNB/USDT:USDT": "SC", "XRP/USDT:USDT": "M", "DOGE/USDT:USDT": "MA",
            "ADA/USDT:USDT": "TA", "AVAX/USDT:USDT": "RB", "LINK/USDT:USDT": "SA",
            "LTC/USDT:USDT": "RU"}
SEGMENTS = [(2020, 2022, "2020-22"), (2023, 2024, "2023-24"), (2025, 2026, "2025-26")]
# 补裁（小克 09:51）：A1 验收并列报告两段——2020-2023（前置）/ 2024-2026（近两年
# ddkklau OOS 段）；提升若全集中 2024-2026 须标「提升集中于近两年，前置段未验证」
SEGMENTS_2 = [(2020, 2023, "2020-2023"), (2024, 2026, "2024-2026")]


def _beijing_date(iso: str) -> str:
    from datetime import datetime, timedelta, timezone
    dt = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    dt = dt.astimezone(timezone(timedelta(hours=8)))
    d = dt + timedelta(days=1) if dt.hour >= 21 else dt
    return d.strftime("%Y-%m-%d")


def _sl_key(pair: str, open_date: str, is_short: bool) -> str:
    from datetime import datetime
    dt = datetime.fromisoformat(str(open_date).replace("Z", "+00:00"))
    if dt.tzinfo is not None:
        dt = dt.replace(tzinfo=None)
    return f"{pair}|{dt:%Y-%m-%d %H:%M:%S}|{is_short}"


def _hold_days(open_date: str, close_date: str) -> float:
    """持仓天数 = close − open（自然天）。"""
    from datetime import datetime
    o = datetime.fromisoformat(str(open_date).replace("Z", "+00:00"))
    c = datetime.fromisoformat(str(close_date).replace("Z", "+00:00"))
    return (c - o).total_seconds() / 86400.0


def _load_specs():
    with open(ROOT / "user_data" / "configs" / "cn_futures_specs.json",
              encoding="utf-8") as f:
        return json.load(f)["specs"]


def _mult_of(sym: str) -> float:
    return float(_load_specs()[sym]["multiplier"])


def load_arm(zp: Path):
    with zipfile.ZipFile(zp) as z:
        main = [n for n in z.namelist() if n.endswith(".json") and "_config" not in n][0]
        d = json.loads(z.read(main))
    sname = [k for k in d["strategy"] if k.startswith("ChanSmartMoney")][0]
    trades = d["strategy"][sname]["trades"]
    # sidecar 选择：按 trade key（pair|open_date|is_short）命中率投票，不依赖 mtime
    # （龙哥 01-02 裁：cp 丢 mtime 致 ±300s 匹配失败是打补丁，修根因=按 key 匹配）
    first_sl, best_hits = None, 0
    sample = trades[:80]
    for p in sorted(RESULTS.glob("_first_sl_*.json")):
        try:
            with open(p, encoding="utf-8") as f:
                fs = json.load(f)
        except (OSError, ValueError):
            continue
        hits = sum(
            1 for t in sample
            if t["pair"] in fs and _sl_key(t["pair"], t["open_date"],
                                          bool(t.get("is_short"))) in fs[t["pair"]])
        if hits > best_hits:
            first_sl, best_hits = fs, hits
    if best_hits == 0:
        first_sl = None
    return trades, first_sl


def per_trade(trades, first_sl):
    rows = []
    for t in trades:
        sym = PAIR2SYM[t["pair"]]
        lots = int(round(t["amount"] / _mult_of(sym)))
        close_today = _beijing_date(t["open_date"]) == _beijing_date(t["close_date"])
        cb = compute_cn_cost(sym, float(t["open_rate"]), float(t["close_rate"]),
                             lots=lots, side="short" if t.get("is_short") else "long",
                             close_today=close_today, slip_ticks=0, caliber="primary")
        direction = -1.0 if t.get("is_short") else 1.0
        gross = (float(t["close_rate"]) - float(t["open_rate"])) * t["amount"] * direction
        net = gross - cb.fee_open - cb.fee_close
        # 初始风险 R：|open − first_sl| × amount（CN 元）；sidecar 取不到 → None
        sl = None
        if first_sl:
            e = first_sl.get(t["pair"], {}).get(
                _sl_key(t["pair"], t["open_date"], bool(t.get("is_short"))))
            if e is not None:
                sl = float(e)
        risk = None if sl is None else abs(float(t["open_rate"]) - sl) * t["amount"]
        rows.append({
            "net": net, "risk": risk, "year": int(_beijing_date(t["open_date"])[:4]),
            "reason": t.get("exit_reason"),
            "hold": _hold_days(t["open_date"], t["close_date"]),
            "amount": t["amount"],
        })
    return rows


def arm_stats(name, zp):
    trades, first_sl = load_arm(zp)
    rows = per_trade(trades, first_sl)
    n = len(rows)
    total_net = sum(r["net"] for r in rows)
    # realized 回撤（v9 同口径：equity=1M+cumsum(net)，mdd=(peak−v)/1M）
    eq = ORIGINAL_EQUITY
    peak, mdd = eq, 0.0
    for r in rows:
        eq += r["net"]
        peak = max(peak, eq)
        mdd = max(mdd, (peak - eq) / ORIGINAL_EQUITY)
    # 简单年化（v9 口径）：净利/7年/100万（七年窗口 2545 天≈6.97 年，按 7 计）
    ann = total_net / ORIGINAL_EQUITY / 7.0 * 100
    calmar = ann / (mdd * 100) if mdd > 0 else float("inf")
    with_r = [r for r in rows if r["risk"] and r["risk"] > 0]
    # expectancy 每笔 R = mean(net/risk)（等权 R，有首损的笔）；风险取不到笔数另报
    exp = (sum(r["net"] / r["risk"] for r in with_r) / len(with_r)) if with_r else float("nan")
    # 金额加权 R = Σnet/Σrisk（B 臂框架③：R 与 CN 符号相反时分列，不混用）
    exp_cnw = (sum(r["net"] for r in with_r) / sum(r["risk"] for r in with_r)) \
        if with_r and sum(r["risk"] for r in with_r) else float("nan")
    pos = sum(r["net"] for r in rows if r["net"] > 0)
    neg = abs(sum(r["net"] for r in rows if r["net"] < 0))
    pf = pos / neg if neg > 0 else float("inf")
    segs = {}
    for y0, y1, label in SEGMENTS:
        srows = [r for r in rows if y0 <= r["year"] <= y1]
        sw = [r for r in srows if r["risk"] and r["risk"] > 0]
        segs[label] = {
            "n": len(srows),
            "net": sum(r["net"] for r in srows),
            "exp": (sum(r["net"] / r["risk"] for r in sw) / len(sw)) if sw else float("nan"),
        }
    # 补裁两段并列（2020-2023 / 2024-2026，ddkklau OOS 段）
    segs2 = {}
    for y0, y1, label in SEGMENTS_2:
        srows = [r for r in rows if y0 <= r["year"] <= y1]
        sw = [r for r in srows if r["risk"] and r["risk"] > 0]
        segs2[label] = {
            "n": len(srows),
            "net": sum(r["net"] for r in srows),
            "exp": (sum(r["net"] / r["risk"] for r in sw) / len(sw)) if sw else float("nan"),
        }
    # 机制一致性（补裁 09:51）：平均持仓时长（天）与单笔净利均值
    avg_hold_days = sum(r["hold"] for r in rows) / n if n else float("nan")
    avg_net = total_net / n if n else float("nan")
    print(f"[{name}] {n}笔 CN净利 {total_net:,.2f} 回撤 {mdd*100:.4f}% "
          f"年化 {ann:.4f}% Calmar {calmar:.4f} PF {pf:.4f} "
          f"expectancy {exp:.4f}R(等权) {exp_cnw:.4f}R(金额加权) (首损命中{len(with_r)}/{n}) "
          f"均持仓 {avg_hold_days:.1f}天 均净利 {avg_net:,.2f}")
    if (exp > 0) != (exp_cnw > 0):
        print(f"   ⚠ R/CN 符号相反：等权R {exp:+.4f} vs 金额加权R {exp_cnw:+.4f}——分列不混用")
    for label, s in segs.items():
        print(f"   {label}: {s['n']}笔 净利 {s['net']:,.2f} expectancy {s['exp']:.4f}R")
    for label, s in segs2.items():
        print(f"   [{label}]: {s['n']}笔 净利 {s['net']:,.2f} expectancy {s['exp']:.4f}R")
    return {"n": n, "net": total_net, "mdd": mdd, "ann": ann, "calmar": calmar,
            "pf": pf, "exp": exp, "segs": segs,
            "segs2": segs2, "n_with_r": len(with_r),
            "avg_hold_days": avg_hold_days, "avg_net": avg_net}


def _feather_name(pair: str) -> str:
    return pair.replace("/", "_").replace(":", "_")


def _daily_gap_p90() -> dict:
    """每品种日级 gap%（日开盘/前日收盘−1）的 P90 阈值（1h feather 聚合）。"""
    out = {}
    for pair, sym in PAIR2SYM.items():
        fp = ROOT / "user_data" / "data" / "zw24" / "futures" / \
            f"{_feather_name(pair)}-1h-futures.feather"
        if not fp.exists():
            continue
        df = pd.read_feather(fp)
        df["day"] = pd.to_datetime(df["date"]).dt.tz_localize(None).dt.date \
            if getattr(pd.to_datetime(df["date"]).dt, "tz", None) is not None else \
            pd.to_datetime(df["date"]).dt.date
        dopen = df.groupby("day")["open"].first()
        dclose = df.groupby("day")["close"].last()
        gap = (dopen / dclose.shift(1) - 1).abs().dropna()
        if len(gap):
            out[sym] = float(gap.quantile(0.90))
    return out


def shock_day_check(a0_zip: Path, a1_zip: Path):
    """冲击日检查（补裁 11:05③）：冲击日=|gap%|>品种 7 年 gap P90 的开仓日；
    A1 止损距离须显著小于 A0 结构止损距离，否则机制一致性 FAIL。"""
    p90 = _daily_gap_p90()
    print(f"冲击日 P90 阈值: { {k: f'{v*100:.2f}%' for k, v in p90.items()} }")
    res = {}
    for tag, zp in (("A0", a0_zip), ("A1", a1_zip)):
        trades, first_sl = load_arm(zp)
        rows = []
        for t in trades:
            if not first_sl:
                continue
            e = first_sl.get(t["pair"], {}).get(
                _sl_key(t["pair"], t["open_date"], bool(t.get("is_short"))))
            if e is None:
                continue
            sym = PAIR2SYM[t["pair"]]
            bd = _beijing_date(t["open_date"])
            rows.append({
                "sym": sym, "day": bd,
                "dist": abs(float(t["open_rate"]) - float(e)),
            })
        # 冲击日筛选：开仓日的品种 gap > P90
        gap_by_day = {}
        for pair, sym in PAIR2SYM.items():
            fp = ROOT / "user_data" / "data" / "zw24" / "futures" / \
                f"{_feather_name(pair)}-1h-futures.feather"
            if not fp.exists():
                continue
            df = pd.read_feather(fp)
            df["day"] = pd.to_datetime(df["date"]).dt.date
            dopen = df.groupby("day")["open"].first()
            dclose = df.groupby("day")["close"].last()
            gap = (dopen / dclose.shift(1) - 1).abs()
            for d, g in gap.dropna().items():
                gap_by_day[(sym, str(d))] = float(g)
        shock = [r for r in rows
                 if gap_by_day.get((r["sym"], r["day"]), 0.0) > p90.get(r["sym"], 1.0)]
        res[tag] = {"n": len(rows), "shock_n": len(shock),
                    "shock_dist": sorted(r["dist"] for r in shock)}
        if shock:
            med = sorted(r["dist"] for r in shock)[len(shock) // 2]
            print(f"{tag} 冲击日笔 {len(shock)}/{len(rows)} 止损距离中位数 {med:,.2f}")
        else:
            print(f"{tag} 冲击日笔 0/{len(rows)}")
    a0s, a1s = res.get("A0", {}), res.get("A1", {})
    if a0s.get("shock_dist") and a1s.get("shock_dist"):
        d0 = a0s["shock_dist"][len(a0s["shock_dist"]) // 2]
        d1 = a1s["shock_dist"][len(a1s["shock_dist"]) // 2]
        # 显著小于：中位数至少低 10%（相对）且绝对值更低
        ok = d1 < d0 * 0.90
        print(f"冲击日检查: A0 中位 {d0:,.2f} vs A1 中位 {d1:,.2f} → "
              f"{'PASS（A1 显著更近）' if ok else 'FAIL（A1 未显著更近——机制一致性 FAIL）'}")
        return ok
    print("冲击日检查: 数据不足，暂不可判")
    return None


def _quantile_report(name, rows):
    """按仓位（amount）三分位报告：各档 R 均值/CN 净利/胜率。
    龙哥 01-02 裁决三：判 R-CN 符号相反是「大仓赢小仓输」还是分布偏态。"""
    import numpy as np
    df = pd.DataFrame(rows)
    if df.empty or df["amount"].nunique() < 3:
        print(f"[{name}分档] 仓位无区分度，跳过")
        return
    q33, q66 = df["amount"].quantile([1 / 3, 2 / 3])
    labels = [f"小仓(<{q33:.0f})", f"中仓({q33:.0f}~{q66:.0f})", f"大仓(>{q66:.0f})"]
    df["bucket"] = pd.cut(df["amount"], [-np.inf, q33, q66, np.inf], labels=labels)
    print(f"[{name} 仓位分档] 三分位阈值 q33={q33:.0f} q66={q66:.0f}")
    for lab in labels:
        g = df[df["bucket"] == lab]
        if g.empty:
            print(f"  {lab}: 0笔")
            continue
        rvals = [net / rk for net, rk in zip(g["net"], g["risk"])
                 if rk and rk > 0]
        r_mean = float(np.mean(rvals)) if rvals else float("nan")
        win = float((g["net"] > 0).mean())
        print(f"  {lab}: {len(g)}笔 CN净利 {g['net'].sum():,.2f} "
              f"R均值 {r_mean:+.4f} 胜率 {win:.1%}")


def _distance_quantile_report(name, rows):
    """按止损距离（risk/amount=|open−first_sl|，CN元）三分位报告。
    龙哥 01-02 二裁：风险平价下小仓=宽止损代理，判「小仓赢」是否「宽止损赢」。"""
    import numpy as np
    df = pd.DataFrame(rows)
    df["dist"] = [rk / am if rk and am else np.nan
                  for rk, am in zip(df["risk"], df["amount"])]
    df = df.dropna(subset=["dist"])
    if df.empty or df["dist"].nunique() < 3:
        print(f"[{name}止损距离分档] 数据不足，跳过")
        return
    q33, q66 = df["dist"].quantile([1 / 3, 2 / 3])
    labels = [f"窄止损(<{q33:.0f})", f"中({q33:.0f}~{q66:.0f})", f"宽止损(>{q66:.0f})"]
    df["bucket"] = pd.cut(df["dist"], [-np.inf, q33, q66, np.inf], labels=labels)
    print(f"[{name} 止损距离分档] 三分位阈值 q33={q33:.0f} q66={q66:.0f}")
    for lab in labels:
        g = df[df["bucket"] == lab]
        if g.empty:
            print(f"  {lab}: 0笔")
            continue
        rvals = [n / rk for n, rk in zip(g["net"], g["risk"]) if rk and rk > 0]
        r_mean = float(np.mean(rvals)) if rvals else float("nan")
        win = float((g["net"] > 0).mean())
        print(f"  {lab}: {len(g)}笔 CN净利 {g['net'].sum():,.2f} "
              f"R均值 {r_mean:+.4f} 胜率 {win:.1%} 均止损距离 {g['dist'].mean():.0f}")


def main():
    print("== K4 第四刀验收（七年全样本，冻结版 knife4 判据）==")
    arms = ["A0", "A1", "A2", "B1", "B2", "B3"]
    stats = {}
    for arm in arms:
        hits = sorted(RESULTS.glob(f"k4_{arm}-*.zip")) or sorted(RESULTS.glob(f"k4_{arm}/*.zip"))
        if not hits:
            print(f"[{arm}] 无产物（未跑/跑批中）")
            continue
        zp = hits[-1] if len(hits) == 1 else sorted(hits)[-1]
        stats[arm] = arm_stats(arm, zp)
    a0 = stats.get("A0")
    if a0:
        # 段稳定度（对 A0 自身：各段 expectancy 方向与全样本同向计数）
        same = 0
        for _, s in a0["segs"].items():
            if (s["exp"] > 0) == (a0["exp"] > 0):
                same += 1
        print(f"A0 分段稳定度: {same}/3 同向（判据 ≥2/3）")
        for arm in ["A1", "A2", "B1", "B2", "B3"]:
            a = stats.get(arm)
            if not a:
                continue
            dexp = a["exp"] - a0["exp"]
            dpf = a["pf"] - a0["pf"]
            cut = (a0["n"] - a["n"]) / a0["n"] * 100 if a0["n"] else 0.0
            if arm == "A1":
                b1 = dexp >= 0.05 and dpf >= 0
                b2 = dpf >= 0.1 and dexp >= 0
                verdict = "签收" if (b1 or b2) else "归档"
                print(f"A1 主臂: Δexp {dexp:+.4f}R ΔPF {dpf:+.4f} "
                      f"分支一{dexp >= 0.05 and dpf >= 0} 分支二{dpf >= 0.1 and dexp >= 0} → {verdict}")
                # 补裁②机制一致性：exp 提升伴随单笔收益下降/持仓缩短 = 先验 trade-off
                if a["exp"] > a0["exp"]:
                    d_net = a["avg_net"] - a0["avg_net"]
                    d_hold = a["avg_hold_days"] - a0["avg_hold_days"]
                    if d_net < 0 or d_hold < 0:
                        print(f"A1 机制一致性: 均净利 {d_net:+,.2f} 均持仓 {d_hold:+,.1f}天"
                              f"——exp 提升伴随单笔收益下降/持仓缩短，符合外部先验"
                              f"trade-off（趋势利润换风控），非失败")
                    else:
                        print(f"A1 机制一致性: 均净利 {d_net:+,.2f} 均持仓 {d_hold:+,.1f}天"
                              f"——未伴随收益/持仓收缩，提升路径待归因分开")
                # 补裁①两段并列：提升是否全集中 2024-2026（ddkklau OOS 段）
                pre = a["segs2"].get("2020-2023", {}).get("exp", float("nan"))
                post = a["segs2"].get("2024-2026", {}).get("exp", float("nan"))
                pre0 = a0["segs2"].get("2020-2023", {}).get("exp", float("nan"))
                post0 = a0["segs2"].get("2024-2026", {}).get("exp", float("nan"))
                if not (pre != pre) and not (post != post) and not (pre0 != pre0) and not (post0 != post0):
                    if (post - post0) > 0.05 and (pre - pre0) <= 0.05:
                        print("A1 两段警示: 提升集中于 2024-2026（近两年），前置段"
                              " 2020-2023 未验证——不因七年均值过线就签收")
            else:
                obs = dexp >= 0.05 and cut <= 30
                if dexp >= 0.05:
                    flag = " 达阈值" if cut <= 0.30 else f" 达阈值但削减{cut:.0%}>30%"
                elif dexp > 0:
                    flag = " 有正信号未达阈值(+0.05R)"  # 龙哥01-02裁：与纯降频区别定性
                else:
                    flag = " 纯降频（无 expectancy 提升）"
                print(f"{arm} 观察线: Δexp {dexp:+.4f}R 交易数削减 {cut:.1f}% → "
                      f"{'过线(仅观察)' if obs else '不过线'}{flag}")
    # 冲击日检查（补裁 11:05③）：A1 有产物且 A0 在时运行
    if stats.get("A1") and a0:
        a0_zp = sorted(RESULTS.glob("k4_A0-*.zip")) or sorted(RESULTS.glob("k4_A0/*.zip"))
        a1_zp = sorted(RESULTS.glob("k4_A1-*.zip")) or sorted(RESULTS.glob("k4_A1/*.zip"))
        if a0_zp and a1_zp:
            shock_day_check(a0_zp[-1], a1_zp[-1])
    # B3 仓位分档 R 分布（龙哥 01-02 裁决三：等权R负/金额加权R正 → 大仓赢小仓输？）
    if stats.get("B3"):
        rows = per_trade(*load_arm(sorted(RESULTS.glob("k4_B3-*.zip"))[-1]))
        _quantile_report("B3", rows)
        _distance_quantile_report("B3", rows)


if __name__ == "__main__":
    main()

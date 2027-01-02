# -*- coding: utf-8 -*-
"""封板止损扫描（小克 09:16 质疑 → 逐 bar 核 1777 笔）。

对 A0 七年回测所有 stop_loss/trailing_stop_loss 出场笔，逐笔核触发 bar
（close_date 所在 5m bar）是否 cn_limit_hit 封板 bar（bar 涨跌幅 ≥ LIMIT_PCT
或 open 跳空 ≥ LIMIT_PCT）。封板 bar 上的止损成交 = 回测假象（实盘触板难成交）。

运行：.venv/Scripts/python.exe scripts/_temp/scan_limit_stop.py
"""
import json
import sys
import zipfile
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "user_data" / "strategies"))

from ChanSmartMoneyStrategyCN import (  # noqa: E402
    ChanSmartMoneyStrategyCN, PAIR2SYM,
)
LIMIT_PCT = ChanSmartMoneyStrategyCN.LIMIT_PCT
RESULTS = ROOT / "user_data" / "backtest_results"


def feather_path(pair: str) -> Path:
    return RESULTS.parent / "data" / "zw24" / "futures" / \
        f"{pair.replace('/', '_').replace(':', '_')}-5m-futures.feather"


def is_limit_bar(df5: pd.DataFrame, close_dt) -> bool:
    """触发 bar 是否封板（bar 涨跌幅或 open 跳空 ≥ 品种 LIMIT_PCT）。"""
    dt = pd.to_datetime(close_dt, utc=True)
    pos = df5.index.get_indexer([dt], method="nearest")[0] \
        if isinstance(df5.index, pd.DatetimeIndex) else None
    if pos is None or pos < 1:
        return False
    row = df5.iloc[pos]
    prev = df5.iloc[pos - 1]
    bar_ret = abs(row["close"] / prev["close"] - 1)
    gap_ret = abs(row["open"] / prev["close"] - 1)
    return bar_ret >= lim or gap_ret >= lim


def main():
    zps = sorted(RESULTS.glob("k4_A0-*.zip")) or sorted(RESULTS.glob("k4_A0/*.zip"))
    if not zps:
        print("无 A0 产物")
        return
    zp = zps[-1]
    with zipfile.ZipFile(zp) as z:
        main_json = [n for n in z.namelist() if n.endswith(".json") and "_config" not in n][0]
        d = json.loads(z.read(main_json))
    sname = [k for k in d["strategy"] if k.startswith("ChanSmartMoney")][0]
    trades = d["strategy"][sname]["trades"]
    print(f"A0 产物: {zp.name}, {len(trades)} 笔")

    hits, details = [], []
    n_sl = 0
    _cache = {}
    for t in trades:
        if t.get("exit_reason") not in ("stop_loss", "trailing_stop_loss"):
            continue
        n_sl += 1
        pair = t["pair"]
        sym = PAIR2SYM[pair]
        lim = LIMIT_PCT.get(sym, 0.10)
        if pair not in _cache:
            fp = feather_path(pair)
            if not fp.exists():
                _cache[pair] = None
                details.append((sym, str(t["close_date"]), "数据缺失"))
                continue
            df5 = pd.read_feather(fp)
            _cache[pair] = df5.set_index(pd.to_datetime(df5["date"]))
        df5 = _cache[pair]
        if df5 is None:
            continue
        dt = pd.to_datetime(t["close_date"], utc=True)
        idx = df5.index.get_indexer([dt], method="nearest")[0]
        if idx < 1:
            continue
        row, prev = df5.iloc[idx], df5.iloc[idx - 1]
        bar_ret = abs(row["close"] / prev["close"] - 1)
        gap_ret = abs(row["open"] / prev["close"] - 1)
        if bar_ret >= lim or gap_ret >= lim:
            hits.append(t)
            details.append((sym, str(t["close_date"]), t["exit_reason"],
                            f"bar_ret={bar_ret*100:.2f}% gap={gap_ret*100:.2f}% "
                            f"lim={lim*100:.0f}%"))
    print(f"止损类出场共 {n_sl} 笔；**封板 bar 触发 {len(hits)} 笔**")
    by_sym = {}
    for t in hits:
        by_sym[PAIR2SYM[t["pair"]]] = by_sym.get(PAIR2SYM[t["pair"]], 0) + 1
    print(f"按品种: {by_sym}")
    for row in details:
        print(f"  {row}")
    print(f"\n影响面: 封板止损 {len(hits)}/{n_sl} 笔 = {len(hits)/n_sl*100:.2f}%")


if __name__ == "__main__":
    main()

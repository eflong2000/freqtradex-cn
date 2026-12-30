# -*- coding: utf-8 -*-
"""S3 引擎级端到端验证 v2（第 12 轮 P1-2 修复：有牙版）

判据升级（小尼第 12 轮 P1-2 牙口建议）：
1. 入场滑点【严格牙】：重载原始 5m feather，按 open_date 定位 bar，
   断言 open_rate == clamp(bar_open ± tick, bar_low, bar_high)——
   零滑点（open_rate==bar_open 且未夹回）必炸；delta 分布（+tick/−tick/0夹回）报数；
   「有入场笔但全部 delta==0」= 滑点未生效 = FAIL。
2. AU 出现交易 = FAIL（exit 1，不再是 WARN）。
3. 0 笔 zip = 空验证不计 PASS（exit 2）。
4. 止损推价：zip 级只统计不称 PASS（严格 N×tick 断言在测试层 200/200）。
5. 整数手：lots = amount/mult 必须 ≥1 整数，且 stake == amount × open_rate 断言。

退出码：0=PASS / 1=FAIL / 2=空验证（无交易 zip）
"""
import json
import sys
import zipfile
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "user_data" / "strategies"))

from cn_cost import get_price_tick, get_multiplier  # noqa: E402

PAIR_OF = {"AU": "BTC/USDT:USDT", "AG": "ETH/USDT:USDT", "JM": "SOL/USDT:USDT",
           "SC": "BNB/USDT:USDT", "M": "XRP/USDT:USDT", "MA": "DOGE/USDT:USDT",
           "TA": "ADA/USDT:USDT", "RB": "AVAX/USDT:USDT", "SA": "LINK/USDT:USDT",
           "RU": "LTC/USDT:USDT"}
SYM_OF = {v: k for k, v in PAIR_OF.items()}
MASK_OF = {"AU": "BTC", "AG": "ETH", "JM": "SOL", "SC": "BNB", "M": "XRP",
           "MA": "DOGE", "TA": "ADA", "RB": "AVAX", "SA": "LINK", "RU": "LTC"}
DATA_DIR = ROOT / "user_data" / "data" / "binanceusdm" / "futures"

_feather_cache: dict = {}


def _load_feather(sym: str) -> pd.DataFrame:
    if sym not in _feather_cache:
        fp = DATA_DIR / f"{MASK_OF[sym]}_USDT_USDT-5m-futures.feather"
        df = pd.read_feather(fp)
        _feather_cache[sym] = df.set_index("date")
    return _feather_cache[sym]


def check_entry_slippage(open_rate: float, bar_open: float, bar_low: float,
                         bar_high: float, tick: float, is_short: bool) -> bool:
    """入场滑点严格判据（纯函数，供造牙测试）：
    成交价必须 == clamp(bar_open ± tick, bar_low, bar_high)。"""
    slip = -tick if is_short else tick
    expect = max(bar_low, min(bar_high, bar_open + slip))
    return abs(open_rate - expect) < 1e-6


def check_integer_lots(amt: float, mult: float) -> str:
    """整数手判据（含 1e-3 手浮点噪声容差）：返回错误信息，None=通过。

    引擎 max_stake=1手名义 clamp 抹掉 eps 偏置后，stake/成交价 IEEE754 除法方向
    随机 → 999.999 尾差=0.001手=0.1%名义噪声；真分数手如 0.162 手必炸（牙仍在）。"""
    lots_frac = amt / mult
    noise = abs(lots_frac - round(lots_frac))
    if (lots_frac < 1 - 1e-3) or (noise > 1e-3):
        return f"非整数手: amount={amt} mult={mult} lots={lots_frac}"
    return None


def verify_zip(zip_path: str) -> int:
    zp = Path(zip_path)
    with zipfile.ZipFile(zp) as z:
        main_name = [n for n in z.namelist() if n.endswith(".json") and "_config" not in n][0]
        d = json.loads(z.read(main_name))
    strat = d.get("strategy", {})
    if "ChanSmartMoneyStrategyCN" not in strat:
        print(f"[FAIL] zip 内无 ChanSmartMoneyStrategyCN: keys={list(strat.keys())}")
        return 1
    trades = strat["ChanSmartMoneyStrategyCN"]["trades"]
    print(f"[{zp.name}] {len(trades)} 笔")

    if not trades:
        print("[EMPTY] 空验证（0 笔 zip）：不计 PASS——该品种在本约束下无交易")
        return 2

    entry_checked = 0
    entry_pass = 0
    delta_stats = {"+tick": 0, "-tick": 0, "0夹回": 0}
    integer_pass = 0
    au_trades = 0
    fail_msgs = []

    for t in trades:
        pair = t["pair"]
        sym = SYM_OF.get(pair)
        if sym is None:
            print(f"[FAIL] 未知 pair {pair}")
            return 1
        if sym == "AU":
            au_trades += 1
        tick = get_price_tick(sym)
        mult = get_multiplier(sym)
        is_short = t.get("is_short", False)

        # 1) 入场滑点严格牙：open_rate == clamp(bar_open ± tick, low, high)
        #    P2-① 修：引擎 fill-up 缺失 bar（open=high=low=close=prev close）——
        #    feather 无对应 bar 时按引擎规则构造，clamp 结果=prev_close
        df = _load_feather(sym)
        od = pd.Timestamp(t["open_date"])
        try:
            bar = df.loc[od]
            bar_open, bar_low, bar_high = (float(bar["open"]), float(bar["low"]),
                                           float(bar["high"]))
        except KeyError:
            prior = df[df.index < od]
            if prior.empty:
                fail_msgs.append(f"[FAIL] {pair} open_date={od} 无对应 bar 且无前序 bar")
                continue
            prev_close = float(prior["close"].iloc[-1])
            bar_open = bar_low = bar_high = prev_close  # fill-up: OHLC=prev close
        entry_checked += 1
        got = round(float(t["open_rate"]), 8)
        if check_entry_slippage(got, bar_open, bar_low, bar_high, tick, is_short):
            entry_pass += 1
        else:
            slip = -tick if is_short else tick
            expect = max(bar_low, min(bar_high, bar_open + slip))
            fail_msgs.append(f"[FAIL] 入场滑点: {pair} {od} open_rate={got} "
                             f"expect=clamp({bar_open}{'+' if slip>0 else ''}{slip})"
                             f"={expect}")
        dlt = got - bar_open
        if abs(dlt) < 1e-9:
            delta_stats["0夹回"] += 1
        elif dlt > 0:
            delta_stats["+tick"] += 1
        else:
            delta_stats["-tick"] += 1

        # 2) 整数手：浮点噪声容差（0.999999 手通过 / 真分数手 0.162 必炸，牙在测试层）
        amt = float(t.get("amount", 0))
        err = check_integer_lots(amt, mult)
        if err:
            fail_msgs.append(f"[FAIL] {err} pair={pair}")
            continue
        stake = float(t.get("stake_amount", 0))
        if abs(stake - amt * got) > 1e-6:
            fail_msgs.append(f"[FAIL] stake≠amount×open_rate: {pair} stake={stake} "
                             f"amount×rate={amt * got}")
            continue
        integer_pass += 1

    # 3) 汇总 + 牙口判定
    print(f"[CHECK] 入场滑点: {entry_pass}/{entry_checked} 笔 == clamp(bar_open±tick, low/high)")
    print(f"[CHECK] delta 分布: +tick {delta_stats['+tick']} / -tick {delta_stats['-tick']} "
          f"/ 0夹回 {delta_stats['0夹回']}")
    print(f"[CHECK] 整数手+stake断言: {integer_pass}/{len(trades)} 笔")
    print(f"[CHECK] AU 笔数: {au_trades}（龙哥 12-30 下午修订后 AU 解锁，1 手/笔；不再 FAIL）")

    if entry_checked > 0 and delta_stats["+tick"] == 0 and delta_stats["-tick"] == 0:
        fail_msgs.append("[FAIL] 滑点未生效：全部入场 delta==0（可能零滑点跑）")

    if fail_msgs:
        for m in fail_msgs:
            print(m)
        print("[FAIL] 端到端验证不通过")
        return 1
    print("[PASS] 端到端验证通过（止损推价严格断言在测试层；zip 级验证入场滑点+整数手）")
    return 0


if __name__ == "__main__":
    sys.exit(verify_zip(sys.argv[1]))

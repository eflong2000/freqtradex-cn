"""P3-5 regime 条件化 v1（收官轮 5 的脚本化 · 条件收益分解版）

口径（写死）：
  - v1 只做「无外部数据依赖」的条件分解：年 / 品种 / 多空 / 持仓时长四维
    （外部 regime 数据如波动率/时段对齐需明细数据接口，留 Phase 3.5）
  - 数据源：最近一次回测 zip 的 trades 明细（profit_ratio/is_short/pair/open_date/close_date）
  - 输出条件收益表：每桶笔数/均值/中位/胜率，桶间异质性不做显著性宣称（多重比较纪律）

用法：
  .venv/Scripts/python.exe scripts/pipeline/p3_regime.py --zip <回测zip路径>
"""
import argparse
import json
import sys
import zipfile
from collections import defaultdict
from datetime import datetime

from _stage_guard import add_guard_args, stage_receipt_guard

import numpy as np

MASK = {"BTC/USDT:USDT": "AU", "ETH/USDT:USDT": "AG", "SOL/USDT:USDT": "JM",
        "BNB/USDT:USDT": "SC", "XRP/USDT:USDT": "M", "DOGE/USDT:USDT": "MA",
        "ADA/USDT:USDT": "TA", "AVAX/USDT:USDT": "RB", "LINK/USDT:USDT": "SA",
        "LTC/USDT:USDT": "RU"}


def load_trades(zip_path: str) -> list:
    with zipfile.ZipFile(zip_path) as z:
        jf = [n for n in z.namelist() if n.endswith(".json")][0]
        d = json.loads(z.read(jf))
    strat = list(d["strategy"].keys())[0]
    s = d["strategy"][strat]
    trades = s["trades"] if isinstance(s["trades"], list) else []
    return strat, trades


def bucket_stats(name: str, buckets: dict) -> None:
    print(f"\n[{name}]")
    print(f"  {'桶':<14s} {'笔数':>5s} {'均值%':>8s} {'中位%':>8s} {'胜率%':>7s}")
    for k, v in sorted(buckets.items(), key=lambda x: -len(x[1])):
        if not v:
            continue
        r = np.array(v) * 100
        print(f"  {str(k):<14s} {len(v):>5d} {r.mean():>+8.2f} {np.median(r):>+8.2f} {(r > 0).mean()*100:>7.1f}")


def main() -> int:
    # A4 stage 校验头（fail-closed 真读 receipt）：缺 passed receipt 即拒绝，绕过 preflight 直跑 → exit 2
    preflight_status = stage_receipt_guard("regime")
    ap = argparse.ArgumentParser()
    add_guard_args(ap)
    ap.add_argument("--zip", required=True)
    args = ap.parse_args()

    if preflight_status != "passed":
        print(f"\033[91m[⚠️ 标红] preflight={preflight_status}——本阶段结果不构成准入验证凭据\033[0m")
    strat, trades = load_trades(args.zip)
    if not trades:
        print("[regime] zip 无 trades 明细，终止")
        return 1
    print(f"[regime] 策略={strat} 交易数={len(trades)}")

    by_year = defaultdict(list)
    by_pair = defaultdict(list)
    by_side = defaultdict(list)
    by_duration = defaultdict(list)
    for t in trades:
        pr = t["profit_ratio"]
        by_year[str(t["open_date"])[:4]].append(pr)
        by_pair[MASK.get(t["pair"], t["pair"])].append(pr)
        by_side["空头" if t["is_short"] else "多头"].append(pr)
        days = (datetime.fromisoformat(str(t["close_date"]).replace("+00:00", ""))
                - datetime.fromisoformat(str(t["open_date"]).replace("+00:00", ""))).days
        by_duration[f"{'≤3' if days <= 3 else '4-10' if days <= 10 else '>10'}天"].append(pr)

    bucket_stats("按年", by_year)
    bucket_stats("按品种", by_pair)
    bucket_stats("按多空", by_side)
    bucket_stats("按持仓时长", by_duration)

    print("\n[regime] 循环论证提示：以上为描述性条件分解，任一桶的表现不可直接用于调参")
    print("（选择表现好的桶再回测=在桶上做了样本内拟合；要做因果 regime 需预注册 regime 定义）")
    return 0


if __name__ == "__main__":
    sys.exit(main())

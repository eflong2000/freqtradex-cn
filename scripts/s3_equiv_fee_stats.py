# -*- coding: utf-8 -*-
"""S3 · 等效费率证据链三要素统计（基准价/偏离分布/误差量化）

读 10 品种 5m feather 回测数据，统计 close 价格分布：
  1. 基准价 = 中位数（理由：费用误差是「价格偏离基准」的函数，中位数使偏离对称）
  2. 偏离分布 = min/median/max 相对基准价的 %
  3. 误差量化 = 偏离 X% → 固定额费用误差 Y%
  4. 等效费率 = 单边费用 ÷ (基准价 × 乘数)；主口径往返费用 = 开 + 平昨（保守侧，
     平今免收不享）；单边 = 往返/2
输出：scripts/equiv_fee_stats.json
"""
import json
import os
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "user_data" / "data" / "binanceusdm" / "futures"
SPECS_PATH = ROOT / "user_data" / "configs" / "cn_futures_specs.json"

MASK_FILE = {
    "AU": "BTC", "AG": "ETH", "JM": "SOL", "SC": "BNB", "M": "XRP",
    "MA": "DOGE", "TA": "ADA", "RB": "AVAX", "SA": "LINK", "RU": "LTC",
}

specs = json.load(open(SPECS_PATH, encoding="utf-8"))["specs"]
out = {}
for sym, mask in MASK_FILE.items():
    fp = DATA_DIR / f"{mask}_USDT_USDT-5m-futures.feather"
    if not fp.exists():
        print(f"[SKIP] {sym}: {fp.name} 不存在")
        continue
    df = pd.read_feather(fp)
    closes = df["close"].astype(float)
    spec = specs[sym]
    mult = float(spec["multiplier"])
    fee = spec.get("actual_fee") or spec.get("user_ref_fee")
    addon = float(fee.get("addon_per_side_per_lot", 0.0))

    median = float(closes.median())
    dev = ((closes - median) / median) * 100
    # 单边费用：开 + 平昨（保守侧），固定额含 addon；ratio 按基准价折算
    if fee["mode"] == "fixed":
        open_fee = float(fee["open"]) + addon
        close_fee = float(fee["close_yday"]) + addon
    else:
        open_fee = median * mult * float(fee["open"]) + addon
        close_fee = median * mult * float(fee["close_yday"]) + addon
    side_fee = (open_fee + close_fee) / 2
    equiv = side_fee / (median * mult)

    # 误差量化（固定额品种）：价格 +25%/-25% 时费用误差
    if fee["mode"] == "fixed":
        err_up = (open_fee / (median * 1.25 * mult)) / (open_fee / (median * mult)) - 1
        err_dn = (open_fee / (median * 0.75 * mult)) / (open_fee / (median * mult)) - 1
    else:
        err_up = err_dn = 0.0

    out[sym] = {
        "mask": mask,
        "median_price": round(median, 4),
        "dev_pct": {"min": round(float(dev.min()), 2),
                    "median": round(float(dev.median()), 2),
                    "max": round(float(dev.max()), 2)},
        "open_fee_yuan": round(open_fee, 4),
        "close_fee_yuan": round(close_fee, 4),
        "side_fee_yuan": round(side_fee, 4),
        "equiv_fee_ratio": round(equiv, 10),
        "err_pct_at_plus25": round(err_up * 100, 2),
        "err_pct_at_minus25": round(err_dn * 100, 2),
    }
    print(f"[OK] {sym}: median={median:.2f} dev=[{out[sym]['dev_pct']['min']}%,"
          f"{out[sym]['dev_pct']['median']}%,{out[sym]['dev_pct']['max']}%] "
          f"side_fee={side_fee:.3f} equiv={equiv:.8f}")

outpath = ROOT / "scripts" / "equiv_fee_stats.json"
with open(outpath, "w", encoding="utf-8") as f:
    json.dump(out, f, ensure_ascii=False, indent=2)
print(f"[DONE] -> {outpath}")

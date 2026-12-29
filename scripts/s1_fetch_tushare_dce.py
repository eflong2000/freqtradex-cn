# -*- coding: utf-8 -*-
"""S1 · tushare fut_trade_param_dce 拉大商所官方交易参数（JM/M）
token 从 HKCU 注册表 TUSHARE_TOKEN 读取
"""
import json
import os
import sys
import winreg

# 注册表读 token
k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Environment")
token, _ = winreg.QueryValueEx(k, "TUSHARE_TOKEN")
winreg.CloseKey(k)

import tushare as ts

ts.set_token(token)
pro = ts.pro_api()

# 拉最近交易日 DCE 全合约参数（JM2705/M2705 主力）
out = {}
for code in ("JM2705.DCE", "M2705.DCE"):
    try:
        df = pro.fut_trade_param_dce(ts_code=code)
        if df is not None and len(df):
            row = df.iloc[0]
            out[code] = {
                "trade_date": str(row.get("trade_date", "")),
                "spec_buy_rate": float(row.get("spec_buy_rate", 0)),
                "spec_sell_rate": float(row.get("spec_sell_rate", 0)),
                "hedge_buy_rate": float(row.get("hedge_buy_rate", 0)),
                "hedge_sell_rate": float(row.get("hedge_sell_rate", 0)),
                "rise_limit_rate": float(row.get("rise_limit_rate", 0)),
                "fall_limit_rate": float(row.get("fall_limit_rate", 0)),
                "rise_limit": float(row.get("rise_limit", 0)),
                "fall_limit": float(row.get("fall_limit", 0)),
            }
            print(f"[OK] {code}: {out[code]}")
        else:
            print(f"[EMPTY] {code}")
    except Exception as e:
        print(f"[FAIL] {code}: {e}")

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "tushare_dce_param.json"),
          "w", encoding="utf-8") as f:
    json.dump(out, f, ensure_ascii=False, indent=2)
print("[DONE]")

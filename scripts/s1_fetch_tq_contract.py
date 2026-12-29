# -*- coding: utf-8 -*-
"""S1 规格表 · 天勤 quote 字段参照采集（字段结构参照层）
10 品种: AU/AG/JM/SC/M/MA/TA/RB/SA/RU
tqsdk 3.10 无合约规格接口（multiplier/保证金率/手续费不可得），仅行情层字段：
  upper_limit/lower_limit（当日涨跌停价）、pre_settlement、trading_time、
  underlying_symbol、ins_class。规格字段由交易所官网做主锚。
"""
import json
import os

try:
    import winreg
    _k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Environment")
    for _name in ("TQ_USER", "TQ_PASSWORD"):
        if _name not in os.environ:
            try:
                _v, _ = winreg.QueryValueEx(_k, _name)
                os.environ[_name] = _v
            except OSError:
                pass
    winreg.CloseKey(_k)
except ImportError:
    pass

from tqsdk import TqApi, TqAuth

SYMBOLS = ["AU", "AG", "JM", "SC", "M", "MA", "TA", "RB", "SA", "RU"]
EXCH = {"AU": "SHFE", "AG": "SHFE", "RB": "SHFE", "RU": "SHFE",
        "JM": "DCE", "M": "DCE", "SC": "INE",
        "MA": "CZCE", "TA": "CZCE", "SA": "CZCE"}

api = TqApi(auth=TqAuth(os.environ["TQ_USER"], os.environ["TQ_PASSWORD"]))

out = {}
for sym in SYMBOLS:
    # 郑商所产品代码大写（KQ.m@CZCE.MA），其余小写
    _code = sym.upper() if EXCH[sym] == "CZCE" else sym.lower()
    q = api.get_quote(f"KQ.m@{EXCH[sym]}.{_code}")
    # 等主力合约代码 + 行情就绪
    import time
    t0 = time.time()
    while time.time() - t0 < 30:
        api.wait_update(deadline=3)
        if q.underlying_symbol and str(q.pre_settlement) not in ("", "nan"):
            break
    out[sym] = {
        "symbol": sym,
        "exchange": EXCH[sym],
        "main_contract": q.underlying_symbol,
        "product_id": q.product_id,
        "ins_class": q.ins_class,
        "upper_limit": float(q.upper_limit),
        "lower_limit": float(q.lower_limit),
        "pre_settlement": float(q.pre_settlement),
        "last_price": float(q.last_price) if str(q.last_price) != "nan" else None,
        "trading_time_day": [[t[0], t[1]] for t in q.trading_time.day],
        "trading_time_night": [[t[0], t[1]] for t in q.trading_time.night],
        "datetime": str(q.datetime),
    }
    print(f"[OK] {sym} main={q.underlying_symbol} presettle={q.pre_settlement} "
          f"up={q.upper_limit} down={q.lower_limit}")

api.close()

outpath = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tq_quote_ref.json")
with open(outpath, "w", encoding="utf-8") as f:
    json.dump(out, f, ensure_ascii=False, indent=2)
print(f"[DONE] -> {outpath}")

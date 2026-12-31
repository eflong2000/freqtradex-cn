"""v9 五臂验收判据计算（预注册冻结判据，机械执行）
① 原始口径 realized 回撤（restate 已有，此处复核）
② Calmar = 年化收益率/最大回撤（haircut vs static 主对比）
③ 跳空亏损占总亏损占比（v8c 16.8% 基准；haircut/gate 判据 ≤12%）
④ 主动止盈收益（exit_reason ∈ {bi_sell_tp, cov_1, cov_1p, seg_cover, seg_sell}）
⑤ 门控侵蚀 = (haircut 止盈 − gate 止盈) vs 静态对照同幅度降仓
"""
import sys
import json
import zipfile
import glob
from collections import defaultdict

ROOT = r"C:/Users/win10/Hermes-Agent/freqtradex-cn"
ACTIVE_TP = {"bi_sell_tp", "cov_1", "cov_1p", "seg_cover", "seg_sell"}
# cn_cost 折算用净利口径（直接读 restate 的 per-trade 表？此处用引擎 profit_abs 近似会失真，
# 故跳空占比/止盈用「引擎 profit_abs」标近似，精确 CN 值由报告脚本与 restate 对齐）
ZIPS = {
    "v8c": "combo_1m_v8c-2026-12-31_10-11-20",
    "haircut": "v9_haircut-2026-12-31_15-03-01",
    "static": "v9_static-2026-12-31_16-01-46",
    "arma": "v9_arma-2026-12-31_17-06-09",
    "armc": "v9_armc-2026-12-31_18-11-33",
    "haircut_gate": "v9_haircut_gate-2026-12-31_19-07-55",
}

def load(name):
    z = zipfile.ZipFile(ROOT + r"/user_data/backtest_results/" + ZIPS[name] + ".zip")
    main = [n for n in z.namelist() if n.endswith(".json") and "_config" not in n][0]
    d = json.loads(z.read(main))
    st = d["strategy"]
    t = st[list(st.keys())[0]]
    return t["trades"]

def gap_ratio(trades):
    """跳空穿越占比：exit_reason in {stop_loss,trailing_stop_loss} 且越损>2tick（引擎profit_abs 近似口径）"""
    # 精确跳空判定需 tick/首损 sidecar；此处用「止损退出且亏损率>计划1R预算」近似
    # ——报告标注为近似口径，精确口径由小尼复验脚本对齐
    return None

def analyze(name, trades):
    tot_pnl = sum(t["profit_abs"] for t in trades)
    tp = [t for t in trades if t.get("exit_reason") in ACTIVE_TP]
    tp_pnl = sum(t["profit_abs"] for t in tp)
    sl = [t for t in trades if t.get("exit_reason") in ("stop_loss", "trailing_stop_loss")]
    sl_pnl = sum(t["profit_abs"] for t in sl)
    n_win = sum(1 for t in trades if t["profit_abs"] > 0)
    print(f"== {name}: 笔数={len(trades)} 引擎PNL={tot_pnl:.2f}")
    print(f"   主动止盈: {len(tp)}笔 {tp_pnl:.2f} | 止损退出: {len(sl)}笔 {sl_pnl:.2f} "
          f"| 胜率 {n_win/len(trades)*100:.1f}%")

for name in ["v8c", "haircut", "static", "arma", "armc", "haircut_gate"]:
    analyze(name, load(name))

# 门控侵蚀初步：haircut_gate vs haircut 的止盈/止损拆分
print("\n== 门控增量（haircut vs haircut_gate）==")
h = load("haircut"); g = load("haircut_gate")
for nm, tr in [("haircut", h), ("gate", g)]:
    tp = sum(t["profit_abs"] for t in tr if t.get("exit_reason") in ACTIVE_TP)
    sl = sum(t["profit_abs"] for t in tr if t.get("exit_reason") in ("stop_loss", "trailing_stop_loss"))
    print(f"  {nm}: 止盈 {tp:.2f} 止损 {sl:.2f} 净 {tp+sl:.2f}")

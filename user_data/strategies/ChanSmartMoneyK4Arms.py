# -*- coding: utf-8 -*-
"""第四刀 K4 子类（小克 01-01 冻结版 knife4 · 单变量 ablation）

- K4A1（主验收臂）：止损锚 = prev_close ± 1.5×ATR(20)（前收 ATR）
- K4A2（对照臂）：止损锚 = entry ± 1.5×ATR(20)（入场 ATR）
- K4B1（探索臂）：进场筛选 = 量比（信号 bar 成交量 > 前 20 根均量 ×1.5）
- K4B2（探索臂）：进场筛选 = TSI > 0.8（标准 TSI 25/13）
- K4B3（探索臂）：进场筛选 = 1h 同向（定义待小克确认后落）
基线 A0 = ChanSmartMoneyStrategyCN（K4 全 None，v8c 原样）七年重跑。

验收（冻结版 §4）：主臂制——仅 A1 按分支内 AND（expectancy≥0.05R 且 PF 不降 /
PF≥0.1 且 expectancy 不降）签收；A2/B1/B2/B3 过线只记观察。
"""
from ChanSmartMoneyStrategyCN import ChanSmartMoneyStrategyCN


class ChanSmartMoneyK4A1(ChanSmartMoneyStrategyCN):
    K4_STOP_ANCHOR = "prev_close_atr"


class ChanSmartMoneyK4A2(ChanSmartMoneyStrategyCN):
    K4_STOP_ANCHOR = "entry_atr"


class ChanSmartMoneyK4B1(ChanSmartMoneyStrategyCN):
    K4_ENTRY_FILTER = "volume_ratio"


class ChanSmartMoneyK4B2(ChanSmartMoneyStrategyCN):
    K4_ENTRY_FILTER = "tsi"


class ChanSmartMoneyK4B3(ChanSmartMoneyStrategyCN):
    K4_ENTRY_FILTER = "multi_tf"

    def informative_pairs(self):
        """B3 多周期：声明 1h informative 数据（10 伪装 pair × 1h）。"""
        return [(p, "1h") for p in ChanSmartMoneyStrategyCN.PAIR2SYM.keys()]

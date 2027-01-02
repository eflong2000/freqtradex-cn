# -*- coding: utf-8 -*-
"""第五刀 E 子类（小克 01-02 knife5 · 离场结构 ablation）

- E1（主臂）：逻辑性证伪——方向标识翻转状态（chan_bsp_last 方向）持续 N=12 根已完成 bar
  主动离场（不等触及结构首损）。
- E3（主臂）：trailing 确认窗口——trailing 触发后 stop 冻结、连续 M=3 根已完成 bar 仍在
  线外才离场；确认窗口期间首损先触发。
- E2（诊断臂）：时间性强制退出（撤主臂降诊断，只报分布不作签收判据，落码另议）。

基线 A0 = ChanSmartMoneyStrategyCN（E 全 False，v8c 原样）。E 钩子与 K4/V9 正交。
"""
from ChanSmartMoneyStrategyCN import ChanSmartMoneyStrategyCN


class ChanSmartMoneyE1(ChanSmartMoneyStrategyCN):
    E1_ENABLED = True


class ChanSmartMoneyE3(ChanSmartMoneyStrategyCN):
    E3_ENABLED = True

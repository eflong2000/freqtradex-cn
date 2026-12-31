"""v9 对照臂：静态等比例降仓（乘数 0.1484=v8c 笔数加权 9 品种口径，AU 0 笔不参与）
全品种统一乘数，使平均仓位缩减幅度与 haircut 主臂对齐。
"""
from ChanSmartMoneyStrategyCN import ChanSmartMoneyStrategyCN


class ChanSmartMoneyV9Static(ChanSmartMoneyStrategyCN):
    V9_MODE = "static"

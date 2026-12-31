"""v9 附加子臂：haircut + 时段门控（休市前 1h 不开新仓）
与 haircut 单用对比增量；不单独占 N_eff。门控=事前减少跨休市暴露，已持仓不追平。
"""
from ChanSmartMoneyStrategyCN import ChanSmartMoneyStrategyCN


class ChanSmartMoneyV9HaircutGate(ChanSmartMoneyStrategyCN):
    V9_MODE = "haircut_gate"

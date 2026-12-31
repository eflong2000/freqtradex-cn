"""v9 探索臂 ArmC：静态减半（组合 4%→2%、品种 2%→1%、单笔 1.5% 不动）
仅作 ArmA 的增量基准，不是 haircut 的对照。
"""
from ChanSmartMoneyStrategyCN import ChanSmartMoneyStrategyCN


class ChanSmartMoneyV9ArmC(ChanSmartMoneyStrategyCN):
    V9_MODE = "armc"

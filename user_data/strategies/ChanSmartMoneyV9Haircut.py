"""v9 主臂：跳空 haircut（解释 B，P99 品种特定，预注册 12-31 冻结）
有效风险预算 = 名义风险预算 × scale[sym]，scale = stop_med/(stop_med+extra_P99)。
"""
from ChanSmartMoneyStrategyCN import ChanSmartMoneyStrategyCN


class ChanSmartMoneyV9Haircut(ChanSmartMoneyStrategyCN):
    V9_MODE = "haircut"

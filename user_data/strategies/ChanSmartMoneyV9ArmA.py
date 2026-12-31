"""v9 探索臂 ArmA：回撤分层触发降仓（不计 N_eff，不签收依据）
档位 5/10/15 → 0.75/0.5/0.25，乘在组合 4%/2% 上（单笔 1.5% 不动），对称恢复。
DD 口径 abs/原始权益 1M（名义钱包口径，running peak 策略层跟踪）。
"""
from ChanSmartMoneyStrategyCN import ChanSmartMoneyStrategyCN


class ChanSmartMoneyV9ArmA(ChanSmartMoneyStrategyCN):
    V9_MODE = "arma"

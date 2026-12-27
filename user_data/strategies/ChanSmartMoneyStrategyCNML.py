"""ChanSmartMoneyStrategyCNML —— ML 开关对比实验副本（龙哥 12-27 指令：测试 ML 门控是否改善 CN 结果）

口径声明（写死）：
  1. 仅在 ChanSmartMoneyStrategyCN 上把 enable_ml_gate 从 False 改为 True，
     其余全部继承（killzone 中性化 / 涨跌停约束 / 换月剔除数据 / BTC 锚中性化）
  2. 使用上游 Binance 币圈预训练 ml_best_long.joblib **跨域直用，未用 CN 数据重训**
  3. 门控只作用多头 enter_long（ml_proba >= 0.65），空头不受影响（上游原设计）
  4. 本文件仅用于 A/B 对比实验，**不构成 ML 门控部署授权**——
     收官铁律不变（上游 OOF 判别力未证实 AUC 0.491；且预训练域=币圈≠国内期货）

预期（假设，待实测）：CN 数据特征分布与 Binance 训练分布偏移，proba 分布可能
整体偏低（门槛过滤掉大部分多头信号）或整体偏高（门槛形同虚设）——实验目的
正是用数据回答「跨域直用是否有增益」。
"""
from ChanSmartMoneyStrategyCN import ChanSmartMoneyStrategyCN


class ChanSmartMoneyStrategyCNML(ChanSmartMoneyStrategyCN):
    enable_ml_gate = True  # 唯一变量：ML 门控开

"""ChanSmartMoneyStrategyCN —— freqtradeX 主力策略的国内期货版（Phase 2 smoke 用）

与上游 ChanSmartMoneyStrategy 的差异（全部显式声明，口径先写死）：
  1. ML 门控默认关（enable_ml_gate=False）——收官铁律：ML 门控 OOF 判别力未证实
     （AUC 0.491），运行不部署；代码全量保留（D2=A），升级=今后另立项
  2. BTC 市场锚中性化（smc_btc_trend=0）——国内期货无加密市场锚；
     regime 替代方案（涨跌停/换月/夜盘）在 Phase 2.2 单独写死，此处仅 smoke 跑通
  3. 无 funding rate——上游策略若读 funding 数据按 0 处理（Phase 2.2 核对）

上游原文件（ChanSmartMoneyStrategy.py）一字不改，本文件为唯一国内化入口。
"""
from ChanSmartMoneyStrategy import ChanSmartMoneyStrategy


class ChanSmartMoneyStrategyCN(ChanSmartMoneyStrategy):
    # 收官铁律（2026-12-26 五轮收官定性）：ML 门控不构成部署依据，运行默认关
    enable_ml_gate = False

    # 国内期货无 BTC 市场锚：不加载 informative pair，_add_btc_regime 直写中性列
    market_anchor_pair = None

    def informative_pairs(self):
        return []

    def _add_btc_regime(self, df, metadata):
        # 中性直通：BTC 闸门失效（0 既不满足强势也不满足弱势），全通道无市场锚门控
        # regime 重做（Phase 2.2）：涨跌停/换月/夜盘分段的市场状态定义
        df["smc_btc_trend"] = 0
        return df

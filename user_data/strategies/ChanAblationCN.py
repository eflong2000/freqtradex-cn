"""ChanAblationCN —— 消融开关矩阵策略（Phase 3 消融阶段用，非生产）

与上游 ChanSmartMoneyStrategy.populate_entry_trend（L405-460）逻辑同构，
三闸门做成类属性开关；上游文件一字不改（消融复制的逻辑，上游改版需同步本文件）。

开关语义：
  smc_gate=True  → 空头趋势通道(3a/3b)需 bear_score >= smc_score_required（SMC 流动性共振）
  btc_gate=True  → 市场锚闸门：多头1p需 btc_t>=0、空头3a需 btc_t<=0（BTC/AU 锚 regime）
                   False=中性化（smc_btc_trend 恒 0，闸门恒放行）
  ml_gate=True   → 多头 ml_proba>=0.65（ML 质量门控；跨域直用已证伪，见 CNML 实验）
  killzone_hours → CN 已中性化置空，消融变体继承 CN 默认
"""
from ChanSmartMoneyStrategyCN import ChanSmartMoneyStrategyCN

import pandas as pd

# 三档消融预置（p3_ablation.py 按此矩阵跑）
ABLATION_PRESETS = {
    "base":       {"smc_gate": True,  "btc_gate": False, "ml_gate": False},  # = CN 现状基线
    "no_smc":     {"smc_gate": False, "btc_gate": False, "ml_gate": False},  # 关空头SMC共振
    "btc_gate":   {"smc_gate": True,  "btc_gate": True,  "ml_gate": False},  # 开市场锚(AU占位)
    "ml_gate":    {"smc_gate": True,  "btc_gate": False, "ml_gate": True},   # = CNML 实验
}


class ChanAblationCN(ChanSmartMoneyStrategyCN):
    smc_gate = True
    btc_gate = False
    ml_gate = False

    # btc_gate=True 时需要锚数据（AU 占位，同 CNML 口径）
    market_anchor_pair = "BTC/USDT:USDT"

    def informative_pairs(self):
        return [("BTC/USDT:USDT", "1h")] if self.btc_gate else []

    def _add_btc_regime(self, df, metadata):
        if not self.btc_gate:
            df["smc_btc_trend"] = 0
            return df
        # 锚数据 MA20 regime（与上游同口径；锚=AU 数据占位）
        btc = self.dp.get_pair_dataframe(self.market_anchor_pair, self.timeframe)
        if btc is not None and len(btc) > 30:
            trend = (btc["close"] >= btc["close"].rolling(20).mean()).astype(int).replace(0, -1)
            btc_t = pd.Series(index=df["date"])
            merged = df[["date"]].merge(
                pd.DataFrame({"date": btc["date"], "t": trend.values}),
                on="date", how="left",
            )
            df["smc_btc_trend"] = merged["t"].fillna(0).astype(int).values
        else:
            df["smc_btc_trend"] = 0
        return df

    def populate_entry_trend(self, dataframe, metadata):
        # 与上游 L405-460 同构 + 三开关 + CN 涨跌停过滤
        bull_score = (
            dataframe["smc_sweep_bull_recent"] * 2
            + dataframe["smc_fvg_bull"]
            + dataframe["smc_killzone"]
        )
        bear_score = (
            dataframe["smc_sweep_bear_recent"] * 2
            + dataframe["smc_fvg_bear"]
            + dataframe["smc_killzone"]
        )
        sell_trend = dataframe["chan_bsp_sshort_tag"].str.contains("3a|3b", na=False)
        long_ok = dataframe["chan_bsp_buy"] == 1
        short_ok = (dataframe["chan_bsp_sshort"] == 1) & (
            (~sell_trend) | (bear_score >= self.smc_score_required)
        )
        if not self.smc_gate:
            # 移除 SMC 共振门槛：空头 3a/3b 直通
            short_ok = dataframe["chan_bsp_sshort"] == 1
        dataframe["enter_long"] = long_ok.astype(int)
        dataframe.loc[long_ok, "enter_tag"] = "smc_" + dataframe["chan_bsp_buy_tag"]
        dataframe["enter_short"] = short_ok.astype(int)
        dataframe.loc[short_ok, "enter_tag"] = "smc_" + dataframe["chan_bsp_sshort_tag"]

        if "smc_btc_trend" in dataframe.columns and self.btc_gate:
            btc_t = dataframe["smc_btc_trend"]
            long_is_1p = dataframe["chan_bsp_buy_tag"].str.contains("1p", na=False)
            short_is_3a = dataframe["chan_bsp_sshort_tag"].str.contains("3a", na=False)
            dataframe["enter_long"] = (
                dataframe["enter_long"] & ((btc_t >= 0) | ~long_is_1p)
            ).astype(int)
            dataframe["enter_short"] = (
                dataframe["enter_short"] & ((btc_t <= 0) | ~short_is_3a)
            ).astype(int)

        if self.ml_gate and "ml_proba" in dataframe.columns:
            ml_ok = dataframe["ml_proba"] >= self.ml_proba_threshold
            dataframe["enter_long"] = (dataframe["enter_long"] & ml_ok).astype(int)
            dataframe.loc[dataframe["enter_long"] == 1, "enter_tag"] = (
                "ml_" + dataframe["chan_bsp_buy_tag"]
            )

        # CN 涨跌停过滤（继承口径）
        dataframe["enter_long"] = (dataframe["enter_long"] & ~dataframe["cn_limit_hit"]).astype(int)
        dataframe["enter_short"] = (dataframe["enter_short"] & ~dataframe["cn_limit_hit"]).astype(int)
        return dataframe

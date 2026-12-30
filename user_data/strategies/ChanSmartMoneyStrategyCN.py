"""ChanSmartMoneyStrategyCN —— freqtradeX 主力策略的国内期货版（Phase 2.2 国内化）

与上游 ChanSmartMoneyStrategy 的差异（全部显式声明，口径先写死）：
  1. ML 门控默认关（enable_ml_gate=False）——收官铁律：ML 门控 OOF 判别力未证实
     （AUC 0.491），运行不部署；代码全量保留（D2=A），升级=今后另立项
  2. BTC 市场锚中性化（smc_btc_trend=0）——国内期货无加密市场锚；
     regime 替代方案（涨跌停/换月/夜盘）Phase 2.2 逐步落，killzone 一并重定义（码哥 P2-3 挂账）
  3. 无 funding rate——策略代码零 funding 引用；引擎层数据缺失自动按 0（已核对，无改动）
  4. 换月剔除窗口——数据层已剔除（scripts/tqsdk_to_freqtrade.py --roll-records，
     双源=官方切换∪OI反超，zone=[b-12,b+11] 24 根 5m；龙哥 12-27 裁死：剔除不向前复权）
  5. 涨跌停约束——cn_limit_hit 过滤入出场信号（口径见 LIMIT_PCT 注释）

上游原文件（ChanSmartMoneyStrategy.py）一字不改，本文件为唯一国内化入口。
"""
from ChanSmartMoneyStrategy import ChanSmartMoneyStrategy

from cn_cost import get_margin_rate, get_multiplier, get_price_tick, max_lots_nominal

# 伪装 pair → 品种 反查（与 scripts/tqsdk_to_freqtrade.py CN_MASK_MAP 镜像，改动须同步两处）
PAIR2SYM = {
    "BTC/USDT:USDT": "AU",
    "ETH/USDT:USDT": "AG",
    "SOL/USDT:USDT": "JM",
    "BNB/USDT:USDT": "SC",
    "XRP/USDT:USDT": "M",
    "DOGE/USDT:USDT": "MA",
    "ADA/USDT:USDT": "TA",
    "AVAX/USDT:USDT": "RB",
    "LINK/USDT:USDT": "SA",
    "LTC/USDT:USDT": "RU",
}


class ChanSmartMoneyStrategyCN(ChanSmartMoneyStrategy):
    # 收官铁律（2026-12-26 五轮收官定性）：ML 门控不构成部署依据，运行默认关
    enable_ml_gate = False

    # 国内期货无 BTC 市场锚：不加载 informative pair，_add_btc_regime 直写中性列
    market_anchor_pair = None

    # killzone 中性化（龙哥 12-27 裁：临时禁用优先于错位使用）——
    # 上游 killzone_hours=(7,8,13,14,15,16) UTC 为伦敦/纽约开盘时段，与国内交易时段
    # （日盘 01:00-07:00 UTC / 夜盘 13:00-18:30 UTC）系统性错位：活跃时段被误过滤、
    # 非活跃时段被误放行。置空 → smc_killzone 恒 0 → 空头 3a/3b 闸门回到
    # 「无 killzone 贡献」基线。国内 killzone 定义随 regime 重做（Phase 2.2 后续）一并落。
    killzone_hours = ()

    # 涨跌停幅度（现行交易所规则近似值；历史分段+官方核验留 Phase 3.2+）：
    # AU 沪金8% / AG 沪银9% / JM 焦煤8% / SC 原油8% / M 豆粕6% / MA 甲醇7% /
    # TA PTA6% / RB 螺纹5% / SA 纯碱7% / RU 橡胶6%
    LIMIT_PCT = {
        "AU": 0.08, "AG": 0.09, "JM": 0.08, "SC": 0.08, "M": 0.06,
        "MA": 0.07, "TA": 0.06, "RB": 0.05, "SA": 0.07, "RU": 0.06,
    }

    def informative_pairs(self):
        return []

    def _add_btc_regime(self, df, metadata):
        # 中性直通：BTC 闸门失效（0 既不满足强势也不满足弱势），全通道无市场锚门控
        # regime 重做（Phase 2.2）：涨跌停/换月/夜盘分段的市场状态定义 + killzone 重定义
        df["smc_btc_trend"] = 0
        return df

    # ---- 涨跌停约束 ----
    # 口径（近似，写死）：单根 bar 涨跌幅度 ≥ limit_pct，或 open 相对前收跳空 ≥ limit_pct
    # （两大触板形态近似：盘中封板 / 开盘即封板）。逐品种阈值用现行规则；
    # 真实涨跌停价=昨结算价×(1±N%)，历史分段与官方核验留 Phase 3.2+。
    def _add_cn_limit(self, df, metadata):
        sym = PAIR2SYM.get(metadata["pair"], "AU")
        lim = self.LIMIT_PCT.get(sym, 0.10)
        prev_close = df["close"].shift(1)
        bar_ret = df["close"].pct_change().abs()
        gap_ret = (df["open"] / prev_close - 1).abs()
        df["cn_limit_hit"] = ((bar_ret >= lim) | (gap_ret >= lim)).fillna(False)
        return df

    def populate_indicators(self, dataframe, metadata):
        dataframe = super().populate_indicators(dataframe, metadata)
        dataframe = self._add_cn_limit(dataframe, metadata)
        return dataframe

    def populate_entry_trend(self, dataframe, metadata):
        dataframe = super().populate_entry_trend(dataframe, metadata)
        # 触板 bar 信号不可成交（封板无法入场）
        dataframe["enter_long"] = (dataframe["enter_long"] & ~dataframe["cn_limit_hit"]).astype(int)
        dataframe["enter_short"] = (dataframe["enter_short"] & ~dataframe["cn_limit_hit"]).astype(int)
        return dataframe

    def populate_exit_trend(self, dataframe, metadata):
        dataframe = super().populate_exit_trend(dataframe, metadata)
        # 触板 bar 出场信号同样不可成交（封板无法出场）
        if "exit_long" in dataframe.columns:
            dataframe["exit_long"] = (dataframe["exit_long"] & ~dataframe["cn_limit_hit"]).astype(int)
        if "exit_short" in dataframe.columns:
            dataframe["exit_short"] = (dataframe["exit_short"] & ~dataframe["cn_limit_hit"]).astype(int)
        return dataframe

    def custom_exit(self, pair, trade, current_time, current_rate, current_profit, **kwargs):
        # 触板 bar 不出场（涨跌停无法成交；止损/止盈顺延到下一可成交 bar）
        df, _ = self.dp.get_analyzed_dataframe(pair, self.timeframe)
        row = df.loc[df["date"] == current_time]
        if not row.empty and "cn_limit_hit" in row.columns and bool(row.iloc[0]["cn_limit_hit"]):
            return None
        return super().custom_exit(pair, trade, current_time, current_rate, current_profit, **kwargs)

    # ---- 滑点（跳数滑点法 · Phase 3.2 S3 落码）----
    # 落点：custom_entry_price / custom_exit_price / custom_stoploss（策略层，不触
    #   scripts/pipeline/ 管道层）。
    # 引擎事实：freqtrade 回测原生无滑点（官方文档 + Issue #13575，backtesting 无
    #   slippage 参数）→ 滑点只能经策略层成交价/止损价回调实现。
    # 引擎覆盖边界（backtesting.py:878-881 实读）：custom_exit_price 只在
    #   exit_type∈(EXIT_SIGNAL, CUSTOM_EXIT, PARTIAL_EXIT) 调用；STOP_LOSS/
    #   TRAILING_STOP_LOSS 走 custom_stoploss（本类覆盖推价），FORCE_EXIT 按 bar
    #   open 成交（引擎硬路径，无回调，0.52% 占比记录在案）。
    # 方向语义：多开买贵(+N跳)/多平卖便宜(-N跳)/多止损卖便宜(止损价下推)；
    #   空开卖便宜(-N跳)/空平买贵(+N跳)/空止损买贵(止损价上推)。
    # 档位：类属性可覆写（默认 1 跳；0=关闭滑点）。验收锚见 tests/test_cn_slippage.py。
    entry_slippage_ticks = 1
    exit_slippage_ticks = 1

    def _tick_of(self, pair: str) -> float:
        """伪装 pair → 品种 tick。未知 pair fail-loud（不静默回退 AU）。"""
        sym = PAIR2SYM[pair]  # KeyError = 未知 pair，与 get_price_tick 行为一致
        return get_price_tick(sym)

    def custom_entry_price(self, pair, trade, current_time, proposed_rate,
                           entry_tag, side, **kwargs):
        n = self.entry_slippage_ticks
        if n == 0:
            return proposed_rate
        tick = self._tick_of(pair)
        direction = 1 if side == "long" else -1
        return proposed_rate + direction * n * tick

    def custom_exit_price(self, pair, trade, current_time, proposed_rate,
                          current_profit, exit_tag, **kwargs):
        n = self.exit_slippage_ticks
        if n == 0:
            return proposed_rate
        tick = self._tick_of(pair)
        direction = -1 if not trade.is_short else 1
        return proposed_rate + direction * n * tick

    def custom_stoploss(self, pair, trade, current_time, current_rate,
                        current_profit, after_fill, **kwargs):
        """覆盖上游 custom_stoploss：止损类出场（STOP_LOSS/TRAILING_STOP_LOSS，
        约 89.7% 出场）不走 custom_exit_price → 滑点在此推价。
        推价方向：多头止损卖出卖便宜 → 止损价下推 N×tick；空头止损买入买贵 →
        止损价上推 N×tick。比率增量 = N×tick/current_rate×leverage（多空同式）。
        边界：r<=0（立即离场信号）不推价。"""
        r = super().custom_stoploss(pair, trade, current_time, current_rate,
                                    current_profit, after_fill, **kwargs)
        n = self.exit_slippage_ticks
        if r is None or n == 0 or r <= 0 or current_rate <= 0:
            return r
        tick = self._tick_of(pair)
        return r + n * tick / current_rate * trade.leverage

    # ---- 整数手 + 保证金约束（Phase 3.2 S3）----
    # 落点：custom_stake_amount（策略层，不触管道层）。
    # 语义评估（S3 第五项「tradable_balance 语义」，2026-12-30 实读源码结论）：
    #   freqtrade wallets.validate_stake_amount：stake 上限 = min(exchange_max,
    #   get_available_stake_amount())——可用余额是保证金口径，**不随 leverage 放大**；
    #   stake < min_stake 会被 clamp 到 min_stake（微量仓），**返回 0 才拒单**
    #   （`stake_amount <= 0 → ignoring possible trade`）。
    #   ⇒ 整数手按「名义单价 = 现价×乘数」约束（保守于真实保证金约束：真实可开
    #     floor(余额/(名义×保证金率)) 手，引擎只放 floor(余额/名义) 手）；保证金率
    #     不引入 leverage 回调（引擎上限不放大），保留在 cn_cost 保证金占用计算。
    #   不足一手名义 → 返回 0.0 拒单（不返回 min×0.5——会被 clamp 成微量仓，端到端
    #   验证 2026-12-30_00-24-23.zip 曾抓出 AU 7 笔微量仓即此因）。
    def custom_stake_amount(self, pair, current_time, current_rate, proposed_stake,
                            min_stake, max_stake, leverage, entry_tag, side, **kwargs):
        sym = PAIR2SYM[pair]  # 未知 pair fail-loud
        lots = max_lots_nominal(sym, current_rate, max_stake)
        if lots <= 0:
            return 0.0  # 引擎「stake <= 0 → ignoring possible trade」拒单
        mult = get_multiplier(sym)
        return lots * current_rate * mult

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

import json
import os
from typing import Optional

import pandas as pd
from freqtrade.persistence import Trade
from freqtrade.strategy import stoploss_from_absolute

from cn_cost import (get_margin_rate, get_multiplier, get_price_tick,
                     max_lots_for_budget, to_original_equity)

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

    def __init__(self, config):
        super().__init__(config)
        # 用户 12-30 14:47 口径：单笔风险=进场后首张止损单触发亏损。
        # after_fill 首次 custom_stoploss 记录（pair → trade_id → 止损绝对价），
        # 每进程独立 sidecar（pid 区分，供并行回测多进程互不覆盖）。
        self._first_sl_by_trade = {}
        self._first_sl_path = os.path.join(
            "user_data/backtest_results", f"_first_sl_{os.getpid()}.json")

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
        if self.K4_ENTRY_FILTER == "tsi":
            # 标准 TSI 双平滑（25/13 经典参数）：TSI=100×EMA(EMA(mom,25),13)/
            # EMA(EMA(|mom|,25),13)。冻结阈值 >0.8（B2 冻结版）。基线不算（列不增）。
            mom = dataframe["close"].diff()
            s1 = mom.ewm(span=25, adjust=False).mean()
            s2 = s1.ewm(span=13, adjust=False).mean()
            a1 = mom.abs().ewm(span=25, adjust=False).mean()
            a2 = a1.ewm(span=13, adjust=False).mean()
            dataframe["tsi"] = 100.0 * s2 / a2.replace(0, float("nan"))
        elif self.K4_ENTRY_FILTER == "multi_tf":
            # B3 1h 同向（小克 08:54 钉死定义）：最近一根已完结 1h bar 的 close 对
            # 1h MA20（SMA，最近 20 根已完结 1h 收盘价简单平均）；多头 close>MA20 /
            # 空头 close<MA20，相等=不确认（fail-closed）；「已完结」=该 1h bar 收盘
            # 时刻 ≤ 5m 信号 bar 收盘时刻（无未来函数）；只闸进场不闸平仓。
            pair = metadata["pair"]
            h1 = self.dp.get_pair_dataframe(pair, "1h")
            if h1 is None or len(h1) == 0:
                dataframe["mtf_long_ok"] = False
                dataframe["mtf_short_ok"] = False
                return dataframe
            h1 = h1.copy()
            # 精度归一：feather 1h date 是 datetime64[ms,UTC]，引擎 5m 是 [us,UTC]——
            # merge_asof 混配会静默全 NaN 或 MergeError（B3 首跑/重跑双实锤）。
            # 动态跟随引擎 dtype（不同 pandas/引擎版本 ns/us 会漂移，写死不稳）。
            h1["date"] = h1["date"].astype(dataframe["date"].dtype)
            h1["close_time"] = h1["date"] + pd.Timedelta(hours=1)  # 1h bar 收盘时刻
            h1["ma20_h"] = h1["close"].rolling(20).mean()
            d5 = dataframe[["date"]].copy()
            d5["_sig_close"] = d5["date"] + pd.Timedelta(minutes=5)  # 5m 信号 bar 收盘
            m = pd.merge_asof(
                d5.sort_values("_sig_close"),
                h1[["close_time", "close", "ma20_h"]].sort_values("close_time"),
                left_on="_sig_close", right_on="close_time", direction="backward")
            merged = m.set_index("date")[["close", "ma20_h"]]
            # 按 date 列对齐（不依赖 dataframe.index——回测 dataframe 默认 RangeIndex）
            aligned = dataframe[["date"]].merge(merged, left_on="date",
                                                right_index=True, how="left")
            dataframe["mtf_long_ok"] = (aligned["close"] > aligned["ma20_h"]).astype(bool)
            dataframe["mtf_short_ok"] = (aligned["close"] < aligned["ma20_h"]).astype(bool)
            # fail-loud：合并后须有有效值（预热外），全 NaN=对齐失败，禁静默全杀
            assert dataframe["mtf_long_ok"].notna().sum() > 0, \
                "mtf 合并全 NaN（对齐失败）"
        if self.K4_STOP_ANCHOR in ("prev_close_atr", "entry_atr"):
            # 补裁（小克 11:05，龙哥拍板）：ATR(20) 裁死 = prev_ATR——产出列名写死
            # atr20_prev = TR(20) 简单均值 .shift(1)（绝对 ATR 口径，TR=max(high-low,
            # |high-prev_close|, |low-prev_close|)，与 _ml_derived:156-162 同式）。
            # prev_ATR = 前一根 bar 的 ATR20——防冲击日（开仓 bar 当天 gap 巨大）膨胀
            # TR 推远止损；A1/A2 止损 = anchor ± 1.5×atr20_prev。基线（None）不加列。
            prev_close = dataframe["close"].shift(1)
            tr = pd.concat([
                dataframe["high"] - dataframe["low"],
                (dataframe["high"] - prev_close).abs(),
                (dataframe["low"] - prev_close).abs(),
            ], axis=1).max(axis=1)
            dataframe["atr20_prev"] = tr.rolling(20).mean().shift(1)
            # fail-loud 回归牙：锚臂产出列必须存在（防未来重构删列致静默零笔）
            assert "atr20_prev" in dataframe.columns, "atr20_prev 产出列缺失"
        return dataframe

    def _apply_k4_entry_filter(self, dataframe):
        """K4 进场筛选（单变量，一次一个条件——B1 量比 / B2 TSI；基线 None 不动）。
        独立方法便于单测（不依赖 base populate 全链）。"""
        if self.K4_ENTRY_FILTER == "volume_ratio":
            vol = dataframe["volume"]
            ok = (vol > vol.rolling(20).mean() * 1.5)
            dataframe.loc[~ok.fillna(False), ["enter_long", "enter_short"]] = 0
        elif self.K4_ENTRY_FILTER == "tsi":
            ok = dataframe["tsi"] > 0.8
            dataframe.loc[~ok.fillna(False), ["enter_long", "enter_short"]] = 0
        elif self.K4_ENTRY_FILTER == "multi_tf":
            # 多头信号用多头同向（1h close>MA20）、空头信号用空头同向（1h close<MA20）
            dataframe.loc[~dataframe["mtf_long_ok"].fillna(False), "enter_long"] = 0
            dataframe.loc[~dataframe["mtf_short_ok"].fillna(False), "enter_short"] = 0
        return dataframe

    def populate_entry_trend(self, dataframe, metadata):
        dataframe = super().populate_entry_trend(dataframe, metadata)
        # 触板 bar 信号不可成交（封板无法入场）
        dataframe["enter_long"] = (dataframe["enter_long"] & ~dataframe["cn_limit_hit"]).astype(int)
        dataframe["enter_short"] = (dataframe["enter_short"] & ~dataframe["cn_limit_hit"]).astype(int)
        return self._apply_k4_entry_filter(dataframe)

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
        # E1 逻辑性证伪：方向标识翻转状态持续 N 根已完成 bar → 主动离场（不等触及首损）
        if self.E1_ENABLED and self._e1_flip_streak(pair, trade, current_time) >= self.E1_N:
            return "e1_logic_invalid"
        return super().custom_exit(pair, trade, current_time, current_rate, current_profit, **kwargs)

    def _e1_flip_streak(self, pair, trade, current_time) -> int:
        """E1 逻辑性证伪：方向标识翻转状态连续 N 根已完成 bar 的当前计数。

        翻转状态列 = 方向标识状态（非点信号）：多头看 `chan_bsp_last` 以 `s` 开头（最近笔点是
        sshort / 空头方向）、空头看 `chan_bsp_last` 以 `b` 开头（buy / 多头方向）。从开仓后第一根
        已完成 bar 起逐根计数，翻转状态=1 则 streak+1，回 0 则清零（连续计数，非累计）。
        """
        dataframe, _ = self.dp.get_analyzed_dataframe(pair, self.timeframe)
        if dataframe is None or len(dataframe) == 0 or "chan_bsp_last" not in dataframe.columns:
            return 0
        idx = self._open_candle_index(dataframe["date"], trade.open_date_utc)
        cur = self._open_candle_index(dataframe["date"], current_time)
        if cur <= idx:
            return 0
        prefix = "s" if not trade.is_short else "b"
        streak = 0
        for i in range(idx + 1, cur + 1):
            v = dataframe.iloc[i].get("chan_bsp_last")
            flipped = isinstance(v, str) and v.startswith(prefix)
            streak = streak + 1 if flipped else 0
        return streak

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
        边界：r<=0（立即离场信号）不推价。
        首次调用记录「进场后首张止损单」价（用户 12-30 14:47 口径：
        单笔风险=止损单被触发的亏损金额）→ sidecar 供 cn_cost_restate 重算。"""
        r = super().custom_stoploss(pair, trade, current_time, current_rate,
                                    current_profit, after_fill, **kwargs)
        n = self.exit_slippage_ticks
        if r is not None and n > 0 and r > 0 and current_rate > 0:
            tick = self._tick_of(pair)
            r = r + n * tick / current_rate * trade.leverage
        # 首张止损单记录（用户 12-30 14:47 口径：单笔风险=进场后止损单触发亏损）。
        # 第 15 轮小尼校正：stoploss_from_absolute 恒返 ≥0 比率（多头止损在下方=正数），
        # 记录条件 = r>0（r==0/None 不记）；按方向换价 long=rate×(1−r/lev)、
        # short=rate×(1+r/lev)（current_rate 是 bound 价：多头 high/空头 low）；
        # 记 after-slippage 最终 r（含 N×tick 推价，不低估风险）；setdefault 取每笔
        # 首值；dump 全量 dict（组合单进程多 pair 不被最后 pair 覆盖）。
        if r is not None and r > 0:
            try:
                lev = float(getattr(trade, "leverage", 1.0) or 1.0)
                if getattr(trade, "is_short", False):
                    sl_price = current_rate * (1 + r / lev)
                else:
                    sl_price = current_rate * (1 - r / lev)
                od = getattr(trade, "open_date_utc", None)
                key = f"{pair}|{od:%Y-%m-%d %H:%M:%S}|{trade.is_short}"
                self._first_sl_by_trade.setdefault(pair, {})
                self._first_sl_by_trade[pair].setdefault(key, sl_price)
                with open(self._first_sl_path, "w", encoding="utf-8") as f:
                    json.dump(self._first_sl_by_trade, f)
            except (OSError, TypeError, ValueError):
                pass
        # E3 trailing 确认窗口（状态机，仅 E3_ENABLED 时介入）
        if self.E3_ENABLED:
            return self._e3_confirm_window(pair, trade, current_time, current_rate, r)
        return r

    def _e3_confirm_window(self, pair, trade, current_time, current_rate, r):
        """E3 trailing 确认窗口状态机。

        trailing 触发（价格穿越结构跟踪止损位）后不立即离场：stop 冻结在触发值，连续 M 根
        已完成 bar 仍在线外才离场（返回 -0.001 立即离场）；确认窗口期间首损先触发（返回首损价）。
        状态存 trade custom_data（e3_state），跨 bar 持久。基线 r 为上游结构跟踪止损比率。
        """
        if r is None or r <= 0:
            return r
        lev = float(getattr(trade, "leverage", 1.0) or 1.0)
        is_short = bool(getattr(trade, "is_short", False))
        # 上游结构跟踪止损绝对价 S（从比率反推，与 _first_sl_by_trade 记录同式）
        s_abs = current_rate * (1 + r / lev) if is_short else current_rate * (1 - r / lev)
        if s_abs <= 0:
            return r
        # 首损价（入场结构止损；取不到则回退上游 r，入场链已 fail-closed）
        if is_short:
            entry_stop = self._entry_stop_price_short(pair, trade)
        else:
            entry_stop = self._entry_stop_price(pair, trade)
        # 当前 bar 的 low/high（穿越检测；custom_stoploss 的 current_rate 是 bound 价：多头 high/空头 low）
        dataframe, _ = self.dp.get_analyzed_dataframe(pair, self.timeframe)
        low = high = None
        if dataframe is not None and len(dataframe) > 0:
            i = self._open_candle_index(dataframe["date"], current_time)
            if i >= 0:
                row = dataframe.iloc[i]
                low = row.get("low")
                high = row.get("high")

        def _crossed(s: float) -> bool:
            if is_short:
                return high is not None and not pd.isna(high) and float(high) >= s
            return low is not None and not pd.isna(low) and float(low) <= s

        state = trade.get_custom_data("e3_state") or {}
        if state.get("phase") != "confirming":
            # normal：首次穿越 trailing 位（s_abs）→ 进入确认窗口，冻结 S
            if _crossed(s_abs):
                trade.set_custom_data("e3_state", {"phase": "confirming",
                                                   "frozen_s": s_abs, "bars_outside": 1})
            else:
                return r
        else:
            # confirming：用冻结的 S 判断，仍在位外计数、回到位内取消
            frozen_s = float(state.get("frozen_s", s_abs))
            if _crossed(frozen_s):
                bars = int(state.get("bars_outside", 0)) + 1
                if bars >= self.E3_M:
                    trade.set_custom_data("e3_state", {"phase": "normal"})
                    return -0.001  # 连续 M 根仍在线外 → 立即离场
                state["bars_outside"] = bars
                trade.set_custom_data("e3_state", state)
            else:
                trade.set_custom_data("e3_state", {"phase": "normal"})
                return r  # 回到位内 → 恢复正常 trailing
        # 确认窗口期间：返回首损价（首损先触发；取不到首损则保持上游 r）
        if entry_stop is not None and entry_stop > 0:
            return stoploss_from_absolute(entry_stop, current_rate,
                                          is_short=is_short, leverage=lev)
        return r

    # ---- 风险平价仓位 + 保证金约束（Phase 3.2 风控对齐·1 · 龙哥 12-31 三裁 + 3a/3b）----
    # 落点：custom_stake_amount（策略层，不触管道层）。
    # 两个基准分列声明（裁死，不得混用）：
    #   ① 风险预算锚定原始权益：budget = 原始权益 × RISK_BUDGET_PCT（1.5% 为
    #     Phase 3.2 保守取法，阶段 0 约束卡 2% 为上界——证据链显式声明）。
    #     原始权益 = config dry_run_wallet / NOMINAL_MULT（不随名义化钱包放大）。
    #   ② 保证金约束取 available_margin：max_stake 参数 = 引擎
    #     wallets.get_available_stake_amount()（stake_available 口径，引擎源码
    #     backtesting.py 实读），名义化钱包口径。
    # 3a 覆盖关系（龙哥 12-31 裁死）：P1-1①「预算基准=proposed_stake」在本框架下
    #   被覆盖——保证金约束取 available_margin（max_stake），proposed_stake 降级
    #   为策略参考预算（不作保证金硬上限；3 万配额卡不住 AU/SC 一手保证金，且
    #   分散的实质已由 max_open_trades=6 槽位 + 每笔 1.5% 风险预算承接）。
    # 3b 一手豁免（硬条件）：lots=0 时，资金够开 1 手 且 1 手名义风险
    #   （首损距离×乘数×1）≤ 风险预算 → 开 1 手；缺一拒绝（防「最小交易单位
    #   不可分」突破风控底线）。
    # 首损距离取「首损距离」= 入场时结构止损距离（_first_stop_for_stake 复刻
    #   _entry_stop_price 链），禁 trailing 后动态距离（look-ahead 变体）。
    RISK_BUDGET_PCT = 0.015  # Phase 3.2 保守预算 1.5%（阶段 0 约束卡 2% 为上界）
    COMB_RISK_BUDGET_PCT = 0.04  # 组合总风险预算（预注册 12-31：原始权益×4%，主线）
    SYM_RISK_CAP_PCT = 0.02      # 单品种名义风险 cap（预注册 12-31：原始权益×2%，兜底）
    # ---- v9 机制（预注册 12-31 冻结，跑完不回调；None=基线零变化）----
    V9_MODE = None  # None|haircut|static|arma|armc|haircut_gate（子类覆盖）
    HAIRCUT_SCALE = {  # 解释 B：scale = stop_med/(stop_med+extra_P99)，品种特定（3cbb8ac 冻结）
        "AU": 0.1718, "AG": 0.1176, "JM": 0.1699, "SC": 0.1119, "M": 0.1856,
        "MA": 0.1236, "TA": 0.1621, "RB": 0.1488, "SA": 0.2090, "RU": 0.1508,
    }
    STATIC_MULT = 0.1484  # 对照臂静态乘数（v8c 笔数加权 9 品种口径，AU 0 笔不参与）
    ARM_A_TIERS = ((0.05, 0.75), (0.10, 0.50), (0.15, 0.25))  # 探索臂 DD 分层（5/10/15 原值）
    ARM_C_BUDGET_MULT = 0.5  # ArmC 静态减半：组合 4%→2%、品种 2%→1%（单笔 1.5% 不动）
    ORIGINAL_EQUITY = 1000000.0  # 原始权益固定分母（ArmA 冻结式 abs/1M）

    # ---- 第四刀 K4 钩子（小克 01-01 冻结版 knife4 · 单变量 ablation）----
    # K4_STOP_ANCHOR：止损锚替换（None=结构基线 / 'prev_close_atr'=A1 前收 ATR /
    #   'entry_atr'=A2 入场 ATR），k=1.5×ATR(20) 冻结；止盈/入场/仓位/预算不动。
    # K4_ENTRY_FILTER：进场筛选（None / 'volume_ratio'=B1 量比>1.5 / 'tsi'=B2
    #   TSI>0.8 / 'multi_tf'=B3 1h 同向，定义确认后落）。
    # 基线（None/None）行为与 v8c 逐位一致——V9_MODE 与 K4 正交。
    K4_STOP_ANCHOR = None
    K4_ENTRY_FILTER = None
    K4_ATR_K = 1.5
    K4_ATR_LEN = 20  # 引擎侧 ATR 列 atr20 已按 20 根算（base 策略），常量对齐
    GATE_UTC_HOURS = frozenset({6, 14})  # 门控：北京14时(UTC6)/22时(UTC14)=休市前1h 不开新仓

    # ---- 第五刀 E 钩子（小克 01-02 knife5 · 离场结构 ablation）----
    # E1（逻辑性证伪）：方向标识翻转状态（chan_bsp_last 方向，非点信号）持续 N 根已完成 bar
    #   主动离场；E3（trailing 确认窗口）：trailing 触发后 stop 冻结、连续 M 根已完成 bar
    #   仍在线外才离场。基线（E1/E3 都 False）行为与 v8c 逐位一致——E 钩子与 K4/V9 正交。
    E1_ENABLED = False
    E1_N = 12  # 翻转状态连续 N 根已完成 bar 才触发（1 小时）
    E3_ENABLED = False
    E3_M = 3   # trailing 触发后连续 M 根已完成 bar 仍在线外才离场（15 分钟）

    def _open_nominal_risk(self, sym=None) -> float:
        """已持仓名义风险合计（原始口径 CNY）：Σ 持仓 |open−入场首损|×手数×乘数。
        口径说明（小尼 16:34 第二次证伪 + 龙哥裁决②「名义风险=首损距离×手数」）：
        - initial_stop_loss 是引擎 −20% 静态占位（第一次证伪，禁用）；
        - stop_loss 会被棘轮/结构更新在浮亏时也向有利方向移动（v7 实证 250/258
          笔净亏仓 final_stop 比 first_sl 更有利且仍在风险侧），≠ 入场首损
          （第二次证伪，禁用）；
        - 唯一精确源 = 入场时 custom_stake_amount 算出的 first_stop → 记录进
          _first_stop_memo（key=pair|open_date，成交 bar 与 open_date 同根）。
          回测路径同根（backtesting.py:1142 current_time=row date 同传
          custom_stake_amount 与 LocalTrade open_date，trade_model.py:537-538
          open_date_utc 仅换时区）→ memo 完整无回退；
          ⚠️ 实盘/dry_run 路径不同根（freqtradebot.py:1369 与 :1214 两次独立
          datetime.now(UTC) 微秒差 → key 恒不匹配 → 每笔新仓都回退，且回退用
          stop_loss 会因棘轮浮亏上移而低估组合风险）——阻塞挂账：实盘部署前
          必须修（memo key 改稳定标识或持久化首损），责任人小墨。"""
        memo = getattr(self, "_first_stop_memo", None) or {}
        total = 0.0
        for tr in Trade.get_open_trades():
            s = PAIR2SYM.get(tr.pair)
            if s is None or (sym is not None and s != sym):
                continue
            sl = memo.get(f"{tr.pair}|{tr.open_date}")
            if sl is None or sl <= 0:
                # 回退（进程重启后旧持仓）：风险侧 stop_loss 近似
                sl = getattr(tr, "stop_loss", None)
                if sl is None or sl <= 0:
                    continue
                risk_side = ((not tr.is_short and sl < tr.open_rate)
                             or (tr.is_short and sl > tr.open_rate))
                if not risk_side:
                    continue
            m = get_multiplier(s)
            dist = abs(tr.open_rate - sl)
            lots = tr.amount / m
            total += dist * lots * m
        return total

    def _risk_budget(self, sym=None) -> float:
        """单笔风险预算 = 原始权益 × 1.5%（锚定原始权益，禁名义化钱包放大）。
        原始权益 = to_original_equity(dry_run_wallet)（单一折算源，与 margin_lots
        共用同一入口——12-31 裁死，禁止本处各写 /NOMINAL_MULT）。
        v9：haircut/static/armc 在预算上乘缩放；arma 组合层另行乘 DD scale
        （ArmA 档位只乘 4%/2% 组合层，单笔 1.5% 不动——冻结版写死）。"""
        wallet = float((getattr(self, "config", None) or {}).get("dry_run_wallet") or 0.0)
        if wallet <= 0:
            return 0.0
        budget = to_original_equity(wallet) * self.RISK_BUDGET_PCT
        mode = self.V9_MODE
        if mode in ("haircut", "haircut_gate"):
            budget *= self.HAIRCUT_SCALE.get(sym, 1.0)  # 品种特定；未知品种不缩放
        elif mode == "static":
            budget *= self.STATIC_MULT
        # armc 不缩单笔预算——冻结版：单笔 1.5% 不变，只缩组合 4%→2%/品种 2%→1%
        # （_v9_comb_cap_mult 处理；小尼第 20 轮复验钉：单笔×0.5=实现偏离）
        return budget

    def _arm_a_scale(self) -> float:
        """ArmA 回撤分层 scale（探索臂，不计 N_eff）：DD 口径钉死 = abs/原始权益
        1M（冻结版写死，小尼第 20 轮复验钉死公式）= (raw_peak − raw_total) /
        1_000_000——**绝对差额 ÷ 固定分母**，不是相对比例（相对口径下名义/原始
        线性缩放约掉、峰值仅 1.87% 永不触发，实测零触发即此因）。
        raw 序列 = 引擎 wallet 名义值（起始 14,285,714 占位 + CN 真实已实现利润
        累加），其差额即 CN 真实已实现盈亏（profit_abs 本为真实 CNY 元）。
        对称恢复、无滞回 → 纯函数。"""
        raw = float(self.wallets.get_total_stake_amount())
        peak = getattr(self, "_arm_a_peak", None)
        if peak is None or raw > peak:
            self._arm_a_peak = raw
            peak = raw
        if peak <= 0:
            return 1.0
        dd = (peak - raw) / self.ORIGINAL_EQUITY  # 冻结式：绝对跌幅/原始权益 1M
        for thresh, scale in reversed(self.ARM_A_TIERS):  # 从高阈值起（DD≥15% 优先）
            if dd >= thresh - 1e-12:  # 浮点残差护栏
                return scale
        return 1.0

    def _v9_comb_cap_mult(self) -> float:
        """组合层（4%/2%）缩放乘数：armc=静态 0.5；arma=DD 分层；其余 1.0。"""
        mode = self.V9_MODE
        if mode == "armc":
            return self.ARM_C_BUDGET_MULT
        if mode == "arma":
            return self._arm_a_scale()
        return 1.0

    def _k4_atr_stop(self, pair: str, current_time, anchor: float, is_short: bool) -> Optional[float]:
        """K4 止损锚：anchor ± K4_ATR_K×atr20_prev。anchor=prev_close(A1)/entry(A2)。
        与 _first_stop_for_stake 共用——仓位预算首损与运行时止损同锚（单变量纯净）。
        atr20_prev = TR(20) 简单均值 .shift(1)（绝对 ATR，补裁 11:05 裁死 prev_ATR）。
        取开仓 bar 的 atr20_prev 值（列已 shift，开仓 bar 读到的即前一根 bar 的
        ATR20——防冲击日膨胀推远止损）。"""
        dataframe, _ = self.dp.get_analyzed_dataframe(pair, self.timeframe)
        if dataframe is None or len(dataframe) == 0:
            return None
        idx = max(self._open_candle_index(dataframe["date"], current_time), 0)
        row = dataframe.iloc[idx]
        atr_prev = row.get("atr20_prev")
        if atr_prev is None or pd.isna(atr_prev) or float(atr_prev) <= 0:
            return None
        atr_abs = float(atr_prev)
        if is_short:
            return anchor + self.K4_ATR_K * atr_abs
        return anchor - self.K4_ATR_K * atr_abs

    def _entry_stop_price(self, pair: str, trade) -> Optional[float]:
        """K4 覆盖：止损锚替换（单变量——只换 entry_stop 锚，动态止损候选链/
        保本位/止盈/仓位不动）。基线（K4_STOP_ANCHOR=None）走结构链。"""
        if self.K4_STOP_ANCHOR is None:
            return super()._entry_stop_price(pair, trade)
        cached = trade.get_custom_data("k4_entry_stop")
        if cached is not None:
            return float(cached)
        dataframe, _ = self.dp.get_analyzed_dataframe(pair, self.timeframe)
        if dataframe is None or len(dataframe) == 0:
            return None
        idx = max(self._open_candle_index(dataframe["date"], trade.open_date_utc), 0)
        if self.K4_STOP_ANCHOR == "prev_close_atr":
            anchor = float(dataframe.iloc[idx - 1]["close"]) if idx > 0 \
                else float(dataframe.iloc[idx]["close"])
        elif self.K4_STOP_ANCHOR == "entry_atr":
            anchor = float(trade.open_rate)
        else:
            return None
        price = self._k4_atr_stop(pair, trade.open_date_utc, anchor, bool(trade.is_short))
        if price is None:
            return None
        trade.set_custom_data("k4_entry_stop", price)
        return price

    def _first_stop_for_stake(self, pair: str, current_time, entry_tag, side: str,
                              entry_price: float):
        """custom_stake_amount 时点复刻首张止损单价（1:1 复刻运行时链
        _entry_stop_price / _entry_stop_price_short / _special_entry_stop）。

        - current_time = 成交 bar date（引擎 _enter_trade row[DATE_IDX] 实读），与
          custom_stoploss 的 trade.open_date_utc 定位同一根 bar → 定位天然一致。
        - entry_price = 含滑点成交价估计（复刻 custom_entry_price），用于
          _special_entry_stop 的有效性判断（原链用 trade.open_rate）。
        - 全链取不到（结构列缺失）→ None → 上层 fail-closed 拒绝入场。
        """
        if self.K4_STOP_ANCHOR is not None:
            # K4 模式：预算首损与运行时止损同锚（单变量纯净）
            if self.K4_STOP_ANCHOR == "prev_close_atr":
                dataframe, _ = self.dp.get_analyzed_dataframe(pair, self.timeframe)
                if dataframe is None or len(dataframe) == 0:
                    return None
                idx = max(self._open_candle_index(dataframe["date"], current_time), 0)
                anchor = float(dataframe.iloc[idx - 1]["close"]) if idx > 0 \
                    else float(dataframe.iloc[idx]["close"])
            else:  # entry_atr
                anchor = float(entry_price)
            return self._k4_atr_stop(pair, current_time, anchor, side == "short")
        dataframe, _ = self.dp.get_analyzed_dataframe(pair, self.timeframe)
        if dataframe is None or len(dataframe) == 0:
            return None
        idx = self._open_candle_index(dataframe["date"], current_time)
        row = dataframe.iloc[max(idx, 0)]
        tag = entry_tag or ""
        # _special_entry_stop 分型（与 ChanFuturesStrategy._special_entry_stop 1:1）：
        # 3a/3b = 中枢边界 + min_stop_buffer；2/2s = 前低/前高（ref2）+ min_stop_buffer；
        # 有效性（原链用 open_rate 判断 stop 相对方向，此处用 entry_price）。
        # 分型不满足/无效 → 原链 _special_entry_stop 返 None → _entry_stop_price
        # 回退默认结构位（本函数 fall through 到回退段，不复刻「提前 return」）。
        special: Optional[float] = None
        if "3a" in tag or "3b" in tag:
            if side == "short":
                zs_low = row.get("chan_zs_low")
                if zs_low is not None and not pd.isna(zs_low) and zs_low > 0:
                    stop = float(zs_low) * (1 + self.min_stop_buffer)
                    if stop > entry_price:
                        special = stop
            else:
                zs_high = row.get("chan_zs_high")
                if zs_high is not None and not pd.isna(zs_high) and zs_high > 0:
                    stop = float(zs_high) * (1 - self.min_stop_buffer)
                    if stop < entry_price:
                        special = stop
        elif "_2" in tag or "2s" in tag:
            if side == "short":
                ref2 = row.get("chan_stop_ref2_s")
                if ref2 is not None and not pd.isna(ref2) and ref2 > 0:
                    stop = float(ref2) * (1 + self.min_stop_buffer)
                    if stop > entry_price:
                        special = stop
            else:
                ref2 = row.get("chan_stop_ref2")
                if ref2 is not None and not pd.isna(ref2) and ref2 > 0:
                    stop = float(ref2) * (1 - self.min_stop_buffer)
                    if stop < entry_price:
                        special = stop
        if special is not None:
            return special
        # 回退默认结构位（与 _entry_stop_price 回退 1:1：无有效性判断）：
        # 多头 = 最近下笔低点 chan_stop_ref×(1−buf)；空头 = 最近上笔高点
        # chan_stop_ref_s×(1+buf)；buf = max(min_stop_buffer, entry_stop_amp_k×amp)
        if side == "short":
            ref, amp = row.get("chan_stop_ref_s"), row.get("chan_stop_amp_s")
        else:
            ref, amp = row.get("chan_stop_ref"), row.get("chan_stop_amp")
        if ref is None or pd.isna(ref) or ref <= 0:
            return None
        amp = 0.0 if (amp is None or pd.isna(amp)) else float(amp)
        buf = max(self.min_stop_buffer, self.entry_stop_amp_k * amp)
        if side == "short":
            return float(ref) * (1 + buf)
        return float(ref) * (1 - buf)

    def custom_stake_amount(self, pair, current_time, current_rate, proposed_stake,
                            min_stake, max_stake, leverage, entry_tag, side, **kwargs):
        sym = PAIR2SYM[pair]  # 未知 pair fail-loud
        # 浮点残差修复（12-30 AU/SC 解锁后 999.999 抓出）：current_rate 在少数
        # 路径（如 custom_entry_price 返回与 propose 相等/夹回笔）是未对齐 tick 的
        # 原始 bar open 浮点，stake=rate×mult 后 amount=stake/成交价出现 999.999。
        # 对齐 tick 再算——对齐价才是真实成交语义。
        tick = get_price_tick(sym)
        rate = round(current_rate / tick) * tick
        # 截断防护：freqtrade amount_to_precision 向下截断（ROUND_DOWN），
        # amount=stake/成交价的浮点残差若在截断侧 → 999.999。stake×1e-9 相对偏置
        # 保证除法 ≥ 精确整数（引擎 L1191 回算 stake=amount×成交价，zip 值仍精确）。
        eps = 1.0 + 1e-9
        mult = get_multiplier(sym)
        # 入场价估计（含滑点，复刻 custom_entry_price：多开买贵 +N tick / 空开卖便宜 −N tick）
        n = self.entry_slippage_ticks
        entry_price = rate + (1.0 if side == "long" else -1.0) * n * tick
        # 首损价（入场时结构止损距离；取不到 = 无法执行风险平价 → fail-closed 拒绝）
        first_stop = self._first_stop_for_stake(pair, current_time, entry_tag, side,
                                                entry_price)
        if first_stop is None:
            return 0.0
        # 记录入场首损 memo（组合约束 _open_nominal_risk 的唯一精确源：
        # initial_stop_loss=−20% 占位 / stop_loss 会被棘轮在浮亏时移动，均不可用）。
        # key=pair|open_date（current_time=成交 bar date 与 open_date 同根，引擎
        # _enter_trade 实读）；若本信号最终未成交 → 幽灵条目不匹配任何真实 trade
        # 的 key，不参与计算，无害。
        memo = getattr(self, "_first_stop_memo", None)
        if memo is None:
            memo = {}
            self._first_stop_memo = memo
        memo[f"{pair}|{current_time}"] = first_stop
        dist = abs(entry_price - first_stop)
        # v9 时段门控（haircut_gate 附加子臂）：休市前 1h（北京 14-15 时 / 22-23 时）
        # 不开新仓——事前减少跨休市暴露；已持仓不追平（不引入强制平仓新机制）。
        if self.V9_MODE == "haircut_gate":
            if pd.Timestamp(current_time).hour in self.GATE_UTC_HOURS:
                return 0.0
        risk_budget = self._risk_budget(sym)
        # 风险平价仓（首损距离参与仓位；距离越大手数越小，每笔风险 ≤ 预算）
        risk_lots = int(risk_budget / (dist * mult)) if (dist > 0 and risk_budget > 0) else 0
        # 保证金约束仓（3a：available_margin = max_stake 引擎 stake_available 口径，
        # proposed_stake 已降级为策略参考预算，不再作保证金硬约束）。
        # 量纲折算（小克复核 CRITICAL · 12-31）：max_stake 是名义化钱包口径
        # （原始权益×NOMINAL_MULT），rate×mult×margin_rate 是真实 CNY 每手保证金——
        # 分子必须折回原始口径，否则 margin_lots 放大 14.28 倍（保证金约束形同虚设，
        # 真实世界爆仓而回测不报）。折算走 to_original_equity 单一入口（12-31 裁死，
        # 与 _risk_budget 共用，禁止本处各写 /NOMINAL_MULT）。
        margin_lots = max_lots_for_budget(sym, rate, to_original_equity(max_stake),
                                          side=side)
        lots = min(risk_lots, margin_lots)
        comb_blocked = False
        if lots > 0:
            # 组合回撤约束（预注册 12-31 883fa0f 冻结，跑后不得回调）：
            # ② 组合总风险预算 = 原始权益×4%（同时持仓合计名义风险上限，主线）
            # ③ 单品种名义风险 cap = 原始权益×2%（兜底）
            # 口径：已持仓名义风险 = Σ |open−入场首损memo|×手数×乘数（计划 1R，
            # 不含出场滑点 tick；与新仓 dist 同口径，见 _open_nominal_risk）；
            # 原始权益经 to_original_equity 单一折算源。
            equity_orig = to_original_equity(float(
                (getattr(self, "config", None) or {}).get("dry_run_wallet") or 0.0))
            if equity_orig > 0:
                # v9 组合层缩放（armc 静态 0.5 / arma DD 分层；haircut 只缩单笔预算
                # 不缩组合 cap——冻结版：ArmA 乘 4%/2%、ArmC 乘 4%/2%、haircut 不乘）
                cap_mult = self._v9_comb_cap_mult()
                comb_cap = equity_orig * self.COMB_RISK_BUDGET_PCT * cap_mult
                sym_cap = equity_orig * self.SYM_RISK_CAP_PCT * cap_mult
                per_risk = dist * mult
                open_total = self._open_nominal_risk()
                open_sym = self._open_nominal_risk(sym)
                room_comb = comb_cap - open_total - lots * per_risk
                if room_comb < 0:
                    lots = max(0, int((comb_cap - open_total) / per_risk))
                room_sym = sym_cap - open_sym - lots * per_risk
                if room_sym < 0:
                    lots = max(0, int((sym_cap - open_sym) / per_risk))
                if lots == 0 and (room_comb < 0 or room_sym < 0):
                    comb_blocked = True
        if lots > 0:
            return lots * rate * mult * eps  # stake=名义（整数手）
        if comb_blocked:
            # 组合预算/品种 cap 已满——3b 一手豁免不适用（防「组合上限已满时
            # 豁免放 1 手」绕过预注册的组合回撤约束）。
            return 0.0
        # 3b 一手豁免（硬条件，缺一拒绝）：① 保证金够开 1 手（margin_lots ≥ 1，
        #   available_margin 口径）② 1 手名义风险 = 首损距离 × 乘数 × 1 ≤ 风险预算。
        # 注：条件②与 risk_lots=0（1 手风险 > 预算）数学互斥（int(x)=0 ⟺ x<1）——
        # 豁免形式上保留、实际收紧为「0 必拒」，堵死「最小交易单位不可分」后门；
        # 保留分支防未来公式改动（如预算含手续费）引入绕过路径。
        if margin_lots >= 1 and dist * mult <= risk_budget:
            return rate * mult * eps  # 1 手名义（含截断防护偏置）
        return 0.0

# -*- coding: utf-8 -*-
"""第五刀 E 补牙（小克 01-02 knife5 · 离场结构 ablation · 龙哥钉死歧义后落码）

锁死 4 个易错场景（龙哥 01-02 裁）：
  1. E1 用「进行中 bar」判翻转 → 应 fail（未来函数）：只算开仓后到 current_time 的已完成 bar
  2. E3 trailing 在确认窗口内移动 → 应 fail：确认窗口期间 stop 冻结在 frozen_s，不随上游上移
  3. E3 确认窗口期间价格先触及首损 → 首损先触发（取先到者）应过：返回首损价
  4. E1 翻转列方向：多头看 sshort（chan_bsp_last 's' 开头）、空头看 buy（'b' 开头），写反应 fail
"""
import sys
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "user_data" / "strategies"))

from ChanSmartMoneyStrategyCN import ChanSmartMoneyStrategyCN  # noqa: E402
from ChanSmartMoneyEArms import ChanSmartMoneyE1, ChanSmartMoneyE3  # noqa: E402


def _df(n=60, seed=1):
    rng = np.random.default_rng(seed)
    dates = pd.date_range("2025-01-01", periods=n, freq="5min", tz="UTC")
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    df = pd.DataFrame({
        "date": dates, "open": close, "high": close + 1, "low": close - 1,
        "close": close,
    })
    df["chan_bsp_last"] = "b1p"  # 默认 buy 方向（多头未翻转 / 空头已翻转）
    return df


class _FakeTrade:
    def __init__(self, open_rate, is_short, open_date_utc):
        self.open_rate = open_rate
        self.is_short = is_short
        self.open_date_utc = open_date_utc
        self.leverage = 1.0
        self._cd = {}

    def get_custom_data(self, k):
        return self._cd.get(k)

    def set_custom_data(self, k, v):
        self._cd[k] = v


def _make(cls):
    s = object.__new__(cls)
    s.config = {"dry_run_wallet": 1000000.0}
    s.dp = mock.Mock()
    s.dp.get_analyzed_dataframe = lambda pair, tf: (None, {})
    return s


class TestE1FlipStreak(unittest.TestCase):
    def _streak(self, cls, df, open_idx, cur_idx, is_short):
        s = _make(cls)
        s.dp.get_analyzed_dataframe = lambda pair, tf: (df, {})
        t = _FakeTrade(open_rate=float(df.iloc[open_idx]["close"]), is_short=is_short,
                       open_date_utc=df.iloc[open_idx]["date"])
        return s._e1_flip_streak("XRP/USDT:USDT", t, df.iloc[cur_idx]["date"])

    def test_no_future_flip(self):
        """① 进行中 bar 未来函数：只算开仓后到 current_time，其后 bar 的翻转不计入。"""
        df = _df(60)
        df.loc[20:59, "chan_bsp_last"] = "s1p"  # bar 20 起翻转，延续到末端（含未来）
        # 开仓 bar 10，current_time bar 30：应只算 bar 11..30 的连续翻转
        got = self._streak(ChanSmartMoneyE1, df, 10, 30, is_short=False)
        # bar 11..19 = 'b'（清零），bar 20..30 = 's'（连续 11 根）
        self.assertEqual(got, 11)
        # current_time 提到 bar 40（更多已完成 bar），未来 bar 41..59 仍不计入
        got2 = self._streak(ChanSmartMoneyE1, df, 10, 40, is_short=False)
        self.assertEqual(got2, 21)

    def test_direction_specific(self):
        """④ 翻转列方向：多头看 's'（sshort）、空头看 'b'（buy），写反清零。"""
        df = _df(30)
        df.loc[10:19, "chan_bsp_last"] = "s1p"  # sshort 段
        df.loc[20:24, "chan_bsp_last"] = "b1p"  # buy 段
        # 多头：bar 10..19 = 's' 连续 10 根（翻转），bar 20..24 = 'b' 清零
        self.assertEqual(self._streak(ChanSmartMoneyE1, df, 5, 24, is_short=False), 0)
        self.assertEqual(self._streak(ChanSmartMoneyE1, df, 5, 19, is_short=False), 10)
        # 空头：'s' 不算翻转（清零），'b' 算翻转（连续 5 根）
        self.assertEqual(self._streak(ChanSmartMoneyE1, df, 5, 19, is_short=True), 0)
        self.assertEqual(self._streak(ChanSmartMoneyE1, df, 5, 24, is_short=True), 5)


class TestE3ConfirmWindow(unittest.TestCase):
    def _win(self, s, trade, df, cur_idx, current_rate, r):
        s.dp.get_analyzed_dataframe = lambda pair, tf: (df, {})
        return s._e3_confirm_window("XRP/USDT:USDT", trade, df.iloc[cur_idx]["date"],
                                    current_rate, r)

    def test_frozen_stop_no_move(self):
        """② 确认窗口内 trailing 移动：用 frozen_s 判断，不随上游上移。"""
        s = _make(ChanSmartMoneyE3)
        df = _df(30)
        t = _FakeTrade(open_rate=100.0, is_short=False, open_date_utc=df.iloc[0]["date"])
        t.set_custom_data("e3_state", {"phase": "confirming", "frozen_s": 100.0,
                                       "bars_outside": 1})
        # 上游 r=0.05 → s_abs = 110×0.95 = 104.5（trailing 已上移）；frozen_s 仍是 100
        df.loc[10, "low"] = 102.0  # low=102 > frozen_s(100) 回到位内，但 < s_abs(104.5)
        df.loc[10, "high"] = 103.0
        s._entry_stop_price = mock.Mock(return_value=90.0)
        got = self._win(s, t, df, 10, current_rate=110.0, r=0.05)
        # 正确：回到位内 → 取消确认窗口，返回上游 r；错误：仍 frozen_s 判断会 bars++（不取消）
        self.assertEqual(got, 0.05)
        self.assertEqual(t.get_custom_data("e3_state"), {"phase": "normal"})

    def test_first_stop_priority(self):
        """③ 确认窗口期间首损先触发：返回首损价（取先到者）。"""
        s = _make(ChanSmartMoneyE3)
        df = _df(30)
        t = _FakeTrade(open_rate=100.0, is_short=False, open_date_utc=df.iloc[0]["date"])
        t.set_custom_data("e3_state", {"phase": "confirming", "frozen_s": 100.0,
                                       "bars_outside": 1})
        df.loc[10, "low"] = 95.0   # low=95 仍在 frozen_s(100) 位外，但 > 首损 90（未触及首损）
        df.loc[10, "high"] = 105.0
        s._entry_stop_price = mock.Mock(return_value=90.0)
        got = self._win(s, t, df, 10, current_rate=100.0, r=0.05)
        # 返回首损价 90 → 比率 (1 - 90/100) = 0.1（首损先触发）
        self.assertAlmostEqual(got, 0.1, places=8)
        self.assertEqual(t.get_custom_data("e3_state")["phase"], "confirming")
        self.assertEqual(t.get_custom_data("e3_state")["bars_outside"], 2)

    def test_exit_after_m_bars(self):
        """连续 M 根仍在线外 → 返回 -0.001 立即离场（E3_M 默认 3）。"""
        s = _make(ChanSmartMoneyE3)
        df = _df(30)
        t = _FakeTrade(open_rate=100.0, is_short=False, open_date_utc=df.iloc[0]["date"])
        t.set_custom_data("e3_state", {"phase": "confirming", "frozen_s": 100.0,
                                       "bars_outside": 2})  # 已 2 根，再来 1 根 = 3 = M
        df.loc[10, "low"] = 95.0
        df.loc[10, "high"] = 105.0
        s._entry_stop_price = mock.Mock(return_value=90.0)
        got = self._win(s, t, df, 10, current_rate=100.0, r=0.05)
        self.assertEqual(got, -0.001)
        self.assertEqual(t.get_custom_data("e3_state"), {"phase": "normal"})

    def test_baseline_e3_disabled(self):
        """基线 E3_ENABLED=False：custom_stoploss 不介入（E3 钩子正交）。"""
        s = _make(ChanSmartMoneyStrategyCN)
        self.assertFalse(s.E3_ENABLED)
        self.assertFalse(s.E1_ENABLED)


if __name__ == "__main__":
    unittest.main()

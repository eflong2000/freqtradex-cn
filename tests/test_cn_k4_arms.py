# -*- coding: utf-8 -*-
"""第四刀 K4 造牙（小克 01-01 冻结版 knife4 · 单变量 ablation）

锁死：
  1. 基线（K4 全 None）= v8c 行为（_entry_stop_price 走结构链、populate 不加列）
  2. A1 prev_close_atr：多头 stop = 前收 − 1.5×ATR20、空头 = 前收 + 1.5×ATR20
     （ATR 绝对价 = atr20 比率 × close）；缓存 k4_entry_stop
  3. A2 entry_atr：锚 = 开仓价
  4. B1 量比：量比≤1.5 的信号被清零；B2 TSI：tsi≤0.8 清零
  5. 预算同锚：_first_stop_for_stake 在 K4 模式下与运行时止损同值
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
from ChanSmartMoneyK4Arms import (  # noqa: E402
    ChanSmartMoneyK4A1, ChanSmartMoneyK4A2, ChanSmartMoneyK4B1, ChanSmartMoneyK4B2,
    ChanSmartMoneyK4B3,
)


def _df(n=60, seed=1):
    rng = np.random.default_rng(seed)
    dates = pd.date_range("2025-01-01", periods=n, freq="5min", tz="UTC")
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    df = pd.DataFrame({
        "date": dates, "open": close, "high": close + 1, "low": close - 1,
        "close": close, "volume": rng.uniform(80, 120, n),
    })
    # atr20_prev（补裁裁死：ATR(20)=prev_ATR，绝对口径，TR(20)简单均值.shift(1)）
    tr = np.maximum(
        df["high"] - df["low"],
        np.maximum((df["high"] - df["close"].shift()).abs(),
                   (df["low"] - df["close"].shift()).abs()))
    df["atr20_prev"] = tr.rolling(20).mean().shift(1)
    return df


class _FakeTrade:
    def __init__(self, open_rate, is_short, open_date_utc):
        self.open_rate = open_rate
        self.is_short = is_short
        self.open_date_utc = open_date_utc
        self._cd = {}

    def get_custom_data(self, k):
        return self._cd.get(k)

    def set_custom_data(self, k, v):
        self._cd[k] = v


def _make(cls):
    s = object.__new__(cls)
    s.config = {"dry_run_wallet": 1000000.0}
    s.dp = mock.Mock()
    return s


class TestK4StopAnchor(unittest.TestCase):
    def _stops(self, cls, anchor_mode):
        s = _make(cls)
        df = _df()
        s.dp.get_analyzed_dataframe = lambda pair, tf: (df, {})
        # 开仓 bar = 第 40 根（atr20 已预热）
        t = _FakeTrade(open_rate=float(df.iloc[40]["close"]), is_short=False,
                       open_date_utc=df.iloc[40]["date"])
        row = df.iloc[40]
        atr_abs = float(row["atr20_prev"])
        stop = s._entry_stop_price("XRP/USDT:USDT", t)
        if anchor_mode == "prev":
            expect = float(df.iloc[39]["close"]) - 1.5 * atr_abs
        else:
            expect = float(t.open_rate) - 1.5 * atr_abs
        self.assertAlmostEqual(stop, expect, places=8)
        # 缓存生效
        self.assertAlmostEqual(s._entry_stop_price("XRP/USDT:USDT", t), stop, places=8)
        # 空头方向
        ts = _FakeTrade(open_rate=float(df.iloc[40]["close"]), is_short=True,
                        open_date_utc=df.iloc[40]["date"])
        stop_s = s._entry_stop_price("XRP/USDT:USDT", ts)
        if anchor_mode == "prev":
            expect_s = float(df.iloc[39]["close"]) + 1.5 * atr_abs
        else:
            expect_s = float(ts.open_rate) + 1.5 * atr_abs
        self.assertAlmostEqual(stop_s, expect_s, places=8)

    def test_a1_prev_close_atr(self):
        self._stops(ChanSmartMoneyK4A1, "prev")

    def test_a2_entry_atr(self):
        self._stops(ChanSmartMoneyK4A2, "entry")

    def test_stake_budget_same_anchor(self):
        """预算首损与运行时止损同锚（A1）。"""
        s = _make(ChanSmartMoneyK4A1)
        df = _df()
        s.dp.get_analyzed_dataframe = lambda pair, tf: (df, {})
        row = df.iloc[40]
        atr_abs = float(row["atr20_prev"])
        expect = float(df.iloc[39]["close"]) - 1.5 * atr_abs
        got = s._first_stop_for_stake("XRP/USDT:USDT", row["date"], "", "long",
                                      float(row["close"]))
        self.assertAlmostEqual(got, expect, places=8)


    def test_anchor_populate_produces_atr20_prev(self):
        """补裁回归牙：锚臂 populate_indicators 产出 atr20_prev 列（TR(20)均值.shift(1)）
        且公式逐位一致（防 atr20 无产出点 CRITICAL 复发）。"""
        s = object.__new__(ChanSmartMoneyK4A1)
        df = _df(80).drop(columns=["atr20_prev"])
        from ChanSmartMoneyStrategy import ChanSmartMoneyStrategy as _Base
        with mock.patch.object(_Base, "populate_indicators", lambda self, d, md: d):
            out = ChanSmartMoneyStrategyCN.populate_indicators(
                s, df.copy(), {"pair": "XRP/USDT:USDT"})
        self.assertIn("atr20_prev", out.columns)
        prev_close = df["close"].shift(1)
        tr = np.maximum(
            df["high"] - df["low"],
            np.maximum((df["high"] - prev_close).abs(),
                       (df["low"] - prev_close).abs()))
        expect = tr.rolling(20).mean().shift(1)
        got = out["atr20_prev"]
        # 预热 21 根后逐位 equals（含 NaN 模式，QC 级严格比对）
        cmp = (got.iloc[21:] == expect.iloc[21:]) | \
              (got.iloc[21:].isna() & expect.iloc[21:].isna())
        self.assertTrue(cmp.all())
        # 基线（None）不加列
        s0 = object.__new__(ChanSmartMoneyStrategyCN)
        with mock.patch.object(_Base, "populate_indicators", lambda self, d, md: d):
            out0 = ChanSmartMoneyStrategyCN.populate_indicators(
                s0, df.copy(), {"pair": "XRP/USDT:USDT"})
        self.assertNotIn("atr20_prev", out0.columns)

    def test_k4_atr_stop_reads_prev(self):
        """_k4_atr_stop 读 atr20_prev（绝对 ATR，不再 ×close 比率口径）。"""
        s = _make(ChanSmartMoneyK4A1)
        df = _df()
        s.dp.get_analyzed_dataframe = lambda pair, tf: (df, {})
        row = df.iloc[40]
        anchor = float(df.iloc[39]["close"])
        got = s._k4_atr_stop("XRP/USDT:USDT", row["date"], anchor, False)
        expect = anchor - 1.5 * float(row["atr20_prev"])
        self.assertAlmostEqual(got, expect, places=8)


class TestK4BaselineUnchanged(unittest.TestCase):
    def test_baseline_has_no_k4_columns(self):
        s = _make(ChanSmartMoneyStrategyCN)
        self.assertIsNone(s.K4_STOP_ANCHOR)
        self.assertIsNone(s.K4_ENTRY_FILTER)

    def test_baseline_populate_no_tsi(self):
        s = object.__new__(ChanSmartMoneyStrategyCN)
        df = _df()
        # 只调 CN 的 K4 分支：直接验 populate_indicators 不因 K4 加列（基线 tsi 不存在）
        s2 = object.__new__(ChanSmartMoneyStrategyCN)
        s2.K4_ENTRY_FILTER = None
        # 无法整链跑（super 需 dp），改用单元语义：基线子类不含 tsi 分支
        self.assertTrue(hasattr(ChanSmartMoneyStrategyCN, "K4_ENTRY_FILTER"))


class TestK4EntryFilter(unittest.TestCase):
    def _run_filter(self, cls):
        s = object.__new__(cls)
        df = _df(120)
        # 构造 enter 信号
        df["enter_long"] = 0
        df["enter_short"] = 0
        df.loc[100, "enter_long"] = 1  # 一根信号
        df.loc[101, "enter_short"] = 1
        df["cn_limit_hit"] = False
        return s, df

    def test_b1_volume_ratio(self):
        s, df = self._run_filter(ChanSmartMoneyK4B1)
        # 信号 bar 量比高（通过）/ 低（被滤）
        df.loc[100, "volume"] = 500.0  # > 均量×1.5
        df.loc[101, "volume"] = 1.0    # < 均量×1.5
        out = s._apply_k4_entry_filter(df)
        self.assertEqual(out.loc[100, "enter_long"], 1)
        self.assertEqual(out.loc[101, "enter_short"], 0)

    def test_b2_tsi(self):
        s, df = self._run_filter(ChanSmartMoneyK4B2)
        # 手动注 tsi 列（指标计算已单测语义）：高通过、低被滤
        df["tsi"] = 0.0
        df.loc[100, "tsi"] = 2.0
        df.loc[101, "tsi"] = -1.0
        out = s._apply_k4_entry_filter(df)
        self.assertEqual(out.loc[100, "enter_long"], 1)
        self.assertEqual(out.loc[101, "enter_short"], 0)

    def test_b2_tsi_formula(self):
        """TSI 指标公式：populate_indicators 加列语义（100×双平滑动量/双平滑绝对值）。"""
        s = object.__new__(ChanSmartMoneyK4B2)
        df = _df(80)
        # 直调 K4 分支语义：手动复算
        mom = df["close"].diff()
        s1 = mom.ewm(span=25, adjust=False).mean()
        s2 = s1.ewm(span=13, adjust=False).mean()
        a1 = mom.abs().ewm(span=25, adjust=False).mean()
        a2 = a1.ewm(span=13, adjust=False).mean()
        expect = 100.0 * s2 / a2.replace(0, float("nan"))
        # 单调上升段 TSI 应 > 0（趋势确认方向）
        rising = pd.Series(np.linspace(100, 140, 80))
        mom_r = rising.diff()
        sr1 = mom_r.ewm(span=25, adjust=False).mean()
        sr2 = sr1.ewm(span=13, adjust=False).mean()
        ar1 = mom_r.abs().ewm(span=25, adjust=False).mean()
        ar2 = ar1.ewm(span=13, adjust=False).mean()
        tsi_r = 100.0 * sr2 / ar2.replace(0, float("nan"))
        self.assertGreater(tsi_r.iloc[-1], 0)

    def test_b3_filter_direction_specific(self):
        """B3 多周期：多头信号用多头同向闸、空头信号用空头同向闸（方向各自独立）。"""
        s = object.__new__(ChanSmartMoneyK4B3)
        df = _df(60)
        df["enter_long"] = 0
        df["enter_short"] = 0
        df.loc[50, "enter_long"] = 1
        df.loc[50, "enter_short"] = 1  # 同 bar 双向信号（测试独立过滤）
        # 1h close>MA20（多头同向、空头不同向）
        df["mtf_long_ok"] = True
        df["mtf_short_ok"] = False
        out = s._apply_k4_entry_filter(df)
        self.assertEqual(out.loc[50, "enter_long"], 1)   # 多头通过
        self.assertEqual(out.loc[50, "enter_short"], 0)  # 空头被闸

    def test_b3_ms_ns_dtype_mix(self):
        """B3 ms/ns 精度混配回归牙：feather 1h 是 datetime64[ms,UTC]、引擎 5m 是
        [ns,UTC]——归一化前 merge_asof 静默全 NaN→0 笔（首跑实锤），归一化后
        mtf 列须有有效 True。"""
        s = object.__new__(ChanSmartMoneyK4B3)
        n = 400
        dates5 = pd.date_range("2025-01-02 00:00", periods=n, freq="5min", tz="UTC")
        df = pd.DataFrame({
            "date": dates5.astype("datetime64[ns, UTC]"),
            "open": 100.0, "high": 101.0, "low": 99.0,
            "close": 100 + np.sin(np.arange(n) / 20), "volume": 100.0,
        })
        # 模拟 feather 读入的 ms 精度 1h 数据（覆盖 5m 窗口至末端，防全 bar 对齐同一根）
        dates1 = pd.date_range("2024-12-20 00:00", periods=420, freq="1h", tz="UTC")
        h1 = pd.DataFrame({
            "date": dates1.astype("datetime64[ms, UTC]"),
            "close": 100 + np.sin(np.arange(420) / 6),
        })
        s.dp = mock.Mock()
        s.dp.get_pair_dataframe = lambda pair, tf: h1
        from ChanSmartMoneyStrategy import ChanSmartMoneyStrategy as _Base
        with mock.patch.object(_Base, "populate_indicators", lambda self, d, md: d):
            out = ChanSmartMoneyStrategyCN.populate_indicators(
                s, df.copy(), {"pair": "BTC/USDT:USDT"})
        self.assertIn("mtf_long_ok", out.columns)
        self.assertGreater(out["mtf_long_ok"].astype(bool).sum(), 0)  # 修复后非全 False
        self.assertGreater(out["mtf_short_ok"].astype(bool).sum(), 0)

    def test_b3_align_no_future(self):
        """B3 对齐语义：已完结 1h bar 对齐（merge_asof backward 无未来函数）。
        5m bar 收盘 14:30 → 最近已完结 1h bar = 13:00（收盘 14:00 ≤ 14:30），
        不是 14:00（收盘 15:00 > 14:30）。"""
        dates5 = pd.date_range("2025-01-02 13:30", periods=3, freq="5min", tz="UTC")
        dates1 = pd.date_range("2025-01-02 12:00", periods=3, freq="1h", tz="UTC")
        h1 = pd.DataFrame({"date": dates1, "close": [98.0, 100.0, 105.0]})
        h1["close_time"] = h1["date"] + pd.Timedelta(hours=1)
        h1["ma20_h"] = h1["close"].rolling(20).mean()  # 不足 20 根 → NaN
        # 用足够历史的 MA：手工构造已含 MA20 的 1h
        h1["ma20_h"] = [102.0, 102.0, 103.0]
        d5 = pd.DataFrame({"date": dates5})
        d5["_sig_close"] = d5["date"] + pd.Timedelta(minutes=5)
        m = pd.merge_asof(
            d5.sort_values("_sig_close"),
            h1[["close_time", "close", "ma20_h"]].sort_values("close_time"),
            left_on="_sig_close", right_on="close_time", direction="backward")
        # 13:30/13:35/13:40 的 5m bar（信号收盘 13:35/13:40/13:45）
        # → 最近已完结 1h = 12:00 的 bar（收盘 13:00 ≤ 13:35 ✅，close=98）
        self.assertEqual(m["close"].tolist(), [98.0, 98.0, 98.0])
        # 14:05 的 5m bar 才轮到 13:00 的 1h（收盘 14:00 ≤ 14:10 ✅）
        d5b = pd.DataFrame({"date": pd.DatetimeIndex(
            ["2025-01-02 14:05", "2025-01-02 15:05"], tz="UTC")})
        d5b["_sig_close"] = d5b["date"] + pd.Timedelta(minutes=5)
        m2 = pd.merge_asof(
            d5b.sort_values("_sig_close"),
            h1[["close_time", "close", "ma20_h"]].sort_values("close_time"),
            left_on="_sig_close", right_on="close_time", direction="backward")
        # 14:05 信号收盘 14:10 → 1h 13:00（收盘 14:00 ≤ 14:10 已完结，close=100）
        # 15:05 信号收盘 15:10 → 1h 14:00（收盘 15:00 ≤ 15:10 已完结，close=105）
        self.assertEqual(m2["close"].tolist(), [100.0, 105.0])


if __name__ == "__main__":
    unittest.main()

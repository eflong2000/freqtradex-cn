# -*- coding: utf-8 -*-
"""Phase 3.2 风控对齐·1 仓位风险预算（风险平价仓位）造牙（龙哥 12-31 三裁 + 3a/3b）

裁死锚：
  1. 止损距离参与仓位（核心牙「止损距离不参与仓位则 fail」）——同品种同价格同
     available_margin，首损距离越大手数越小；距离不参与 → 本组测试必炸。
  2. 3a：保证金约束仓基准 = available_margin（max_stake 引擎 stake_available 口径），
     proposed_stake 降级为策略参考预算——proposed 变化不影响手数，max_stake 变化影响。
  3. 3b 一手豁免硬条件（缺一拒绝）：
     ① 资金够开 1 手（1 手名义 ≤ max_stake）且 1 手名义风险 > 风险预算 → 拒绝 0；
     ② 资金够且 1 手名义风险 ≤ 风险预算 → 放行 1 手。
  4. 首损价取不到（结构列缺失）→ fail-closed 拒绝 0（P1-A 同族：不静默回退）。
  5. 风险预算锚定原始权益（dry_run_wallet/NOMINAL_MULT），不随名义化钱包放大。

运行：.venv/Scripts/python.exe -m unittest discover -s tests -v
"""
import sys
import unittest
from pathlib import Path
from unittest import mock

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "user_data" / "strategies"))
sys.path.insert(0, str(ROOT / "scripts"))

from cn_cost import NOMINAL_MULT, to_original_equity  # noqa: E402
from ChanSmartMoneyStrategyCN import ChanSmartMoneyStrategyCN  # noqa: E402
PAIR_OF = {"M": "XRP/USDT:USDT", "AU": "BTC/USDT:USDT", "SC": "BNB/USDT:USDT"}
# 名义化钱包 = 原始权益 100 万 × NOMINAL_MULT（与 config_futures_cn.json 一致）
WALLET = 1000000.0 * NOMINAL_MULT  # 14285714
RISK_BUDGET = 1000000.0 * 0.015    # 15000 元/笔


def _make_strategy(df=None):
    """构造策略实例：不经 __init__，手工注入 config 与 dp mock。"""
    s = object.__new__(ChanSmartMoneyStrategyCN)
    s.config = {"dry_run_wallet": WALLET}
    if df is None:
        df = pd.DataFrame()
    s.dp = mock.Mock()
    s.dp.get_analyzed_dataframe = lambda pair, tf: (df, {})
    return s


def _df_long(chan_stop_ref, amp=0.01, zs_high=None, zs_low=None,
             ref2=None, ref2_s=None):
    """多头侧结构列 df（单行）。"""
    row = {
        "date": pd.Timestamp("2025-01-02 05:00:00"),
        "chan_stop_ref": chan_stop_ref,
        "chan_stop_amp": amp,
        "chan_stop_ref2": ref2 if ref2 is not None else float("nan"),
        "chan_stop_amp2": float("nan"),
        "chan_zs_high": zs_high if zs_high is not None else float("nan"),
        "chan_zs_low": zs_low if zs_low is not None else float("nan"),
    }
    return pd.DataFrame([row])


def _df_short(chan_stop_ref_s, amp_s=0.01, zs_high=None, zs_low=None,
              ref2_s=None):
    """空头侧结构列 df（单行）。"""
    row = {
        "date": pd.Timestamp("2025-01-02 05:00:00"),
        "chan_stop_ref_s": chan_stop_ref_s,
        "chan_stop_amp_s": amp_s,
        "chan_stop_ref2_s": ref2_s if ref2_s is not None else float("nan"),
        "chan_stop_amp2_s": float("nan"),
        "chan_zs_high": zs_high if zs_high is not None else float("nan"),
        "chan_zs_low": zs_low if zs_low is not None else float("nan"),
    }
    return pd.DataFrame([row])


def _stake(df, sym, rate, proposed=30000.0, max_stake=1400000.0, side="long",
           entry_tag=None, current_time=None):
    s = _make_strategy(df)
    if current_time is None:
        current_time = df.iloc[0]["date"]
    # 组合约束的持仓查询需 Trade.get_open_trades（无 DB 环境）→ 统一 mock 空持仓
    with mock.patch("ChanSmartMoneyStrategyCN.Trade.get_open_trades", return_value=[]):
        return s.custom_stake_amount(
            pair=PAIR_OF[sym], current_time=current_time, current_rate=rate,
            proposed_stake=proposed, min_stake=10.0, max_stake=max_stake,
            leverage=1.0, entry_tag=entry_tag, side=side)


class TestRiskParityCore(unittest.TestCase):
    """核心牙：止损距离参与仓位。"""

    # 口径锚：多头 entry_price = rate + 1×tick（custom_entry_price 多开买贵 +1 tick）
    def test_首损距离参与仓位_距离大手数小(self):
        # M 2654 多头：buf=max(0.008, 0.5×0.01)=0.008；entry=2654+1=2655
        # 场景A chan_stop_ref=2600 → stop=2579.2 → dist=75.8 → risk=758 元/手
        #   risk_lots=floor(15000/758)=19 手
        # 场景B chan_stop_ref=2500 → stop=2480 → dist=175 → risk=1750 元/手
        #   risk_lots=floor(15000/1750)=8 手
        # 同 proposed/max_stake/价格——只有止损距离不同 → 手数必须不同（否则距离没参与）
        got_a = _stake(_df_long(2600.0), "M", 2654.0)
        got_b = _stake(_df_long(2500.0), "M", 2654.0)
        self.assertAlmostEqual(got_a, 19 * 2654 * 10, delta=19 * 2654 * 10 * 1e-6,
                               msg="场景A 手数≠19：首损距离未按公式参与仓位")
        self.assertAlmostEqual(got_b, 8 * 2654 * 10, delta=8 * 2654 * 10 * 1e-6,
                               msg="场景B 手数≠8：首损距离未按公式参与仓位")
        self.assertLess(got_b, got_a, "距离大手数必须更小")

    def test_每笔风险不超过预算(self):
        # 任意距离下 lots×dist×mult ≤ 15000（floor 保证）；entry=2655
        for ref in (2650.0, 2600.0, 2500.0, 2400.0, 2200.0):
            buf = 0.008
            stop = ref * (1 - buf)
            dist = 2655.0 - stop
            got = _stake(_df_long(ref), "M", 2654.0)
            lots = round(got / (2654.0 * 10.0))
            self.assertLessEqual(lots * dist * 10.0, RISK_BUDGET + 1e-6,
                                 f"ref={ref} 风险 {lots * dist * 10.0:.1f} 超预算")

    def test_空头镜像_距离参与(self):
        # 空头 M 2654：chan_stop_ref_s=2700 → stop=2700×1.008=2721.6
        # dist=2721.6−2654=67.6（entry_price=rate−1tick=2653，dist=|2653−2721.6|=68.6）
        got = _stake(_df_short(2700.0), "M", 2654.0, side="short")
        # entry_price = 2654 − 1×1 = 2653；stop = 2721.6；dist = 68.6
        # risk_lots = floor(15000/686) = 21 手
        self.assertAlmostEqual(got, 21 * 2654 * 10, delta=21 * 2654 * 10 * 1e-6)

    def test_首损价取不到_fail_closed拒绝(self):
        # df 无结构列（chan_stop_ref=NaN）→ first_stop None → 拒绝 0
        got = _stake(_df_long(float("nan")), "M", 2654.0)
        self.assertEqual(got, 0.0, "首损价取不到必须拒绝（fail-closed），不静默回退")


class TestMarginBase3a(unittest.TestCase):
    """3a：保证金约束仓基准 = available_margin（max_stake）；proposed 降级。"""

    def test_proposed变化不影响手数(self):
        # proposed 从 30000 → 100 → 10000000 手数不变（proposed 已降级为参考预算）
        df = _df_long(2600.0)
        got_30k = _stake(df, "M", 2654.0, proposed=30000.0)
        got_100 = _stake(df, "M", 2654.0, proposed=100.0)
        got_big = _stake(df, "M", 2654.0, proposed=10000000.0)
        self.assertEqual(got_30k, got_100)
        self.assertEqual(got_30k, got_big)

    def test_max_stake约束生效(self):
        # M 2654、ref=2645、amp=0 → buf=0.008 → stop=2623.84 → entry=2655 → dist=31.16
        # risk_lots=floor(15000/311.6)=48 手
        # max_stake 是名义化钱包口径，须 /NOMINAL_MULT 折回原始口径：
        # max_stake=50000 → 折算 3500 → margin_lots=floor(3500/1857.8)=1 → lots=1
        # max_stake=1000000 → 折算 70000 → margin_lots=floor(70000/1857.8)=37 → lots=37
        df = _df_long(2645.0, amp=0.0)
        got_small = _stake(df, "M", 2654.0, max_stake=50000.0)
        got_big = _stake(df, "M", 2654.0, max_stake=1000000.0)
        self.assertAlmostEqual(got_small, 1 * 2654 * 10, delta=26.54e-3,
                               msg="max_stake=50000 折算后保证金约束仓=1 手必须生效")
        self.assertAlmostEqual(got_big, 37 * 2654 * 10, delta=37 * 2654 * 10 * 1e-6,
                               msg="max_stake=1000000 折算后保证金约束仓=37 手必须生效")

    def test_名义化钱包量纲折算_防保证金放大(self):
        # 小克复核 CRITICAL 补牙：真实引擎 max_stake=名义化 14285714，若分子不折算
        # → margin_lots 放大 14.28 倍（爆仓假绿）。构造极小首损（3a 中枢边界贴近
        # 入场价）使 risk_lots 巨大、margin 主导：
        # zs_high=2676 → stop=2676×0.992=2654.592 < entry 2655 → dist=0.408
        # risk=4.08 元/手 → risk_lots=3676 手
        # 正确 margin_lots=floor((14285714/14.2857)/1857.8)=538 → lots=min(3676,538)=538
        # 不折算则 lots=3676（保证金 683 万 > 原始权益 100 万 = 爆仓假绿）
        df = _df_long(2650.0, zs_high=2676.0)
        got = _stake(df, "M", 2654.0, max_stake=WALLET, entry_tag="chan_3a")
        self.assertAlmostEqual(got, 538 * 2654 * 10, delta=538 * 2654 * 10 * 1e-6,
                               msg="名义化钱包须折算：538 手正确；3676 手=量纲 bug 复发")


class TestSingleConversionSource(unittest.TestCase):
    """折算单一源（龙哥 12-31 裁死）：risk/margin 两分支共用 to_original_equity，
    堵「一边折一边漏」复发路径。"""

    def test_折算走单一入口_两分支调用(self):
        # 结构级牙：跑一次 custom_stake_amount（risk+margin 双分支），
        # to_original_equity 必须被调用 ≥2 次（两分支都走单一入口）。
        # 若任何分支改回硬编码 /NOMINAL_MULT → call_count 掉 → 本牙炸。
        df = _df_long(2600.0)
        s = _make_strategy(df)
        with mock.patch("ChanSmartMoneyStrategyCN.to_original_equity",
                        wraps=to_original_equity) as m, \
             mock.patch("ChanSmartMoneyStrategyCN.Trade.get_open_trades",
                        return_value=[]):
            s.custom_stake_amount(
                pair=PAIR_OF["M"], current_time=df.iloc[0]["date"],
                current_rate=2654.0, proposed_stake=30000.0, min_stake=10.0,
                max_stake=WALLET, leverage=1.0, entry_tag=None, side="long")
            calls = m.call_count
        self.assertGreaterEqual(
            calls, 2,
            f"to_original_equity 调用 {calls} 次：有分支未走单一折算入口（一边折一边漏复发）")

    def test_保证金约束不超原始权益承载(self):
        # 数值级牙（与 538/3676 并存不替代）：margin 主导场景下，最终手数×每手
        # 保证金不得超过折算后原始权益（≈100 万）。若折算漏掉 → 手数暴涨 → 本牙炸。
        df = _df_long(2650.0, zs_high=2676.0)  # 极小首损 → risk_lots=3676，margin 主导
        got = _stake(df, "M", 2654.0, max_stake=WALLET, entry_tag="chan_3a")
        lots = round(got / (2654.0 * 10.0))
        margin_used = lots * 2654.0 * 10.0 * 0.07
        original_equity = to_original_equity(WALLET)
        self.assertLessEqual(
            margin_used, original_equity + 1e-6,
            f"{lots} 手保证金 {margin_used:.0f} > 折算后原始权益 {original_equity:.0f}"
            f"（保证金约束超原始权益承载=折算漏）")


class TestCombRiskCap(unittest.TestCase):
    """组合回撤约束牙（预注册 12-31 883fa0f：组合总风险预算 4% + 品种 cap 2%；
    持仓名义风险唯一精确源 = 入场首损 memo——initial_stop_loss 是 −20% 占位、
    stop_loss 会被棘轮在浮亏时移动，均禁用，小尼两次证伪实证）。"""

    @staticmethod
    def _fake_trade(pair, open_ts, amount=100.0, open_rate=2654.0):
        """真实引擎语义 fake trade：amount=mult×手数；stop_loss 可被棘轮移动。"""
        t = mock.Mock()
        t.pair = pair
        t.open_date = pd.Timestamp(open_ts)
        t.open_rate = open_rate
        t.amount = amount          # M: amount=10×手数
        t.initial_stop_loss = open_rate * 0.8   # 引擎 −20% 静态占位
        t.is_short = False
        return t

    def _stake_with(self, open_risks, sym="M", max_stake=WALLET):
        """open_risks: [(pair, open_ts, first_sl, cur_stop_loss), ...]。
        已持仓首损走策略 memo（=入场时 custom_stake_amount 记录），cur_stop_loss
        模拟棘轮后的当前止损（不参与计算）。"""
        df = _df_long(2600.0)  # 新仓 dist=75.8 per_risk=758
        # 新仓 bar 与 fake 持仓时间戳错开：memo key=pair|open_date，同 pair 同 bar
        # 会覆盖（真实引擎一 bar 一信号无冲突，测试构造须防）
        df.loc[0, "date"] = pd.Timestamp("2025-01-03 05:00:00")
        s = _make_strategy(df)
        s._first_stop_memo = {}
        trades = []
        for pair, open_ts, first_sl, cur_sl in open_risks:
            t = self._fake_trade(pair, open_ts)
            t.stop_loss = cur_sl
            trades.append(t)
            s._first_stop_memo[f"{pair}|{t.open_date}"] = first_sl
        with mock.patch("ChanSmartMoneyStrategyCN.Trade.get_open_trades",
                        return_value=trades):
            return s.custom_stake_amount(
                pair=PAIR_OF[sym], current_time=df.iloc[0]["date"], current_rate=2654.0,
                proposed_stake=30000.0, min_stake=10.0, max_stake=max_stake,
                leverage=1.0, entry_tag=None, side="long")

    def test_memo首损为唯一源_棘轮止损不参与(self):
        # 小尼 16:34 证伪场景：first_sl=2617.88、棘轮后 stop_loss=2633.752（仍风险侧）
        # memo 口径 dist=2654−2617.88=36.12 → 1 手风险 361.2；
        # 误用 stop_loss → dist=20.248（少算 44%）；误用 initial_stop_loss → 530.8
        s = _make_strategy()
        t = self._fake_trade(PAIR_OF["M"], "2025-01-07 05:40:00", amount=10.0)
        t.stop_loss = 2633.752
        s._first_stop_memo = {f"{t.pair}|{t.open_date}": 2617.88}
        with mock.patch("ChanSmartMoneyStrategyCN.Trade.get_open_trades",
                        return_value=[t]):
            got = s._open_nominal_risk()
        self.assertAlmostEqual(got, 36.12 * 1 * 10.0, delta=1e-6,
                               msg="首损 memo 唯一源：361.2 正确；20.248/530.8=字段误用复发")

    def test_盈利仓仍按入场首损计入(self):
        # 龙哥裁决②：约束对象=计划风险 1R（入场承诺），盈利仓不剔除
        s = _make_strategy()
        t = self._fake_trade(PAIR_OF["M"], "2025-01-07 05:40:00", amount=10.0)
        t.stop_loss = 2700.0   # 已 trailing 到盈利侧
        s._first_stop_memo = {f"{t.pair}|{t.open_date}": 2579.2}
        with mock.patch("ChanSmartMoneyStrategyCN.Trade.get_open_trades",
                        return_value=[t]):
            got = s._open_nominal_risk()
        self.assertAlmostEqual(got, (2654.0 - 2579.2) * 1 * 10.0, delta=1e-6,
                               msg="盈利仓 1R 仍计入：748 正确")

    def test_memo缺失_回退风险侧stop_loss(self):
        # 进程重启后旧持仓：memo 缺失 → 风险侧 stop_loss 近似；盈利侧剔除
        s = _make_strategy()
        t = self._fake_trade(PAIR_OF["M"], "2025-01-07 05:40:00", amount=10.0)
        t.stop_loss = 2633.752  # 风险侧（sl<open）
        s._first_stop_memo = {}
        with mock.patch("ChanSmartMoneyStrategyCN.Trade.get_open_trades",
                        return_value=[t]):
            got = s._open_nominal_risk()
        self.assertAlmostEqual(got, (2654.0 - 2633.752) * 1 * 10.0, delta=1e-6)
        t.stop_loss = 2700.0    # 盈利侧 → 回退口径剔除
        with mock.patch("ChanSmartMoneyStrategyCN.Trade.get_open_trades",
                        return_value=[t]):
            self.assertEqual(s._open_nominal_risk(), 0.0)

    def test_空头持仓_首损在open上方(self):
        # 空头 memo 首损在 open 上方，正常计入
        s = _make_strategy()
        t = self._fake_trade(PAIR_OF["M"], "2025-01-07 05:40:00", amount=20.0)
        t.is_short = True
        t.initial_stop_loss = 2654.0 * 1.2
        t.stop_loss = 2700.0
        s._first_stop_memo = {f"{t.pair}|{t.open_date}": 2654.0 + 60.0}
        with mock.patch("ChanSmartMoneyStrategyCN.Trade.get_open_trades",
                        return_value=[t]):
            got = s._open_nominal_risk()
        self.assertAlmostEqual(got, 60.0 * 2 * 10.0, delta=1e-6)

    def test_组合预算_缩减新仓(self):
        # 已持仓合计名义风险 35,000（memo 口径），组合预算 40,000 → 余量 5,000
        # 新仓 risk_lots=19（风险 14,402）→ 缩减到 int(5000/758)=6 手
        # 10 手×dist×10 = risk → dist = risk/100；first_sl = 2654−dist
        opens = []
        for i, risk in enumerate((12000.0, 13000.0, 10000.0)):
            dist = risk / 100.0
            opens.append((["XRP/USDT:USDT", "ETH/USDT:USDT", "BNB/USDT:USDT"][i],
                          f"2025-01-02 05:{i:02d}:00", 2654.0 - dist, 2654.0 - dist))
        got = self._stake_with(opens)
        self.assertAlmostEqual(got, 6 * 2654 * 10, delta=6 * 2654 * 10 * 1e-6,
                               msg="组合预算余量 5000 → 6 手")

    def test_品种cap_缩减新仓(self):
        opens = [("XRP/USDT:USDT", "2025-01-02 05:00:00", 2654.0 - 180.0, 2654.0 - 180.0)]
        got = self._stake_with(opens)
        self.assertAlmostEqual(got, 2 * 2654 * 10, delta=2 * 2654 * 10 * 1e-6,
                               msg="品种 cap 余量 2000 → 2 手")

    def test_组合预算满_硬拒_豁免不绕过(self):
        opens = [("XRP/USDT:USDT", "2025-01-02 05:00:00", 2654.0 - 395.0, 2654.0 - 395.0)]
        got = self._stake_with(opens)
        self.assertEqual(got, 0.0, msg="组合预算已满必须硬拒，3b 豁免不得绕过")

    def test_品种cap满_硬拒_豁免不绕过(self):
        opens = [("XRP/USDT:USDT", "2025-01-02 05:00:00", 2654.0 - 195.0, 2654.0 - 195.0)]
        got = self._stake_with(opens)
        self.assertEqual(got, 0.0, msg="品种 cap 已满必须硬拒，3b 豁免不得绕过")

    def test_无持仓_不受影响(self):
        got = self._stake_with([])
        self.assertAlmostEqual(got, 19 * 2654 * 10, delta=19 * 2654 * 10 * 1e-6,
                               msg="无持仓时组合约束不得影响原风险平价仓")

    def test_入场记录memo(self):
        # custom_stake_amount 入场路径必须把 first_stop 记入 memo
        df = _df_long(2600.0)
        s = _make_strategy(df)
        with mock.patch("ChanSmartMoneyStrategyCN.Trade.get_open_trades",
                        return_value=[]):
            s.custom_stake_amount(
                pair=PAIR_OF["M"], current_time=df.iloc[0]["date"], current_rate=2654.0,
                proposed_stake=30000.0, min_stake=10.0, max_stake=WALLET,
                leverage=1.0, entry_tag=None, side="long")
        key = f"{PAIR_OF['M']}|{df.iloc[0]['date']}"
        self.assertAlmostEqual(s._first_stop_memo[key], 2579.2, delta=1e-6,
                               msg="入场首损必须记录 memo（组合约束唯一精确源）")


class TestOneLotExemption3b(unittest.TestCase):
    """3b 一手豁免硬条件（龙哥 12-31 裁死：缺一拒绝）。"""

    def test_资金够但一手风险超预算_拒绝(self):
        # AU 800：ref=760 → buf=0.008 → stop=753.92 → entry=800+0.02=800.02
        # dist=46.1 → 1 手风险=46.1×1000=46100 > 15000 → 拒绝 0
        # （旧 12-30 豁免会开 1 手——本牙验证新硬条件把这条后门堵死）
        got = _stake(_df_long(760.0), "AU", 800.0, max_stake=1400000.0)
        self.assertEqual(got, 0.0, "1 手风险 4.6 万 > 1.5 万预算必须拒绝（防绕过）")

    def test_资金够且一手风险预算内_恰好一手(self):
        # 龙哥 3b-②语义：资金够 + 1 手风险 ≤ 预算 + 2 手风险 > 预算 → 恰好 1 手
        # M 2654：ref=1668 → buf=0.008 → stop=1654.656 → entry=2655 → dist=1000.344
        # 1 手风险=10003.44 ≤ 15000；2 手=20006.9 > 15000 → risk_lots=1
        got = _stake(_df_long(1668.0, amp=0.0), "M", 2654.0)
        self.assertAlmostEqual(got, 1 * 2654 * 10, delta=26.54e-3,
                               msg="1 手风险≤预算且 2 手超预算 → 恰好 1 手")

    def test_资金不够_拒绝(self):
        # max_stake=1000 < 1 手保证金 1857.8 → margin_lots=0 → 拒绝（钱不够，与风险无关）
        got = _stake(_df_long(2620.0, amp=0.0), "M", 2654.0, max_stake=1000.0)
        self.assertEqual(got, 0.0)


class TestTagBranches(unittest.TestCase):
    """分型复刻：3a/3b 中枢边界 / 2/2s 前低前高 / 有效性判断（小克实现级风险①③）。"""

    def test_多头3a_中枢边界止损(self):
        # 多头 tag=chan_3a：zs_high=2660 → stop=2660×0.992=2638.72 < entry 2655 → 有效
        # dist=2655−2638.72=16.28 → risk_lots=floor(15000/162.8)=92 手
        df = _df_long(2600.0, zs_high=2660.0)
        got = _stake(df, "M", 2654.0, max_stake=WALLET, entry_tag="chan_3a")
        self.assertAlmostEqual(got, 92 * 2654 * 10, delta=92 * 2654 * 10 * 1e-6)

    def test_多头3a_中枢在下方无效_回退默认(self):
        # zs_high=NaN → 分型 None → 回退默认 ref=2600 → stop=2579.2
        # dist=75.8 → 19 手（与 test_首损距离场景A 相同——回退链必须与默认一致）
        df = _df_long(2600.0)  # zs_high=NaN
        got = _stake(df, "M", 2654.0, entry_tag="chan_3a")
        self.assertAlmostEqual(got, 19 * 2654 * 10, delta=19 * 2654 * 10 * 1e-6)

    def test_多头2s_前低止损(self):
        # 多头 tag=chan_2s：ref2=2580 → stop=2580×0.992=2559.36 < entry → 有效
        # dist=2655−2559.36=95.64 → risk_lots=floor(15000/956.4)=15 手
        df = _df_long(2600.0, ref2=2580.0)
        got = _stake(df, "M", 2654.0, entry_tag="chan_2s")
        self.assertAlmostEqual(got, 15 * 2654 * 10, delta=15 * 2654 * 10 * 1e-6)

    def test_空头3a_中枢边界止损(self):
        # 空头 tag=chanS_3a：zs_low=2640 → stop=2640×1.008=2661.12 > entry 2653 → 有效
        # dist=2661.12−2653=8.12 → risk_lots=floor(15000/81.2)=184 手
        df = _df_short(2700.0, zs_low=2640.0)
        got = _stake(df, "M", 2654.0, max_stake=WALLET, side="short", entry_tag="chanS_3a")
        self.assertAlmostEqual(got, 184 * 2654 * 10, delta=184 * 2654 * 10 * 1e-6)

    def test_空头3a_中枢在上方无效_回退默认(self):
        # zs_low=NaN → 回退默认 ref_s=2700 → stop=2721.6 → dist=68.6 → 21 手
        df = _df_short(2700.0)
        got = _stake(df, "M", 2654.0, side="short", entry_tag="chanS_3a")
        self.assertAlmostEqual(got, 21 * 2654 * 10, delta=21 * 2654 * 10 * 1e-6)


if __name__ == "__main__":
    unittest.main()

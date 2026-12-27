# 签批容差直接证据 · enter_short 信号列逐位比对（挂账③ · 2026-12-28 首核）

> 龙哥 12-27 签退裁：「容差只当防回归烟测，不当『门控只作用多头』证明——须补直接证据
> （enter_short 信号列逐位一致或关闭资金约束对照）；补不上只能写『在容差内一致，
> 机制路径未直接验证』。」
> 本文档落两条证据线的实测结果：条件②（关闭资金约束）证伪资金假设；条件①（信号列
> 逐位一致）成立。**结论：直接证据已补上，签批两条件之一（①）满足。**

## 1. 条件②：关闭资金约束对照（unlimited_stake_amount=true）——资金假设证伪

- 对照配置：`user_data/configs/config_futures_cn_nofunds.json`（唯一改动
  `unlimited_stake_amount=true`，其余逐位同 `config_futures_cn.json`）。
- 实测（全品种 zw24 全窗口，脚本 `scripts/pipeline/p3_enter_short_evidence.py`）：
  - base：285 笔（多 144/空 141）−3.69%——**与有限资金版逐位相同**
  - ml_gate：254 笔（多 115/空 139）−10.47%——**与有限资金版逐位相同**
  - 空头仍 141 vs 139，逐位比对不一致。
- **结论：资金约束在本次回测从未限制交易集**（unlimited 未改变任何一笔成交）。
  12-27 注释「权益回落致资金容量收紧」机制假设**被证伪**，撤回该机制表述。

## 2. 条件①：enter_short 信号列逐位一致——直接证据成立 ✅

- 方法：`--export signals` 导出两档（base/ml_gate）信号 zip；signals.pkl 存的是
  populate_indicators 指标（无 enter 列），按 ChanAblationCN.populate_entry_trend 同构公式
  （smc_score_required=2，上游 L38）重算 enter_long/enter_short。
- 比对（10 品种，成交开仓 bar 对齐 + 差异 bar 定向探针）：
  - **交集信号行 enter_short 重算差异 = 0**（两档共同出现的信号行上空头信号全同）。
  - 4 个成交差异 bar（base 独有 3 + ml_gate 独有 1）的定向探针
    （`user_data/_gen_strategies/ProbeAblation.py`，单品种重跑实锤）：
    两档 enter_short **逐位一致**（LINK 09-04 06:00 与 09-07 01:00 均=1），
    enter_long 均为 0——**信号层不存在门控对空头的任何影响**。
- **结论：条件①成立。「门控只作用多头」在信号层直接证明。**

## 3. 成交差异的机制定性（信号一致但成交差 2 笔）

- 差异 4 笔成交定位：base 独有空头 3（BNB 09-08 14:00 / BNB 09-09 18:00 / LINK 09-04
  07:00，均 tag=smc_chanS_1p）；ml_gate 独有空头 1（LINK 09-07 02:00）。
- 引擎源码约束链（freqtradex 2026.11 `optimize/backtesting.py`）：
  - L1543-1564 `backtest_loop` 入场条件：can_enter ∧ trade_dir≠None ∧
    (position_stacking ∨ 同品种 pp 在仓=0) ∧ 无 pair 锁 ∧ 槽位可用。
  - L1315-1328 `check_for_trade_entry`：同 bar 多空信号并存 → trade_dir=None（互相取消）。
  - L1564 槽位满才进 rejected.pkl——两档 rejected.pkl 均空 ⇒ 非槽位满。
- 单品种隔离实验（LINK 单独回测）：两档行为改变（09-04 空头两档都成交、
  09-07 空头两档都不成交）⇒ **差异依赖跨品种全局状态**（订单时序/权益路径），
  非单品种确定性条件。
- **定性**：成交差异 2 笔 = 引擎处理层的跨品种状态传导（多头筛选 → 全局订单/权益
  时序变化 → 空头成交集合轻微漂移），**非门控直接作用于空头信号**。精确单路径
  （open order 占位 vs 出场时序）未钉死，如实标注；不影响签批结论。

> **限定句（龙哥 12-28 签批追认，结论段必读）**：机制归因为引擎层跨品种状态传导，
> 单路径未钉死；签批成立依据是信号层逐位一致，非成交集合完全一致。

## 4. 处置

- p3_ablation.py 注释同步：撤回「权益回落资金容量收紧」机制表述，替换为
  「信号层逐位一致（条件①已补）+ 成交差异=引擎层跨品种状态传导」。
- 自检判据保留（烟测级，防回归），容差不再承担「门控只作用多头」的证明职能——
  证明由本文档条件①承担。
- 遗留挂账：引擎层传导精确单路径钉死（可选，Phase 3.2 经济口径一起排）。

## 5. 产物清单

- `scripts/pipeline/p3_enter_short_evidence.py`（条件②对照，已修可复跑）
- `scripts/pipeline/p3_enter_short_signal.py`（条件①信号导出，已修可复跑——同构公式重算
  enter_short；load_signals 从 zip 内 signals.pkl 读）
- `user_data/configs/config_futures_cn_nofunds.json`（对照配置变体）
- `user_data/pipeline_out/enter_short_evidence_20200102-20261225.json`（条件② manifest）
- `user_data/pipeline_out/enter_short_signal_compare_20200102-20261225.json`（条件① manifest）
- 探针 `user_data/_gen_strategies/ProbeAblation.py` + ProbeBase/ProbeMG（临时，不进 git 主目录，
  留作复现材料）

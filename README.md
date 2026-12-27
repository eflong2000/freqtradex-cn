# freqtradex-cn

freqtradeX（缠论 × Smart Money × ML 的 freqtrade 策略库）的**国内期货移植项目**。

## 定位（龙哥 2026-12-27 拍板）

| 决策 | 内容 |
|---|---|
| D1 位置 | 本地 `C:\Users\win10\Hermes-Agent\freqtradex-cn` / 远端 `github.com/eflong2000/freqtradex-cn` |
| D2 深度 | A·全量移植：策略原样含 ML 门控代码 + train_ml 训练管道 + 预训练 joblib，**ML 门控考虑今后升级**；运行默认 ML disable（收官结论铁律：AUC 0.491 未证实、不构成交易授权） |
| D3 数据 | 10 品种 × 5m 起步（1m 二期）：AU/AG/JM/SC/M/MA/TA/RB/SA/RU |

**移植的是框架能力+验证流水线，不是「策略可盈利」预期**。上游五轮验证收官定性（2026-12-26，小墨线 `AI-news/_research/freqtradeX/reports/00-收官归档_20261226.md`）：+79.8% 是 Binance 口径乐观上界；缠论信号独立可盈利性被证伪（OOF −0.558% p=0.044）；ML 门控 AUC 0.491 未证实；策略框架级偏上，**不构成交易授权**。

## 上游来源

- 原仓：`beatyman/freqtradeX` @ **e5c7478db84b1a9f2037b270449f447f6d01e0eb**（2026-09-28）
- vendor 进本仓 `upstream/`（去 .git，README 保留）
- 缠论引擎：Vespa314/chan.py（纯标准库），vendor 于 `user_data/chan/`

## 目录

```
freqtradex-cn/
├── upstream/                # 上游 pinned 快照（只读基准，vendor 化）
├── user_data/
│   ├── chan/                # vendored 缠论引擎（上游原样）
│   ├── strategies/          # 三策略（ChanSmartMoneyStrategy 主力 / ChanFuturesStrategy 基座 / ChanStructStrategy 教学）
│   ├── configs/             # config_futures_cn.json（国内化）+ 上游原 configs
│   ├── ml/                  # train_ml.py + ml_best_long.joblib（D2=A 全量保留）
│   ├── data/                # 双目录物理隔离：binance/=enc 复现（真币），binanceusdm/=国内伪装（天勤转换）
├── scripts/                 # tqsdk_to_freqtrade.py 转换层等工具
└── docs/                    # 计划/报告
```

## 数据管道（Phase 1 已完成）

天勤 DataDownloader CSV → freqtrade feather（**--dst 必须指向 config exchange 对应的目录 binanceusdm/futures**）：

```bash
.venv/Scripts/python.exe scripts/tqsdk_to_freqtrade.py \
  --src "C:/Users/win10/Hermes-Agent/Harness/quant_research/l2_liquidation_20261226/data/raw" \
  --dst user_data/data/binanceusdm/futures --tf 5m
```

铁律（口径先写死，不回调）：
- 时区：天勤北京时间 naive → UTC tz-aware（−8h）；夜盘 02:30 北京 = 前一日 18:30 UTC
- 价格 raw as returned，不复权不换月（换月口径 Phase 2.2 单独写死）
- volume=bar 成交量原值；OI 进 `-open_interest.feather` 附加文件
- **pair 伪装映射**（引擎 pair 校验无绕过口）：品种→Binance USD-M 真实 pair，真名对照 `docs/pair_mask.md`；60m 数据文件名用 1h（freqtrade 命名约定）
- QC 与源 CSV 逐位一致（行数/OHLC/NaN），已与小尼 30/30 manifest 对齐（5m 总 1,342,326 行 / 60m 总 135,402 行）

## 环境（与小尼 12-26 冻结清单逐位一致）

- Python 3.12.13（uv：`uv venv --python 3.12 .venv`）
- freqtrade==2026.11 / ccxt 4.5.99 / pandas 3.1.2 / numpy 2.5.5 / scikit-learn 1.9.0 / joblib 1.6.0 / ta-lib 0.8.4
- 安装：`UV_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple uv pip install --python .venv freqtrade==2026.11 scikit-learn==1.9.0 ta-lib==0.8.4 joblib==1.6.0`

## 回测（Phase 2 进行中）

enc 基线（Phase 2.1 验收，已通过）：
```bash
.venv/Scripts/python.exe -m freqtrade backtesting \
  --config user_data/configs/config_binance_repro.json \
  --strategy ChanSmartMoneyStrategy \
  --timerange 20240301-20260920 --cache none \
  --timeframe 1h --timeframe-detail 5m
# 结果：205 笔 +78.78% —— 与收官数字逐位一致
```

国内 smoke（10 品种 5m/1h，ChanSmartMoneyStrategyCN）：
```bash
.venv/Scripts/python.exe -m freqtrade backtesting \
  --config user_data/configs/config_futures_cn.json \
  --strategy ChanSmartMoneyStrategyCN \
  --timerange 20200102-20261225 --cache none \
  --timeframe 1h --timeframe-detail 5m
```

注意：国内无 funding rate，策略内 funding 相关逻辑置 0（Phase 2.2）；涨跌停/换月口径在 Phase 2.2 写死；
**USDT=CNY 语义占位**，金额口径 Phase 3.2 成本模型还原。

## 立项计划

`AI-news/docs/freqtradeX国内期货移植_立项计划_v0.1_20261227.md`（含分期/验收/风险预注册铁律）。

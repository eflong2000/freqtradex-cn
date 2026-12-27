# 品种 ↔ 伪装 pair 映射表

freqtrade 的 pairlist 校验强制 `pair in exchange.markets`（`IPairList._whitelist_for_active_markets`，无官方绕过口），
国内期货品种（AU/AG/JM/...）不在任何 ccxt 交易所 markets 中。因此数据文件名与 config whitelist 一律使用
**Binance USD-M (binanceusdm) 真实永续交易对**伪装，内容=对应国内品种的天勤主连数据。
（选 binanceusdm 理由：fapi.binance.com 本机直连 200 可达，markets/tickers 加载无需代理；OKX www.okx.com 需代理且 sync 客户端偶发不走代理。）

| 国内品种 | 天勤主连 | 伪装 pair（Binance USD-M） | 数据文件名前缀 |
|---|---|---|---|
| 沪金 | KQ.m@SHFE.au | BTC/USDT:USDT | BTC_USDT_USDT |
| 沪银 | KQ.m@SHFE.ag | ETH/USDT:USDT | ETH_USDT_USDT |
| 焦煤 | KQ.m@DCE.jm | SOL/USDT:USDT | SOL_USDT_USDT |
| 原油 | KQ.m@INE.sc | BNB/USDT:USDT | BNB_USDT_USDT |
| 豆粕 | KQ.m@DCE.m | XRP/USDT:USDT | XRP_USDT_USDT |
| 甲醇 | KQ.m@CZCE.MA | DOGE/USDT:USDT | DOGE_USDT_USDT |
| PTA | KQ.m@CZCE.TA | ADA/USDT:USDT | ADA_USDT_USDT |
| 螺纹 | KQ.m@SHFE.rb | AVAX/USDT:USDT | AVAX_USDT_USDT |
| 纯碱 | KQ.m@CZCE.SA | LINK/USDT:USDT | LINK_USDT_USDT |
| 橡胶 | KQ.m@SHFE.ru | LTC/USDT:USDT | LTC_USDT_USDT |

铁律：
- 映射唯一真相源 = `scripts/tqsdk_to_freqtrade.py` 的 `CN_MASK_MAP`（本文档为对照说明，改动须同步两处）
- 任何报告/分析写结论时**必须用真品种名**（AU/AG/...），伪 pair 名只在引擎配置/文件层出现
- enc 复现数据（真 Binance 数据）在 `user_data/data/binance/futures/`，与国内数据（binanceusdm 目录伪装）物理隔离，勿混淆
- 伪装的代价（USDT=CNY 语义占位、金额单位失真）在 Phase 3.2 成本模型用合约乘数/price_tick 还原

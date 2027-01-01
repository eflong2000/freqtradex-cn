#!/bin/bash
# B3 补跑（接 K4 主链 A0-A2-B1-B2 之后，串行纪律）
cd /c/Users/win10/Hermes-Agent/freqtradex-cn || exit 1
PY=.venv/Scripts/python.exe
CONFIG=user_data/configs/config_futures_cn.json
TR=20200102-20261225
DATADIR=user_data/data/zw24
OUT=user_data/backtest_results
echo "[k4b3] == start B3 (ChanSmartMoneyK4B3) $(date +%F_%T)"
$PY -m freqtrade backtesting --config "$CONFIG" --strategy ChanSmartMoneyK4B3 \
  --timerange "$TR" --cache none --timeframe 5m \
  --datadir "$DATADIR" \
  --backtest-directory "$OUT/k4_B3" \
  > "$OUT/k4_B3.log" 2>&1
echo "[k4b3] == done B3 rc=$? $(date +%F_%T)"

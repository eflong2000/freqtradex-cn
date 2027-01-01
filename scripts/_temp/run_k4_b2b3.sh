#!/bin/bash
# B2/B3 串行补跑（B2 首次启动撞 binance 451 瞬时失败 rc=2，重跑）
cd /c/Users/win10/Hermes-Agent/freqtradex-cn || exit 1
# 直连 binance API（代理出口 IP 被 451 地域限制；curl 直连实测 200）
unset HTTP_PROXY HTTPS_PROXY http_proxy https_proxy
PY=.venv/Scripts/python.exe
CONFIG=user_data/configs/config_futures_cn.json
TR=20200102-20261225
DATADIR=user_data/data/zw24
OUT=user_data/backtest_results
for arm in B2 B3; do
  echo "[k4] == start $arm $(date +%F_%T)"
  $PY -m freqtrade backtesting --config "$CONFIG" --strategy "ChanSmartMoneyK4${arm}" \
    --timerange "$TR" --cache none --timeframe 5m \
    --datadir "$DATADIR" \
    --backtest-directory "$OUT/k4_${arm}" \
    > "$OUT/k4_${arm}.log" 2>&1
  echo "[k4] == done $arm rc=$? $(date +%F_%T)"
done

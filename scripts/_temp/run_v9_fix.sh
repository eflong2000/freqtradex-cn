#!/bin/bash
# ArmA（绝对口径版）+ ArmC（单笔不变版）重跑（小尼第 20 轮复验钉死口径）
cd /c/Users/win10/Hermes-Agent/freqtradex-cn || exit 1
PY=.venv/Scripts/python.exe
CONFIG=user_data/configs/config_futures_cn.json
TR=20250101-20261225
OUT=user_data/backtest_results

for arm in arma armc; do
  case $arm in
    arma) strat=ChanSmartMoneyV9ArmA ;;
    armc) strat=ChanSmartMoneyV9ArmC ;;
  esac
  echo "[v9fix] == start $arm ($strat) $(date +%H:%M:%S)"
  $PY -m freqtrade backtesting --config "$CONFIG" --strategy "$strat" \
    --timerange "$TR" --cache none --timeframe 5m \
    --backtest-directory "$OUT/v9_${arm}_fix" \
    > "$OUT/v9_${arm}_fix.log" 2>&1
  echo "[v9fix] == done $arm rc=$? $(date +%H:%M:%S)"
done
echo "[v9fix] ALL DONE $(date +%H:%M:%S)"

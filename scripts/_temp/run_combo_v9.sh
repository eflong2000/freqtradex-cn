#!/bin/bash
# combo v9 五臂顺序回测（预注册 12-31 冻结；跑完 FAIL 不调系数）
# 臂序：haircut(主臂) → static(对照) → arma(探索) → armc(探索) → haircut_gate(附加子臂)
cd /c/Users/win10/Hermes-Agent/freqtradex-cn || exit 1
PY=.venv/Scripts/python.exe
CONFIG=user_data/configs/config_futures_cn.json
TR=20250101-20261225
OUT=user_data/backtest_results

declare -A ARMS=(
  [haircut]=ChanSmartMoneyV9Haircut
  [static]=ChanSmartMoneyV9Static
  [arma]=ChanSmartMoneyV9ArmA
  [armc]=ChanSmartMoneyV9ArmC
  [haircut_gate]=ChanSmartMoneyV9HaircutGate
)
for arm in haircut static arma armc haircut_gate; do
  strat=${ARMS[$arm]}
  echo "[v9] == start $arm ($strat) $(date +%H:%M:%S)"
  $PY -m freqtrade backtesting --config "$CONFIG" --strategy "$strat" \
    --timerange "$TR" --cache none --timeframe 5m \
    --backtest-directory "$OUT/v9_$arm" \
    > "user_data/backtest_results/v9_${arm}.log" 2>&1
  rc=$?
  echo "[v9] == done $arm rc=$rc $(date +%H:%M:%S)"
done
echo "[v9] ALL DONE $(date +%H:%M:%S)"

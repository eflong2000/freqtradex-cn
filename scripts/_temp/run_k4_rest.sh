#!/bin/bash
# K4 后续臂串行（A1→A2→B1→B2→B3；B3 用 run_k4_b3.sh 或并入）
# 注意：B1→B2→B3 串行不并行写死；A0 已确认（小克复核 13:12 + 小尼复算通过）
cd /c/Users/win10/Hermes-Agent/freqtradex-cn || exit 1
PY=.venv/Scripts/python.exe
CONFIG=user_data/configs/config_futures_cn.json
TR=20200102-20261225
DATADIR=user_data/data/zw24
OUT=user_data/backtest_results
for arm in A1 A2 B1 B2; do
  echo "[k4] == start $arm $(date +%F_%T)"
  $PY -m freqtrade backtesting --config "$CONFIG" --strategy "ChanSmartMoneyK4${arm}" \
    --timerange "$TR" --cache none --timeframe 5m \
    --datadir "$DATADIR" \
    --backtest-directory "$OUT/k4_${arm}" \
    > "$OUT/k4_${arm}.log" 2>&1
  echo "[k4] == done $arm rc=$? $(date +%F_%T)"
done

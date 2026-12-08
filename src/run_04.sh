#!/usr/bin/env bash
# 仅重跑 04_predict（需 MySQL 在线，特征/模型已落盘）
set -e

# 公共函数库：环境变量 / python 定位 / MySQL 启动
source /data/common.sh

airq_load_env
cd "$AIRQ_HOME"
airq_resolve_python
airq_start_mysql 40

"$AIRQ_PY" scripts/04_predict.py
airq_log "RUN04_DONE"

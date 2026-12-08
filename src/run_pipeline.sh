#!/usr/bin/env bash
# run_pipeline.sh —— 一键跑通：启动 MySQL → 建库 → ETL → 特征 → 训练 → 预测
set -e

# 公共函数库：环境变量 / python 定位 / MySQL 启动
source /data/common.sh

airq_load_env
cd "$AIRQ_HOME"
airq_resolve_python
airq_start_mysql 40

for step in init_db.py scripts/01_etl.py scripts/02_feature.py \
            scripts/03_train.py scripts/04_predict.py; do
  airq_log "=== ${step} ==="
  "$AIRQ_PY" "$step"
done

airq_log "ALL_PIPELINE_DONE"

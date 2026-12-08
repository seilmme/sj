#!/bin/bash
# ==============================================================
#  近期真实数据管线（最近一个月 / 全国地级及以上城市）
#  作用：为「历史趋势 / 污染预测 / 污染日历」三页补充真实近期数据
#
#  用法：
#      wsl -u root bash /data/run_recent.sh            # 采集 + 入库 + 建模
#      wsl -u root bash /data/run_recent.sh  skip      # 跳过采集，直接用已有 CSV
#      wsl -u root bash /data/run_recent.sh  coords    # 仅重建全国城市坐标表
# ==============================================================
set -u

# 公共函数库：环境变量 / python 定位 / MySQL 启动
source /data/common.sh

airq_load_env
cd "$AIRQ_HOME"
airq_resolve_python
airq_start_mysql 60
mysqladmin --socket="$AIRQ_SOCK" ping 2>&1 | head -1

# ---- 全国城市坐标表（缺失则先构建，约 7 分钟；仅首次需要） ----
if [ ! -f "$AIRQ_HOME/crawler/china_cities.csv" ] || [ "${1:-}" = "coords" ]; then
  airq_log "===== 0/2 构建全国城市坐标表（Photon 地理编码）====="
  "$AIRQ_PY" crawler/build_city_coords.py
  [ "${1:-}" = "coords" ] && airq_log "COORDS_DONE" && exit 0
fi

# ---- 采集（可选跳过） ----
if [ "${1:-}" != "skip" ]; then
  airq_log "===== 1/2 采集近 ${RECENT_DAYS:-30} 天真实数据 ====="
  "$AIRQ_PY" -u crawler/openmeteo_collector.py || {
    airq_err "采集失败（网络抖动/超时），为避免复用旧 CSV 污染数据，终止管线。"
    exit 1
  }
else
  airq_log "===== 跳过采集，复用已有 CSV ====="
fi

# ---- 入库 + 特征 + 建模 + 预测 + 应用表 ----
airq_log "===== 2/2 入库 / 特征 / 建模 / 预测 ====="
"$AIRQ_PY" scripts/05_recent_pipeline.py
airq_log "RECENT_PIPELINE_DONE"

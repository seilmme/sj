#!/usr/bin/env bash
# ==============================================================
#  common.sh —— 部署脚本公共函数库（设计文档 §3.4 公共支撑层）
#
#  用法（每个启动脚本第一行 source 即可）：
#      source /data/common.sh
#      airq_load_env
#      airq_resolve_python
#      airq_start_mysql 40
#      "$AIRQ_PY" web/app.py
#
#  抽取原因：原先 start_services.sh / run_pipeline.sh / run_04.sh /
#  run_recent.sh 四处各写了一遍「启动 MySQL + 等待就绪 + 清理残留 socket」
#  的逻辑，等待秒数、报错文案还不一致，改一处要改四处。
# ==============================================================

# 可用环境变量覆盖，便于迁移目录或在别处复用
export AIRQ_HOME="${AIRQ_HOME:-/data}"
export AIRQ_RUN_DIR="${AIRQ_RUN_DIR:-$AIRQ_HOME/mysql_run}"
export AIRQ_SOCK="${AIRQ_SOCK:-$AIRQ_RUN_DIR/mysql.sock}"
export AIRQ_PY="${AIRQ_PY:-/opt/miniconda3/envs/airq/bin/python}"

# ---- 日志 ----
airq_log() { printf '[%s] %s\n' "$(date '+%H:%M:%S')" "$*"; }
airq_warn() { printf '[%s] [WARN] %s\n' "$(date '+%H:%M:%S')" "$*" >&2; }
airq_err() { printf '[%s] [ERROR] %s\n' "$(date '+%H:%M:%S')" "$*" >&2; }
airq_die() { airq_err "$*"; exit 1; }

# ---- 环境 ----
airq_load_env() {
  if [ -f "$AIRQ_HOME/env.sh" ]; then
    # shellcheck disable=SC1090
    source "$AIRQ_HOME/env.sh"
  else
    airq_warn "未找到 $AIRQ_HOME/env.sh，沿用当前环境变量"
  fi
}

# 定位 airq 环境 python（root 下 PATH 可能不含 conda），结果写回 AIRQ_PY
airq_resolve_python() {
  if [ ! -x "$AIRQ_PY" ]; then
    AIRQ_PY="$(command -v python || true)"
  fi
  [ -n "$AIRQ_PY" ] && [ -x "$AIRQ_PY" ] \
    || airq_die "找不到 airq 环境的 python，请确认 /opt/miniconda3/envs/airq 已创建"
  export AIRQ_PY
  airq_log "使用 Python: $AIRQ_PY"
}

# ---- MySQL ----
airq_mysql_ping() { mysqladmin --socket="$AIRQ_SOCK" ping >/dev/null 2>&1; }

# 启动 MySQL 并等待就绪；参数：最长等待秒数（默认 40）
airq_start_mysql() {
  local wait_s="${1:-40}"
  local i

  mkdir -p "$AIRQ_RUN_DIR"
  chown -R mysql:mysql "$AIRQ_RUN_DIR" 2>/dev/null || true

  if airq_mysql_ping; then
    airq_log "MySQL 已在运行"
    return 0
  fi

  airq_log "启动 MySQL ..."
  # WSL 重启后残留的 socket/pid 会让 mysqld 报
  # "Another process with pid xx is using unix socket file" 起不来
  rm -f "$AIRQ_SOCK" "$AIRQ_SOCK.lock" "$AIRQ_RUN_DIR/mysql.pid"
  setsid mysqld --user=mysql --datadir=/var/lib/mysql \
    --socket="$AIRQ_SOCK" \
    --pid-file="$AIRQ_RUN_DIR/mysql.pid" \
    --log-error="$AIRQ_RUN_DIR/mysql.err" --mysqlx=OFF >/dev/null 2>&1 &

  for i in $(seq 1 "$wait_s"); do
    if airq_mysql_ping; then
      airq_log "MySQL ready after ${i}s"
      return 0
    fi
    sleep 1
  done

  airq_die "MySQL 启动失败，请查看 $AIRQ_RUN_DIR/mysql.err"
}

# 确保 MySQL 在线（已在运行则直接返回），供各脚本入口统一调用
airq_require_mysql() { airq_start_mysql "${1:-40}"; }

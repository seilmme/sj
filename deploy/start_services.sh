#!/usr/bin/env bash
# start_services.sh —— 启动空气质量监测系统（MySQL + Flask）
# 用法（在 Windows CMD / PowerShell 里）：
#   wsl -u root bash /data/start_services.sh
# 启动后保持此终端窗口打开，浏览器访问 http://localhost:5000
# （WSL 无 systemd，MySQL 与 Flask 都靠本脚本前台拉起；关掉窗口服务即停）
set -e

# 公共函数库：环境变量 / python 定位 / MySQL 启动
source /data/common.sh

airq_load_env
cd "$AIRQ_HOME"
airq_resolve_python

# 端口 5000 若已被旧进程占用，先停掉，避免 "Address already in use"
OLD_PID=$(ss -lntp 2>/dev/null | grep ':5000' | grep -o 'pid=[0-9]*' | head -1 | cut -d= -f2)
if [ -n "${OLD_PID:-}" ]; then
  airq_log "端口 5000 已被进程 ${OLD_PID} 占用，先停止旧服务"
  kill "$OLD_PID" 2>/dev/null || true
  sleep 2
fi

airq_start_mysql 40

# 启动 Flask（前台运行，终端不关则服务不灭）
airq_log "启动 Flask，访问 http://localhost:5000 （Ctrl+C 退出）"
exec "$AIRQ_PY" web/app.py

#!/usr/bin/env bash
# verify.sh —— 端到端联调验证：MySQL → 采集 → Flask → 10 个 API → 退出
# 用法：wsl -u root bash /data/verify.sh
source /data/env.sh
cd /data
export PY=/opt/miniconda3/envs/airq/bin/python
SOCK=/data/mysql_run/mysql.sock

# ---- MySQL（WSL 无 systemd；先清残留 socket/pid，否则 mysqld 起不来） ----
mkdir -p /data/mysql_run && chown -R mysql:mysql /data/mysql_run
if ! mysqladmin --socket="$SOCK" ping >/dev/null 2>&1; then
  rm -f "$SOCK" "$SOCK.lock" /data/mysql_run/mysql.pid
  setsid mysqld --user=mysql --datadir=/var/lib/mysql \
    --socket="$SOCK" --pid-file=/data/mysql_run/mysql.pid \
    --log-error=/data/mysql_run/mysql.err --mysqlx=OFF >/dev/null 2>&1 &
  for i in $(seq 1 40); do
    mysqladmin --socket="$SOCK" ping >/dev/null 2>&1 && { echo "MySQL ready ${i}s"; break; }
    sleep 1
  done
fi
if ! mysqladmin --socket="$SOCK" ping >/dev/null 2>&1; then
  echo "ERROR: MySQL 启动失败，查看 /data/mysql_run/mysql.err"; exit 1
fi

# ---- 实时采集（失败不阻塞，库里已有数据也能测通） ----
$PY web/realtime_collector.py || echo "[WARN] 实时采集失败，继续用库内数据"

# ---- Flask ----
$PY web/app.py > /tmp/flask_verify.log 2>&1 &
FLASK_PID=$!
trap 'kill $FLASK_PID 2>/dev/null' EXIT
for i in $(seq 1 40); do
  (exec 3<>/dev/tcp/127.0.0.1/5000) 2>/dev/null && { echo "Flask ready ${i}s"; break; }
  sleep 1
done

FAIL=0
check() {   # check <名称> <URL>
  local name="$1" url="$2" body code
  body=$(curl -s -m 30 -w '\n%{http_code}' "http://127.0.0.1:5000$url")
  code=$(echo "$body" | tail -1)
  if [ "$code" != "200" ]; then
    echo "  [FAIL] $name  HTTP=$code"; FAIL=$((FAIL + 1)); return
  fi
  # HTTP 200 不代表有数据：空 series/data 在页面就是空白图，同样算联调失败
  if echo "$body" | grep -qE '"(series|data)":\[\]'; then
    echo "  [EMPTY] $name  返回空数据集"; FAIL=$((FAIL + 1)); return
  fi
  echo "  [OK]   $name  ($(echo "$body" | head -c 90 | tr -d '\n'))"
}

echo "=== A1–A10 接口联调 ==="
check "A9 总览"            "/api/overview"
check "A1 实时(北京市)"    "/api/aqi/realtime?city=%E5%8C%97%E4%BA%AC%E5%B8%82"
check "A2 城市列表"        "/api/aqi/cities?province=%E5%8C%97%E4%BA%AC"
check "A10 分析城市"       "/api/cities/analysis"
check "A3 趋势(日)"        "/api/trend?city=%E5%8C%97%E4%BA%AC&granularity=day"
check "A3 趋势(时)"        "/api/trend?city=%E5%8C%97%E4%BA%AC&granularity=hour&start=2026-09-19%2000:00:00&end=2026-09-20%2023:59:59"
check "A3 趋势(月)"        "/api/trend?city=%E5%8C%97%E4%BA%AC&granularity=month"
check "A4 下一小时"        "/api/predict/next?city=%E5%8C%97%E4%BA%AC"
check "A5 实际vs预测"      "/api/predict/compare?city=%E5%8C%97%E4%BA%AC&hours=72"
check "A6 污染日历"        "/api/calendar?city=%E5%8C%97%E4%BA%AC&year=2026"
check "A7 模型评估"        "/api/model/info"
check "A8 特征重要性"      "/api/model/importance"

echo "=== 汇总 ==="
if [ "$FAIL" -eq 0 ]; then echo "ALL_APIS_OK"; else echo "FAILED=$FAIL"; fi
exit "$FAIL"

#!/usr/bin/env bash
# ==============================================================
#  sync.sh —— 把 Windows 侧项目代码同步进 WSL 的 /data
#
#  为什么要有这个脚本：
#    Windows 与 WSL 不共享文件系统（/data 是 WSL 内部目录），改完代码
#    必须显式复制。而 CMD / PowerShell 不支持用反斜杠续行，多行命令
#    粘进 CMD 会报 "unexpected EOF while looking for matching `'`"。
#    本脚本把整套复制动作收成一条命令。
#
#  用法（Windows CMD / PowerShell 任选其一）：
#    wsl -u root bash /mnt/e/gingz/biyesheji/deploy/sync.sh
#    wsl -u root bash /mnt/e/gingz/biyesheji/deploy/sync.sh --start   # 同步后直接启动
#    wsl -u root bash /mnt/e/gingz/biyesheji/deploy/sync.sh --check   # 只做语法校验
#
#  可用环境变量覆盖：AIRQ_SRC（默认 /mnt/e/gingz/biyesheji）
#                    AIRQ_HOME（默认 /data）
# ==============================================================
set -euo pipefail

SRC="${AIRQ_SRC:-/mnt/e/gingz/biyesheji}"
DST="${AIRQ_HOME:-/data}"
DO_START=0
CHECK_ONLY=0

for arg in "$@"; do
  case "$arg" in
    -s|--start) DO_START=1 ;;
    -c|--check) CHECK_ONLY=1 ;;
    -h|--help)
      sed -n '2,22p' "$0" | sed 's/^# \{0,1\}//'
      exit 0 ;;
    *)
      echo "[ERROR] 未知参数: $arg（可用：--start / --check / --help）" >&2
      exit 2 ;;
  esac
done

say()  { printf '[%s] %s\n' "$(date '+%H:%M:%S')" "$*"; }
die()  { printf '[%s] [ERROR] %s\n' "$(date '+%H:%M:%S')" "$*" >&2; exit 1; }

[ -d "$SRC" ] || die "找不到源目录 $SRC"
[ -d "$DST" ] || die "找不到目标目录 $DST（WSL 中 /data 未初始化？）"

# 复制某个目录下的全部条目（跳过 __pycache__），子目录递归
copy_group() {
  local src_dir="$1" dst_dir="$2" label="$3"
  [ -d "$src_dir" ] || return 0
  mkdir -p "$dst_dir"
  local n=0 f base
  for f in "$src_dir"/*; do
    [ -e "$f" ] || continue
    base="$(basename "$f")"
    case "$base" in __pycache__|*.pyc) continue ;; esac
    if [ -d "$f" ]; then
      mkdir -p "$dst_dir/$base"
      cp -Rf "$f/." "$dst_dir/$base/"
    else
      cp -f "$f" "$dst_dir/"
    fi
    n=$((n + 1))
  done
  printf '  %-24s -> %-16s %2d 项\n' "$label" "$dst_dir" "$n"
}

sync_all() {
  say "同步 $SRC  ->  $DST"
  copy_group "$SRC/src/common"     "$DST/common"     "src/common"
  copy_group "$SRC/src/scripts"    "$DST/scripts"    "src/scripts"
  copy_group "$SRC/src/web"        "$DST/web"        "src/web"
  copy_group "$SRC/src/crawler"    "$DST/crawler"    "src/crawler"
  copy_group "$SRC/src/sql"        "$DST/sql"        "src/sql"

  cp -f "$SRC/src/init_db.py"      "$DST/" 2>/dev/null || true
  cp -f "$SRC/src/run_pipeline.sh" "$DST/" 2>/dev/null || true
  cp -f "$SRC/src/run_04.sh"       "$DST/" 2>/dev/null || true

  # deploy/ 只同步脚本：env.sh / config.py / requirements.txt 属于环境配置，
  # WSL 内可能已按实际路径调整过，不能用仓库副本覆盖
  local n=0 f
  for f in "$SRC/deploy"/*.sh; do
    [ -e "$f" ] || continue
    cp -f "$f" "$DST/"
    n=$((n + 1))
  done
  printf '  %-24s -> %-16s %2d 项\n' "deploy/*.sh" "$DST" "$n"

  chmod +x "$DST"/*.sh 2>/dev/null || true

  # 清理陈旧字节码，避免旧 .pyc 干扰（Python 3.10 的缓存按源文件校验，一般无需清理）
  find "$DST/common" "$DST/scripts" "$DST/web" "$DST/crawler" \
       -name '__pycache__' -type d -prune -exec rm -rf {} + 2>/dev/null || true

  say "同步完成"
}

check_syntax() {
  local py="${AIRQ_PY:-/opt/miniconda3/envs/airq/bin/python}"
  [ -x "$py" ] || py="$(command -v python3 || true)"
  [ -n "$py" ] || die "找不到可用的 python 解释器"
  say "语法校验（$py）"
  ( cd "$DST" \
    && "$py" -m py_compile common/*.py scripts/*.py web/*.py \
         crawler/*.py init_db.py ) \
    || die "语法校验未通过，请查看上面的报错"
  say "语法校验通过"
}

[ "$CHECK_ONLY" -eq 1 ] || sync_all
check_syntax

if [ "$DO_START" -eq 1 ]; then
  say "启动服务 ..."
  exec bash "$DST/start_services.sh"
fi

say "下一步：wsl -u root bash $DST/start_services.sh"

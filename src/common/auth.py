# -*- coding: utf-8 -*-
"""
common/auth.py —— 系统账号与登录鉴权

设计要点（论文「系统安全设计」可写）：
  1. 口令不落明文：werkzeug.security 的 scrypt/pbkdf2 哈希 + 随机盐；
  2. 登录失败锁定：同一用户名 10 分钟内连续失败 5 次，临时锁定，
     防止在线暴力猜解（进程内计数，单实例部署足够）；
  3. 登录留痕：成功/失败都写 sys_login_log，供审计；
  4. 会话只存 uid，每次请求回查用户状态，禁用账号立即失效。

本模块不依赖 Flask，脚本与 Web 均可调用。
"""
import os
import time
from datetime import datetime

from werkzeug.security import check_password_hash, generate_password_hash

from common.db import execute, query
from common.logger import get_logger

log = get_logger("auth")

SQL_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "sql", "auth_notice.sql")

# 默认管理员：首次部署自动创建；生产环境请用环境变量覆盖口令
DEFAULT_ADMIN = "admin"
DEFAULT_ADMIN_PASS = os.environ.get("AIRQ_ADMIN_PASS", "admin123")
DEFAULT_ADMIN_NAME = "系统管理员"

MAX_FAIL = 5              # 连续失败次数上限
LOCK_SECONDS = 10 * 60    # 锁定时长
_fail_box = {}            # {username: [timestamp, ...]}  进程内失败记录

PUBLIC_FIELDS = ("id", "username", "display_name", "role", "status",
                 "last_login", "login_count", "created_at")


# ----------------------------- 建表 -----------------------------
def ensure_schema():
    """执行 auth_notice.sql（全部 IF NOT EXISTS，可重复调用）。"""
    from sqlalchemy import text
    from common.db import get_engine

    with open(SQL_PATH, "r", encoding="utf-8") as f:
        sql = f.read()
    stmts = [s.strip() for s in sql.split(";") if s.strip()]
    engine = get_engine()
    with engine.begin() as conn:
        for s in stmts:
            conn.execute(text(s))
    return len(stmts)


# ----------------------------- 口令 -----------------------------
def hash_password(raw):
    return generate_password_hash(str(raw))


def _public(row):
    return {k: row.get(k) for k in PUBLIC_FIELDS} if row else None


def _locked(username):
    """返回剩余锁定秒数（0 表示未锁定）。"""
    now = time.time()
    stamps = [t for t in _fail_box.get(username, []) if now - t < LOCK_SECONDS]
    _fail_box[username] = stamps
    if len(stamps) >= MAX_FAIL:
        return int(LOCK_SECONDS - (now - stamps[0]))
    return 0


def _mark_fail(username):
    _fail_box.setdefault(username, []).append(time.time())


def clear_fail(username):
    _fail_box.pop(username, None)


def get_user(uid):
    rows = query("SELECT * FROM sys_user WHERE id=:id", {"id": uid})
    return rows[0] if rows else None


def get_user_by_name(username):
    rows = query("SELECT * FROM sys_user WHERE username=:u", {"u": username})
    return rows[0] if rows else None


def authenticate(username, password):
    """校验账号口令。返回 (user|None, msg)。"""
    username = (username or "").strip()
    if not username or not password:
        return None, "请输入用户名和密码"

    left = _locked(username)
    if left:
        return None, f"失败次数过多，请 {max(1, left // 60)} 分钟后再试"

    row = get_user_by_name(username)
    # 用户不存在与口令错误返回同一文案，避免账号枚举
    if not row or not check_password_hash(row["password_hash"], str(password)):
        _mark_fail(username)
        return None, "用户名或密码错误"
    if int(row.get("status", 1)) != 1:
        return None, "账号已被禁用，请联系管理员"

    clear_fail(username)
    execute("UPDATE sys_user SET last_login=NOW(), login_count=login_count+1 "
            "WHERE id=:id", {"id": row["id"]})
    row = get_user(row["id"])
    return _public(row), "ok"


def log_login(username, ip, ua, success, msg, db_ok=True):
    """记录登录日志；数据库异常不能影响登录主流程。"""
    if not db_ok:
        return
    try:
        execute("INSERT INTO sys_login_log (username, ip, user_agent, success, msg) "
                "VALUES (:u, :ip, :ua, :s, :m)",
                {"u": (username or "")[:50], "ip": (ip or "")[:64],
                 "ua": (ua or "")[:255], "s": 1 if success else 0,
                 "m": (msg or "")[:100]})
    except Exception as e:  # noqa: BLE001
        log.warning("写登录日志失败: %s", e)


def record_audit(username, ip, ua, success, msg):
    log_login(username, ip, ua, success, msg)


# ----------------------------- 用户管理 -----------------------------
def ensure_admin():
    """无任何账号时创建默认管理员；已存在则不改动（不重置口令）。"""
    rows = query("SELECT COUNT(*) c FROM sys_user")
    if rows and rows[0]["c"]:
        return False
    create_user(DEFAULT_ADMIN, DEFAULT_ADMIN_PASS,
                DEFAULT_ADMIN_NAME, role="admin")
    log.warning("[AUTH] 已创建默认管理员 %s / %s，请尽快修改口令",
                DEFAULT_ADMIN, DEFAULT_ADMIN_PASS)
    return True


def create_user(username, password, display_name=None, role="admin"):
    username = (username or "").strip()
    if not username or not password:
        raise ValueError("用户名与密码不能为空")
    if get_user_by_name(username):
        raise ValueError("用户名已存在")
    execute("INSERT INTO sys_user (username, password_hash, display_name, role) "
            "VALUES (:u, :p, :d, :r)",
            {"u": username, "p": hash_password(password),
             "d": (display_name or username)[:50], "r": role})
    return get_user_by_name(username)


def change_password(uid, new_password):
    if not new_password or len(str(new_password)) < 6:
        raise ValueError("新密码长度不得少于 6 位")
    execute("UPDATE sys_user SET password_hash=:p WHERE id=:id",
            {"p": hash_password(new_password), "id": uid})


def set_status(uid, status):
    execute("UPDATE sys_user SET status=:s WHERE id=:id",
            {"s": 1 if int(status) else 0, "id": uid})


def list_users():
    return [_public(r) for r in
            query("SELECT * FROM sys_user ORDER BY id")]


def recent_logins(limit=20, username=None):
    """最近登录记录；username 非空时只查该账号（普通用户看自己的）。"""
    sql = ("SELECT username, ip, success, msg, login_time "
           "FROM sys_login_log")
    params = {"n": max(1, min(int(limit), 200))}
    if username:
        sql += " WHERE username=:u"
        params["u"] = username
    sql += " ORDER BY id DESC LIMIT :n"
    rows = query(sql, params)
    for r in rows:
        if isinstance(r.get("login_time"), datetime):
            r["login_time"] = r["login_time"].strftime("%Y-%m-%d %H:%M:%S")
    return rows


def count_users():
    """按角色/状态统计账号数量（系统管理页顶部指标）。"""
    rows = query("SELECT COUNT(*) total, "
                 "SUM(CASE WHEN role='admin' THEN 1 ELSE 0 END) admins, "
                 "SUM(CASE WHEN status=1 THEN 1 ELSE 0 END) enabled "
                 "FROM sys_user")
    r = rows[0] if rows else {}
    return {"total": int(r.get("total") or 0),
            "admins": int(r.get("admins") or 0),
            "enabled": int(r.get("enabled") or 0)}

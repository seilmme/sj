# -*- coding: utf-8 -*-
"""
app.py —— Flask Web 服务（设计文档 §10 / §11）

提供：
  - 页面：登录页 / 主看板
  - 账号：登录、登出、会话校验、修改口令
  - 公告：公开列表/详情 + 管理员发布、编辑、删除
  - 业务接口 10 个（A1–A10）+ 健康检查（A11）

统一响应/异常兜底/访问日志由 common.webapi 提供；
鉴权与会话由本文件 + common.auth 提供；启动时拉起 APScheduler 实时采集。
"""
import hmac
import os
import re
import secrets
import sys
from datetime import datetime, timedelta
from functools import wraps

from flask import (Flask, redirect, render_template, request, session,
                   url_for)

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.dirname(HERE)  # /data
if DATA not in sys.path:
    sys.path.insert(0, DATA)
from common import auth as auth_mod
from common import citymap
from common import config
from common import forecast as forecast_mod
from common import geo
from common import notice as notice_mod
from common.aqi import aqi_level
from common.db import execute, query
from common.logger import get_logger
from common.utils import clamp_int, parse_dt, pick
from common.webapi import normalize_dt, register_common, resp, safe

log = get_logger("web")

app = Flask(__name__)
app.config.update(
    SECRET_KEY=config.SECRET_KEY,
    SESSION_COOKIE_HTTPONLY=True,      # 禁止 JS 读取会话 Cookie，防 XSS 窃取
    SESSION_COOKIE_SAMESITE="Lax",     # 跨站请求不带 Cookie，配合 CSRF Token
    PERMANENT_SESSION_LIFETIME=timedelta(hours=config.SESSION_HOURS),
)

# 公共能力：访问日志 / 全局异常兜底 / /api/health 健康检查
register_common(app, logger=log)

# 无需登录即可访问的路径（其余页面跳登录、接口返回 401）
OPEN_PATHS = ("/login", "/logout", "/api/health", "/favicon.ico")


# ============================ 鉴权基础 ============================
def current_user():
    """从会话取当前用户，并回查数据库确认账号仍然启用。

    只把 uid 放进会话，权限与状态每次实时回查：管理员禁用某账号后
    该账号下一次请求立即失效，不必等会话过期。
    """
    uid = session.get("uid")
    if not uid:
        return None
    row = safe(lambda: auth_mod.get_user(uid), tip="auth.me")
    if not row or int(row.get("status") or 0) != 1:
        session.clear()
        return None
    return row


def csrf_token():
    """会话级 CSRF Token（首次访问生成）。"""
    tok = session.get("_csrf")
    if not tok:
        tok = secrets.token_urlsafe(24)
        session["_csrf"] = tok
    return tok


def fail(msg, http=400):
    """带真实 HTTP 状态码的错误响应。

    前端靠 401 触发跳转登录、靠非 2xx 走 fail 回调，因此鉴权/校验类
    错误不能只写在响应体 code 里而 HTTP 仍是 200。
    """
    return resp(None, http, msg), http


def admin_required(fn):
    @wraps(fn)
    def _wrap(*args, **kwargs):
        u = current_user()
        if not u or u.get("role") != "admin":
            return fail("仅管理员可执行该操作", 403)
        return fn(*args, **kwargs)
    return _wrap


@app.before_request
def _auth_guard():
    path = request.path

    # 静态资源不鉴权，否则登录页自己的 CSS/JS 都加载不出来
    if path.startswith("/static/"):
        return None

    # 登录页：已登录用户直接回首页
    if path == "/login":
        if request.method == "GET" and current_user():
            return redirect(url_for("index"))
        return None

    if path in OPEN_PATHS:
        return None

    user = current_user()
    if not user:
        if path.startswith("/api/"):
            return fail("未登录或会话已过期", 401)
        nxt = path + (("?" + request.query_string.decode("utf-8", "ignore"))
                      if request.query_string else "")
        return redirect(url_for("login", next=nxt))

    # 写操作统一校验 CSRF Token（前端在 X-CSRF-Token 头里带）
    if request.method in ("POST", "PUT", "DELETE", "PATCH"):
        sent = request.headers.get("X-CSRF-Token") or request.form.get("csrf_token")
        if not hmac.compare_digest(str(sent or ""), str(session.get("_csrf") or "")):
            return fail("页面令牌已失效，请刷新后重试", 403)
    return None


@app.context_processor
def _inject_globals():
    return {"csrf_token": csrf_token}


# ----------------------------- 登录 / 登出 -----------------------------
@app.route("/login", methods=["GET", "POST"])
def login():
    err = ""
    username = ""
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        sent = request.form.get("csrf_token") or ""
        ip = (request.headers.get("X-Forwarded-For") or
              request.remote_addr or "").split(",")[0].strip()
        ua = request.headers.get("User-Agent", "")

        # 登录表单也要校验 CSRF：否则第三方站点可诱导用户以攻击者账号登录
        if not hmac.compare_digest(sent, session.get("_csrf") or ""):
            err = "页面已过期，请刷新后重新登录"
        else:
            user, msg = auth_mod.authenticate(username, password)
            auth_mod.log_login(username, ip, ua, bool(user), msg)
            if user:
                session.clear()
                # 勾选「保持登录」→ 持久 Cookie（8 小时）；
                # 不勾选 → 浏览器会话 Cookie，关窗即失效
                session.permanent = bool(request.form.get("remember"))
                session["uid"] = user["id"]
                session["uname"] = user["display_name"] or user["username"]
                session["role"] = user["role"]
                csrf_token()
                nxt = request.args.get("next") or "/"
                # 只允许站内相对路径，防止开放重定向
                if not nxt.startswith("/") or nxt.startswith("//"):
                    nxt = "/"
                log.info("[AUTH] %s 登录成功 ip=%s", username, ip)
                return redirect(nxt)
            err = msg
            log.warning("[AUTH] %s 登录失败：%s (ip=%s)", username, msg, ip)

    return render_template("login.html", err=err, username=username, year=2026)


@app.route("/logout")
def logout():
    uname = session.get("uname")
    if uname:
        auth_mod.log_login(session.get("uname"), request.remote_addr or "", "",
                           True, "logout")
        log.info("[AUTH] %s 退出登录", uname)
    session.clear()
    return redirect(url_for("login", bye=1))


# ----------------------------- 页面 -----------------------------
@app.route("/")
def index():
    u = current_user()
    return render_template(
        "index.html",
        user={"name": u.get("display_name") or u.get("username"),
              "username": u.get("username"), "role": u.get("role"),
              "initial": (u.get("display_name") or u.get("username") or "U")[0]},
    )


# ----------------------------- 当前用户信息 -----------------------------
@app.route("/api/auth/me")
def auth_me():
    u = current_user()
    if not u:
        return fail("未登录", 401)
    normalize_dt([u], keys=("last_login", "created_at"))
    return resp({"user": {"id": u["id"], "username": u["username"],
                          "display_name": u.get("display_name"),
                          "role": u.get("role"),
                          "status": u.get("status"),
                          "created_at": (u.get("created_at").strftime(
                              "%Y-%m-%d %H:%M:%S")
                              if hasattr(u.get("created_at"), "strftime")
                              else u.get("created_at")),
                          "last_login": u.get("last_login"),
                          "login_count": u.get("login_count")},
                 "csrf": csrf_token(),
                 "notice": safe(notice_mod.stats, default={"total": 0, "active": 0,
                                                           "urgent": 0},
                                tip="auth.notice_stats")})


@app.route("/api/auth/password", methods=["POST"])
def auth_password():
    body = request.get_json(silent=True) or request.form.to_dict()
    old = body.get("old_password") or ""
    new = body.get("new_password") or ""
    u = current_user()
    _, msg = auth_mod.authenticate(u["username"], old)
    if msg != "ok":
        return fail("原密码不正确", 400)
    try:
        auth_mod.change_password(u["id"], new)
    except ValueError as e:
        return fail(str(e), 400)
    log.info("[AUTH] %s 修改口令成功", u["username"])
    return resp({"changed": True}, msg="口令已更新，请牢记新密码")


@app.route("/api/auth/logs")
@admin_required
def auth_logs():
    return resp(safe(lambda: auth_mod.recent_logins(20), default=[],
                     tip="auth.logs"))


@app.route("/api/auth/mylogs")
def auth_mylogs():
    """当前账号自己的登录记录（普通用户也可看）。"""
    u = current_user()
    rows = safe(lambda: auth_mod.recent_logins(8, username=u["username"]),
                default=[], tip="auth.mylogs")
    return resp(rows or [])


# ============================ 用户管理（管理员） ============================
USER_ROLES = ("admin", "viewer")
ROLE_TEXT = {"admin": "管理员", "viewer": "只读用户"}
USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,20}$")


def _role_text(rows):
    for r in rows or []:
        r["role_text"] = ROLE_TEXT.get(r.get("role"), r.get("role"))
        r["status_text"] = "启用" if int(r.get("status") or 0) == 1 else "已禁用"
    return rows


@app.route("/api/users", methods=["GET", "POST"])
@admin_required
def users_api():
    if request.method == "GET":
        rows = safe(auth_mod.list_users, default=[], tip="users.list")
        _role_text(rows)
        normalize_dt(rows, keys=("last_login", "created_at"))
        return resp({"items": rows, "stats": safe(
            auth_mod.count_users,
            default={"total": len(rows), "admins": 0, "enabled": 0},
            tip="users.stats")})

    body = request.get_json(silent=True) or request.form.to_dict()
    uname = (body.get("username") or "").strip()
    pwd = str(body.get("password") or "")
    role = pick(body.get("role"), USER_ROLES, "viewer")
    name = (body.get("display_name") or "").strip() or uname

    if not USERNAME_RE.match(uname):
        return fail("用户名需为 3-20 位字母、数字、下划线或点", 400)
    if len(pwd) < 6:
        return fail("初始密码不得少于 6 位", 400)
    try:
        auth_mod.create_user(uname, pwd, name, role)
    except ValueError as e:
        return fail(str(e), 400)
    log.info("[USER] %s 新增账号 %s（%s）",
             current_user()["username"], uname, role)
    return resp({"username": uname, "role": role}, msg="账号已创建")


@app.route("/api/users/<int:uid>", methods=["PUT"])
@admin_required
def user_update(uid):
    me = current_user()
    target = auth_mod.get_user(uid)
    if not target:
        return fail("用户不存在", 404)

    body = request.get_json(silent=True) or request.form.to_dict()
    new_role = pick(body.get("role"), USER_ROLES, target["role"]) \
        if "role" in body else target["role"]
    if "status" in body:
        new_status = 1 if str(body.get("status")).lower() in (
            "1", "true", "on", "yes") else 0
    else:
        new_status = int(target.get("status") or 0)
    new_name = (body.get("display_name") or "").strip()[:50] \
        if "display_name" in body else (target.get("display_name") or "")

    # 自我保护：不能把自己禁用/降权，否则当前会话立刻失效、系统可能没人能管
    if uid == me["id"] and (new_status != 1 or new_role != "admin"):
        return fail("不能禁用自己的账号或取消自己的管理员权限", 400)

    # 兜底：任何操作都必须留下至少一个启用的管理员
    if target.get("role") == "admin" and (new_role != "admin" or new_status != 1):
        rows = safe(lambda: query(
            "SELECT COUNT(*) c FROM sys_user "
            "WHERE role='admin' AND status=1 AND id<>:id", {"id": uid}),
            default=None, tip="users.admin_count")
        if not rows or not rows[0]["c"]:
            return fail("系统至少需保留一个启用的管理员账号", 400)

    execute("UPDATE sys_user SET display_name=:d, role=:r, status=:s "
            "WHERE id=:id",
            {"d": new_name or target["username"], "r": new_role,
             "s": new_status, "id": uid})
    log.info("[USER] %s 修改账号 %s：role=%s status=%s",
             me["username"], target["username"], new_role, new_status)
    return resp({"id": uid, "role": new_role, "status": new_status},
                msg="账号信息已更新")


@app.route("/api/users/<int:uid>/password", methods=["POST"])
@admin_required
def user_reset_password(uid):
    target = auth_mod.get_user(uid)
    if not target:
        return fail("用户不存在", 404)
    body = request.get_json(silent=True) or request.form.to_dict()
    pwd = str(body.get("password") or "")
    if len(pwd) < 6:
        return fail("新密码不得少于 6 位", 400)
    auth_mod.change_password(uid, pwd)
    # 重置口令同时解除登录失败锁定，避免管理员改完仍登不进
    auth_mod.clear_fail(target["username"])
    log.info("[USER] %s 重置账号 %s 的口令",
             current_user()["username"], target["username"])
    return resp({"reset": True}, msg="密码已重置")


# ============================ 公告 ============================
@app.route("/api/notice", methods=["GET", "POST"])
def notice_api():
    if request.method == "GET":
        limit = clamp_int(request.args.get("limit", 30), 30, 1, 200)
        city = request.args.get("city") or None
        show_all = request.args.get("all") in ("1", "true")
        u = current_user()
        # 只有管理员能看已下线/已过期公告
        only_active = not (show_all and u and u.get("role") == "admin")
        rows = safe(lambda: notice_mod.list_notices(limit=limit,
                                                    only_active=only_active,
                                                    city=city),
                    default=[], tip="notice.list")
        return resp(rows or [])

    # 发布公告（管理员）
    u = current_user()
    if not u or u.get("role") != "admin":
        return fail("仅管理员可发布公告", 403)
    body = request.get_json(silent=True) or request.form.to_dict()
    try:
        item = notice_mod.create_notice(body, publisher=u.get("username"))
    except notice_mod.NoticeError as e:
        return fail(str(e), 400)
    log.info("[NOTICE] %s 发布公告 #%s %s", u["username"],
             item and item.get("id"), body.get("title"))
    return resp(item, msg="公告已发布")


@app.route("/api/notice/<int:nid>", methods=["GET", "PUT", "DELETE"])
def notice_item(nid):
    if request.method == "GET":
        row = safe(lambda: notice_mod.get_notice(nid), tip="notice.get")
        return resp(row) if row else fail("公告不存在", 404)

    u = current_user()
    if not u or u.get("role") != "admin":
        return fail("仅管理员可操作公告", 403)

    if request.method == "DELETE":
        ok = notice_mod.delete_notice(nid)
        return resp({"deleted": ok}, msg="公告已删除") if ok \
            else fail("公告不存在", 404)

    body = request.get_json(silent=True) or request.form.to_dict()
    try:
        item = notice_mod.update_notice(nid, body)
    except notice_mod.NoticeError as e:
        return fail(str(e), 400)
    return resp(item, msg="公告已更新") if item else fail("公告不存在", 404)


@app.route("/api/notice/stats")
def notice_stats():
    return resp(safe(notice_mod.stats, default={"total": 0, "active": 0,
                                                "urgent": 0},
                     tip="notice.stats"))


# ----------------------------- A9 总览 -----------------------------
@app.route("/api/overview")
def overview():
    ods = safe(lambda: query("SELECT COUNT(*) c FROM ods_air_quality"),
               tip="overview.ods")
    rt = safe(lambda: query(
        "SELECT * FROM ads_aqi_realtime ORDER BY update_time DESC"),
        tip="overview.realtime")
    best = safe(lambda: query(
        "SELECT * FROM model_info WHERE is_best=1 LIMIT 1"),
        tip="overview.model")
    years = safe(lambda: query(
        "SELECT DISTINCT YEAR(stat_date) y FROM ads_calendar"),
        tip="overview.years")
    nt = safe(notice_mod.stats, default={"total": 0, "active": 0, "urgent": 0},
              tip="overview.notice")
    return resp({
        "total_records": ods[0]["c"] if ods else 0,
        "realtime_count": len(rt) if rt else 0,
        "best_model": best[0] if best else None,
        "calendar_years": [r["y"] for r in (years or [])],
        "default_city": config.DEFAULT_CITY,
        "notice": nt,
        "system": {"name": config.SYSTEM_NAME, "version": config.SYSTEM_VERSION},
    })


# ----------------------------- A1 实时 AQI -----------------------------
@app.route("/api/aqi/realtime")
def aqi_realtime():
    city = request.args.get("city")
    sql = "SELECT * FROM ads_aqi_realtime"
    params = {}
    if city:
        sql += " WHERE city=:city"
        params = {"city": city}
    rows = safe(lambda: query(sql, params), tip="realtime")
    if not rows:
        return resp([], code=200, msg="no realtime data, run collector")
    return resp(rows[0] if city else rows)


# ----------------------------- A2 多城市列表 -----------------------------
@app.route("/api/aqi/cities")
def cities():
    province = request.args.get("province")
    sql = ("SELECT city, province, aqi, level, color, "
           "primary_pollutant, pm25, update_time FROM ads_aqi_realtime")
    params = {}
    if province:
        sql += " WHERE province=:p"
        params = {"p": province}
    sql += " ORDER BY aqi DESC"
    rows = safe(lambda: query(sql, params), tip="cities")
    # MySQL 的 TIMESTAMP 经 jsonify 会变成 RFC 1123 字符串，
    # 前端按 "YYYY-MM-DD HH:MM:SS" 解析，这里统一格式化
    normalize_dt(rows or [])
    return resp(rows or [])


# ----------------------------- A3 历史趋势 -----------------------------
@app.route("/api/trend")
def trend():
    city = request.args.get("city", config.DEFAULT_CITY)
    # 白名单校验（公共工具 pick）：非法粒度回退 day，避免脏参数进 SQL
    gran = pick(request.args.get("granularity"), ("hour", "day", "month"), "day")
    start = request.args.get("start")
    end = request.args.get("end")
    sql = ("SELECT stat_time, pm25_avg, pm25_max FROM ads_pm25_trend "
           "WHERE city=:city AND granularity=:gran")
    params = {"city": city, "gran": gran}
    if start:
        sql += " AND stat_time >= :start"
        params["start"] = start
    if end:
        sql += " AND stat_time <= :end"
        params["end"] = end
    # hour 粒度未指定时间范围时全量可达 4 万+ 行（UCI 2010-2014），
    # 限定最近 1000 点保护接口与前端渲染，并还原为时间升序
    bounded = (gran == "hour" and not start and not end)
    sql += (" ORDER BY stat_time DESC LIMIT 1000" if bounded
            else " ORDER BY stat_time")
    rows = safe(lambda: query(sql, params), tip="trend")
    if rows and bounded:
        rows = list(reversed(rows))
    return resp({"city": city, "granularity": gran, "series": rows or []})


# ----------------------------- A4 下一小时预测 -----------------------------
@app.route("/api/predict/next")
def predict_next():
    city = request.args.get("city", config.DEFAULT_CITY)
    row = safe(lambda: query(
        "SELECT * FROM ads_forecast WHERE city=:c", {"c": city}),
        tip="predict.next")
    if not row:
        return resp(None, msg="no forecast, run 04_predict.py")
    r = row[0]
    raw_target = r.get("target_time")     # ads_forecast.target_time 是 VARCHAR
    normalize_dt([r])                     # 时间字段统一格式化（公共组件）
    # pm25_predicted 为 NULL 时避免 int(None) 抛 500，显式给出「无数据」降级
    pred_val = r.get("pm25_predicted")
    if pred_val is not None:
        level, color, tip = aqi_level(int(round(pred_val)))
    else:
        level, color, tip = "无数据", "#999999", "预报值缺失，请重跑近期数据管线"
    r["level"] = level
    r["color"] = color
    r["health_tip"] = tip
    # 预报新鲜度：ads_forecast 由离线管线写入，若长期未重跑，
    # 前端仍在展示「下一小时」，会误导演示与答辩，这里显式标记。
    target_dt = parse_dt(raw_target)
    r["stale"] = True
    r["age_hours"] = None
    if target_dt is not None:
        age = (__import__("datetime").datetime.now() - target_dt).total_seconds() / 3600.0
        r["age_hours"] = round(age, 1)
        r["stale"] = age > 6
    return resp(r)


# ----------------------------- A5 实际 vs 预测对比 -----------------------------
@app.route("/api/predict/compare")
def predict_compare():
    city = request.args.get("city", config.DEFAULT_CITY)
    # 非法/越界参数由公共工具兜底：默认 72，夹在 1~2000
    hours = clamp_int(request.args.get("hours", 72), 72, 1, 2000)
    rows = safe(lambda: query(
        "SELECT target_time, pm25_actual, pm25_predicted FROM ads_prediction "
        "WHERE city=:city ORDER BY target_time DESC LIMIT :n",
        {"city": city, "n": hours}), tip="predict.compare")
    if rows:
        rows = list(reversed(rows))
    return resp({"city": city, "series": rows or []})


# ----------------------------- A6 污染日历 -----------------------------
@app.route("/api/calendar")
def calendar():
    city = request.args.get("city", config.DEFAULT_CITY)
    year = request.args.get("year")
    sql = "SELECT stat_date, aqi_avg, level, color_value FROM ads_calendar WHERE city=:city"
    params = {"city": city}
    if year:
        sql += " AND YEAR(stat_date)=:year"
        params["year"] = year
    sql += " ORDER BY stat_date"
    rows = safe(lambda: query(sql, params), tip="calendar")
    # MySQL DATE 经 jsonify 会按 RFC 1123 序列化（如 "Sat, 22 Aug 2026 00:00:00 GMT"），
    # 前端 ECharts 日历图需要 YYYY-MM-DD，这里统一规范化
    for r in (rows or []):
        if r.get("stat_date") is not None:
            r["stat_date"] = str(r["stat_date"])[:10]
    return resp({"city": city, "series": rows or []})


# ----------------------------- A10 分析城市/时间范围 ----------------------------
# 返回 ads_pm25_trend 中存在数据的城市及其数据时间范围，
# 供「历史趋势 / 污染预测 / 污染日历」三页做城市切换（含近期真实数据城市）。
@app.route("/api/cities/analysis")
def cities_analysis():
    def _q():
        try:
            # 关联城市维表取省份（用于前端按省分组）
            return query(
                "SELECT t.city, MIN(t.stat_time) min_time, "
                "MAX(t.stat_time) max_time, COUNT(*) n, "
                "MAX(d.province) province "
                "FROM ads_pm25_trend t "
                "LEFT JOIN dim_city d ON d.city = t.city "
                "WHERE t.granularity='day' GROUP BY t.city "
                "ORDER BY t.city")
        except Exception:
            return query(
                "SELECT city, MIN(stat_time) min_time, "
                "MAX(stat_time) max_time, COUNT(*) n "
                "FROM ads_pm25_trend WHERE granularity='day' "
                "GROUP BY city ORDER BY city")
    return resp(safe(_q, tip="cities.analysis") or [])


# ----------------------------- A12 浏览器定位 -> 最近城市 ----------------------------
# 前端把 Geolocation 拿到的经纬度传上来，服务端在全国城市坐标表里做
# Haversine 最近邻匹配（不做逆地理编码，无需第三方服务与 Key）。
@app.route("/api/geo/locate")
def geo_locate():
    hit = safe(lambda: geo.nearest_city(request.args.get("lat"),
                                        request.args.get("lon")),
               tip="geo.locate")
    if not hit:
        return fail("定位坐标无效或缺失", 400)

    # 坐标表（分析口径）-> dim_city（分析口径）-> 实时口径，逐级归一
    analysis_city = citymap.to_analysis(hit["city"])
    rt_city = citymap.to_realtime(analysis_city)
    row = safe(lambda: query("SELECT * FROM ads_aqi_realtime WHERE city=:c",
                             {"c": rt_city}), tip="geo.realtime")
    normalize_dt(row or [])
    prov = hit.get("province")
    if not prov:
        d = safe(lambda: query("SELECT province FROM dim_city WHERE city=:c",
                               {"c": analysis_city}), tip="geo.prov")
        prov = d[0]["province"] if d else None
    return resp({
        "city": rt_city,
        "analysis_city": analysis_city,
        "province": prov,
        "distance_km": hit["distance_km"],
        "lat": hit["lat"], "lon": hit["lon"],
        "realtime": row[0] if row else None,
        "note": "按定位坐标就近匹配城市中心（Haversine 距离），非精确行政区划归属",
    })


# ----------------------------- A13 城市今日 / 近几日空气质量 ----------------------------
# 一次返回：今日实况（实时表）+ 过去 N 天（污染日历）+ 未来 N 天（CAMS 预报）
# 前端「城市空气质量概况」卡片与定位后的自动摘要都用这个接口。
@app.route("/api/city/brief")
def city_brief():
    raw = request.args.get("city") or config.DEFAULT_CITY
    analysis_city = citymap.to_analysis(raw)
    rt_city = citymap.to_realtime(analysis_city)
    past_n = clamp_int(request.args.get("past"), 3, 1, 15)
    future_n = clamp_int(request.args.get("future"), 3, 0, 7)

    prov = safe(lambda: query("SELECT province FROM dim_city WHERE city=:c",
                              {"c": analysis_city}), tip="brief.prov")
    province = prov[0]["province"] if prov else None

    # ---- 今日实况（站点实测，实时表）----
    rt = safe(lambda: query(
        "SELECT city, aqi, level, color, pm25, primary_pollutant, "
        "health_tip, update_time FROM ads_aqi_realtime WHERE city=:c",
        {"c": rt_city}), tip="brief.realtime")
    normalize_dt(rt or [])
    today = None
    if rt:
        r = rt[0]
        today = {"date": datetime.now().strftime("%Y-%m-%d"),
                 "aqi": r.get("aqi"), "level": r.get("level"),
                 "color": r.get("color"), "pm25": r.get("pm25"),
                 "primary_pollutant": r.get("primary_pollutant"),
                 "health_tip": r.get("health_tip"),
                 "update_time": r.get("update_time"), "kind": "today"}

    # ---- 过去 N 天（污染日历，日 AQI）----
    hist = safe(lambda: query(
        "SELECT stat_date, aqi_avg, level, color_value FROM ads_calendar "
        "WHERE city=:c AND stat_date < CURDATE() "
        "ORDER BY stat_date DESC LIMIT :n",
        {"c": analysis_city, "n": past_n}), tip="brief.history") or []
    past = []
    for r in reversed(hist):
        past.append({"date": str(r["stat_date"])[:10],
                     "aqi": r.get("aqi_avg"), "level": r.get("level"),
                     "color": r.get("color_value"), "kind": "past"})

    # ---- 未来 N 天（CAMS 预报）----
    # 多取一天：预报从「今天」开始，而今天已有实测，需跳过
    fc = safe(lambda: forecast_mod.by_city(analysis_city, future_n + 1),
              default=[], tip="brief.forecast") or []
    future = []
    for r in fc:
        if today and r["forecast_date"] == today["date"]:
            continue            # 今天已有实测，不重复展示预报
        future.append({"date": r["forecast_date"], "aqi": r.get("aqi"),
                       "level": r.get("level"), "color": r.get("color"),
                       "kind": "future"})

    days = past + ([today] if today else []) + future

    # ---- 与昨日对比 + 文字结论 ----
    # 只跟「昨天」比；若昨天缺数据（近期管线未重跑）则退化为最近一条记录，
    # 并把基准日期一起返回，前端据此显示「较昨日」还是「较 11-09」。
    delta, trend, compare_date = None, "flat", None
    yest = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
    if today and today.get("aqi") is not None:
        base = next((x for x in past if x["date"] == yest), None)
        if base is None and past:
            base = past[-1]
        if base and base.get("aqi") is not None:
            compare_date = base["date"]
            delta = int(today["aqi"]) - int(base["aqi"])
            trend = "up" if delta >= 5 else ("down" if delta <= -5 else "flat")

    summary = _brief_summary(rt_city, today, past, future, delta, trend,
                             compare_date, yest)

    fresh = safe(lambda: forecast_mod.freshness(), default={},
                 tip="brief.fresh") or {}
    return resp({
        "city": rt_city, "analysis_city": analysis_city,
        "province": province,
        "today": today, "days": days,
        "delta": delta, "trend": trend,
        "compare_date": compare_date, "compare_is_yesterday": compare_date == yest,
        "summary": summary,
        "forecast_updated": fresh.get("last_at"),
        "forecast_cities": fresh.get("cities"),
    })


def _brief_summary(city, today, past, future, delta, trend,
                   compare_date=None, yest=None):
    """拼一句人话结论，避免前端再写一遍判断逻辑。"""
    if not today or today.get("aqi") is None:
        return f"{city} 暂无实时监测数据，请确认实时采集任务已运行。"
    aqi = int(today["aqi"])
    lv = today.get("level") or aqi_level(aqi)[0]
    parts = [f"{city} 当前 AQI {aqi}（{lv}）"]
    if delta is None:
        parts.append("暂无历史数据可对比")
    else:
        base = "昨日" if compare_date == yest else f"{compare_date[5:]} 记录"
        if trend == "up":
            parts.append(f"较{base}升高 {delta}")
        elif trend == "down":
            parts.append(f"较{base}下降 {abs(delta)}")
        else:
            parts.append(f"与{base}基本持平")
    if past:
        avg = sum(int(x["aqi"]) for x in past if x.get("aqi") is not None)
        n = len([x for x in past if x.get("aqi") is not None])
        if n:
            parts.append(f"近 {n} 天日均 AQI 约 {avg / n:.0f}")
    if future:
        f_avg = [int(x["aqi"]) for x in future if x.get("aqi") is not None]
        if f_avg:
            parts.append(f"未来 {len(f_avg)} 天预报 AQI {min(f_avg)}~"
                         f"{max(f_avg)}")
    tip = today.get("health_tip") or aqi_level(aqi)[2]
    return "，".join(parts) + "。" + tip + "。"


# ----------------------------- A7 模型评估 -----------------------------
@app.route("/api/model/info")
def model_info():
    rows = safe(lambda: query(
        "SELECT model_name, ablation, rmse, mae, r2, mape, is_best "
        "FROM model_info ORDER BY r2 DESC"), tip="model.info")
    return resp(rows or [])


# ----------------------------- A8 特征重要性 -----------------------------
@app.route("/api/model/importance")
def model_importance():
    model = request.args.get("model_name")
    # 未指定模型时，默认取特征数最多的那个模型，避免把 LR/RF/GBDT 的
    # 同名特征混在一张柱状图里（会出现重复特征名、数值错位）。
    if not model:
        top = safe(lambda: query(
            "SELECT model_name FROM feature_importance "
            "GROUP BY model_name ORDER BY COUNT(*) DESC LIMIT 1"),
            tip="model.importance.top")
        if top:
            model = top[0]["model_name"]
    sql = ("SELECT model_name, feature_name, importance "
           "FROM feature_importance")
    params = {}
    if model:
        sql += " WHERE model_name=:m"
        params = {"m": model}
    sql += " ORDER BY importance DESC LIMIT 15"
    rows = safe(lambda: query(sql, params), tip="model.importance")
    return resp(rows or [])


if __name__ == "__main__":
    # 启动即补齐账号/公告表（幂等），避免忘记执行 06 脚本导致登录失败
    try:
        auth_mod.ensure_schema()
        if auth_mod.ensure_admin():
            log.info("[APP] 已创建默认管理员 admin / admin123")
    except Exception as e:  # noqa: BLE001
        log.exception("[APP] 账号表初始化失败（请先启动 MySQL 并执行 06_setup_auth.py）: %s", e)
    try:
        forecast_mod.ensure_table()
    except Exception as e:  # noqa: BLE001
        log.exception("[APP] 预报表初始化失败: %s", e)
    try:
        from scheduler import start_scheduler
        start_scheduler()
    except Exception as e:
        log.exception("[APP] 调度启动失败: %s", e)
    log.info("[APP] Flask 服务启动，监听 http://%s:%s",
             config.FLASK_HOST, config.FLASK_PORT)
    app.run(host=config.FLASK_HOST, port=config.FLASK_PORT,
            debug=config.FLASK_DEBUG)

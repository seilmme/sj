# -*- coding: utf-8 -*-
"""
Web 公共支撑层（设计文档 §3.4 公共支撑层 / §10 接口规范）

把 app.py 里原先内联的 resp / safe 提升为公共组件，并补齐三件原先缺失的
服务级能力（异常统一兜底、访问日志、健康检查）：

    from common.webapi import resp, safe, register_common
    app = Flask(__name__)
    register_common(app, logger=log)      # 注册日志/异常/健康检查

统一响应体（保持与既有 10 个接口完全一致，前端无需改动）：
    {"code": 200, "msg": "success", "data": ...}
"""
import logging
import time
from datetime import datetime

from flask import g, jsonify, request
from werkzeug.exceptions import HTTPException

from common import config
from common.logger import get_logger
from common.utils import fmt_dt

# 常见 HTTP 错误的统一中文文案（接口返回用，避免把 Werkzeug 英文描述抛给前端）
HTTP_MSG = {
    400: "请求参数有误",
    401: "未授权",
    403: "禁止访问",
    404: "接口不存在",
    405: "请求方法不允许",
    500: "服务器内部错误",
}


def resp(data=None, code=200, msg="success"):
    """统一 JSON 响应体。"""
    return jsonify({"code": code, "msg": msg, "data": data})


def safe(fn, default=None, logger=None, tip=""):
    """执行查询/计算，异常时记录日志并返回 default（接口不因单点失败而 500）。"""
    try:
        return fn()
    except Exception as e:  # noqa: BLE001
        (logger or get_logger("web")).warning("查询失败%s: %s", f"（{tip}）" if tip else "", e)
        return default


def normalize_dt(rows, keys=("created_at", "update_time", "target_time")):
    """批量把结果集中的 datetime 字段格式化为 'YYYY-MM-DD HH:MM:SS'。"""
    for r in (rows or []):
        for k in keys:
            if k in r:
                r[k] = fmt_dt(r[k])
    return rows


def _default_db_ping():
    from common.db import query
    query("SELECT 1")


def register_common(app, logger=None, health_path="/api/health",
                    db_ping=None, quiet_werkzeug=True):
    """给 Flask 应用挂上公共能力：访问日志、全局异常处理、健康检查接口。

    quiet_werkzeug=True 时关闭 Werkzeug 自带的逐请求访问日志，
    避免与 after_request 里的结构化访问日志重复刷屏。
    """
    log = logger or get_logger("web")
    ping = db_ping or _default_db_ping

    if quiet_werkzeug:
        logging.getLogger("werkzeug").setLevel(logging.WARNING)

    @app.before_request
    def _airq_mark_start():  # noqa: ANN202
        g._airq_t0 = time.time()

    @app.after_request
    def _airq_access_log(response):  # noqa: ANN001, ANN202
        t0 = getattr(g, "_airq_t0", None)
        if t0 is not None and request.path != health_path:
            log.info("%s %s -> %s (%.0f ms)", request.method,
                     request.path, response.status_code,
                     (time.time() - t0) * 1000)
        return response

    @app.errorhandler(HTTPException)
    def _airq_http_error(e):  # noqa: ANN001, ANN202
        # 接口路径返回 JSON，页面路径保留 Flask 默认 HTML 错误页
        if request.path.startswith("/api/"):
            return resp(None, e.code,
                        HTTP_MSG.get(e.code, e.description or e.name)), e.code
        return e

    @app.errorhandler(Exception)
    def _airq_unhandled(e):  # noqa: ANN001, ANN202
        log.exception("未捕获异常: %s %s", request.method, request.path)
        if request.path.startswith("/api/"):
            return resp(None, 500, "服务器内部错误，请查看 /data/logs"), 500
        return "服务器内部错误，请查看 /data/logs", 500

    @app.route(health_path)
    def _airq_health():  # noqa: ANN202
        db_ok = True
        try:
            ping()
        except Exception as e:  # noqa: BLE001
            db_ok = False
            log.warning("健康检查：数据库不可用: %s", e)
        body = {
            "status": "ok" if db_ok else "degraded",
            "db": db_ok,
            "system": config.SYSTEM_NAME,
            "version": config.SYSTEM_VERSION,
            "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        return (resp(body) if db_ok
                else resp(body, code=503, msg="database unavailable")), \
            (200 if db_ok else 503)

    return app

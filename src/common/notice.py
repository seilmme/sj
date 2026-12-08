# -*- coding: utf-8 -*-
"""
common/notice.py —— 系统公告（类天气预报的常驻轮播 + 公告中心）

产品定位：
  - 顶部公告条像天气预报一样常驻、自动轮播，重要公告（预警）优先曝光；
  - 「公告中心」提供完整列表、筛选与详情；
  - 管理员可发布/编辑/下线公告，普通用户只读。

有效期规则：status=1 且 expire_time 为 NULL 或晚于当前时间才对外可见，
过期公告自动从前台消失但保留在库中，便于追溯。
"""
from datetime import datetime, timedelta

from common.db import execute, query

LEVELS = ("info", "success", "warn", "urgent")
LEVEL_TEXT = {"info": "通知", "success": "达标", "warn": "提醒", "urgent": "预警"}
LEVEL_RANK = {"urgent": 4, "warn": 3, "success": 2, "info": 1}


class NoticeError(ValueError):
    """公告参数校验失败（由 Web 层转成 400）。"""


def _fmt(dt):
    if isinstance(dt, datetime):
        return dt.strftime("%Y-%m-%d %H:%M:%S")
    return dt


def _clean(row):
    if not row:
        return None
    row["publish_time"] = _fmt(row.get("publish_time"))
    row["expire_time"] = _fmt(row.get("expire_time"))
    row["created_at"] = _fmt(row.get("created_at"))
    row["level_text"] = LEVEL_TEXT.get(row.get("level"), "通知")
    row["is_top"] = int(row.get("is_top") or 0)
    row["status"] = int(row.get("status") or 0)
    return row


def _parse_time(value):
    """接受 'YYYY-MM-DD HH:MM:SS' / 'YYYY-MM-DD HH:MM' / 'YYYY-MM-DD' / ISO。"""
    if not value:
        return None
    s = str(value).strip().replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(s[:len(datetime.now().strftime(fmt))], fmt)
        except ValueError:
            continue
    raise NoticeError("有效期格式应为 YYYY-MM-DD 或 YYYY-MM-DD HH:MM")


def _validate(data, partial=False):
    out = {}
    if "title" in data or not partial:
        title = (data.get("title") or "").strip()
        if not title:
            raise NoticeError("公告标题不能为空")
        if len(title) > 120:
            raise NoticeError("公告标题不得超过 120 字")
        out["title"] = title
    if "content" in data or not partial:
        content = (data.get("content") or "").strip()
        if not content:
            raise NoticeError("公告内容不能为空")
        if len(content) > 5000:
            raise NoticeError("公告内容不得超过 5000 字")
        out["content"] = content
    if "level" in data or not partial:
        level = (data.get("level") or "info").strip()
        if level not in LEVELS:
            raise NoticeError("公告级别不合法")
        out["level"] = level
    if "city" in data or not partial:
        city = (data.get("city") or "").strip() or None
        out["city"] = city
    if "is_top" in data or not partial:
        out["is_top"] = 1 if str(data.get("is_top", 0)) in ("1", "true", "True") else 0
    if "status" in data or not partial:
        out["status"] = 0 if str(data.get("status", 1)) in ("0", "false", "False") else 1
    if "expire_time" in data or not partial:
        out["expire_time"] = _parse_time(data.get("expire_time"))
    return out


# ----------------------------- 查询 -----------------------------
def list_notices(limit=50, only_active=True, city=None, level=None):
    sql = ("SELECT id, title, content, level, city, is_top, status, "
           "publish_time, expire_time, publisher, created_at, updated_at "
           "FROM sys_notice WHERE 1=1")
    params = {}
    if only_active:
        sql += " AND status=1 AND (expire_time IS NULL OR expire_time > NOW())"
    if city:
        # 全国公告 + 指定城市公告
        sql += " AND (city IS NULL OR city='' OR city=:city)"
        params["city"] = city
    if level in LEVELS:
        sql += " AND level=:lv"
        params["lv"] = level
    sql += " ORDER BY is_top DESC, publish_time DESC, id DESC LIMIT :n"
    params["n"] = max(1, min(int(limit), 200))
    return [_clean(r) for r in query(sql, params)]


def get_notice(nid, only_active=False):
    sql = ("SELECT id, title, content, level, city, is_top, status, "
           "publish_time, expire_time, publisher, created_at, updated_at "
           "FROM sys_notice WHERE id=:id")
    if only_active:
        sql += " AND status=1 AND (expire_time IS NULL OR expire_time > NOW())"
    rows = query(sql, {"id": nid})
    return _clean(rows[0]) if rows else None


def stats():
    rows = query("SELECT COUNT(*) total, "
                 "SUM(CASE WHEN status=1 AND (expire_time IS NULL "
                 "         OR expire_time > NOW()) THEN 1 ELSE 0 END) active, "
                 "SUM(CASE WHEN level='urgent' AND status=1 "
                 "         AND (expire_time IS NULL OR expire_time > NOW()) "
                 "         THEN 1 ELSE 0 END) urgent "
                 "FROM sys_notice")
    r = rows[0] if rows else {}
    return {"total": int(r.get("total") or 0),
            "active": int(r.get("active") or 0),
            "urgent": int(r.get("urgent") or 0)}


# ----------------------------- 写入 -----------------------------
def create_notice(data, publisher=None):
    v = _validate(data)
    v["publisher"] = (publisher or "system")[:50]
    execute("INSERT INTO sys_notice "
            "(title, content, level, city, is_top, status, expire_time, publisher) "
            "VALUES (:title, :content, :level, :city, :is_top, :status, "
            "        :expire_time, :publisher)", v)
    rows = query("SELECT LAST_INSERT_ID() id")
    return get_notice(rows[0]["id"]) if rows else None


def update_notice(nid, data):
    if not get_notice(nid):
        return None
    v = _validate(data, partial=True)
    if not v:
        return get_notice(nid)
    sets = ", ".join(f"{k}=:{k}" for k in v)
    v["id"] = nid
    execute(f"UPDATE sys_notice SET {sets} WHERE id=:id", v)
    return get_notice(nid)


def delete_notice(nid):
    if not get_notice(nid):
        return False
    execute("DELETE FROM sys_notice WHERE id=:id", {"id": nid})
    return True


# ----------------------------- 初始化示例数据 -----------------------------
def demo_samples():
    """四条演示公告（预警/提醒/达标/通知各一条），时间以「当前」为基准。"""
    now = datetime.now()
    return [
        {"title": "重污染天气预警：华北中南部将出现连续性静稳天气",
         "content": "预计未来 48 小时华北中南部大气扩散条件转差，PM2.5 浓度将逐步升高，"
                    "部分城市可能出现中度至重度污染。建议儿童、老年人及心肺疾病患者减少户外活动，"
                    "出行请关注实时 AQI 与健康提示。",
         "level": "urgent", "is_top": 1,
         "publish_time": now - timedelta(minutes=20),
         "expire_time": now + timedelta(days=2)},
        {"title": "系统维护通知：本周日 02:00-04:00 进行数据重算",
         "content": "为更新特征工程与模型评估结果，本周日 02:00-04:00 将重跑 Spark 离线管线，"
                    "期间历史趋势与预测页面可能出现短时数据延迟，实时监测不受影响。",
         "level": "warn", "is_top": 0,
         "publish_time": now - timedelta(hours=5),
         "expire_time": now + timedelta(days=7)},
        {"title": "全国 341 个城市近期真实数据已更新",
         "content": "基于 Open-Meteo（ERA5 气象 + CAMS 大气成分）的近 30 天逐小时数据已完成入库，"
                    "覆盖全国 341 个城市，可按省份/城市切换查看趋势、预测与污染日历。",
         "level": "success", "is_top": 0,
         "publish_time": now - timedelta(hours=9),
         "expire_time": None},
        {"title": "使用提示：趋势页可切换「近 30 天」与「数据集全量」",
         "content": "历史趋势页默认展示近 30 天真实采集数据；切换到「数据集全量」可回溯 "
                    "UCI 北京 2010-2014 年历史数据，用于对比不同时期的污染特征。",
         "level": "info", "is_top": 0,
         "publish_time": now - timedelta(days=1),
         "expire_time": None},
    ]


def seed_defaults():
    """公告表为空时写入几条示例，便于首次启动就能看到轮播效果。"""
    rows = query("SELECT COUNT(*) c FROM sys_notice")
    if rows and rows[0]["c"]:
        return 0
    samples = demo_samples()
    for s in samples:
        execute("INSERT INTO sys_notice "
                "(title, content, level, is_top, status, publish_time, "
                " expire_time, publisher) "
                "VALUES (:title, :content, :level, :is_top, 1, :publish_time, "
                "        :expire_time, 'system')", s)
    return len(samples)


def refresh_demo():
    """把演示公告的时效重置为「相对当前」，并按标题幂等写入。

    公告有过期自动隐藏机制，演示/答辩前若距首次初始化超过两天，
    预警与维护通知就会从公告中心消失。执行本函数可一键恢复四条演示公告，
    已有同标题记录则更新内容与时效，不产生重复。
    """
    n = 0
    for s in demo_samples():
        rows = query("SELECT id FROM sys_notice WHERE title=:t",
                     {"t": s["title"]})
        if rows:
            execute("UPDATE sys_notice SET content=:content, level=:level, "
                    "is_top=:is_top, status=1, publish_time=:publish_time, "
                    "expire_time=:expire_time WHERE id=:id",
                    dict(s, id=rows[0]["id"]))
        else:
            execute("INSERT INTO sys_notice "
                    "(title, content, level, is_top, status, publish_time, "
                    " expire_time, publisher) "
                    "VALUES (:title, :content, :level, :is_top, 1, "
                    "        :publish_time, :expire_time, 'system')", s)
        n += 1
    return n

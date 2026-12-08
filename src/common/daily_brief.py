# -*- coding: utf-8 -*-
"""
common/daily_brief.py —— 每日城市空气质量播报（自动公告）

产品逻辑：公告中心像天气预报一样，每天自动出一条「空气质量日报」，
汇总全国 341 城的实时 AQI：整体水平、等级分布、污染较重城市、空气最优城市、
健康提示。严重时升级为「预警」级别并置顶。

幂等：以标题 `空气质量日报 · YYYY-MM-DD` 为唯一标识，重复执行只更新不新增。
时效：默认 BRIEF_KEEP_DAYS 天，过期后自动从前台隐藏但保留在库中。
"""
from datetime import datetime, timedelta

from common import config
from common.aqi import aqi_level
from common.db import execute, query
from common.logger import get_logger

log = get_logger("web")

TITLE_PREFIX = "空气质量日报"
PUBLISHER = "system-daily"
LEVEL_ORDER = ["优", "良", "轻度污染", "中度污染", "重度污染", "严重污染"]


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _snapshot():
    """取实时快照（每城一行），按 AQI 降序。"""
    rows = query(
        "SELECT city, province, aqi, level, pm25, primary_pollutant, "
        "update_time FROM ads_aqi_realtime "
        "WHERE aqi IS NOT NULL ORDER BY aqi DESC")
    out, seen = [], set()
    for r in rows:
        if r["city"] in seen:
            continue
        seen.add(r["city"])
        out.append(r)
    return out


def _dist(rows):
    """六档等级分布，按 AQI 数值重新分档（不依赖库里的 level 文本）。"""
    cnt = {k: 0 for k in LEVEL_ORDER}
    for r in rows:
        v = _num(r.get("aqi"))
        if v is None:
            continue
        cnt[aqi_level(int(v))[0]] += 1
    return cnt


def build(rows=None):
    """构造日报文案，返回 (title, content, level, is_top) 或 None（无数据）。

    级别规则（取最高命中）：
      有重度污染（AQI>200）城市   -> urgent（预警，置顶）
      有中度污染（AQI>150）城市   -> warn（提醒）
      有轻度污染（AQI>100）城市   -> info（通知）
      全部优良                    -> success（达标）
    """
    rows = rows if rows is not None else _snapshot()
    if not rows:
        return None

    vals = [int(_num(r["aqi"])) for r in rows if _num(r.get("aqi")) is not None]
    if not vals:
        return None
    avg = sum(vals) / len(vals)
    dist = _dist(rows)

    heavy = [r for r in rows if (_num(r.get("aqi")) or 0) > 200]
    worse = [r for r in rows if (_num(r.get("aqi")) or 0) > 150]
    exceed = [r for r in rows if (_num(r.get("aqi")) or 0) > 100]

    if heavy:
        level, is_top = "urgent", 1
    elif worse:
        level, is_top = "warn", 0
    elif exceed:
        level, is_top = "info", 0
    else:
        level, is_top = "success", 0

    avg_level, _, avg_tip = aqi_level(int(round(avg)))

    def _fmt_cities(items, limit=5):
        out = []
        for r in items[:limit]:
            prov = r.get("province") or ""
            aqi = int(_num(r["aqi"]))
            lv = aqi_level(aqi)[0]
            out.append(f"{r['city']}（{prov}）{aqi} {lv}")
        return "、".join(out) if out else "无"

    dist_txt = "、".join(f"{k} {dist[k]} 城" for k in LEVEL_ORDER if dist[k])

    lines = [
        f"【全国概况】共 {len(rows)} 个城市参与统计，平均 AQI {avg:.0f}"
        f"（{avg_level}）。等级分布：{dist_txt}。",
        f"【污染较重】{_fmt_cities(rows)}。",
        f"【空气最优】{_fmt_cities(list(reversed(rows)))}。",
        f"【超标情况】AQI 超过 100（轻度污染及以上）的城市共 {len(exceed)} 个，"
        f"占 {len(exceed) / len(rows) * 100:.1f}%。",
        f"【健康提示】{avg_tip}。",
        "【数据说明】数据来源中国环境监测总站实时发布，"
        "按国标 HJ 633-2012 计算 AQI，每日 07:00 自动生成，保留 3 天。",
    ]
    stamp = datetime.now().strftime("%Y-%m-%d")
    return (f"{TITLE_PREFIX} · {stamp}", "\n".join(lines), level, is_top)


def generate(rows=None, keep_days=None, force=False):
    """写入（或更新）当日日报公告，返回结果摘要。

    :param force: 已存在时是否强制刷新内容（默认也刷新，保证数字最新）
    """
    built = build(rows)
    if not built:
        log.warning("[BRIEF] 实时表无有效 AQI，跳过日报生成")
        return {"ok": False, "reason": "no realtime data"}
    title, content, level, is_top = built
    keep = keep_days if keep_days is not None else config.BRIEF_KEEP_DAYS
    expire = datetime.now() + timedelta(days=keep)

    exist = query("SELECT id FROM sys_notice WHERE title=:t", {"t": title})
    if exist:
        if not force:
            return {"ok": True, "skipped": True, "id": exist[0]["id"],
                    "title": title}
        execute("UPDATE sys_notice SET content=:c, level=:l, is_top=:top, "
                "status=1, expire_time=:e WHERE id=:id",
                {"c": content, "l": level, "top": is_top, "e": expire,
                 "id": exist[0]["id"]})
        nid = exist[0]["id"]
    else:
        execute("INSERT INTO sys_notice (title, content, level, city, is_top, "
                "status, publish_time, expire_time, publisher) VALUES "
                "(:t, :c, :l, NULL, :top, 1, NOW(), :e, :p)",
                {"t": title, "c": content, "l": level, "top": is_top,
                 "e": expire, "p": PUBLISHER})
        got = query("SELECT LAST_INSERT_ID() id")
        nid = got[0]["id"] if got else None

    log.info("[BRIEF] 生成空气质量日报 id=%s level=%s", nid, level)
    return {"ok": True, "id": nid, "title": title, "level": level,
            "is_top": is_top}


def cleanup(keep_days=None):
    """把过期日报下线（保留数据，便于追溯）。"""
    keep = keep_days if keep_days is not None else config.BRIEF_KEEP_DAYS
    execute("UPDATE sys_notice SET status=0 WHERE publisher=:p "
            "AND publish_time < DATE_SUB(NOW(), INTERVAL :d DAY)",
            {"p": PUBLISHER, "d": keep})

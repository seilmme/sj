# -*- coding: utf-8 -*-
"""
common/citymap.py —— 城市名口径转换

系统里存在两套城市命名口径：
  1. 实时链路（中国环境监测总站）：带行政后缀，如「安康市」「阿克苏地区」「兴安盟」
  2. 分析链路（Open-Meteo / dim_city / 坐标表）：多为简称，如「安康」「北京」，
     但个别县级行政区仍是全称（「阿克苏地区」「阿拉善盟」），两套口径不完全互补。

本模块用「原样 → 去后缀 → 加后缀 → 唯一前缀包含」四级匹配做双向映射，
避免前端切换城市时因名称不一致查不到数据（曾导致点排行榜后图表空白）。
城市表是静态的，匹配结果在进程内缓存；城市表更新后重启服务即可。
"""
from common.logger import get_logger

log = get_logger("web")

# 按长度降序，避免「市」先于「地区」被匹配掉
SUFFIXES = ("特别行政区", "自治区", "自治州", "地区", "盟", "市", "县")

_cache = {"analysis": set(), "realtime": set(), "a2r": {}, "r2a": {}}


def _variants(name):
    out = [name]
    for s in SUFFIXES:
        if name.endswith(s) and len(name) > len(s):
            out.append(name[:-len(s)])
    for s in SUFFIXES:
        out.append(name + s)
    return out


def _match(name, pool):
    """在 pool 中为 name 找对应写法；找不到返回 None。"""
    if not name or not pool:
        return None
    if name in pool:
        return name
    for v in _variants(name):
        if v in pool:
            return v
    cands = [p for p in pool if p.startswith(name) or name.startswith(p)]
    if len(cands) == 1:
        return cands[0]
    if cands:
        # 多个候选时取与目标最长公共前缀者（如「阿拉善盟」优先于「阿拉善右旗」）
        return max(cands, key=lambda p: len(_common_prefix(p, name)))
    return None


def _common_prefix(a, b):
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return a[:n]


def _load():
    """从库中加载两套城市名并预建映射（只做一次）。"""
    if _cache["a2r"] and _cache["r2a"]:
        return
    from common.db import query
    try:
        analysis = {r["city"] for r in query("SELECT city FROM dim_city")}
    except Exception as e:  # noqa: BLE001
        log.warning("[CITYMAP] 读取 dim_city 失败，映射退化为原样: %s", e)
        analysis = set()
    try:
        realtime = {r["city"] for r in query(
            "SELECT DISTINCT city FROM ads_aqi_realtime")}
    except Exception as e:  # noqa: BLE001
        log.warning("[CITYMAP] 读取 ads_aqi_realtime 失败: %s", e)
        realtime = set()

    _cache["analysis"], _cache["realtime"] = analysis, realtime
    a2r, r2a = {}, {}
    for a in analysis:
        r = _match(a, realtime)
        if r:
            a2r[a] = r
            r2a[r] = a
    for r in realtime - set(r2a):
        a = _match(r, analysis)
        if a:
            r2a[r] = a
            a2r.setdefault(a, r)
    _cache["a2r"], _cache["r2a"] = a2r, r2a
    log.info("[CITYMAP] 分析口径 %s 城 / 实时口径 %s 城，成功映射 %s 对",
             len(analysis), len(realtime), len(a2r))


def to_analysis(name):
    """实时口径 -> 分析口径（div/日历/预报用）。"""
    _load()
    return _cache["r2a"].get(name) or name


def to_realtime(name):
    """分析口径 -> 实时口径（实时仪表盘用）。"""
    _load()
    return _cache["a2r"].get(name) or name


def reset():
    """清空缓存（城市表变更或测试用）。"""
    _cache.update({"analysis": set(), "realtime": set(),
                   "a2r": {}, "r2a": {}})

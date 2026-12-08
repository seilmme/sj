# -*- coding: utf-8 -*-
"""
common/geo.py —— 浏览器定位 → 最近城市匹配

用途：首页「实时监测」读取浏览器定位（经纬度）后，自动切换到用户所在城市。
匹配算法：在 config.RECENT_CITIES（全国 341 城坐标表）中做 Haversine 球面距离
最小化。城市级别粒度下该做法足够准确（相邻城市中心距离通常 40km 以上）。

注意：只做「就近匹配」，不做逆地理编码（无需第三方服务、无需 Key、离线可用）。
"""
import math

from common import config

EARTH_R = 6371.0088  # 地球平均半径（km）

_META = {
    "city": "最近城市匹配基于全国 341 个城市中心坐标（Haversine 距离），"
            "为就近估算，可能与行政区划边界存在偏差。"
}


def haversine(lat1, lon1, lat2, lon2):
    """两点球面距离（km）。"""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = (math.sin(dp / 2) ** 2
         + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2)
    return 2 * EARTH_R * math.asin(math.sqrt(min(1.0, a)))


def nearest_city(lat, lon):
    """返回距离 (lat, lon) 最近的城市信息；无坐标表时返回 None。

    :return: {city, province, lat, lon, distance_km}
    """
    try:
        lat = float(lat)
        lon = float(lon)
    except (TypeError, ValueError):
        return None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None

    best = None
    for name, prov, clat, clon in config.RECENT_CITIES:
        d = haversine(lat, lon, clat, clon)
        if best is None or d < best["distance_km"]:
            best = {"city": name, "province": prov,
                    "lat": clat, "lon": clon, "distance_km": round(d, 1)}
    return best


def city_coord(city):
    """按城市名反查坐标；找不到返回 None。"""
    for name, prov, lat, lon in config.RECENT_CITIES:
        if name == city:
            return {"city": name, "province": prov, "lat": lat, "lon": lon}
    return None


def meta():
    return dict(_META)

# -*- coding: utf-8 -*-
"""
构建全国城市坐标表 —— 为「历史趋势 / 污染预测 / 污染日历」三页提供全国城市。

城市清单来源：ads_aqi_realtime（中国环境监测总站实时接口入库的全国 341 城）。
坐标来源：Photon（OpenStreetMap 地理编码，免费、支持中文），逐个解析并限速 1.1s。

输出：crawler/china_cities.csv  (city, province, lat, lon)
      供 openmeteo_collector.py 批量采集近 30 天真实历史数据。

名称规范化：仅将结尾的「市」去掉（北京市 -> 北京），使近期数据与 UCI 历史
            数据中的「北京」合并为同一城市；「地区 / 盟 / 自治州」保留原名。
"""
import os
import sys
import time
import json
import urllib.request
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.dirname(HERE)
if DATA not in sys.path:
    sys.path.insert(0, DATA)

from common.db import query  # noqa: E402
from common.logger import get_logger  # noqa: E402

log = get_logger("coords")

OUT_CSV = os.path.join(DATA, "crawler", "china_cities.csv")
PHOTON = "https://photon.komoot.io/api/"


def norm_name(name):
    """北京市 -> 北京；其余（地区/盟/自治州/特别行政区）保留。"""
    if name.endswith("市") and len(name) > 2:
        return name[:-1]
    return name


def geocode(name, retry_strip=True):
    """返回 (lat, lon) 或 None。先原名，失败再去后缀重试。"""
    tries = [name]
    if retry_strip and name.endswith("市"):
        tries.append(name[:-1])
    # 自治州 / 地区 / 盟：去掉行政后缀再试一次
    if retry_strip and name.endswith(("自治州", "地区", "盟")):
        tries.append(name[:-3] if name.endswith("自治州") else name[:-2])
    for q in tries:
        if not q:
            continue
        url = PHOTON + "?" + urllib.parse.urlencode({"q": q, "limit": 1})
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": "air-quality-bs/1.0 (graduation project)"})
            with urllib.request.urlopen(req, timeout=25) as r:
                d = json.loads(r.read().decode("utf-8"))
            feats = d.get("features") or []
            if feats:
                lon, lat = feats[0]["geometry"]["coordinates"][:2]
                # 中国经纬度范围校验
                if 17 <= lat <= 54 and 73 <= lon <= 136:
                    return round(lat, 5), round(lon, 5)
        except Exception as e:
            log.warning("    [!] %s 解析异常: %s", q, e)
        time.sleep(1.1)
    return None


def main():
    rows = query(
        "SELECT city, province FROM ads_aqi_realtime "
        "ORDER BY province, city")
    if not rows:
        log.warning("ads_aqi_realtime 为空，请先运行实时采集")
        return

    # 规范化 + 去重
    seen, cities = set(), []
    for r in rows:
        name = norm_name((r["city"] or "").strip())
        if not name or name in seen:
            continue
        seen.add(name)
        cities.append({"city": name, "province": (r["province"] or "").strip(),
                       "raw": r["city"]})
    log.info("待解析城市: %s 个（源 %s 条）", len(cities), len(rows))

    ok, fail = [], []
    for i, c in enumerate(cities, 1):
        coord = geocode(c["raw"])
        if coord:
            c["lat"], c["lon"] = coord
            ok.append(c)
            log.info("  [%s/%s] %-10s %-8s %s, %s", i, len(cities),
                     c["city"], c["province"], coord[0], coord[1])
        else:
            fail.append(c)
            log.warning("  [%s/%s] %-10s %-8s 解析失败（跳过）", i,
                        len(cities), c["city"], c["province"])
        time.sleep(1.1)

    os.makedirs(os.path.dirname(OUT_CSV), exist_ok=True)
    with open(OUT_CSV, "w", encoding="utf-8-sig") as f:
        f.write("city,province,lat,lon\n")
        for c in ok:
            f.write(f"{c['city']},{c['province']},{c['lat']},{c['lon']}\n")
    log.info("[OK] 写入 %s: 成功 %s / 失败 %s", OUT_CSV, len(ok), len(fail))
    if fail:
        log.warning("失败城市: %s", ", ".join(c["city"] for c in fail))

    # 同步写入城市维表，供前端按省份分组展示
    from common.db import execute, executemany
    execute("""CREATE TABLE IF NOT EXISTS dim_city (
        city VARCHAR(50) PRIMARY KEY,
        province VARCHAR(50),
        latitude DECIMAL(9,5),
        longitude DECIMAL(9,5)
    ) DEFAULT CHARSET=utf8mb4""")
    execute("DELETE FROM dim_city")
    executemany(
        "INSERT INTO dim_city (city, province, latitude, longitude) "
        "VALUES (:city, :province, :lat, :lon)",
        [{"city": c["city"], "province": c["province"],
          "lat": c["lat"], "lon": c["lon"]} for c in ok])
    log.info("[DIM] dim_city 写入 %s 城", len(ok))


if __name__ == "__main__":
    main()

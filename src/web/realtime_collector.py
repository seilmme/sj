# -*- coding: utf-8 -*-
"""
realtime_collector.py —— 实时 AQI 采集（设计文档 §8.1，重写于 2026-09-15）

数据源：中国环境监测总站「全国城市空气质量实时发布平台」官方接口
  POST https://air.cnemc.cn:18007/HourChangesPublish/GetAllAQIPublishLive
  - 免费、无需 Key、覆盖全国 31 个省级行政区 / 约 340 个城市
  - 返回站点级六项污染物实时浓度，本模块按城市聚合后按国标 HJ 633-2012 计算 AQI

说明：
  - 接口返回的是「监测站点」级数据（PositionName=站点，Area=城市），
    本模块对同一城市多站点取浓度均值，再用 common.aqi 计算城市级 AQI。
  - 省份由返回的 ProvinceId 经 config.PROVINCE_MAP 映射。
  - 仅在接口请求失败时保留数据库已有数据（不再生成任何模拟/随机值）。
结果写入 ads_aqi_realtime（每城一行，UPSERT，含 province 字段）。
"""
import sys
import os
import urllib3
from collections import defaultdict

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.dirname(HERE)  # /data
if DATA not in sys.path:
    sys.path.insert(0, DATA)
from common import config
from common.aqi import compute_aqi
from common.db import upsert_realtime, query
from common.logger import get_logger
from common.utils import to_float

log = get_logger("collector")

# 关闭 insecure 请求的告警（总站证书在非标准端口）。
# 只精准屏蔽 InsecureRequestWarning，不全局压制 warnings，
# 避免掩盖 numpy/pandas 等其它库的真实告警信息。
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

CNEMC_URL = "https://air.cnemc.cn:18007/HourChangesPublish/GetAllAQIPublishLive"
# 接口字段名 → 本系统污染物键
_POLLUTANT_MAP = {
    "PM2_5": "pm25", "PM10": "pm10", "SO2": "so2",
    "NO2": "no2", "CO": "co", "O3": "o3",
}


def fetch_cnemc():
    """POST 拉取全国实时数据，返回站点级 list[dict]；失败返回 []。"""
    try:
        r = requests.post(
            CNEMC_URL, data="", timeout=30, verify=False,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
                "Content-Type": "application/x-www-form-urlencoded",
                "Referer": "https://air.cnemc.cn:18007/",
            })
        r.raise_for_status()
        data = r.json()
        # 不同版本可能嵌套，逐层兜底取出 list
        if isinstance(data, dict):
            for k in ("data", "rows", "result", "list"):
                v = data.get(k)
                if isinstance(v, list):
                    return v
            return []
        return data if isinstance(data, list) else []
    except Exception as e:
        log.warning("[CNEMC] 请求失败: %s", e)
        return []


def aggregate(rows):
    """按城市(Area)聚合站点浓度均值 → 城市级 AQI。返回 list[dict]。"""
    groups = defaultdict(list)
    prov = {}
    for it in rows:
        area = it.get("Area")
        if not area:
            continue
        prov[area] = config.PROVINCE_MAP.get(it.get("ProvinceId"), "其他")
        groups[area].append(it)

    cities = []
    for city, items in groups.items():
        sums = defaultdict(float)
        cnt = defaultdict(int)
        for it in items:
            for fld, key in _POLLUTANT_MAP.items():
                v = to_float(it.get(fld))
                if v is not None:
                    sums[key] += v
                    cnt[key] += 1
        # 多站点均值保留 2 位小数：原始 float 会出现 132.66666666666666
        # 这类值，前端表格列宽被撑爆、答辩演示也很难看
        avg = {k: (round(sums[k] / cnt[k], 2) if cnt[k] else None)
               for k in _POLLUTANT_MAP.values()}
        res = compute_aqi(avg)
        # 该城市本次无可计算 AQI（六项污染物均为空/无效）时跳过，
        # 保留库内已有实时行，避免插入 NULL 触发 IntegrityError 中断整批刷新。
        if res.get("aqi") is None:
            continue
        cities.append({
            "city": city,
            "province": prov[city],
            "aqi": res["aqi"],
            "level": res["level"],
            "color": res["color"],
            "primary_pollutant": res.get("primary_pollutant"),
            "pm25": avg["pm25"], "pm10": avg["pm10"], "so2": avg["so2"],
            "no2": avg["no2"], "co": avg["co"], "o3": avg["o3"],
            "health_tip": res["health_tip"],
        })
    return cities


def collect():
    """抓取全国真实实时数据并写入 ads_aqi_realtime（每城一行）。返回城市数。"""
    # 先探一次库：MySQL 未就绪时直接退出，避免 341 个城市逐个抛
    # "Connection refused"（日志刷屏且耗时数十秒）。
    try:
        query("SELECT 1")
    except Exception as e:
        log.warning("[COLLECT] MySQL 不可用，本次采集中止: %s", e)
        return 0
    rows = fetch_cnemc()
    if not rows:
        log.warning("[COLLECT] cnemc 无数据，保留数据库已有实时数据（不生成模拟值）")
        return 0
    cities = aggregate(rows)
    if not cities:
        return 0
    ok = 0
    for c in cities:
        try:
            upsert_realtime(c)
            ok += 1
        except Exception as e:
            log.warning("[COLLECT] 写入 %s 失败，已跳过: %s", c.get("city"), e)
    log.info("[COLLECT] 已写入 %s/%s 个城市实时 AQI（真实数据，来源：环境监测总站）",
             ok, len(cities))
    return ok


if __name__ == "__main__":
    n = collect()
    log.info("collected cities: %s", n)

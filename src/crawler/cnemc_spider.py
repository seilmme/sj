# -*- coding: utf-8 -*-
"""
cnemc_spider.py —— 中国环境监测总站 多城市实时空气质量采集（规模扩充，可选）

⚠️ 已弃用（2026-11-03）：实时采集统一由 web/realtime_collector.py 承担
（POST GetAllAQIPublishLive，341 城 / 31 省）。本脚本指向的旧接口
（www.cnemc.cn/airservice/getAllCityLiveAirQuality）可能已失效，
且逐条 sleep 限速效率低，仅供历史参考，勿再用于演示。

设计文档 §5.1.2 / R7 合规要求：
  - 请求间隔 ≥ 2 秒，单线程
  - 仅用于学术研究
  - 失败不抛异常，记录日志后跳过
采集结果写入 ods_air_quality（source='CNEMC'）。
"""
import sys
import os
import time
import json
import requests
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.join(os.path.dirname(os.path.dirname(HERE)), "web")
if WEB not in sys.path:
    sys.path.insert(0, WEB)
import config
from common.db import execute, executemany

CNEMC_API = "http://www.cnemc.cn/airservice/getAllCityLiveAirQuality"
INTERVAL = 2.0  # 秒，合规下限


def fetch_all():
    try:
        r = requests.get(CNEMC_API, timeout=20)
        if r.status_code != 200:
            print(f"[CNEMC] HTTP {r.status_code}")
            return []
        data = r.json()
        # 不同版本返回结构可能嵌套，兼容常见字段
        if isinstance(data, dict):
            data = data.get("data", data.get("rows", []))
        return data
    except Exception as e:
        print(f"[CNEMC] 请求失败: {e}")
        return []


def parse_row(item):
    # 字段名可能因版本不同而异，做容错映射
    def g(*keys):
        for k in keys:
            if k in item and item[k] not in (None, ""):
                return item[k]
        return None
    return {
        "city": g("city", "cityName", "name"),
        "aqi": g("aqi", "AQI"),
        "pm25": g("pm2_5", "pm25", "PM2_5"),
        "pm10": g("pm10", "PM10"),
        "so2": g("so2", "SO2"),
        "no2": g("no2", "NO2"),
        "co": g("co", "CO"),
        "o3": g("o3", "O3"),
        "primary_pollutant": g("primary_pollutant", "primaryPollutant"),
    }


def collect(limit_cities=None, interval=INTERVAL):
    rows = fetch_all()
    if not rows:
        print("[CNEMC] 未获取到数据，跳过")
        return 0
    out = []
    ts = datetime.now().strftime("%Y-%m-%d %H:00:00")
    count = 0
    for item in rows:
        p = parse_row(item)
        if not p["city"]:
            continue
        out.append({
            "city": p["city"],
            "record_time": ts,
            "pm25": p["pm25"], "pm10": p["pm10"], "so2": p["so2"],
            "no2": p["no2"], "co": p["co"], "o3": p["o3"],
            "aqi": p["aqi"], "primary_pollutant": p["primary_pollutant"],
            "source": "CNEMC",
        })
        count += 1
        if limit_cities and count >= limit_cities:
            break
        time.sleep(interval)  # 合规限速
    if out:
        execute("DELETE FROM ods_air_quality WHERE source='CNEMC'")
        executemany(
            "INSERT INTO ods_air_quality "
            "(city, record_time, pm25, pm10, so2, no2, co, o3, aqi, "
            "primary_pollutant, source, etl_time) "
            "VALUES (:city, :record_time, :pm25, :pm10, :so2, :no2, :co, "
            ":o3, :aqi, :primary_pollutant, :source, NOW())", out)
    print(f"[CNEMC] 采集并写入 {len(out)} 个城市")
    return len(out)


if __name__ == "__main__":
    collect()

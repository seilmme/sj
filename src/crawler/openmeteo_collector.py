# -*- coding: utf-8 -*-
"""
近期真实数据采集器 —— Open-Meteo 历史 API（免费、无需 Key）

用途：为「历史趋势 / 污染预测 / 污染日历」三个页面补充**最近一个月的真实数据**，
      弥补原先只有 UCI 历史数据集（2010-2014 北京）的缺陷。

数据源（均为官方公开免费接口）：
  1. https://air-quality-api.open-meteo.com/v1/air-quality
     六项污染物逐小时：PM2.5 / PM10 / SO2 / NO2 / CO / O3（μg/m³）
     底层为 Copernicus CAMS 全球大气成分再分析数据集
  2. https://archive-api.open-meteo.com/v1/archive
     气象要素逐小时：温度 / 露点 / 气压 / 风速 / 风向 / 降水 / 降雪
     底层为 ECMWF ERA5 再分析数据集

输出：data/raw/recent_airquality.csv（与 UCI 数据集字段同构，便于复用 ETL/建模链路）
"""
import os
import sys
import time
import math
import datetime as dt
import urllib.parse

import numpy as np
import pandas as pd
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

# ---------------------------------------------------------------------------
# 网络修复：WSL 环境下 open-meteo.com 的 DNS 仅返回 IPv6 地址（Cloudflare 2606:），
# 而 WSL 默认没有可用的 IPv6 出口路由，于是 urllib 优先走 IPv6 做 TLS 握手时
# 会一直挂起直到超时（报：_ssl.c: The handshake operation timed out）。
# 这里强制 socket 仅按 IPv4 解析，彻底绕开 IPv6 死路。
# （cnemc 实时接口用 requests 库，自带 Happy-Eyeballs 不受影响；本补丁作用域仅
#   限于本模块进程，不会误伤其它 HTTPS 调用。）
import socket as _socket
_orig_getaddrinfo = _socket.getaddrinfo
def _getaddrinfo_ipv4(host, port, family=0, type=0, proto=0, flags=0):
    """只返回 IPv4(AF_INET) 地址，避免 IPv6 握手挂死。"""
    return _orig_getaddrinfo(host, port, _socket.AF_INET, type, proto, flags)
_socket.getaddrinfo = _getaddrinfo_ipv4
# ---------------------------------------------------------------------------

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.dirname(HERE)  # /data
if DATA not in sys.path:
    sys.path.insert(0, DATA)
from common import config
from common.logger import get_logger

log = get_logger("crawler")

AQ_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
MET_URL = "https://archive-api.open-meteo.com/v1/archive"
CONNECT_TIMEOUT = 20   # 建立连接超时（秒）
READ_TIMEOUT = 120     # 读取响应超时（秒）
BATCH = 10             # 单批城市数（避免 URL 过长）

# 带自动重试的 Session：应对 WSL→Open-Meteo 偶发的握手/连接超时（指数退避，最多 8 次）
_SESSION = requests.Session()
_RETRY = Retry(
    total=8, backoff_factor=2.0,
    status_forcelist=(429, 500, 502, 503, 504),
    allowed_methods=frozenset(["GET"]),
)
_ADAPTER = HTTPAdapter(max_retries=_RETRY, pool_connections=10, pool_maxsize=10)
_SESSION.mount("https://", _ADAPTER)
_SESSION.mount("http://", _ADAPTER)
_SESSION.headers.update({"User-Agent": "Mozilla/5.0 (air-quality-bs)"})


def http_get_json(url, params):
    """带自动重试的 GET 请求（requests + urllib3 Retry），返回解析后的 JSON。

    配合模块顶部的 IPv4 强制解析，绕开 WSL 下 open-meteo.com 仅 AAAA 解析导致的
    TLS 握手挂死；连接/读取分别设超时，单次失败后按指数退避重试最多 8 次。
    """
    r = _SESSION.get(url, params=params,
                     timeout=(CONNECT_TIMEOUT, READ_TIMEOUT))
    r.raise_for_status()
    return r.json()


def date_window(days=30):
    """
    采集窗口：往前推 days 天。
    Open-Meteo 当日数据往往尚未完整，故结束日取「昨天」，保证整日完整。
    """
    end = dt.date.today() - dt.timedelta(days=1)
    start = end - dt.timedelta(days=days - 1)
    return start.isoformat(), end.isoformat()


def cbwd_of(wind_dir, wind_speed):
    """
    把风向（度）与风速映射为 UCI 数据集同类的风向标签：cv / NE / SE / NW。
    cv = 静稳风（风速 < 1 m/s）；其余按风向扇区归并。
    """
    if wind_speed is None or wind_dir is None:
        return "cv"
    if wind_speed < 1.0:
        return "cv"
    d = wind_dir % 360
    if 45 <= d < 180:
        return "SE"
    if 180 <= d < 315:
        return "NW"
    return "NE"


def fetch_batch(cities, start, end):
    """拉取一批城市的污染物 + 气象数据，返回 list[DataFrame]。"""
    lats = ",".join(str(c[2]) for c in cities)
    lons = ",".join(str(c[3]) for c in cities)

    log.info("  -> 空气质量 %s 城 ...", len(cities))
    aq = http_get_json(AQ_URL, {
        "latitude": lats, "longitude": lons,
        "hourly": ("pm2_5,pm10,sulphur_dioxide,nitrogen_dioxide,"
                   "carbon_monoxide,ozone"),
        "start_date": start, "end_date": end,
        "timezone": "Asia/Shanghai",
    })
    log.info("  -> 气象要素 %s 城 ...", len(cities))
    mt = http_get_json(MET_URL, {
        "latitude": lats, "longitude": lons,
        "hourly": ("temperature_2m,dew_point_2m,surface_pressure,"
                   "wind_speed_10m,wind_direction_10m,precipitation,snowfall"),
        "start_date": start, "end_date": end,
        "timezone": "Asia/Shanghai",
    })

    if isinstance(aq, dict):
        aq, mt = [aq], [mt]

    frames = []
    for (name, prov, _, _), a, m in zip(cities, aq, mt):
        ah, mh = a["hourly"], m["hourly"]
        n = len(ah["time"])
        if n != len(mh["time"]):
            n = min(n, len(mh["time"]))
        co = np.array(ah["carbon_monoxide"], dtype="float64") / 1000.0  # μg/m³→mg/m³
        df = pd.DataFrame({
            "city": name,
            "province": prov,
            "record_time": pd.to_datetime(ah["time"][:n]),
            "pm25": pd.to_numeric(pd.Series(ah["pm2_5"][:n]), errors="coerce"),
            "pm10": pd.to_numeric(pd.Series(ah["pm10"][:n]), errors="coerce"),
            "so2": pd.to_numeric(pd.Series(ah["sulphur_dioxide"][:n]), errors="coerce"),
            "no2": pd.to_numeric(pd.Series(ah["nitrogen_dioxide"][:n]), errors="coerce"),
            "co": pd.Series(co[:n]),
            "o3": pd.to_numeric(pd.Series(ah["ozone"][:n]), errors="coerce"),
            "temp": pd.to_numeric(pd.Series(mh["temperature_2m"][:n]), errors="coerce"),
            "dewp": pd.to_numeric(pd.Series(mh["dew_point_2m"][:n]), errors="coerce"),
            "pres": pd.to_numeric(pd.Series(mh["surface_pressure"][:n]), errors="coerce"),
            "iws": pd.to_numeric(pd.Series(mh["wind_speed_10m"][:n]), errors="coerce"),
            "wind_dir": pd.to_numeric(pd.Series(mh["wind_direction_10m"][:n]), errors="coerce"),
            "precip": pd.to_numeric(pd.Series(mh["precipitation"][:n]), errors="coerce"),
            "snow": pd.to_numeric(pd.Series(mh["snowfall"][:n]), errors="coerce"),
        })
        df["cbwd"] = [cbwd_of(d, s) for d, s in zip(df["wind_dir"], df["iws"])]
        df["is_snow"] = (df["snow"].fillna(0) > 0).astype(int)
        df["is_rain"] = (df["precip"].fillna(0) > 0).astype(int)
        frames.append(df)
    time.sleep(1)  # 友好限速（按批次）
    return frames


def main(days=None):
    days = days or config.RECENT_DAYS
    cities = config.RECENT_CITIES
    start, end = date_window(days)
    log.info("=== 近期真实数据采集 ===")
    log.info("目标城市: %s 个（全国城市表 china_cities.csv）", len(cities))
    log.info("采集窗口: %s ~ %s（%s 天）", start, end, days)

    frames = []
    for i in range(0, len(cities), BATCH):
        batch = cities[i:i + BATCH]
        names = "/".join(c[0] for c in batch)
        log.info("[批次 %s/%s] %s", i // BATCH + 1,
                 (len(cities) + BATCH - 1) // BATCH, names)
        frames.extend(fetch_batch(batch, start, end))

    df = pd.concat(frames, ignore_index=True)
    df = df.sort_values(["city", "record_time"]).reset_index(drop=True)
    os.makedirs(config.RAW_DIR, exist_ok=True)
    df.to_csv(config.RECENT_CSV, index=False, encoding="utf-8-sig")
    log.info("[OK] 写入 %s: %s 行 / %s 城市", config.RECENT_CSV,
             len(df), df["city"].nunique())
    log.info("时间范围: %s ~ %s", df["record_time"].min(), df["record_time"].max())
    log.info("PM2.5 均值: %.1f μg/m³，缺失率: %.2f%%",
             df["pm25"].mean(), df["pm25"].isna().mean() * 100)
    return df


if __name__ == "__main__":
    main()

# -*- coding: utf-8 -*-
"""
未来 5 天城市 AQI 预报采集 —— 供「城市今日 / 近几日空气质量」卡片使用

数据源：Open-Meteo Air Quality API（CAMS 全球大气成分预报，未来 5 天）
       https://air-quality-api.open-meteo.com/v1/air-quality?forecast_days=5
       接口只有 hourly，本脚本在内存中按天聚合为日均浓度，再用国标 HJ 633-2012
       折算为日 AQI（与 08_calendar_3y.py 完全同一套口径）。

输出：MySQL ads_aqi_forecast_daily（每城每日一行，整城替换写入）

用法：
  python3 crawler/aqi_forecast_daily.py           # 立即全量刷新
  python3 crawler/aqi_forecast_daily.py --stale   # 仅在数据超过 6 小时时刷新
被 web/scheduler.py 每 6 小时调用一次。

注意：WSL 下 open-meteo.com 仅解析到 IPv6，必须复用 openmeteo_collector 的
      IPv4 强制解析补丁（导入该模块即生效），否则 TLS 握手会挂死。
"""
import argparse
import os
import sys
from datetime import date

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.dirname(HERE)
if DATA not in sys.path:
    sys.path.insert(0, DATA)

from crawler import openmeteo_collector as omc  # noqa: E402  (含 IPv4 补丁)
from common import config, forecast  # noqa: E402
from common.aqi import compute_aqi  # noqa: E402
from common.logger import get_logger  # noqa: E402

log = get_logger("collector")

HOURLY_VARS = ["pm2_5", "pm10", "sulphur_dioxide", "nitrogen_dioxide",
               "carbon_monoxide", "ozone"]
COLS = {"pm25": "pm2_5", "pm10": "pm10", "so2": "sulphur_dioxide",
        "no2": "nitrogen_dioxide", "co": "carbon_monoxide", "o3": "ozone"}


def fetch_batch(cities):
    """一批城市 -> [(city, [{forecast_date, pm25_mean, aqi, level, color}])]"""
    lats = ",".join(str(c[2]) for c in cities)
    lons = ",".join(str(c[3]) for c in cities)
    js = omc.http_get_json(omc.AQ_URL, {
        "latitude": lats, "longitude": lons,
        "hourly": ",".join(HOURLY_VARS),
        "forecast_days": config.FORECAST_DAYS,
        "timezone": "Asia/Shanghai",
    })
    if isinstance(js, dict):
        js = [js]

    out = []
    for (name, _prov, _, _), item in zip(cities, js):
        h = item.get("hourly") or {}
        times = h.get("time") or []
        if not times:
            log.warning("  [空] %s 无预报数据", name)
            continue
        days = pd.Series([t[:10] for t in times])
        agg = {}
        for key, var in COLS.items():
            s = pd.to_numeric(pd.Series(h.get(var) or []), errors="coerce")
            agg[key] = s.groupby(days.values).mean()
        dates = sorted(set(days))
        rows = []
        for d in dates:
            conc = {k: (None if pd.isna(v.get(d)) else float(v.get(d)))
                    for k, v in agg.items()}
            if conc["co"] is not None:
                conc["co"] = round(conc["co"] / 1000.0, 4)  # μg/m³ -> mg/m³
            res = compute_aqi(conc)
            if res["aqi"] is None:
                continue
            rows.append({"forecast_date": d,
                         "pm25_mean": None if conc["pm25"] is None
                         else round(conc["pm25"], 2),
                         "aqi": int(res["aqi"]),
                         "level": res["level"], "color": res["color"]})
        if rows:
            out.append((name, rows))
    return out


def refresh(force=False, stale_hours=None):
    """拉取并写入未来 5 天预报。

    :param force: 忽略新鲜度检查
    :param stale_hours: 数据超过该小时数才刷新（None 表示总是刷新）
    """
    forecast.ensure_table()
    if not force and stale_hours is not None:
        fresh = forecast.freshness()
        last = fresh.get("last_at")
        if last:
            try:
                age = (pd.Timestamp.now()
                       - pd.Timestamp(last)).total_seconds() / 3600.0
                if age < stale_hours:
                    log.info("[FCST] 预报数据 %.1f 小时前更新，跳过本次刷新", age)
                    return {"skipped": True, "cities": fresh["cities"]}
            except (ValueError, TypeError):
                pass

    cities = config.RECENT_CITIES
    batch = config.HISTORY_BATCH
    today = date.today().isoformat()
    n_city = n_row = 0
    for i in range(0, len(cities), batch):
        part = cities[i:i + batch]
        try:
            for name, rows in fetch_batch(part):
                rows = [r for r in rows if r["forecast_date"] >= today]
                if not rows:
                    continue
                n_row += forecast.replace_city(name, rows)
                n_city += 1
        except Exception as e:  # noqa: BLE001
            log.warning("[FCST] 批次 %s 失败（跳过，保留库内旧值）: %s",
                        i // batch + 1, e)
    log.info("[FCST] 未来 %s 天预报写入 %s 城 / %s 行", config.FORECAST_DAYS,
             n_city, n_row)
    return {"skipped": False, "cities": n_city, "rows": n_row}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--stale", action="store_true",
                    help="仅在数据超过 FORECAST_REFRESH_HOURS 小时时刷新")
    args = ap.parse_args()
    refresh(force=not args.stale,
            stale_hours=config.FORECAST_REFRESH_HOURS if args.stale else None)

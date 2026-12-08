# -*- coding: utf-8 -*-
"""
common/forecast.py —— 未来几日城市 AQI 预报（ads_aqi_forecast_daily）

数据来源：Open-Meteo Air Quality API（CAMS 全球大气成分预报），
由 crawler/aqi_forecast_daily.py 定时写入，Web 层只读。

与 ads_forecast（模型下一小时预报）互补：
  - ads_forecast            -> 机器学习模型，PM2.5 下一小时，全城一条
  - ads_aqi_forecast_daily  -> CAMS 数值预报，未来 5 天逐日 AQI
"""
from common.db import execute, query

DDL = """
CREATE TABLE IF NOT EXISTS ads_aqi_forecast_daily (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  city VARCHAR(50) NOT NULL,
  forecast_date DATE NOT NULL,
  pm25_mean DOUBLE,
  aqi INT,
  level VARCHAR(20),
  color VARCHAR(10),
  source VARCHAR(20) DEFAULT 'CAMS',
  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uk_city_date (city, forecast_date),
  KEY idx_date (forecast_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
"""


def ensure_table():
    """幂等建表（Web 启动与采集脚本都会调用）。"""
    execute(DDL)


def replace_city(city, rows):
    """整城替换：先删后插，避免预报日期前后错位留下脏行。

    :param rows: [{forecast_date, pm25_mean, aqi, level, color}]
    """
    execute("DELETE FROM ads_aqi_forecast_daily WHERE city=:c", {"c": city})
    if not rows:
        return 0
    payload = [dict(r, city=city) for r in rows]
    from common.db import executemany
    executemany(
        "INSERT INTO ads_aqi_forecast_daily "
        "(city, forecast_date, pm25_mean, aqi, level, color) VALUES "
        "(:city, :forecast_date, :pm25_mean, :aqi, :level, :color)", payload)
    return len(payload)


def by_city(city, days=None):
    """读取某城未来预报（只返回今天及以后）。"""
    sql = ("SELECT forecast_date, pm25_mean, aqi, level, color "
           "FROM ads_aqi_forecast_daily "
           "WHERE city=:c AND forecast_date >= CURDATE() "
           "ORDER BY forecast_date")
    params = {"c": city}
    if days:
        sql += " LIMIT :n"
        params["n"] = int(days)
    rows = query(sql, params)
    for r in rows:
        if r.get("forecast_date") is not None:
            r["forecast_date"] = str(r["forecast_date"])[:10]
    return rows


def freshness():
    """最新一批预报的更新时间与覆盖城市数（前端展示数据新鲜度）。"""
    rows = query("SELECT MAX(updated_at) last_at, COUNT(DISTINCT city) cities, "
                 "COUNT(*) rows_n FROM ads_aqi_forecast_daily")
    r = rows[0] if rows else {}
    last = r.get("last_at")
    if hasattr(last, "strftime"):
        last = last.strftime("%Y-%m-%d %H:%M:%S")
    return {"last_at": last,
            "cities": int(r.get("cities") or 0),
            "rows": int(r.get("rows_n") or 0)}

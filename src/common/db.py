# -*- coding: utf-8 -*-
"""
MySQL 访问封装（SQLAlchemy 2.0 风格）。
提供：引擎获取、原始查询转 dict 列表、执行写入。
导入本模块不会立即连接数据库，只有真正执行时才连接。
"""
from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError

# 确保 /data 在路径中，统一从 common 引用配置
import sys
import os
_HERE = os.path.dirname(os.path.abspath(__file__))
_DATA = os.path.dirname(_HERE)
if _DATA not in sys.path:
    sys.path.insert(0, _DATA)
from common import config

_engine = None


def get_engine():
    global _engine
    if _engine is None:
        _engine = create_engine(
            config.SQLALCHEMY_URL,
            pool_pre_ping=True,
            pool_recycle=3600,
        )
    return _engine


def query(sql, params=None):
    """执行 SELECT，返回 dict 列表。"""
    engine = get_engine()
    with engine.connect() as conn:
        result = conn.execute(text(sql), params or {})
        rows = result.mappings().all()
        return [dict(r) for r in rows]


def execute(sql, params=None):
    """执行 INSERT/UPDATE/DELETE，自动提交。"""
    engine = get_engine()
    with engine.begin() as conn:
        conn.execute(text(sql), params or {})


def executemany(sql, param_list, chunk=10000):
    """
    批量执行。param_list: list[dict]。
    分块提交，避免单事务过大（全国 340+ 城、数十万行时尤为必要）。
    """
    if not param_list:
        return 0
    engine = get_engine()
    stmt = text(sql)
    total = len(param_list)
    for i in range(0, total, chunk):
        with engine.begin() as conn:
            conn.execute(stmt, param_list[i:i + chunk])
    return total


def upsert_realtime(row):
    """实时 AQI 表：按 city 更新或插入（每城保留最新一行）。含 province。"""
    sql = """
    INSERT INTO ads_aqi_realtime
        (city, province, aqi, level, color, primary_pollutant,
         pm25, pm10, so2, no2, co, o3, health_tip, update_time)
    VALUES
        (:city, :province, :aqi, :level, :color, :primary_pollutant,
         :pm25, :pm10, :so2, :no2, :co, :o3, :health_tip, NOW())
    ON DUPLICATE KEY UPDATE
        province=VALUES(province),
        aqi=VALUES(aqi), level=VALUES(level), color=VALUES(color),
        primary_pollutant=VALUES(primary_pollutant),
        pm25=VALUES(pm25), pm10=VALUES(pm10), so2=VALUES(so2),
        no2=VALUES(no2), co=VALUES(co), o3=VALUES(o3),
        health_tip=VALUES(health_tip), update_time=NOW()
    """
    execute(sql, row)


if __name__ == "__main__":
    try:
        print("tables:", [r["Tables_in_air_quality"]
              for r in query("SHOW TABLES")])
    except SQLAlchemyError as e:
        print("DB error:", e)

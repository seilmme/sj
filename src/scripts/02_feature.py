# -*- coding: utf-8 -*-
"""
02_feature.py —— 特征工程（DWS 层，Spark）
读取 DWD Parquet，按设计文档 §6.4 构造特征宽表 dws_air_feature：
  - 时间特征、气象特征（01_etl 已派生）
  - 滞后特征：pm25_lag_1/3/6/24（窗口函数 lag）
  - 滑动特征：roll_mean_3/6/24、roll_std_24（窗口函数 avg/stddev）
  - 前 24 行滞后特征为 NULL，训练前剔除
同时产出：
  - dws_air_hourly / dws_air_daily（Parquet 聚合）
  - ads_pm25_trend / ads_calendar（MySQL 应用层）
"""
import sys
import os
import pandas as pd
from pyspark.sql import functions as F

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.dirname(HERE)  # /data
if DATA not in sys.path:
    sys.path.insert(0, DATA)
from common import config
from common.db import executemany, execute
from common.aqi import aqi_level
from common.features import add_lag_features
from common.logger import get_logger
from common.spark import build_spark

log = get_logger("feature")

spark = build_spark("AirFeature")


def build_feature():
    df = spark.read.parquet(config.DWD_PARQUET)
    # DWD 落盘时 record_time 已字符串化（防时区偏移），此处按字面解析还原
    df = df.withColumn(
        "record_time", F.to_timestamp("record_time", "yyyy-MM-dd HH:mm:ss"))
    # 滞后 / 滑动特征由公共组件统一构造，并剔除每城前 24 行 NULL
    feature = add_lag_features(df)
    os.makedirs(config.FEATURE_DIR, exist_ok=True)
    feature.write.mode("overwrite").parquet(config.FEATURE_PARQUET)
    log.info("[FEATURE] 写入 %s: %s 行（剔除前 24 行 NULL 后）",
             config.FEATURE_PARQUET, feature.count())
    return feature


def build_hourly_daily(feature):
    # 小时聚合（DWD 本身即小时级）
    hourly = feature.select(
        "city", "record_time",
        F.col("pm25").alias("pm25_avg"),
        F.col("pm25").alias("pm25_max"),
        F.col("pm25").alias("pm25_min"),
        F.col("aqi").alias("aqi_avg"),
        F.col("aqi").alias("aqi_max"),
        F.col("primary_pollutant"),
    ).withColumnRenamed("record_time", "stat_hour")
    hourly.write.mode("overwrite").parquet(config.HOURLY_PARQUET)

    # 日聚合
    daily = feature.withColumn("stat_date", F.to_date("record_time")) \
        .groupBy("city", "stat_date").agg(
            F.round(F.avg("pm25"), 2).alias("pm25_avg"),
            F.round(F.max("pm25"), 2).alias("pm25_max"),
            F.round(F.avg("aqi"), 1).alias("aqi_avg"),
            F.round(F.max("aqi"), 1).alias("aqi_max"),
        )
    daily.write.mode("overwrite").parquet(config.DAILY_PARQUET)
    log.info("[DWS] 写入 hourly/daily Parquet 完成")
    return hourly, daily


def populate_ads(hourly, daily):
    # ---- ads_pm25_trend（hour + day 两种粒度） ----
    hpdf = hourly.select(
        "city", F.col("stat_hour").cast("string").alias("stat_time"),
        F.lit("hour").alias("granularity"),
        "pm25_avg", "pm25_max").toPandas()
    dpdf = daily.select(
        "city", F.col("stat_date").cast("string").alias("stat_time"),
        F.lit("day").alias("granularity"),
        "pm25_avg", "pm25_max").toPandas()
    trend = pd.concat([hpdf, dpdf], ignore_index=True)
    trend["stat_time"] = trend["stat_time"].astype(str)
    execute("TRUNCATE TABLE ads_pm25_trend")
    executemany(
        "INSERT INTO ads_pm25_trend "
        "(city, stat_time, granularity, pm25_avg, pm25_max) "
        "VALUES (:city, :stat_time, :granularity, :pm25_avg, :pm25_max)",
        trend.to_dict("records"))
    # 月粒度：前端「月」按钮需要，直接用已入库的 day 行聚合，保证整月口径
    execute(
        "INSERT INTO ads_pm25_trend "
        "(city, stat_time, granularity, pm25_avg, pm25_max) "
        "SELECT city, "
        "DATE_SUB(DATE(stat_time), INTERVAL (DAYOFMONTH(stat_time) - 1) DAY), "
        "'month', ROUND(AVG(pm25_avg), 2), ROUND(MAX(pm25_max), 2) "
        "FROM ads_pm25_trend WHERE granularity='day' "
        "GROUP BY city, DATE_SUB(DATE(stat_time), "
        "INTERVAL (DAYOFMONTH(stat_time) - 1) DAY) "
        "ON DUPLICATE KEY UPDATE pm25_avg=VALUES(pm25_avg), "
        "pm25_max=VALUES(pm25_max)")
    log.info("[ADS] 写入 ads_pm25_trend: %s 行（hour+day+month）", len(trend))

    # ---- ads_calendar（按日 AQI 分级着色） ----
    dpdf2 = daily.toPandas()
    dpdf2["level"] = dpdf2["aqi_avg"].apply(lambda a: aqi_level(a)[0])
    dpdf2["color_value"] = dpdf2["aqi_avg"].apply(lambda a: aqi_level(a)[1])
    dpdf2["stat_date"] = dpdf2["stat_date"].astype(str)
    execute("TRUNCATE TABLE ads_calendar")
    executemany(
        "INSERT INTO ads_calendar "
        "(city, stat_date, aqi_avg, level, color_value) "
        "VALUES (:city, :stat_date, :aqi_avg, :level, :color_value)",
        dpdf2[["city", "stat_date", "aqi_avg", "level", "color_value"]]
        .to_dict("records"))
    log.info("[ADS] 写入 ads_calendar: %s 行", len(dpdf2))


def populate_dws(hourly, daily):
    hpdf = hourly.select(
        "city", F.col("stat_hour").cast("string").alias("stat_hour"),
        "pm25_avg", "pm25_max", "pm25_min", "aqi_avg", "aqi_max",
        "primary_pollutant").toPandas()
    hpdf["stat_hour"] = hpdf["stat_hour"].astype(str)
    execute("TRUNCATE TABLE dws_air_hourly")
    executemany(
        "INSERT INTO dws_air_hourly "
        "(city, stat_hour, pm25_avg, pm25_max, pm25_min, aqi_avg, "
        "aqi_max, primary_pollutant) "
        "VALUES (:city, :stat_hour, :pm25_avg, :pm25_max, :pm25_min, "
        ":aqi_avg, :aqi_max, :primary_pollutant)",
        hpdf.to_dict("records"))

    dpdf = daily.toPandas()
    dpdf["stat_date"] = dpdf["stat_date"].astype(str)
    dpdf["aqi_level"] = dpdf["aqi_avg"].apply(lambda a: aqi_level(a)[0])
    dpdf["is_exceeded"] = (dpdf["aqi_avg"] > 100).astype(int)
    execute("TRUNCATE TABLE dws_air_daily")
    executemany(
        "INSERT INTO dws_air_daily "
        "(city, stat_date, pm25_avg, pm25_max, aqi_avg, aqi_max, "
        "aqi_level, is_exceeded) "
        "VALUES (:city, :stat_date, :pm25_avg, :pm25_max, :aqi_avg, "
        ":aqi_max, :aqi_level, :is_exceeded)",
        dpdf[["city", "stat_date", "pm25_avg", "pm25_max",
              "aqi_avg", "aqi_max", "aqi_level", "is_exceeded"]]
        .to_dict("records"))
    log.info("[DWS] 写入 dws_air_hourly: %s 行 / dws_air_daily: %s 行",
             len(hpdf), len(dpdf))


def main():
    log.info("=== 02 特征工程 开始 ===")
    feature = build_feature()
    hourly, daily = build_hourly_daily(feature)
    populate_dws(hourly, daily)
    populate_ads(hourly, daily)
    log.info("=== 02 特征工程 完成 ===")
    spark.stop()


if __name__ == "__main__":
    main()

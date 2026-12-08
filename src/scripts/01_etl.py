# -*- coding: utf-8 -*-
"""
01_etl.py —— 数据清洗（ODS / DWD 层）
读取 UCI 北京 PM2.5 原始 CSV，按设计文档 §6.3 清洗规则处理：
  - 缺失值：时序线性插值（禁止删除）
  - 异常值：剔除负值、PM2.5 > 1000
  - 风向：cbwd 标签编码
  - 时间：合并为标准 TIMESTAMP，并派生时间特征
输出：
  - ods_air_quality（MySQL，原样落地）
  - dwd_air_quality（Parquet，清洗后明细 + 时间特征 + AQI）
"""
import sys
import os
import numpy as np
import pandas as pd
from sqlalchemy import create_engine, text

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.dirname(HERE)  # /data
if DATA not in sys.path:
    sys.path.insert(0, DATA)
from common import config
from common.aqi import compute_aqi
from common.features import add_cbwd_code, add_time_features
from common.logger import get_logger

log = get_logger("etl")


def load_uci():
    if not os.path.exists(config.UCI_CSV):
        raise FileNotFoundError(f"未找到 UCI 数据集：{config.UCI_CSV}")
    df = pd.read_csv(config.UCI_CSV)
    # 重命名统一小写
    df = df.rename(columns={
        "pm2.5": "pm25", "DEWP": "dewp", "TEMP": "temp",
        "PRES": "pres", "Iws": "iws", "Is": "is", "Ir": "ir",
    })
    # 合并时间
    df["record_time"] = pd.to_datetime(dict(
        year=df["year"], month=df["month"], day=df["day"], hour=df["hour"]))
    df = df.sort_values("record_time").reset_index(drop=True)
    return df


def clean(df):
    num_cols = ["pm25", "dewp", "temp", "pres", "iws"]
    # 异常值：负值置空；pm25>1000 视为极端异常置空
    for c in num_cols:
        df.loc[df[c] < 0, c] = np.nan
    df.loc[df["pm25"] > 1000, "pm25"] = np.nan
    # 线性插值（时序）
    df[num_cols] = df[num_cols].interpolate(
        method="linear", limit_direction="both")
    # 风向编码（公共组件，与近期管线口径一致）
    df = add_cbwd_code(df)
    # 积雪/降雨标记
    df["is_snow"] = (df["is"] > 0).astype(int)
    df["is_rain"] = (df["ir"] > 0).astype(int)
    return df


def add_features(df):
    """时间特征统一由 common.features 派生，避免与 05 管线各写一份。"""
    return add_time_features(df)


def compute_dwd_aqi(df):
    # UCI 仅含 PM2.5，按国标对 PM2.5 计算 IAQI 作为 AQI（单污染物）
    aqi_list, primary_list = [], []
    for v in df["pm25"].values:
        r = compute_aqi({"pm25": float(v)})
        aqi_list.append(r["aqi"])
        primary_list.append(r["primary_pollutant"])
    df["aqi"] = aqi_list
    df["primary_pollutant"] = primary_list
    return df


def write_ods(df):
    eng = create_engine(config.SQLALCHEMY_URL)
    with eng.begin() as conn:
        conn.execute(text("TRUNCATE TABLE ods_air_quality"))
    ods = pd.DataFrame({
        "city": config.TRAIN_CITY,
        "record_time": df["record_time"],
        "pm25": df["pm25"], "pm10": np.nan, "so2": np.nan, "no2": np.nan,
        "co": np.nan, "o3": np.nan, "aqi": df["aqi"],
        "primary_pollutant": df["primary_pollutant"],
        "temp": df["temp"], "dewp": df["dewp"], "pres": df["pres"],
        "iws": df["iws"], "cbwd": df["cbwd"],
        "source": "UCI",
    })
    ods["etl_time"] = pd.Timestamp.now()
    ods.to_sql("ods_air_quality", eng, if_exists="append", index=False,
               chunksize=5000)
    log.info("[ODS] 写入 ods_air_quality: %s 行", len(ods))


def write_dwd(df):
    df = df.copy()
    df["city"] = config.TRAIN_CITY
    cols = ["city", "record_time", "pm25", "aqi", "primary_pollutant",
            "temp", "dewp", "pres", "iws", "cbwd_code",
            "hour", "day", "month", "day_of_week", "is_weekend",
            "season", "year", "hour_sin", "hour_cos",
            "is_snow", "is_rain"]
    os.makedirs(config.DWD_DIR, exist_ok=True)
    d = df[cols].copy()
    # 时间戳统一以字符串落盘：WSL 内 JVM 默认 UTC，直接写 datetime 会被
    # Spark 按时区解释整体偏移 +8h（曾导致日历跨天错乱），与 05 管线口径一致。
    d["record_time"] = d["record_time"].dt.strftime("%Y-%m-%d %H:%M:%S")
    d.to_parquet(config.DWD_PARQUET, index=False)
    log.info("[DWD] 写入 %s: %s 行", config.DWD_PARQUET, len(d))


def main():
    log.info("=== 01 ETL 开始 ===")
    df = load_uci()
    log.info("原始记录: %s 行", len(df))
    df = clean(df)
    df = add_features(df)
    df = compute_dwd_aqi(df)
    log.info("清洗后非空 pm25: %s 行", df["pm25"].notna().sum())
    write_ods(df)
    write_dwd(df)
    log.info("=== 01 ETL 完成 ===")


if __name__ == "__main__":
    main()

# -*- coding: utf-8 -*-
"""
05_recent_pipeline.py —— 近期真实数据入库与建模预测管线

背景：原先「历史趋势 / 污染预测 / 污染日历」三页仅有 UCI 数据集（2010-2014 北京）
      的数据，缺少近期真实数据。本脚本把采集到的**最近一个月真实数据**
      （31 个省级中心、逐小时、六项污染物 + 气象）接入同一套数仓与建模链路。

流程（与主线 01~04 完全独立，不覆盖历史数据、不覆盖主消融实验）：
  1. ETL     清洗 + 六项污染物国标 AQI + 时间特征
  2. ODS     ods_air_quality（source='OpenMeteo'，增量）
  3. DWD     近期明细 Parquet
  4. Feature Spark 窗口函数构造滞后/滑动特征
  5. Train   按时间切分训练 LR / RF / GBDT，指标入 model_info
  6. Predict 测试集对比 -> ads_prediction；各城下一小时 -> ads_forecast
  7. ADS     小时/日聚合 -> dws_air_hourly / dws_air_daily / ads_pm25_trend / ads_calendar

幂等性：写入前按采集时间区间删除同名旧行，可安全重复执行。
"""
import sys
import os
import numpy as np
import pandas as pd
from sqlalchemy import create_engine, text

from pyspark.sql import functions as F
from pyspark.ml.feature import VectorAssembler
from pyspark.ml.regression import (LinearRegression, RandomForestRegressor,
                                   GBTRegressor)
from pyspark.ml import Pipeline

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.dirname(HERE)  # /data
if DATA not in sys.path:
    sys.path.insert(0, DATA)
from common import config
from common.db import execute, executemany
from common.aqi import compute_aqi, aqi_level
from common.features import (add_cbwd_code, add_lag_features,
                             add_time_features, build_next_hour_row)
from common.logger import get_logger
from common.model import (feature_importance_rows, regression_metrics,
                          save_pipeline_model)
from common.spark import build_spark

log = get_logger("recent")

NUM_COLS = ["pm25", "pm10", "so2", "no2", "co", "o3",
            "temp", "dewp", "pres", "iws"]

# 近期管线的时间口径为 Asia/Shanghai（历史链路保持 JVM 默认时区，见 common/spark.py）
spark = build_spark("AirRecentPipeline",
                    conf={"spark.sql.session.timeZone": "Asia/Shanghai"})

CTX = {}  # 保存采集窗口，供各处做幂等删除


# ---------------------------------------------------------------- 1. ETL
def etl():
    if not os.path.exists(config.RECENT_CSV):
        raise FileNotFoundError(
            f"未找到采集文件 {config.RECENT_CSV}，请先运行 "
            f"crawler/openmeteo_collector.py")
    df = pd.read_csv(config.RECENT_CSV)
    df["record_time"] = pd.to_datetime(df["record_time"])
    df = df.sort_values(["city", "record_time"]).reset_index(drop=True)
    log.info("[ETL] 读取 %s 行 / %s 城市", len(df), df["city"].nunique())

    # 异常值置空
    for c in NUM_COLS:
        df.loc[df[c] < 0, c] = np.nan
    df.loc[df["pm25"] > 1000, "pm25"] = np.nan

    # 缺失值：按城市分组做时序线性插值（禁止删除）
    miss_before = int(df[NUM_COLS].isna().sum().sum())
    df[NUM_COLS] = df.groupby("city")[NUM_COLS].transform(
        lambda s: s.interpolate(method="linear", limit_direction="both"))
    df[NUM_COLS] = df[NUM_COLS].fillna(method="bfill").fillna(method="ffill")
    log.info("[ETL] 插值补齐缺失值 %s 个", miss_before)

    # 六项污染物 -> 国标 HJ 633-2012 AQI
    aqi_list, primary_list = [], []
    for row in df.itertuples(index=False):
        r = compute_aqi({
            "pm25": getattr(row, "pm25"), "pm10": getattr(row, "pm10"),
            "so2": getattr(row, "so2"), "no2": getattr(row, "no2"),
            "co": getattr(row, "co"), "o3": getattr(row, "o3"),
        })
        aqi_list.append(r["aqi"])
        primary_list.append(r["primary_pollutant"])
    df["aqi"] = aqi_list
    df["primary_pollutant"] = primary_list

    # 风向编码 + 时间特征（公共组件，与 01 历史链路同一份实现）
    df = add_cbwd_code(df)
    df = add_time_features(df)
    df["is_snow"] = df["is_snow"].astype(int)
    df["is_rain"] = df["is_rain"].astype(int)

    CTX["t_min"] = df["record_time"].min()
    CTX["t_max"] = df["record_time"].max()
    CTX["d_min"] = str(CTX["t_min"].date())
    log.info("[AQI] 国标 AQI 计算完成，范围 %s~%s，均值 %.1f",
             int(df["aqi"].min()), int(df["aqi"].max()), df["aqi"].mean())
    return df


# ---------------------------------------------------------------- 2. ODS
def write_ods(df):
    eng = create_engine(config.SQLALCHEMY_URL)
    with eng.begin() as conn:
        conn.execute(text(
            "DELETE FROM ods_air_quality WHERE source=:s AND "
            "record_time BETWEEN :a AND :b"),
            {"s": config.RECENT_SOURCE, "a": str(CTX["t_min"]),
             "b": str(CTX["t_max"])})
    ods = pd.DataFrame({
        "city": df["city"], "record_time": df["record_time"],
        "pm25": df["pm25"], "pm10": df["pm10"], "so2": df["so2"],
        "no2": df["no2"], "co": df["co"], "o3": df["o3"],
        "aqi": df["aqi"], "primary_pollutant": df["primary_pollutant"],
        "temp": df["temp"], "dewp": df["dewp"], "pres": df["pres"],
        "iws": df["iws"], "cbwd": df["cbwd"],
        "source": config.RECENT_SOURCE,
    })
    ods["etl_time"] = pd.Timestamp.now()
    ods.to_sql("ods_air_quality", eng, if_exists="append", index=False,
               chunksize=3000)
    log.info("[ODS] 写入 ods_air_quality: %s 行 (source=%s)",
             len(ods), config.RECENT_SOURCE)


# ---------------------------------------------------------------- 3. DWD
def write_dwd(df):
    cols = ["city", "record_time", "pm25", "aqi", "primary_pollutant",
            "pm10", "so2", "no2", "co", "o3",
            "temp", "dewp", "pres", "iws", "cbwd_code",
            "hour", "day", "month", "day_of_week", "is_weekend",
            "season", "year", "hour_sin", "hour_cos", "is_snow", "is_rain"]
    os.makedirs(config.RECENT_DIR, exist_ok=True)
    d = df[cols].copy()
    # 时间戳统一以字符串落盘，避免 Parquet 时区解释歧义（WSL 内 JVM 默认 UTC）
    d["record_time"] = d["record_time"].dt.strftime("%Y-%m-%d %H:%M:%S")
    d.to_parquet(config.RECENT_DWD_PARQUET, index=False)
    log.info("[DWD] 写入 %s: %s 行", config.RECENT_DWD_PARQUET, len(d))


# ---------------------------------------------------------------- 4. 特征
def build_feature():
    df = spark.read.parquet(config.RECENT_DWD_PARQUET)
    # 字符串 -> timestamp（按 Asia/Shanghai 解析，与采集侧一致，无偏移）
    df = df.withColumn(
        "record_time", F.to_timestamp("record_time", "yyyy-MM-dd HH:mm:ss"))
    # 滞后 / 滑动特征由公共组件统一构造（与 02 历史链路同一份实现）
    feature = add_lag_features(df)
    os.makedirs(config.RECENT_DIR, exist_ok=True)
    feature.write.mode("overwrite").parquet(config.RECENT_FEATURE_PARQUET)
    log.info("[FEATURE] 写入 %s: %s 行（已剔除每城前 24 行 NULL）",
             config.RECENT_FEATURE_PARQUET, feature.count())
    return feature


# ---------------------------------------------------------------- 5~6. 建模
MODELS = {
    "LR": lambda: LinearRegression(maxIter=100, regParam=0.1,
                                   labelCol="pm25", featuresCol="features"),
    "RF": lambda: RandomForestRegressor(numTrees=80, maxDepth=10, maxBins=32,
                                        labelCol="pm25",
                                        featuresCol="features", seed=42),
    "GBDT": lambda: GBTRegressor(maxIter=60, maxDepth=5, maxBins=32,
                                 labelCol="pm25", featuresCol="features",
                                 seed=42),
}


def time_split(feature):
    """按时间切分（禁止随机）：前 75% 训练 / 后 25% 测试。"""
    row = feature.agg(F.min("record_time").alias("mn"),
                      F.max("record_time").alias("mx")).collect()[0]
    mn, mx = pd.Timestamp(row["mn"]), pd.Timestamp(row["mx"])
    boundary = mn + pd.Timedelta(
        seconds=(mx - mn).total_seconds() * (1 - config.RECENT_TEST_RATIO))
    train = feature.filter(F.col("record_time") <= F.lit(
        boundary.to_pydatetime()))
    test = feature.filter(F.col("record_time") > F.lit(
        boundary.to_pydatetime()))
    log.info("[SPLIT] 时间范围 %s ~ %s，切分点 %s", mn, mx, boundary)
    log.info("[SPLIT] 训练 %s 行 / 测试 %s 行", train.count(), test.count())
    return train, test


def metrics_of(preds):
    """四指标复用公共组件，与 03 主消融实验口径一致（MAPE 仅统计真实值>0）。"""
    return regression_metrics(preds)


def train_and_select(train, test):
    feats = (config.TIME_FEATURES + config.WEATHER_FEATURES +
             config.LAG_FEATURES)
    rows, best = [], {"r2": -99}
    fitted = {}
    for name, mk in MODELS.items():
        pipe = Pipeline(stages=[VectorAssembler(
            inputCols=feats, outputCol="features"), mk()])
        model = pipe.fit(train)
        fitted[name] = model
        preds = model.transform(test)
        m = metrics_of(preds)
        rmse, mae, r2, mape = m["rmse"], m["mae"], m["r2"], m["mape"]
        log.info("[TRAIN] %-5s RMSE=%.3f MAE=%.3f R²=%.4f MAPE=%.2f%%",
                 name, rmse, mae, r2, mape)
        rows.append({"model_name": f"{name}-近期", "ablation": "recent_30d",
                     "rmse": round(rmse, 4), "mae": round(mae, 4),
                     "r2": round(r2, 4), "mape": round(mape, 4),
                     "params": f"features={len(feats)}, 近期真实数据(time-split)",
                     "is_best": 0})
        if r2 > best["r2"]:
            best = {"r2": r2, "name": name, "model": model, "feats": feats}
    log.info("[TRAIN] 最优模型: %s (R²=%.4f)", best["name"], best["r2"])
    return best, rows, feats, fitted


def persist_model(best, rows, feats, fitted):
    path = save_pipeline_model(
        best["model"],
        os.path.join(config.RECENT_MODELS_DIR, f"{best['name'].lower()}_pm25"))
    log.info("[MODEL] 保存近期模型 -> %s", path)

    execute("DELETE FROM model_info WHERE ablation='recent_30d'")
    executemany(
        "INSERT INTO model_info (model_name, ablation, rmse, mae, r2, mape, "
        "params, is_best) VALUES (:model_name, :ablation, :rmse, :mae, :r2, "
        ":mape, :params, :is_best)", rows)

    # 特征重要性：LinearRegression 无 featureImportances，回退取树模型
    imp_name, imp = None, []
    for name, m in fitted.items():
        imp = feature_importance_rows(m, feats, f"{name}-近期")
        if imp:
            imp_name = name
            break
    if imp:
        execute("DELETE FROM feature_importance WHERE model_name LIKE "
                "'%-近期'")
        executemany("INSERT INTO feature_importance (model_name, "
                    "feature_name, importance) VALUES (:model_name, "
                    ":feature_name, :importance)", imp)
        log.info("[MODEL] 特征重要性写入 %s 条（来源模型 %s）", len(imp), imp_name)
    else:
        log.warning("无树模型特征重要性可写入")


def predict_test_set(model, test):
    preds = model.transform(test).select(
        "city", F.col("record_time").cast("string").alias("record_time"),
        "pm25", "prediction").toPandas()
    preds["target_time"] = preds["record_time"].astype(str)
    preds["pm25_actual"] = preds["pm25"].astype(float).round(2)
    preds["pm25_predicted"] = preds["prediction"].astype(float).round(2)
    preds["error"] = (preds["pm25_predicted"] - preds["pm25_actual"]).round(2)
    execute("DELETE FROM ads_prediction WHERE target_time >= :t",
            {"t": CTX["d_min"]})
    executemany(
        "INSERT INTO ads_prediction (city, target_time, pm25_actual, "
        "pm25_predicted, error) VALUES (:city, :target_time, :pm25_actual, "
        ":pm25_predicted, :error)",
        preds[["city", "target_time", "pm25_actual",
               "pm25_predicted", "error"]].to_dict("records"))
    log.info("[ADS] 写入 ads_prediction: %s 行（近期测试集对比）", len(preds))


def next_hour_forecast(model):
    """为每个城市构造 t+1 特征，做一步预报（ads_forecast.city 为 UNIQUE）。"""
    feat = spark.read.parquet(config.RECENT_FEATURE_PARQUET).toPandas()
    feat = feat.sort_values(["city", "record_time"])
    rows = []
    for city, g in feat.groupby("city", sort=False):
        g = g.sort_values("record_time").reset_index(drop=True)
        last = g.iloc[-1]
        t_next = last["record_time"] + pd.Timedelta(hours=1)
        # t+1 特征行由公共组件构造（与 04 单城预报同一份实现）
        rows.append(build_next_hour_row(
            last, g["pm25"].tail(24).tolist(), t_next, city=city))

    sdf = spark.createDataFrame(rows)
    out = model.transform(sdf).select("city", "prediction").toPandas()
    recs = [{"city": r["city"],
             "target_time": str(next(
                 x["record_time"] for x in rows if x["city"] == r["city"])),
             "pm25_predicted": round(float(r["prediction"]), 2)}
            for r in out.to_dict("records")]
    executemany(
        "INSERT INTO ads_forecast (city, target_time, pm25_predicted) "
        "VALUES (:city, :target_time, :pm25_predicted) "
        "ON DUPLICATE KEY UPDATE target_time=VALUES(target_time), "
        "pm25_predicted=VALUES(pm25_predicted)", recs)
    log.info("[FORECAST] 写入 ads_forecast: %s 城（UPSERT）", len(recs))


# ---------------------------------------------------------------- 7. ADS
def populate_ads():
    feature = spark.read.parquet(config.RECENT_FEATURE_PARQUET)

    hourly = feature.select(
        "city", F.col("record_time").alias("stat_hour"),
        F.col("pm25").alias("pm25_avg"), F.col("pm25").alias("pm25_max"),
        F.col("pm25").alias("pm25_min"), F.col("aqi").alias("aqi_avg"),
        F.col("aqi").alias("aqi_max"), F.col("primary_pollutant"))
    daily = feature.withColumn("stat_date", F.to_date("record_time")) \
        .groupBy("city", "stat_date").agg(
            F.round(F.avg("pm25"), 2).alias("pm25_avg"),
            F.round(F.max("pm25"), 2).alias("pm25_max"),
            F.round(F.avg("aqi"), 1).alias("aqi_avg"),
            F.round(F.max("aqi"), 1).alias("aqi_max"))

    hpdf = hourly.select(
        "city", F.col("stat_hour").cast("string").alias("stat_hour"),
        "pm25_avg", "pm25_max", "pm25_min", "aqi_avg", "aqi_max",
        "primary_pollutant").toPandas()
    hpdf["stat_hour"] = hpdf["stat_hour"].astype(str)
    execute("DELETE FROM dws_air_hourly WHERE stat_hour >= :t",
            {"t": CTX["d_min"]})
    executemany(
        "INSERT INTO dws_air_hourly (city, stat_hour, pm25_avg, pm25_max, "
        "pm25_min, aqi_avg, aqi_max, primary_pollutant) VALUES "
        "(:city, :stat_hour, :pm25_avg, :pm25_max, :pm25_min, :aqi_avg, "
        ":aqi_max, :primary_pollutant)", hpdf.to_dict("records"))
    log.info("[DWS] 写入 dws_air_hourly: %s 行", len(hpdf))

    dpdf = daily.toPandas()
    dpdf["stat_date"] = dpdf["stat_date"].astype(str)
    dpdf["aqi_level"] = dpdf["aqi_avg"].apply(lambda a: aqi_level(a)[0])
    dpdf["is_exceeded"] = (dpdf["aqi_avg"] > 100).astype(int)
    execute("DELETE FROM dws_air_daily WHERE stat_date >= :t",
            {"t": CTX["d_min"]})
    executemany(
        "INSERT INTO dws_air_daily (city, stat_date, pm25_avg, pm25_max, "
        "aqi_avg, aqi_max, aqi_level, is_exceeded) VALUES "
        "(:city, :stat_date, :pm25_avg, :pm25_max, :aqi_avg, :aqi_max, "
        ":aqi_level, :is_exceeded)",
        dpdf[["city", "stat_date", "pm25_avg", "pm25_max", "aqi_avg",
              "aqi_max", "aqi_level", "is_exceeded"]].to_dict("records"))
    log.info("[DWS] 写入 dws_air_daily: %s 行", len(dpdf))

    # ---- ads_pm25_trend（hour + day） ----
    th = hpdf.assign(granularity="hour").assign(stat_time=hpdf["stat_hour"])
    td = dpdf.assign(granularity="day").assign(stat_time=dpdf["stat_date"])
    trend = pd.concat([
        th[["city", "stat_time", "granularity", "pm25_avg", "pm25_max"]],
        td[["city", "stat_time", "granularity", "pm25_avg", "pm25_max"]],
    ], ignore_index=True)
    execute("DELETE FROM ads_pm25_trend WHERE stat_time >= :t "
            "AND granularity IN ('hour', 'day')",
            {"t": CTX["d_min"]})
    executemany(
        "INSERT INTO ads_pm25_trend (city, stat_time, granularity, "
        "pm25_avg, pm25_max) VALUES (:city, :stat_time, :granularity, "
        ":pm25_avg, :pm25_max)", trend.to_dict("records"))
    # 月粒度：按库内整月 day 行重算（不能只用本次 30 天窗口，否则边界月均值偏样）
    m_start = CTX["d_min"][:7] + "-01"
    execute("DELETE FROM ads_pm25_trend WHERE granularity='month' "
            "AND stat_time >= :t", {"t": m_start})
    execute(
        "INSERT INTO ads_pm25_trend "
        "(city, stat_time, granularity, pm25_avg, pm25_max) "
        "SELECT city, "
        "DATE_SUB(DATE(stat_time), INTERVAL (DAYOFMONTH(stat_time) - 1) DAY), "
        "'month', ROUND(AVG(pm25_avg), 2), ROUND(MAX(pm25_max), 2) "
        "FROM ads_pm25_trend "
        "WHERE granularity='day' AND stat_time >= :t "
        "GROUP BY city, DATE_SUB(DATE(stat_time), "
        "INTERVAL (DAYOFMONTH(stat_time) - 1) DAY) "
        "ON DUPLICATE KEY UPDATE pm25_avg=VALUES(pm25_avg), "
        "pm25_max=VALUES(pm25_max)", {"t": m_start})
    log.info("[ADS] 写入 ads_pm25_trend: %s 行（hour+day+month）", len(trend))

    # ---- ads_calendar ----
    dpdf["level"] = dpdf["aqi_avg"].apply(lambda a: aqi_level(a)[0])
    dpdf["color_value"] = dpdf["aqi_avg"].apply(lambda a: aqi_level(a)[1])
    execute("DELETE FROM ads_calendar WHERE stat_date >= :t",
            {"t": CTX["d_min"]})
    executemany(
        "INSERT INTO ads_calendar (city, stat_date, aqi_avg, level, "
        "color_value) VALUES (:city, :stat_date, :aqi_avg, :level, "
        ":color_value)",
        dpdf[["city", "stat_date", "aqi_avg", "level",
              "color_value"]].to_dict("records"))
    log.info("[ADS] 写入 ads_calendar: %s 行", len(dpdf))


def main():
    log.info("=== 05 近期真实数据管线 开始 ===")
    df = etl()
    write_ods(df)
    write_dwd(df)
    feature = build_feature()
    train, test = time_split(feature)
    best, rows, feats, fitted = train_and_select(train, test)
    persist_model(best, rows, feats, fitted)
    predict_test_set(best["model"], test)
    next_hour_forecast(best["model"])
    populate_ads()
    log.info("=== 05 近期真实数据管线 完成 ===")
    spark.stop()


if __name__ == "__main__":
    main()

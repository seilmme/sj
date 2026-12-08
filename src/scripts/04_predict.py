# -*- coding: utf-8 -*-
"""
04_predict.py —— 批量预测与下一小时预报
  - 在 2014 测试集上输出 实际值 vs 预测值 -> ads_prediction（供对比图）
  - 基于最近序列递归构造 t+1 特征，做一步预报 -> ads_forecast（供 /predict/next）
依赖 03_train.py 保存的最优全特征模型。
"""
import sys
import os
import pandas as pd
from pyspark.sql import functions as F
from pyspark.ml import PipelineModel

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.dirname(HERE)  # /data
if DATA not in sys.path:
    sys.path.insert(0, DATA)
from common import config
from common.db import query, execute, executemany
from common.features import build_next_hour_row
from common.logger import get_logger
from common.spark import build_spark

log = get_logger("predict")

spark = build_spark("AirPredict")

FULL = config.TIME_FEATURES + config.WEATHER_FEATURES + config.LAG_FEATURES


def load_best_model():
    row = query("SELECT model_name FROM model_info WHERE is_best=1 LIMIT 1")
    name = row[0]["model_name"] if row else "GBDT"
    sub = name.lower() + "_pm25"
    path = os.path.join(config.MODELS_DIR, sub)
    if not os.path.exists(path):
        # 兜底：任一存在的模型目录
        for cand in ("gbt_pm25", "randomforest_pm25"):
            p = os.path.join(config.MODELS_DIR, cand)
            if os.path.exists(p):
                path, name = p, cand.replace("_pm25", "").capitalize()
                break
    log.info("[LOAD] 最优模型 %s <- %s", name, path)
    return PipelineModel.load(path), name


def predict_test_set(model):
    df = spark.read.parquet(config.FEATURE_PARQUET)
    test = df.filter((F.col("record_time") > config.TRAIN_END) &
                     (F.col("record_time") <= config.TEST_END))
    preds = model.transform(test).select(
        "city", F.col("record_time").cast("string").alias("record_time"),
        "pm25", "prediction").toPandas()
    preds["target_time"] = preds["record_time"].astype(str)
    preds["pm25_actual"] = preds["pm25"].astype(float)
    preds["pm25_predicted"] = preds["prediction"].astype(float).round(2)
    preds["error"] = (preds["pm25_predicted"] - preds["pm25_actual"]).round(2)
    execute("TRUNCATE TABLE ads_prediction")
    executemany(
        "INSERT INTO ads_prediction "
        "(city, target_time, pm25_actual, pm25_predicted, error) "
        "VALUES (:city, :target_time, :pm25_actual, :pm25_predicted, :error)",
        preds[["city", "target_time", "pm25_actual",
               "pm25_predicted", "error"]].to_dict("records"))
    log.info("[ADS] 写入 ads_prediction: %s 行（测试集对比）", len(preds))


def next_hour_forecast(model):
    feat = spark.read.parquet(config.FEATURE_PARQUET).toPandas()
    feat = feat.sort_values("record_time")
    last = feat.iloc[-1]
    t_next = last["record_time"] + pd.Timedelta(hours=1)

    # t+1 特征行由公共组件构造（与 05 近期管线同一份实现，避免两处口径漂移）
    row = build_next_hour_row(last, feat["pm25"].tail(24).tolist(), t_next)
    sdf = spark.createDataFrame([row])
    pred = model.transform(sdf).select("prediction").collect()[0][0]
    # UPSERT 而非 TRUNCATE：ads_forecast 里还有 05 管线写入的全国 340+ 城预报，
    # 重跑本脚本只应更新北京一行，不能抹掉其它城市的近期预报。
    executemany(
        "INSERT INTO ads_forecast (city, target_time, pm25_predicted, created_at) "
        "VALUES (:city, :target_time, :pm25_predicted, NOW()) "
        "ON DUPLICATE KEY UPDATE target_time=VALUES(target_time), "
        "pm25_predicted=VALUES(pm25_predicted), created_at=NOW()",
        [{"city": row["city"], "target_time": str(t_next),
          "pm25_predicted": round(float(pred), 2)}])
    log.info("[FORECAST] %s %s 下一小时预测 PM2.5 = %s",
             row["city"], t_next, round(float(pred), 2))


def main():
    log.info("=== 04 预测 开始 ===")
    model, _ = load_best_model()
    predict_test_set(model)
    next_hour_forecast(model)
    log.info("=== 04 预测 完成 ===")
    spark.stop()


if __name__ == "__main__":
    main()

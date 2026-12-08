# -*- coding: utf-8 -*-
"""
03_train.py —— 模型训练、评估与消融实验（Spark MLlib）
设计文档 §7：
  - 任务：回归预测下一小时 PM2.5
  - 切分：严格按时间（2010-2013 训练 / 2014 测试，禁止随机）
  - 模型：LinearRegression(基线) / RandomForest / GBDT
  - 消融：time_only / time_weather / time_weather_lag 三组对比
  - 指标：RMSE / MAE / R²(主) / MAPE
  - 持久化：模型落盘 + model_info / feature_importance 入库
"""
import sys
import os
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
from common.logger import get_logger
from common.model import (best_row, feature_importance_rows,
                          regression_metrics, save_pipeline_model)
from common.spark import build_spark

log = get_logger("train")

spark = build_spark("AirTrain")

MODELS = {
    "LinearRegression": lambda: LinearRegression(
        maxIter=100, regParam=0.1, labelCol="pm25", featuresCol="features"),
    "RandomForest": lambda: RandomForestRegressor(
        numTrees=100, maxDepth=10, maxBins=32,
        labelCol="pm25", featuresCol="features", seed=42),
    "GBDT": lambda: GBTRegressor(
        maxIter=100, maxDepth=6, stepSize=0.1,
        labelCol="pm25", featuresCol="features", seed=42),
}


def load_split():
    df = spark.read.parquet(config.FEATURE_PARQUET)
    train = df.filter(F.col("record_time") <= config.TRAIN_END)
    test = df.filter((F.col("record_time") > config.TRAIN_END) &
                     (F.col("record_time") <= config.TEST_END))
    log.info("[SPLIT] 训练 %s 行 / 测试 %s 行", train.count(), test.count())
    return train, test


def metrics(preds):
    """四指标计算复用公共组件，口径与 05 近期管线完全一致。"""
    return regression_metrics(preds)


def run_group(features, train, test):
    assembler = VectorAssembler(inputCols=features, outputCol="features")
    rows = []
    best = {"r2": -99, "name": None, "model": None, "feats": features}
    for name, mk in MODELS.items():
        pipeline = Pipeline(stages=[assembler, mk()])
        model = pipeline.fit(train)
        preds = model.transform(test)
        m = metrics(preds)
        rmse, mae, r2, mape = m["rmse"], m["mae"], m["r2"], m["mape"]
        rows.append({
            "model_name": f"{name}",
            "feature_set": "_".join(features) if len(features) <= 3
            else f"{len(features)}feat",
            "rmse": round(rmse, 3), "mae": round(mae, 3),
            "r2": round(r2, 4), "mape": round(mape, 2),
            "params": str(mk().extractParamMap())[:400],
        })
        log.info("  [%-18s] RMSE=%.2f MAE=%.2f R²=%.4f MAPE=%.2f%%",
                 name, rmse, mae, r2, mape)
        if r2 > best["r2"]:
            best = {"r2": r2, "name": name, "model": model, "feats": features}
    return rows, best


def main():
    log.info("=== 03 模型训练 开始 ===")
    train, test = load_split()
    all_rows = []
    for gname, feats in config.ABLATION_GROUPS.items():
        log.info("--- 消融组: %s (%s 特征) ---", gname, len(feats))
        rows, best = run_group(feats, train, test)
        for r in rows:
            r["ablation"] = gname
        all_rows.extend(rows)
        if gname == "time_weather_lag":
            # 保存最优模型（全特征）
            path = save_pipeline_model(
                best["model"],
                os.path.join(config.MODELS_DIR, f"{best['name'].lower()}_pm25"))
            log.info("[MODEL] 已保存 -> %s", path)
            imp = feature_importance_rows(best["model"], feats, best["name"])
            if imp:
                execute("TRUNCATE TABLE feature_importance")
                executemany(
                    "INSERT INTO feature_importance "
                    "(model_name, feature_name, importance) "
                    "VALUES (:model_name, :feature_name, :importance)", imp)
                log.info("[IMPORTANCE] 写入 %s 条", len(imp))

    # 标记最优模型（全局 R² 最高）
    top = best_row(all_rows)
    for r in all_rows:
        r["is_best"] = 1 if r is top else 0
    # 入库 model_info
    execute("TRUNCATE TABLE model_info")
    executemany(
        "INSERT INTO model_info "
        "(model_name, ablation, rmse, mae, r2, mape, params, is_best) "
        "VALUES (:model_name, :ablation, :rmse, :mae, :r2, :mape, "
        ":params, :is_best)", all_rows)
    log.info("[MODEL_INFO] 写入 %s 条，最优: %s (R²=%s)",
             len(all_rows), top["model_name"], top["r2"])
    log.info("=== 03 模型训练 完成 ===")
    spark.stop()


if __name__ == "__main__":
    main()

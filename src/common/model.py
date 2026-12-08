# -*- coding: utf-8 -*-
"""
公共建模组件（设计文档 §3.4 公共支撑层 / §7 模型评估）

03_train 与 05_recent_pipeline 原先各自实现了一遍「四指标 + 模型落盘 +
特征重要性」，且 MAPE 口径一度不一致（03 曾把 pm25=0 的样本按 0% 计入）。
这里统一为一套实现，保证主消融实验与近期管线口径完全相同。

    from common.model import regression_metrics, save_pipeline_model
    m = regression_metrics(preds)          # {'rmse','mae','r2','mape'}
"""
import os
import shutil


def regression_metrics(preds, label_col="pm25", pred_col="prediction"):
    """计算 RMSE / MAE / R² / MAPE(%)。

    MAPE 只统计真实值 > 0 的样本，避免真实值为 0 时被记为 0% 误差而低估指标。
    """
    from pyspark.ml.evaluation import RegressionEvaluator
    from pyspark.sql import functions as F

    ev = RegressionEvaluator(labelCol=label_col, predictionCol=pred_col)
    rmse = ev.evaluate(preds, {ev.metricName: "rmse"})
    mae = ev.evaluate(preds, {ev.metricName: "mae"})
    r2 = ev.evaluate(preds, {ev.metricName: "r2"})
    mape = preds.filter(F.col(label_col) > 0).withColumn(
        "ape", F.abs((F.col(pred_col) - F.col(label_col)) / F.col(label_col))
    ).agg(F.avg("ape")).collect()[0][0]
    return {"rmse": rmse, "mae": mae, "r2": r2,
            "mape": (mape or 0.0) * 100}


def save_pipeline_model(model, path):
    """保存 PipelineModel：先清理同路径旧目录，再落盘（Spark 不允许覆盖写）。"""
    if os.path.exists(path):
        shutil.rmtree(path)
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    model.save(path)
    return path


def feature_importance_rows(model, features, model_name):
    """从树模型取特征重要性；模型不支持（如 LR）时返回 []。"""
    try:
        vec = model.stages[-1].featureImportances
        if vec is None or len(vec) == 0:
            return []
        return [{"model_name": model_name, "feature_name": f,
                 "importance": round(float(vec[i]), 5)}
                for i, f in enumerate(features)]
    except Exception:  # noqa: BLE001 —— 无该属性即视为不支持
        return []


def best_row(rows, key="r2"):
    """按指定指标取最优一行；rows 为空返回 None。"""
    return max(rows, key=lambda r: r.get(key, -1e9)) if rows else None

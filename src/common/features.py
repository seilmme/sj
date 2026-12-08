# -*- coding: utf-8 -*-
"""
公共特征工程（设计文档 §3.4 公共支撑层 / §6.4 特征构造）

把 01_etl / 02_feature / 05_recent_pipeline 之间重复实现的特征逻辑收拢到一处，
保证历史链路与近期链路口径完全一致（同一份滞后窗口定义、同一份季节编码）：

  - CBWD_MAP / add_cbwd_code   风向标签编码
  - add_time_features          pandas 侧时间特征（小时/日/月/星期/季节/周期编码）
  - add_lag_features           Spark 侧滞后 + 滑窗特征（窗口函数）
  - build_next_hour_row        t+1 时刻的特征行（04 与 05 的单步预报共用）
"""
import math

import numpy as np

from common.utils import season_of

# UCI 风向标签 → 编码（cv = 静稳风）
CBWD_MAP = {"NW": 1, "NE": 2, "SE": 3, "cv": 4}

# 滞后/滑动特征的定义（与 config.LAG_FEATURES 对应）
LAG_STEPS = {"pm25_lag_1": 1, "pm25_lag_3": 3,
             "pm25_lag_6": 6, "pm25_lag_24": 24}
ROLL_WINDOWS = {"pm25_roll_mean_3": 3, "pm25_roll_mean_6": 6,
                "pm25_roll_mean_24": 24}


def add_cbwd_code(df, col="cbwd"):
    """风向标签编码，未知/缺失记 0。"""
    df["cbwd_code"] = df[col].map(CBWD_MAP).fillna(0).astype(int)
    return df


def add_time_features(df, time_col="record_time"):
    """在 pandas DataFrame 上派生时间特征（原地修改并返回）。

    产出：hour / day / month / day_of_week(1-7, 周一=1) / is_weekend /
          season / year / hour_sin / hour_cos
    """
    rt = df[time_col]
    df["hour"] = rt.dt.hour
    df["day"] = rt.dt.day
    df["month"] = rt.dt.month
    df["day_of_week"] = rt.dt.dayofweek + 1
    df["is_weekend"] = (df["day_of_week"] >= 6).astype(int)
    df["season"] = df["month"].map(season_of)
    df["year"] = rt.dt.year
    h = df["hour"].astype(float)
    df["hour_sin"] = np.sin(2 * math.pi * h / 24)
    df["hour_cos"] = np.cos(2 * math.pi * h / 24)
    return df


def add_lag_features(sdf, target="pm25", partition_col="city",
                     order_col="record_time", drop_incomplete=True):
    """用 Spark 窗口函数构造滞后与滑动特征。

    滞后：lag_1 / lag_3 / lag_6 / lag_24
    滑动：roll_mean_3 / roll_mean_6 / roll_mean_24 / roll_std_24
    每个城市前 24 行 lag_24 为 NULL，drop_incomplete=True 时直接剔除。
    """
    from pyspark.sql import functions as F
    from pyspark.sql.window import Window

    w = Window.partitionBy(partition_col).orderBy(order_col)
    for name, step in LAG_STEPS.items():
        sdf = sdf.withColumn(name, F.lag(target, step).over(w))
    for name, win in ROLL_WINDOWS.items():
        sdf = sdf.withColumn(name, F.avg(target).over(w.rowsBetween(-(win - 1), 0)))
    sdf = sdf.withColumn(
        "pm25_roll_std_24", F.stddev(target).over(w.rowsBetween(-23, 0)))

    if drop_incomplete:
        sdf = sdf.filter(F.col("pm25_lag_24").isNotNull())
    return sdf


def build_next_hour_row(last, pm25_history, t_next, city=None):
    """构造 t+1 时刻的单条特征行（供 04 / 05 的一步预报使用）。

    参数：
        last          最近一条记录（pandas Series 或 dict，需含 pm25/气象/编码列）
        pm25_history  截至 last 的 pm25 序列（时间升序，末尾即 last，建议 24 条）
        t_next        下一小时时间戳
        city          城市名，缺省取 last["city"]
    """
    history = [float(v) for v in pm25_history]

    def lag_val(k):
        idx = len(history) - 1 - k
        return history[idx] if idx >= 0 else float(last["pm25"])

    def roll_mean(k):
        return float(np.mean([lag_val(i) for i in range(k)]))

    return {
        "city": city if city is not None else last["city"],
        "record_time": t_next,
        "pm25": float(last["pm25"]),      # 占位：滞后特征已由 history 提供
        "hour": t_next.hour, "day": t_next.day, "month": t_next.month,
        "day_of_week": t_next.isoweekday(),
        "is_weekend": int(t_next.isoweekday() >= 6),
        "season": season_of(t_next.month),
        "year": t_next.year,
        "hour_sin": math.sin(2 * math.pi * t_next.hour / 24),
        "hour_cos": math.cos(2 * math.pi * t_next.hour / 24),
        "temp": float(last["temp"]), "dewp": float(last["dewp"]),
        "pres": float(last["pres"]), "iws": float(last["iws"]),
        "cbwd_code": int(last["cbwd_code"]),
        "is_snow": int(last["is_snow"]), "is_rain": int(last["is_rain"]),
        "pm25_lag_1": lag_val(0), "pm25_lag_3": lag_val(2),
        "pm25_lag_6": lag_val(5), "pm25_lag_24": lag_val(23),
        "pm25_roll_mean_3": roll_mean(3),
        "pm25_roll_mean_6": roll_mean(6),
        "pm25_roll_mean_24": roll_mean(24),
        "pm25_roll_std_24": float(np.std([lag_val(i) for i in range(24)])),
    }

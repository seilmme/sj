# -*- coding: utf-8 -*-
"""
08_calendar_3y.py —— 三年日粒度历史 → 污染日历 / 趋势（day + month）

输入（按优先级）：
  1. data/raw/cnemc_history/cnemc_YYYY-MM.csv   ← crawler/cnemc_history.py
     中国环境监测总站全国城市逐日数据（站点实测，直接含 AQI），主数据源
  2. data/raw/daily_history/daily_*.csv         ← crawler/openmeteo_history.py
     Open-Meteo / CAMS 再分析的日均浓度（需本脚本折算 AQI），补充数据源

输出：
  ads_calendar      每城每日 AQI + 等级 + 色值（供污染日历热力图）
  ads_pm25_trend    granularity='day'，并按日行重算 'month'

口径与幂等：
  - 有现成 AQI 的（cnemc）直接采用；没有的（CAMS）按 common/aqi.py 用日均浓度折算。
  - 近 RECENT_DAYS 天的日数据由 05 管线（逐小时聚合）负责，本脚本对这些日期
    只用 INSERT IGNORE 补空缺，**不覆盖** 05 的结果；更早的日期 UPSERT 重算。
  - ads_calendar 原先无唯一键，首次运行会先补 UNIQUE(city, stat_date)。
  - 城市名统一经 common/citymap 归一到 dim_city 口径。

前置：确保 ads_calendar / ads_pm25_trend 已建（init_db.sql）。
注意：02_feature.py 会 TRUNCATE 这两张表，重跑 02 后必须重跑本脚本。

用法：
  python3 scripts/08_calendar_3y.py
  python3 scripts/08_calendar_3y.py --min-hours 20   # 更严格的完整性门槛
"""
import argparse
import glob
import os
import sys
from datetime import date, timedelta

import numpy as np
import pandas as pd
from sqlalchemy import text

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.dirname(HERE)
if DATA not in sys.path:
    sys.path.insert(0, DATA)

from common import citymap, config
from common.aqi import compute_aqi
from common.db import executemany, get_engine, query
from common.logger import get_logger

log = get_logger("recent")

POLLUTANT_COLS = {"pm25": "pm25_mean", "pm10": "pm10_mean", "so2": "so2_mean",
                  "no2": "no2_mean", "co": "co_mean", "o3": "o3_mean"}

# 数据源优先级：数值越小越可信
SOURCES = (
    (config.CNEMC_HISTORY_DIR, "cnemc_*.csv", 0),   # 站点实测 + 现成 AQI
    (config.DAILY_HISTORY_DIR, "daily_*.csv", 1),   # CAMS 再分析日均浓度
)


# ---------------------------------------------------------------- 索引
def ensure_unique_index():
    """ads_calendar 补 UNIQUE(city, stat_date)，否则无法 UPSERT。

    MySQL 不支持 ADD UNIQUE KEY IF NOT EXISTS，这里查 information_schema 后判断。
    """
    has = query(
        "SELECT COUNT(*) c FROM information_schema.statistics "
        "WHERE table_schema=DATABASE() AND table_name='ads_calendar' "
        "AND index_name='uk_city_date'")
    if has and has[0]["c"]:
        return False
    dup = query("SELECT COUNT(*) c FROM (SELECT city, stat_date FROM "
                "ads_calendar GROUP BY city, stat_date HAVING COUNT(*)>1) t")
    if dup and dup[0]["c"]:
        log.warning("[IDX] ads_calendar 存在 %s 组重复 (city,stat_date)，先清理",
                    dup[0]["c"])
        with get_engine().begin() as conn:
            conn.execute(text(
                "DELETE a FROM ads_calendar a JOIN ads_calendar b "
                "ON a.city=b.city AND a.stat_date=b.stat_date AND a.id<b.id"))
    with get_engine().begin() as conn:
        conn.execute(text("ALTER TABLE ads_calendar "
                          "ADD UNIQUE KEY uk_city_date (city, stat_date)"))
    log.info("[IDX] ads_calendar 已补 UNIQUE(city, stat_date)")
    return True


# ---------------------------------------------------------------- 读取
def load_parts():
    """读取两个数据源的月度/时间分片，按 (city, stat_date) 取优先级最高的那条。"""
    frames = []
    for folder, pattern, prio in SOURCES:
        files = sorted(glob.glob(os.path.join(folder, pattern)))
        if not files:
            log.info("[READ] %s 无分片（%s）", os.path.basename(folder), pattern)
            continue
        n = 0
        for f in files:
            try:
                d = pd.read_csv(f)
            except Exception as e:  # noqa: BLE001
                log.warning("[READ] 跳过损坏分片 %s: %s", os.path.basename(f), e)
                continue
            if d.empty:
                continue
            d["_prio"] = prio
            frames.append(d)
            n += len(d)
        log.info("[READ] %s: %s 个分片 / %s 行", os.path.basename(folder),
                 len(files), n)
    if not frames:
        raise FileNotFoundError(
            "两个数据目录都没有分片，请先运行 crawler/cnemc_history.py")

    df = pd.concat(frames, ignore_index=True)
    if "aqi" not in df.columns:
        df["aqi"] = np.nan

    # 城市名归一到 dim_city 口径（cnemc 用「伊犁哈萨克州」，维表可能写「伊犁」）
    raw_n = df["city"].nunique()
    df["city"] = df["city"].astype(str).str.strip().map(citymap.to_analysis)
    log.info("[READ] 城市名归一：%s -> %s 个", raw_n, df["city"].nunique())

    # 同一 (city, date) 多来源时保留优先级最高的
    before = len(df)
    df = df.sort_values(["_prio", "city", "stat_date"]).drop_duplicates(
        subset=["city", "stat_date"], keep="first")
    log.info("[READ] 合计 %s 行（去重 -%s）", len(df), before - len(df))
    return df


def fill_province(df):
    """从 dim_city 回填省名（前端按省分组需要）。"""
    if "province" in df.columns and df["province"].notna().any():
        pass
    m = {r["city"]: r["province"] for r in query(
        "SELECT city, province FROM dim_city")}
    if not m:
        df["province"] = None
        return df
    df["province"] = df["city"].map(m)
    miss = df["province"].isna()
    if miss.any():
        log.info("[PROV] %s 行城市未在 dim_city 中（省份留空）", int(miss.sum()))
    return df


# ---------------------------------------------------------------- AQI
def resolve_aqi(df, min_hours):
    """补齐 AQI：已有直采 AQI 的保留，其余用日均浓度按国标折算。"""
    if min_hours:
        bad = (pd.to_numeric(df["hours"], errors="coerce") < min_hours).sum()
        if bad:
            log.info("[AQI] 丢弃有效小时数 < %s 的残缺日 %s 行", min_hours, bad)
        df = df[pd.to_numeric(df["hours"], errors="coerce") >= min_hours].copy()

    df["aqi"] = pd.to_numeric(df.get("aqi"), errors="coerce")
    for c in POLLUTANT_COLS.values():
        if c in df.columns:
            df[c] = pd.to_numeric(df[c], errors="coerce")
        else:
            df[c] = np.nan

    need = df["aqi"].isna()
    log.info("[AQI] 直采 AQI %s 行 / 需折算 %s 行", int((~need).sum()),
             int(need.sum()))
    if need.any():
        sub = df[need & df["pm25_mean"].notna()]
        vals = []
        for row in sub.itertuples(index=False):
            vals.append(compute_aqi(
                {k: getattr(row, v) for k, v in POLLUTANT_COLS.items()})["aqi"])
        df.loc[sub.index, "aqi"] = vals

    df = df.dropna(subset=["aqi"])
    df["aqi"] = df["aqi"].astype(float).round().astype(int)
    df["stat_date"] = df["stat_date"].astype(str).str[:10]
    log.info("[AQI] 有效 %s 行 / %s 城 / %s ~ %s，均值 %.1f",
             len(df), df["city"].nunique(), df["stat_date"].min(),
             df["stat_date"].max(), df["aqi"].mean())
    return df


# ---------------------------------------------------------------- 写入
def split_recent(df):
    """把数据切成「历史区」与「近期区」：近期区由 05 管线负责，本脚本不覆盖。"""
    recent_start = (date.today() - timedelta(days=config.RECENT_DAYS - 1))
    border = recent_start.isoformat()
    old = df[df["stat_date"] < border]
    new = df[df["stat_date"] >= border]
    log.info("[SPLIT] 历史区 %s 行（< %s，UPSERT）/ 近期区 %s 行（INSERT IGNORE）",
             len(old), border, len(new))
    return old, new


def write_calendar(old, new):
    from common.aqi import aqi_level
    cols = ["city", "stat_date", "aqi_avg", "level", "color_value"]

    def _recs(d):
        levels = [aqi_level(int(v)) for v in d["aqi"]]
        return pd.DataFrame({
            "city": d["city"].values, "stat_date": d["stat_date"].values,
            "aqi_avg": d["aqi"].values,
            "level": [x[0] for x in levels],
            "color_value": [x[1] for x in levels],
        })[cols].to_dict("records")

    sql_up = ("INSERT INTO ads_calendar (city, stat_date, aqi_avg, level, "
              "color_value) VALUES (:city, :stat_date, :aqi_avg, :level, "
              ":color_value) ON DUPLICATE KEY UPDATE aqi_avg=VALUES(aqi_avg), "
              "level=VALUES(level), color_value=VALUES(color_value)")
    sql_ig = ("INSERT IGNORE INTO ads_calendar (city, stat_date, aqi_avg, "
              "level, color_value) VALUES (:city, :stat_date, :aqi_avg, "
              ":level, :color_value)")
    n1 = executemany(sql_up, _recs(old), chunk=5000) if len(old) else 0
    n2 = executemany(sql_ig, _recs(new), chunk=5000) if len(new) else 0
    log.info("[ADS] ads_calendar 写入 历史 %s 行 / 近期补空 %s 行", n1, n2)


def write_trend_day(old, new):
    def _recs(d):
        pm_mean = pd.to_numeric(d.get("pm25_mean"), errors="coerce")
        pm_max = pd.to_numeric(d.get("pm25_max"), errors="coerce")
        return pd.DataFrame({
            "city": d["city"].values, "stat_time": d["stat_date"].values,
            "pm25_avg": pm_mean.round(2).values,
            "pm25_max": pm_max.round(2).values,
        }).to_dict("records")

    sql_up = ("INSERT INTO ads_pm25_trend (city, stat_time, granularity, "
              "pm25_avg, pm25_max) VALUES (:city, :stat_time, 'day', "
              ":pm25_avg, :pm25_max) ON DUPLICATE KEY UPDATE "
              "pm25_avg=VALUES(pm25_avg), pm25_max=VALUES(pm25_max)")
    sql_ig = ("INSERT IGNORE INTO ads_pm25_trend (city, stat_time, "
              "granularity, pm25_avg, pm25_max) VALUES (:city, :stat_time, "
              "'day', :pm25_avg, :pm25_max)")
    n1 = executemany(sql_up, _recs(old), chunk=5000) if len(old) else 0
    n2 = executemany(sql_ig, _recs(new), chunk=5000) if len(new) else 0
    log.info("[ADS] ads_pm25_trend(day) 写入 历史 %s 行 / 近期补空 %s 行", n1, n2)


def rebuild_month():
    """按 day 行重算月粒度（只重算 CAMS 可用期，避免扰动 UCI 北京历史）。"""
    start = "2022-08-01"
    from common.db import execute
    execute("DELETE FROM ads_pm25_trend WHERE granularity='month' "
            "AND stat_time >= :t", {"t": start})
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
        "pm25_max=VALUES(pm25_max)", {"t": start})
    n = query("SELECT COUNT(*) c FROM ads_pm25_trend "
              "WHERE granularity='month' AND stat_time >= :t", {"t": start})
    log.info("[ADS] ads_pm25_trend(month) 重算 %s 行（>= %s）",
             n[0]["c"] if n else 0, start)


def report():
    cal = query("SELECT COUNT(*) n, COUNT(DISTINCT city) c, "
                "MIN(stat_date) mn, MAX(stat_date) mx FROM ads_calendar")
    y = query("SELECT YEAR(stat_date) y, COUNT(*) n, COUNT(DISTINCT city) c "
              "FROM ads_calendar GROUP BY y ORDER BY y")
    r = cal[0] if cal else {}
    log.info("[VERIFY] ads_calendar: %s 行 / %s 城 / %s ~ %s",
             r.get("n"), r.get("c"), r.get("mn"), r.get("mx"))
    for row in (y or []):
        log.info("[VERIFY]   %s 年: %s 行 / %s 城", row["y"], row["n"], row["c"])


def main(min_hours=20):
    log.info("=== 08 三年日粒度历史 -> 污染日历 开始 ===")
    ensure_unique_index()
    df = load_parts()
    df = fill_province(df)
    df = resolve_aqi(df, min_hours)
    old, new = split_recent(df)
    write_calendar(old, new)
    write_trend_day(old, new)
    rebuild_month()
    report()
    log.info("=== 08 完成 ===")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-hours", type=int, default=20,
                    help="日均有效小时数门槛，低于该值的日期丢弃（默认 20）")
    args = ap.parse_args()
    main(args.min_hours)

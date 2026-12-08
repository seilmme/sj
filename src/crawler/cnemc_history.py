# -*- coding: utf-8 -*-
"""
三年日粒度历史回填（主数据源）—— 为「污染日历」提供近三年数据

数据源：quotsoft.net 中国空气质量历史数据
        https://quotsoft.net/air/data/china_cities_YYYYMMDD.csv（一天一个文件）
        该站点转发中国环境监测总站「全国城市空气质量实时发布平台」数据，
        2014-05-13 起提供，**覆盖 375 个城市**，且直接给出 AQI ——
        与实时页（cnemc）同源，比 CAMS 再分析更适合本系统的中国 AQI 口径。

文件格式（宽表，行=小时×数据类型）：
    date,hour,type,北京,天津,石家庄,...
    20251120,1,AQI,62,55,...
    type 取值：AQI / PM2.5 / PM2.5_24h / PM10 / ... / CO_24h

聚合口径（每城每日）：
    aqi       = 当小时 AQI 的日均值（与 dws_air_daily.aqi_avg 口径一致）
    pm25_mean = PM2.5 小时值日均
    pm25_max  = PM2.5 小时值日最大
    hours     = 有效 AQI 小时数（用于剔除残缺日）

输出：data/raw/cnemc_history/cnemc_YYYY-MM.csv（**按月分片，已存在即跳过**）
      字段：city, province, stat_date, aqi, pm25_mean, pm25_max, hours, source

用法：
  python3 crawler/cnemc_history.py                  # 默认近 1095 天
  python3 crawler/cnemc_history.py --days 60        # 只回填 60 天
  python3 crawler/cnemc_history.py --month 2025-06  # 只补某一个月
断点续跑：中断后重新执行会跳过已存在的月份分片。
"""
import argparse
import datetime as dt
import io
import os
import sys
import time
import urllib.error
import urllib.request

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.dirname(HERE)
if DATA not in sys.path:
    sys.path.insert(0, DATA)

from common import config  # noqa: E402
from common.logger import get_logger  # noqa: E402

log = get_logger("crawler")

BASE = "https://quotsoft.net/air/data/china_cities_%s.csv"
UA = "Mozilla/5.0 (compatible; air-quality-course-project/1.0)"
TIMEOUT = 45
RETRY = 5
# 对方是个人站点，且前置 nginx 有频率限制：并发过高会直接返回 429。
# 这里改为「串行 + 固定间隔 + 429 长退避」，稳定优先于速度。
DELAY = 3.6


def fetch_day(day):
    """下载并解析某一天的全国城市数据，返回按城市聚合的 DataFrame。"""
    url = BASE % day.strftime("%Y%m%d")
    last_err = None
    for attempt in range(RETRY):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                raw = r.read()
            if not raw or len(raw) < 500:
                raise ValueError(f"响应过短（{len(raw)} 字节）")
            time.sleep(DELAY)
            return parse_day(raw, day)
        except urllib.error.HTTPError as e:
            last_err = e
            # 429/503 是限流：退避更久，避免把站点打挂
            wait = 10 * (attempt + 1) if e.code in (429, 503) else 1.5 * (attempt + 1)
            time.sleep(wait)
        except Exception as e:  # noqa: BLE001
            last_err = e
            time.sleep(1.5 * (attempt + 1))
    log.warning("[跳过] %s 下载失败: %s", day, last_err)
    return None


def parse_day(raw, day):
    """宽表 -> 每城一行（AQI 日均、PM2.5 日均/日最大、有效小时数）。"""
    df = pd.read_csv(io.BytesIO(raw), dtype=str, encoding="utf-8-sig")
    if df.empty or "type" not in df.columns:
        raise ValueError("文件格式异常")

    def wide(type_name):
        sub = df[df["type"].astype(str).str.upper() == type_name]
        if sub.empty:
            return None
        # 去掉 date/hour/type 三列，其余每个城市一列
        drop = [c for c in ("date", "hour", "type") if c in sub.columns]
        return sub.drop(columns=drop).apply(pd.to_numeric, errors="coerce")

    aqi = wide("AQI")
    if aqi is None:
        raise ValueError("缺少 AQI 数据")
    pm = wide("PM2.5")

    out = pd.DataFrame({
        "city": aqi.columns.astype(str),
        "aqi": aqi.mean(axis=0, skipna=True).round(1).values,
        "hours": aqi.notna().sum(axis=0).values,
    })
    if pm is not None:
        pm.columns = aqi.columns          # 列顺序一致，直接对齐
        out["pm25_mean"] = pm.mean(axis=0, skipna=True).round(2).values
        out["pm25_max"] = pm.max(axis=0, skipna=True).round(2).values
    else:
        out["pm25_mean"] = None
        out["pm25_max"] = None
    out["stat_date"] = day.isoformat()
    out["source"] = "cnemc-history"
    # 城市行为空的行（表头多余列）直接丢弃
    out = out[out["city"].str.strip().ne("") & out["aqi"].notna()]
    return out


def month_span(year, month):
    first = dt.date(year, month, 1)
    nxt = dt.date(year + (month == 12), month % 12 + 1, 1)
    return first, nxt - dt.timedelta(days=1)


def part_file(year, month):
    return os.path.join(config.CNEMC_HISTORY_DIR, f"cnemc_{year}-{month:02d}.csv")


def pull_month(year, month, workers=3, today=None):
    """下载某月全部日期并写成分片；分片已存在则跳过。"""
    path = part_file(year, month)
    if os.path.exists(path) and os.path.getsize(path) > 200:
        return ("skip", len(pd.read_csv(path)))

    a, b = month_span(year, month)
    if today:
        b = min(b, today)
    if a > b:
        return ("skip-empty", 0)
    days = [a + dt.timedelta(days=i) for i in range((b - a).days + 1)]

    frames, missing = [], 0
    # 串行下载：站点有频率限制，并发会 429；单月 30 天串行约 20~40 秒
    for i, d in enumerate(days, 1):
        res = fetch_day(d)
        if res is None or res.empty:
            missing += 1
            continue
        frames.append(res)
        if i % 10 == 0:
            log.info("  ... %s-%02d 已下载 %s/%s 天", year, month, i, len(days))
    if not frames:
        return ("fail", 0)

    df = pd.concat(frames, ignore_index=True)
    # 省名留空，由 08 脚本按 dim_city 回填
    df["province"] = None
    df = df.sort_values(["stat_date", "city"])
    os.makedirs(config.CNEMC_HISTORY_DIR, exist_ok=True)
    df.to_csv(path, index=False, encoding="utf-8-sig")
    if missing:
        log.warning("[部分] %s-%02d 缺 %s 天（站点当日未发布/服务器故障）",
                    year, month, missing)
    return ("ok", len(df))


def main(days=None, workers=None, only_month=None, end=None):
    days = days or config.CNEMC_HISTORY_DAYS
    workers = workers or config.CNEMC_HISTORY_WORKERS
    today = end or (dt.date.today() - dt.timedelta(days=1))

    if only_month:
        y, m = (int(x) for x in only_month.split("-"))
        res = pull_month(y, m, workers, today)
        log.info("[单月] %s -> %s %s 行", only_month, res[0], res[1])
        return

    start = today - dt.timedelta(days=days - 1)
    log.info("=== 三年日粒度历史（cnemc 站点实测）===")
    log.info("窗口 %s ~ %s（%s 天）", start, today, days)

    months = []
    y, m = start.year, start.month
    while (y, m) <= (today.year, today.month):
        months.append((y, m))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    # 由近及远：污染日历默认展示最新年份，先补最近的月份，让页面尽早可用
    months.reverse()
    log.info("共 %s 个月分片（由近及远），串行下载", len(months))

    total = ok = skip = fail = 0
    for (y, m) in months:
        status, n = pull_month(y, m, workers, today)
        total += n
        if status == "ok":
            ok += 1
            log.info("[%s-%02d] 写入 %s 行", y, m, n)
        elif status == "skip":
            skip += 1
        else:
            fail += 1
            log.warning("[%s-%02d] 失败（可重跑续传）", y, m)
    log.info("[OK] 新增 %s 月 / 跳过 %s 月 / 失败 %s 月，累计 %s 行",
             ok, skip, fail, total)
    log.info("下一步：python3 scripts/08_calendar_3y.py")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=None)
    ap.add_argument("--workers", type=int, default=None)
    ap.add_argument("--month", type=str, default=None, help="只补某月，如 2025-06")
    ap.add_argument("--end", type=str, default=None, help="结束日 YYYY-MM-DD")
    args = ap.parse_args()
    main(args.days, args.workers, args.month,
         dt.date.fromisoformat(args.end) if args.end else None)

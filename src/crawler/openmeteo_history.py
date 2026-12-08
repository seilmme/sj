# -*- coding: utf-8 -*-
"""
三年日粒度历史回填 —— 为「污染日历」提供近三年数据

背景：污染日历原先只有近期 30 天（ads_calendar 由 05 管线写入）+ UCI 北京
      2010-2014，用户希望日历能覆盖「到现在为止的三年」。

难点：Open-Meteo 空气质量接口**只提供逐小时数据**（无 daily 聚合参数），
      直接拉 341 城 × 3 年 × 24 小时 = 2600 万行不现实。
方案：请求时按「时间分片」拉取逐小时数据，**在内存里按天聚合**后落盘，
      只保留日粒度指标（日均浓度 + PM2.5 日最大），数据量降到 37 万行。

数据源：https://air-quality-api.open-meteo.com/v1/air-quality
        （CAMS 全球大气成分，全球域自 2022-08 起可用 → 最长可回填约 3.3 年）

输出：data/raw/daily_history/<start>_<end>.csv（每片一个文件，**已存在即跳过**）
      字段：city, province, stat_date, pm25_mean, pm25_max, pm10_mean,
            pm10_max, so2_mean, no2_mean, co_mean, o3_mean, hours
      注意：本脚本只落「原始日均浓度」，AQI 由 scripts/08_calendar_3y.py 统一计算
            （AQI 口径只保留 common/aqi.py 一处实现）。

用法：
  python3 crawler/openmeteo_history.py                 # 默认近 1095 天，全国 341 城
  python3 crawler/openmeteo_history.py --days 90       # 只回填 90 天（快速验证）
  python3 crawler/openmeteo_history.py --workers 3     # 并发批次数
断点续跑：中断后重新执行会跳过已存在的分片文件。
"""
import argparse
import datetime as dt
import os
import sys
import time

import pandas as pd
import requests

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.dirname(HERE)  # /data
if DATA not in sys.path:
    sys.path.insert(0, DATA)

# 复用近期采集器：IPv4 强制解析补丁（WSL 下 open-meteo.com 仅解析到 IPv6，
# 直连会 TLS 握手超时，勿删）+ 接口地址/超时常量
from crawler import openmeteo_collector as omc  # noqa: E402
from common import config  # noqa: E402
from common.logger import get_logger  # noqa: E402

log = get_logger("crawler")

HOURLY_VARS = ["pm2_5", "pm10", "sulphur_dioxide", "nitrogen_dioxide",
               "carbon_monoxide", "ozone"]

# 免费额度按「城市数 × 天数 × 变量数」加权计费，超出后返回 429
# "Hourly API request limit exceeded"，需等到下一个整点恢复。
# 因此这里串行请求，遇 429 就睡到下一个整点再续，避免白耗重试。
_SESSION = requests.Session()
_SESSION.headers.update({"User-Agent": "Mozilla/5.0 (air-quality-course-project)"})


class QuotaExceeded(Exception):
    """触发 Open-Meteo 小时级调用配额。"""


def sleep_to_next_hour():
    """睡到下一个整点后 40 秒（留出配额刷新余量）。"""
    now = dt.datetime.now()
    nxt = (now.replace(minute=0, second=0, microsecond=0)
           + dt.timedelta(hours=1, seconds=40))
    secs = (nxt - now).total_seconds()
    log.warning("[QUOTA] 已触发免费额度上限，暂停 %.0f 分钟到 %s 后继续",
                secs / 60, nxt.strftime("%H:%M"))
    time.sleep(secs)


def day_chunks(start, end, chunk_days):
    """把 [start, end] 切成若干 (a, b) 闭区间。"""
    cur = start
    while cur <= end:
        stop = min(cur + dt.timedelta(days=chunk_days - 1), end)
        yield cur, stop
        cur = stop + dt.timedelta(days=1)


def part_path(a, b, bi):
    """分片文件名必须带批次号，否则同一时间片的不同城市批次会互相覆盖。"""
    return os.path.join(config.DAILY_HISTORY_DIR,
                        f"daily_{a.isoformat()}_{b.isoformat()}"
                        f"_b{bi:02d}.csv")


def fetch_daily(cities, a, b):
    """拉一批城市 [a,b] 的逐小时数据并在内存里按天聚合，返回 DataFrame。"""
    lats = ",".join(str(c[2]) for c in cities)
    lons = ",".join(str(c[3]) for c in cities)
    params = {
        "latitude": lats, "longitude": lons,
        "hourly": ",".join(HOURLY_VARS),
        "start_date": a.isoformat(), "end_date": b.isoformat(),
        "timezone": "Asia/Shanghai",
    }
    r = _SESSION.get(omc.AQ_URL, params=params,
                     timeout=(omc.CONNECT_TIMEOUT, omc.READ_TIMEOUT))
    if r.status_code == 429:
        raise QuotaExceeded(r.text[:120])
    r.raise_for_status()
    js = r.json()
    if isinstance(js, dict):
        js = [js]

    frames = []
    for (name, prov, _, _), item in zip(cities, js):
        h = item.get("hourly") or {}
        times = h.get("time") or []
        if not times:
            log.warning("  [空] %s %s~%s 无返回数据", name, a, b)
            continue
        # 日期直接由 ISO 字符串前 10 位截取，避免 26 万次 datetime 转换
        days = pd.Series([t[:10] for t in times], name="stat_date")
        src = {
            "pm25_mean": ("pm2_5", "mean"), "pm25_max": ("pm2_5", "max"),
            "pm10_mean": ("pm10", "mean"), "pm10_max": ("pm10", "max"),
            "so2_mean": ("sulphur_dioxide", "mean"),
            "no2_mean": ("nitrogen_dioxide", "mean"),
            "co_mean": ("carbon_monoxide", "mean"),
            "o3_mean": ("ozone", "mean"),
        }
        out = pd.DataFrame({"stat_date": sorted(set(days))})
        for col, (key, how) in src.items():
            s = pd.to_numeric(pd.Series(h.get(key) or []), errors="coerce")
            agg = s.groupby(days.values).agg(how)
            out[col] = out["stat_date"].map(agg).astype(float)
        # CO 单位 μg/m³ -> mg/m³（与 UCI 数据集、国标限值表口径一致）
        out["co_mean"] = (out["co_mean"] / 1000.0).round(4)
        for c in ("pm25_mean", "pm25_max", "pm10_mean", "pm10_max",
                  "so2_mean", "no2_mean", "o3_mean"):
            out[c] = out[c].round(2)
        # 有效小时数（用于识别残缺日，<20 小时的日不做日历展示）
        out["hours"] = days.value_counts().reindex(
            out["stat_date"]).fillna(0).astype(int).values
        out["city"] = name
        out["province"] = prov
        frames.append(out)
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def main(days=None, batch=None, chunk_days=None, workers=1, max_requests=None):
    days = days or config.HISTORY_DAYS
    batch = batch or config.HISTORY_BATCH
    chunk_days = chunk_days or config.HISTORY_CHUNK_DAYS
    cities = config.RECENT_CITIES

    end = dt.date.today() - dt.timedelta(days=1)   # 当日不完整，取到昨天
    start = end - dt.timedelta(days=days - 1)
    os.makedirs(config.DAILY_HISTORY_DIR, exist_ok=True)

    chunks = list(day_chunks(start, end, chunk_days))
    # 由近及远：污染日历默认看最新年份，先把最近的时间片补齐，页面尽早可用
    chunks.reverse()
    batches = [cities[i:i + batch] for i in range(0, len(cities), batch)]
    todo = [(a, b, bi, bt) for (a, b) in chunks
            for bi, bt in enumerate(batches)]
    log.info("=== 三年日粒度历史回填（CAMS 备用源）===")
    log.info("窗口 %s ~ %s（%s 天，%s 个时间分片，由近及远）",
             start, end, days, len(chunks))
    log.info("城市 %s 个 / 每批 %s 城 -> %s 个批次；共 %s 个请求",
             len(cities), batch, len(batches), len(todo))

    done = skipped = failed = 0
    total = len(todo)
    for k, (a, b, bi, bt) in enumerate(todo, 1):
        p = part_path(a, b, bi)
        if os.path.exists(p) and os.path.getsize(p) > 64:
            skipped += 1
            continue
        if max_requests is not None and done >= max_requests:
            log.info("[LIMIT] 已达本次请求上限 %s，停止（可重跑续传）", max_requests)
            break
        df = None
        while df is None:
            try:
                df = fetch_daily(bt, a, b)
            except QuotaExceeded:
                sleep_to_next_hour()     # 配额恢复后重试同一请求
            except Exception as e:  # noqa: BLE001
                failed += 1
                log.warning("[%s/%s] %s~%s 批次 %s 失败: %s", k, total,
                            a, b, bi, e)
                df = pd.DataFrame()
                break
        if df is None or df.empty:
            if df is not None:
                failed += 1
                log.warning("[%s/%s] %s~%s 批次 %s 无数据", k, total, a, b, bi)
            continue
        df.to_csv(p, index=False, encoding="utf-8-sig")
        done += 1
        log.info("[%s/%s] %s~%s 批次 %s -> %s 行", k, total, a, b, bi, len(df))

    files = [f for f in os.listdir(config.DAILY_HISTORY_DIR)
             if f.endswith(".csv")]
    log.info("[OK] 本次写入 %s 个 / 跳过 %s / 失败 %s，目录共 %s 个文件",
             done, skipped, failed, len(files))
    if len(files) < total:
        log.info("仍有分片未完成，重复执行本脚本即可续传（已存在的自动跳过）")
    return done, skipped, failed


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=None)
    ap.add_argument("--batch", type=int, default=None)
    ap.add_argument("--chunk-days", type=int, default=None)
    ap.add_argument("--workers", type=int, default=1, help="已改为串行，保留兼容")
    ap.add_argument("--max-requests", type=int, default=None,
                    help="本次最多请求多少个分片（配合小时配额分批跑）")
    args = ap.parse_args()
    main(args.days, args.batch, args.chunk_days, args.workers,
         args.max_requests)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=None)
    ap.add_argument("--batch", type=int, default=None)
    ap.add_argument("--chunk-days", type=int, default=None)
    ap.add_argument("--workers", type=int, default=3)
    args = ap.parse_args()
    main(args.days, args.batch, args.chunk_days, args.workers)

# -*- coding: utf-8 -*-
"""
scheduler.py —— APScheduler 定时任务（设计文档 §8.1.3）

三个后台作业：
  1. realtime_collect   —— 每 COLLECT_INTERVAL_MIN 分钟，抓全国实时 AQI（cnemc）
  2. forecast_refresh   —— 每 FORECAST_REFRESH_HOURS 小时，拉未来 5 天 CAMS 预报
  3. daily_brief        —— 每天 BRIEF_HOUR 点，生成「空气质量日报」公告
另有两个「数据补齐」作业（低优先级，只为把污染日历填到三年）：
  4. history_backfill   —— 每小时补最多 20 个历史分片（Open-Meteo 免费额度按小时重置）
  5. calendar_rebuild   —— 每天 03:30 把已下载的分片重新灌入 ads_calendar
"""
import sys
import os
import importlib.util
from datetime import datetime

from apscheduler.schedulers.background import BackgroundScheduler

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.dirname(HERE)   # /data，web/config.py 需要能 import common
for _p in (HERE, DATA):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import config
from realtime_collector import collect
from common import daily_brief
from common.logger import get_logger

log = get_logger("scheduler")

_scheduler = None

# 每次定时回填最多请求多少个分片。
# Open-Meteo 免费额度按「城市×天数×变量」加权，每小时大约放行 20~27 个
# 20 城 × 180 天的请求，取 20 留出余量给实时采集与预报任务。
BACKFILL_BATCH = 20


# ---------------- 作业包装：任何异常都不能让调度线程挂掉 ----------------
def _job_collect():
    try:
        collect()
    except Exception as e:  # noqa: BLE001
        log.exception("[SCHED] 实时采集失败: %s", e)


def _job_forecast():
    try:
        from crawler import aqi_forecast_daily
        aqi_forecast_daily.refresh(stale_hours=config.FORECAST_REFRESH_HOURS)
    except Exception as e:  # noqa: BLE001
        log.exception("[SCHED] 预报刷新失败: %s", e)


def _job_brief():
    try:
        daily_brief.generate(force=True)
        daily_brief.cleanup()
    except Exception as e:  # noqa: BLE001
        log.exception("[SCHED] 空气质量日报生成失败: %s", e)


def _job_backfill():
    """每小时补一批历史分片，把污染日历向三年目标推进。"""
    try:
        from crawler import openmeteo_history
        done, skipped, failed = openmeteo_history.main(
            max_requests=BACKFILL_BATCH, workers=1)
        log.info("[SCHED] 历史回填：本次 %s 片 / 跳过 %s / 失败 %s",
                 done, skipped, failed)
    except Exception as e:  # noqa: BLE001
        log.exception("[SCHED] 历史回填失败: %s", e)


def _load_script(name, filename):
    """按文件路径加载 scripts/ 下以数字开头的脚本（不能直接 import）。"""
    path = os.path.join(DATA, "scripts", filename)
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _job_calendar_rebuild():
    """把已下载的历史分片重新灌入 ads_calendar / ads_pm25_trend。"""
    try:
        mod = _load_script("cal3y", "08_calendar_3y.py")
        mod.main()
    except Exception as e:  # noqa: BLE001
        log.exception("[SCHED] 日历重算失败: %s", e)


def start_scheduler():
    global _scheduler
    if _scheduler is not None:
        return _scheduler
    _scheduler = BackgroundScheduler()

    # 启动即执行一次（next_run_time=now 交给调度器在后台线程跑，避免阻塞 Flask 启动），
    # 之后按周期触发。
    # 注意：不能写 next_run_time=None —— APScheduler 3.x 会把该作业视为「暂停」，
    # 定时任务将永不触发（此前版本即因此只采集了启动时的一次）。
    _scheduler.add_job(_job_collect, "interval",
                       minutes=config.COLLECT_INTERVAL_MIN,
                       id="realtime_collect",
                       next_run_time=datetime.now(),
                       max_instances=1,
                       coalesce=True)

    # 未来 5 天预报：每 6 小时一次，启动时先补一次（表为空则必然拉取）
    _scheduler.add_job(_job_forecast, "interval",
                       hours=config.FORECAST_REFRESH_HOURS,
                       id="forecast_refresh",
                       next_run_time=datetime.now(),
                       max_instances=1,
                       coalesce=True)

    # 每日空气质量日报：每天 BRIEF_HOUR:05 生成
    _scheduler.add_job(_job_brief, "cron",
                       hour=config.BRIEF_HOUR, minute=5,
                       id="daily_brief",
                       max_instances=1,
                       coalesce=True,
                       misfire_grace_time=3600)

    # 历史回填：每小时 :20 补一批（免费额度按小时重置，20 片/次约 5~10 分钟）
    _scheduler.add_job(_job_backfill, "cron", minute=20,
                       id="history_backfill",
                       max_instances=1,
                       coalesce=True,
                       misfire_grace_time=1800)

    # 日历重算：每天 03:30 把新下载的分片灌库（与 02_feature 的 TRUNCATE 解耦）
    _scheduler.add_job(_job_calendar_rebuild, "cron",
                       hour=3, minute=30,
                       id="calendar_rebuild",
                       max_instances=1,
                       coalesce=True,
                       misfire_grace_time=7200)

    _scheduler.start()
    log.info("[SCHED] 调度已启动：实时采集 %s 分钟 / 预报 %s 小时 / 日报每天 %s:05 / "
             "历史回填每小时 :20 / 日历重算每天 03:30",
             config.COLLECT_INTERVAL_MIN, config.FORECAST_REFRESH_HOURS,
             config.BRIEF_HOUR)
    return _scheduler

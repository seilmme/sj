# -*- coding: utf-8 -*-
"""
07_demo_notices.py —— 演示公告一键恢复（幂等）

背景：公告有过期自动隐藏机制（status=1 且未过期才对外可见）。首次初始化
写入的「预警 / 维护」两条公告带 expire_time，两天后就会从公告中心消失，
答辩演示时只剩一两条普通通知。本脚本把四条演示公告的发布时间与有效期
重置为相对当前，并按标题幂等写入，不产生重复记录。

用法：
    cd /data && /opt/miniconda3/envs/airq/bin/python scripts/07_demo_notices.py
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.dirname(HERE)
if DATA not in sys.path:
    sys.path.insert(0, DATA)

from common import auth, notice          # noqa: E402
from common.logger import get_logger     # noqa: E402

log = get_logger("setup")


def main():
    auth.ensure_schema()
    n = notice.refresh_demo()
    st = notice.stats()
    log.info("[DEMO] 演示公告已恢复 %s 条，当前统计 %s", n, st)
    for row in notice.list_notices(limit=10):
        log.info("[DEMO] #%s [%s] %s（发布 %s，有效期至 %s）",
                 row["id"], row["level_text"], row["title"],
                 row["publish_time"], row["expire_time"] or "长期")


if __name__ == "__main__":
    main()

# -*- coding: utf-8 -*-
"""
09_daily_brief.py —— 立即生成「空气质量日报」公告（手动补跑）

定时任务（web/scheduler.py 的 daily_brief）每天 BRIEF_HOUR:05 自动执行；
答辩/演示前若想立刻看到当天日报，直接跑本脚本即可（幂等，只更新不重复）。

用法：
  python3 scripts/09_daily_brief.py            # 生成今天的日报
  python3 scripts/09_daily_brief.py --cleanup  # 仅下线过期日报
"""
import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.dirname(HERE)
if DATA not in sys.path:
    sys.path.insert(0, DATA)

from common import daily_brief  # noqa: E402
from common.logger import get_logger  # noqa: E402

log = get_logger("web")


def main(cleanup_only=False):
    if cleanup_only:
        daily_brief.cleanup()
        log.info("[BRIEF] 已下线过期日报")
        return
    res = daily_brief.generate(force=True)
    if not res.get("ok"):
        log.warning("[BRIEF] 生成失败: %s", res.get("reason"))
        return
    log.info("[BRIEF] 已生成《%s》，级别 %s%s", res["title"], res["level"],
             "（置顶）" if res.get("is_top") else "")
    daily_brief.cleanup()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--cleanup", action="store_true")
    args = ap.parse_args()
    main(args.cleanup)

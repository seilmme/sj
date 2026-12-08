# -*- coding: utf-8 -*-
"""
06_setup_auth.py —— 账号与公告模块初始化（幂等，可重复执行）

做三件事：
  1. 建表：sys_user / sys_login_log / sys_notice（CREATE TABLE IF NOT EXISTS）
  2. 账号：库中无任何用户时创建默认管理员 admin / admin123
  3. 公告：公告表为空时写入 4 条示例公告

与 init_db.py 的区别：后者会 DROP 业务表并重建，只适合首次部署；
本脚本只做增量变更，已有数据不会被清空。

用法：
    cd /data && /opt/miniconda3/envs/airq/bin/python scripts/06_setup_auth.py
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
    n = auth.ensure_schema()
    log.info("[SETUP] 建表完成（%s 条 DDL，全部 IF NOT EXISTS）", n)

    if auth.ensure_admin():
        log.info("[SETUP] 已创建默认管理员：%s / %s", auth.DEFAULT_ADMIN,
                 auth.DEFAULT_ADMIN_PASS)
    else:
        log.info("[SETUP] 已存在系统账号，跳过默认管理员创建")

    added = notice.seed_defaults()
    log.info("[SETUP] 示例公告写入 %s 条", added)
    log.info("[SETUP] 当前账号 %s 个，公告统计 %s",
             len(auth.list_users()), notice.stats())


if __name__ == "__main__":
    main()

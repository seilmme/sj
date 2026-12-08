# -*- coding: utf-8 -*-
"""
init_db.py —— 初始化 MySQL 库与全部表
读取 sql/init_db.sql 并执行（按 ; 拆分多条语句）。
"""
import sys
import os
from sqlalchemy import create_engine, text

HERE = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.join(HERE, "web")
if WEB not in sys.path:
    sys.path.insert(0, WEB)
import config
from common.logger import get_logger

log = get_logger("init_db")

SQL_PATH = os.path.join(HERE, "sql", "init_db.sql")


def main():
    with open(SQL_PATH, "r", encoding="utf-8") as f:
        sql = f.read()
    eng = create_engine(config.SQLALCHEMY_URL)
    stmts = [s.strip() for s in sql.split(";") if s.strip()]
    with eng.begin() as conn:
        for s in stmts:
            conn.execute(text(s))
    log.info("[INIT] 已执行 %s 条 SQL，数据库 %s 就绪", len(stmts), config.DB_NAME)


if __name__ == "__main__":
    main()

# -*- coding: utf-8 -*-
"""
统一日志组件（设计文档 §3.4 公共支撑层）

用法：
    from common.logger import get_logger
    log = get_logger(__name__)
    log.info("...") / log.warning("...") / log.exception("...")

特性：
  - 同时输出到控制台与 /data/logs/<主名>.log（按 5MB 轮转 3 份），
    离线管线、Flask 服务、爬虫共用一套格式，排障不必再靠终端回滚；
  - 幂等：同一 logger 重复调用 get_logger() 不会重复挂 handler；
  - 日志目录不可写时（如 Windows 本地调试）自动退化为仅控制台输出，不抛异常。
"""
import logging
import os
import sys
from logging.handlers import RotatingFileHandler

from common import config

_FMT = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
_DATE_FMT = "%Y-%m-%d %H:%M:%S"
_MAX_BYTES = 5 * 1024 * 1024
_BACKUP_COUNT = 3


def _resolve_level(level):
    if isinstance(level, int):
        return level
    name = str(level or config.LOG_LEVEL or "INFO").upper()
    return getattr(logging, name, logging.INFO)


def _file_handler(name):
    """按 logger 主名建同名日志文件；目录不可写时返回 None。"""
    try:
        os.makedirs(config.LOG_DIR, exist_ok=True)
        path = os.path.join(config.LOG_DIR, f"{name.split('.')[0]}.log")
        handler = RotatingFileHandler(
            path, maxBytes=_MAX_BYTES, backupCount=_BACKUP_COUNT,
            encoding="utf-8")
    except OSError:
        return None
    handler.setFormatter(logging.Formatter(_FMT, _DATE_FMT))
    return handler


def get_logger(name="airq", level=None, to_file=True):
    """获取（并首次配置）一个公共 logger。

    name 建议传 __name__；to_file=False 仅用于单元测试等场景。
    """
    logger = logging.getLogger(name)
    if getattr(logger, "_airq_configured", False):
        return logger

    logger.setLevel(_resolve_level(level))
    # 关闭向上冒泡，避免 root logger 的 handler 造成重复输出
    logger.propagate = False

    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(logging.Formatter(_FMT, _DATE_FMT))
    logger.addHandler(console)

    if to_file:
        fh = _file_handler(name)
        if fh is not None:
            logger.addHandler(fh)

    logger._airq_configured = True
    return logger


def log_banner(logger, title):
    """统一的阶段标题输出，便于在日志里快速定位一次管线运行的边界。"""
    logger.info("=" * 8 + f" {title} " + "=" * 8)

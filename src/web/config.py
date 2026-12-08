# -*- coding: utf-8 -*-
"""
Web 层配置（文档要求的 /data/web/config.py）。
实际配置集中在 common/config.py，此处统一转发，避免配置分裂。
"""
from common.config import *  # noqa: F401,F403
from common import config as _cfg  # noqa: F401

# Web 专属：Flask 运行端口
FLASK_HOST = "0.0.0.0"
FLASK_PORT = 5000
FLASK_DEBUG = False

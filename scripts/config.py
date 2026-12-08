# -*- coding: utf-8 -*-
"""
系统配置 - 数据接入相关
使用前请修改此文件中的配置项
"""
import os

# ========== MySQL 配置 ==========
MYSQL_CONFIG = {
    'host': 'localhost',
    'port': 3306,
    'user': 'root',
    'password': '123456',      # 改成你的密码
    'database': 'air_quality',
    'charset': 'utf8mb4'
}

# ========== 和风天气 API 配置 ==========
# 申请地址: https://www.qweather.com/  -> 控制台 -> 创建应用 -> 获取 Key
QWEATHER_KEY = 'YOUR_API_KEY_HERE'          # 改成你的 Key
QWEATHER_API_HOST = 'https://devapi.qweather.com'   # 免费版用 devapi
AIR_NOW_URL = f'{QWEATHER_API_HOST}/v7/air/now'
WEATHER_NOW_URL = f'{QWEATHER_API_HOST}/v7/weather/now'

# 需要监测的城市（和风城市ID，可在 https://dev.qweather.com/docs/configuration/location-list/ 查询）
# 常用: 北京 101010100  上海 101020100  广州 101280101  深圳 101280601
CITIES = [
    {'id': '101010100', 'name': '北京'},
    {'id': '101020100', 'name': '上海'},
    {'id': '101280101', 'name': '广州'},
    {'id': '101280601', 'name': '深圳'},
]

# 采集间隔（分钟）- 免费版1000次/天，建议不低于30分钟
COLLECT_INTERVAL_MINUTES = 30

# ========== 路径配置 ==========
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UCI_CSV_PATH = os.path.join(BASE_DIR, 'data', 'raw', 'PRSA_data_2010.1.1-2014.12.31.csv')
MODEL_DIR = os.path.join(BASE_DIR, 'data', 'models')

# ========== 爬虫配置（环境监测总站） ==========
CRAWLER_CONFIG = {
    'request_delay': 2,        # 请求间隔(秒)，务必 >= 2，避免被封
    'max_retry': 3,
    'timeout': 10,
    'user_agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AirQualityResearch/1.0'
}

# ========== 预测配置 ==========
PREDICT_CONFIG = {
    'lag_hours': 24,           # 滞后特征回溯小时数
    'min_history_hours': 12,   # 低于此值则降级预测
}

# -*- coding: utf-8 -*-
"""
统一配置模块（被 scripts/ 与 web/ 共同引用）
路径、MySQL 连接、和风天气 API、Spark 相关常量集中于此。
"""
import os

# ----------------------------- 路径 -----------------------------
BASE_DIR = "/data"
RAW_DIR = os.path.join(BASE_DIR, "raw")
DATA_DIR = os.path.join(BASE_DIR, "data")
DWD_DIR = os.path.join(DATA_DIR, "dwd")
FEATURE_DIR = os.path.join(DATA_DIR, "feature")
MODELS_DIR = os.path.join(BASE_DIR, "models")

UCI_CSV = os.path.join(RAW_DIR, "PRSA_data_2010.1.1-2014.12.31.csv")
DWD_PARQUET = os.path.join(DWD_DIR, "dwd_air_quality.parquet")
FEATURE_PARQUET = os.path.join(FEATURE_DIR, "dws_air_feature.parquet")
HOURLY_PARQUET = os.path.join(DWD_DIR, "dws_air_hourly.parquet")
DAILY_PARQUET = os.path.join(DWD_DIR, "dws_air_daily.parquet")

# ----------------------------- 近期真实数据（Open-Meteo） -----------------------------
# 独立于 UCI 历史链路，存放"最近 N 天"真实采集数据的目录与产物
RECENT_DIR = os.path.join(DATA_DIR, "recent")
RECENT_CSV = os.path.join(RAW_DIR, "recent_airquality.csv")
RECENT_DWD_PARQUET = os.path.join(RECENT_DIR, "dwd_air_recent.parquet")
RECENT_FEATURE_PARQUET = os.path.join(RECENT_DIR, "dws_air_recent_feature.parquet")
RECENT_MODELS_DIR = os.path.join(MODELS_DIR, "recent")
RECENT_SOURCE = "OpenMeteo"      # ods_air_quality.source 标记
RECENT_DAYS = 30                 # 采集窗口：往前一个月
RECENT_TEST_RATIO = 0.25         # 近期数据按时间切分的测试集比例

# ----------------------------- 三年日粒度历史（污染日历回填） -----------------------------
# 主数据源：quotsoft.net 全国城市逐日数据（转自中国环境监测总站实时发布平台，
#   2014-05-13 起，覆盖 375 个城市，直接提供 AQI，与实时页同源）。
#   URL: https://quotsoft.net/air/data/china_cities_YYYYMMDD.csv（一天一个文件）
# 备用数据源：Open-Meteo / CAMS 再分析（见 crawler/openmeteo_history.py），
#   受免费额度限制（按 城市×天数×变量 计费），仅作补充。
CNEMC_HISTORY_DIR = os.path.join(RAW_DIR, "cnemc_history")
CNEMC_HISTORY_DAYS = 1095        # 污染日历回填窗口：近三年
CNEMC_HISTORY_WORKERS = 3        # 并发下载数（对方是个人站点，勿过高）

DAILY_HISTORY_DIR = os.path.join(RAW_DIR, "daily_history")
HISTORY_DAYS = 1095              # Open-Meteo 备用源回填窗口
HISTORY_BATCH = 20               # 单次请求城市数
HISTORY_CHUNK_DAYS = 180         # 单次请求覆盖天数（时间分片粒度）

# ----------------------------- 未来几日 AQI 预报 -----------------------------
# CAMS 全球预报未来 5 天；由 crawler/aqi_forecast_daily.py 写入 ads_aqi_forecast_daily
FORECAST_DAYS = 5
FORECAST_REFRESH_HOURS = 6

# ----------------------------- 每日空气质量播报（自动公告） -----------------------------
BRIEF_HOUR = 7                   # 每天几点生成「空气质量日报」公告
BRIEF_KEEP_DAYS = 3              # 日报公告的有效天数（过期自动从前台隐藏）

# 采集目标：全国城市
# 优先读取 crawler/china_cities.csv（由 crawler/build_city_coords.py 生成，
# 覆盖全国 340+ 个地级及以上城市）；文件缺失时回退到内置的 31 个省级中心。
# 每项：(城市名, 省/直辖市/自治区, 纬度, 经度)
_FALLBACK_CITIES = [
    ("北京", "北京", 39.9042, 116.4074),
    ("天津", "天津", 39.3434, 117.3616),
    ("石家庄", "河北", 38.0428, 114.5149),
    ("太原", "山西", 37.8706, 112.5489),
    ("呼和浩特", "内蒙古", 40.8414, 111.7519),
    ("沈阳", "辽宁", 41.8057, 123.4315),
    ("长春", "吉林", 43.8171, 125.3235),
    ("哈尔滨", "黑龙江", 45.8038, 126.5349),
    ("上海", "上海", 31.2304, 121.4737),
    ("南京", "江苏", 32.0603, 118.7969),
    ("杭州", "浙江", 30.2741, 120.1551),
    ("合肥", "安徽", 31.8206, 117.2272),
    ("福州", "福建", 26.0745, 119.2965),
    ("南昌", "江西", 28.6820, 115.8579),
    ("济南", "山东", 36.6512, 117.1201),
    ("郑州", "河南", 34.7466, 113.6254),
    ("武汉", "湖北", 30.5928, 114.3055),
    ("长沙", "湖南", 28.2282, 112.9388),
    ("广州", "广东", 23.1291, 113.2644),
    ("南宁", "广西", 22.8170, 108.3665),
    ("海口", "海南", 20.0444, 110.1999),
    ("重庆", "重庆", 29.5630, 106.5516),
    ("成都", "四川", 30.5728, 104.0668),
    ("贵阳", "贵州", 26.6470, 106.6302),
    ("昆明", "云南", 25.0389, 102.7183),
    ("拉萨", "西藏", 29.6520, 91.1721),
    ("西安", "陕西", 34.3416, 108.9398),
    ("兰州", "甘肃", 36.0611, 103.8343),
    ("西宁", "青海", 36.6171, 101.7782),
    ("银川", "宁夏", 38.4872, 106.2309),
    ("乌鲁木齐", "新疆", 43.8256, 87.6168),
]
CITY_CSV = os.path.join(BASE_DIR, "crawler", "china_cities.csv")


def _load_cities():
    """读取全国城市坐标表；缺失或无有效行时回退内置 31 省级中心。"""
    import csv as _csv
    cities = []
    if os.path.exists(CITY_CSV):
        try:
            with open(CITY_CSV, "r", encoding="utf-8-sig") as f:
                for row in _csv.DictReader(f):
                    name = (row.get("city") or "").strip()
                    prov = (row.get("province") or "").strip()
                    if not name:
                        continue
                    try:
                        cities.append((name, prov,
                                       float(row["lat"]), float(row["lon"])))
                    except (KeyError, ValueError, TypeError):
                        continue
        except Exception as e:  # noqa: BLE001
            print(f"[config] 读取 {CITY_CSV} 失败: {e}")
    return cities or _FALLBACK_CITIES


RECENT_CITIES = _load_cities()

# ----------------------------- MySQL -----------------------------
DB_HOST = "127.0.0.1"
DB_PORT = 3306
DB_NAME = "air_quality"
DB_USER = "airq"
# 密码优先读环境变量，硬编码仅作本地演示兜底
DB_PASS = os.environ.get("AIRQ_DB_PASS", "airq123")
DB_CHARSET = "utf8mb4"
SQLALCHEMY_URL = (
    f"mysql+pymysql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
    f"?charset={DB_CHARSET}"
)

# ----------------------------- 和风天气 API -----------------------------
# 免费版接口域名为 devapi.qweather.com；正式版为 api.qweather.com
QWEATHER_API_KEY = os.environ.get("QWEATHER_API_KEY", "YOUR_API_KEY_HERE")
QWEATHER_AIR_NOW = "https://devapi.qweather.com/v7/air/now"
# 北京的城市 ID（和风天气 LocationID），可在 API 文档查询其它城市
QWEATHER_LOCATION = "101010100"
DEFAULT_CITY = "北京"
COLLECT_INTERVAL_MIN = 30  # 实时采集周期（分钟）

# ----------------------------- 多城市/省份 -----------------------------
# 中国环境监测总站接口返回的 ProvinceId（数字）→ 省/直辖市/自治区 名称映射
# 已根据实际接口数据核对（1=北京、3=河北、23=四川 … 共 31 个省级行政区）
PROVINCE_MAP = {
    1: "北京", 2: "天津", 3: "河北", 4: "山西", 5: "内蒙古",
    6: "辽宁", 7: "吉林", 8: "黑龙江", 9: "上海", 10: "江苏",
    11: "浙江", 12: "安徽", 13: "福建", 14: "江西", 15: "山东",
    16: "河南", 17: "湖北", 18: "湖南", 19: "广东", 20: "广西",
    21: "海南", 22: "重庆", 23: "四川", 24: "贵州", 25: "云南",
    26: "西藏", 27: "陕西", 28: "甘肃", 29: "青海", 30: "宁夏",
    31: "新疆",
}

# ----------------------------- 建模 -----------------------------
# 训练城市（UCI 仅含北京；多城市需经爬虫扩充）
TRAIN_CITY = "北京"
# 时序切分：训练 2010-2013，测试 2014（禁止随机切分）
TRAIN_END = "2013-12-31 23:00:00"
TEST_END = "2014-12-31 23:00:00"

# 核心特征（与文档 dws_air_feature 一致）
TIME_FEATURES = ["hour", "day", "month", "day_of_week", "is_weekend",
                 "season", "hour_sin", "hour_cos"]
WEATHER_FEATURES = ["temp", "dewp", "pres", "iws", "cbwd_code",
                    "is_snow", "is_rain"]
LAG_FEATURES = ["pm25_lag_1", "pm25_lag_3", "pm25_lag_6", "pm25_lag_24",
                "pm25_roll_mean_3", "pm25_roll_mean_6",
                "pm25_roll_mean_24", "pm25_roll_std_24"]
# 消融实验三组的输入特征
ABLATION_GROUPS = {
    "time_only": TIME_FEATURES,
    "time_weather": TIME_FEATURES + WEATHER_FEATURES,
    "time_weather_lag": TIME_FEATURES + WEATHER_FEATURES + LAG_FEATURES,
}
TARGET = "pm25"

# ----------------------------- Flask / Web -----------------------------
FLASK_HOST = "0.0.0.0"
FLASK_PORT = 5000
FLASK_DEBUG = False

# ----------------------------- 登录 / 会话 -----------------------------
# 生产环境务必用环境变量 AIRQ_SECRET_KEY 覆盖（否则重启后会话仍可被伪造）
SECRET_KEY = os.environ.get(
    "AIRQ_SECRET_KEY", "airq-spark-biye-2026-change-me-in-production")
# 会话有效期（小时），超时后接口返回 401，前端自动跳转登录页
SESSION_HOURS = 8

# ----------------------------- 系统信息 / 公共 -----------------------------
SYSTEM_NAME = "基于 Spark 的城市空气质量监测预测系统"
SYSTEM_VERSION = "1.0.0"
# 公共日志：/data/logs/{name}.log，按 5MB 轮转 3 份（见 common/logger.py）
LOG_DIR = os.path.join(BASE_DIR, "logs")
LOG_LEVEL = os.environ.get("AIRQ_LOG_LEVEL", "INFO").upper()

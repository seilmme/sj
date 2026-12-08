# 空气质量监测系统 - Web 配置模板
# MySQL 连接（用户 airq / 密码 airq123 / 库 air_quality，部署时已创建）
MYSQL_HOST = "localhost"
MYSQL_PORT = 3306
MYSQL_USER = "airq"
MYSQL_PASSWORD = "airq123"
MYSQL_DB = "air_quality"

# 和风天气 API（需自行注册获取 Key：https://www.qweather.com/）
QWEATHER_API_KEY = "YOUR_API_KEY_HERE"
QWEATHER_API_BASE = "https://devapi.qweather.com/v7"

# 路径
MODEL_DIR = "/data/models"
DATA_DIR = "/data"

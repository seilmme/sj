-- 空气质量监测系统 数据库初始化脚本
-- 数据库：air_quality  字符集：utf8mb4
-- 对应设计文档 §6（数据模型）/ §9（存储设计）

CREATE DATABASE IF NOT EXISTS air_quality
  CHARACTER SET utf8mb4 COLLATE utf8mb4_general_ci;
USE air_quality;

-- ODS 原始数据层（§6.2）
DROP TABLE IF EXISTS ods_air_quality;
CREATE TABLE ods_air_quality (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  city VARCHAR(50),
  record_time DATETIME,
  pm25 DOUBLE, pm10 DOUBLE, so2 DOUBLE, no2 DOUBLE,
  co DOUBLE, o3 DOUBLE, aqi INT, primary_pollutant VARCHAR(50),
  temp DOUBLE, dewp DOUBLE, pres DOUBLE, iws DOUBLE, cbwd VARCHAR(10),
  source VARCHAR(20),
  etl_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  INDEX idx_city_time (city, record_time)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- DWS 小时聚合（§6.4.1）
DROP TABLE IF EXISTS dws_air_hourly;
CREATE TABLE dws_air_hourly (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  city VARCHAR(50),
  stat_hour DATETIME,
  pm25_avg DOUBLE, pm25_max DOUBLE, pm25_min DOUBLE,
  aqi_avg INT, aqi_max INT,
  primary_pollutant VARCHAR(50),
  INDEX idx_city_hour (city, stat_hour)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- DWS 日聚合（§6.4.2）
DROP TABLE IF EXISTS dws_air_daily;
CREATE TABLE dws_air_daily (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  city VARCHAR(50),
  stat_date DATE,
  pm25_avg DOUBLE, pm25_max DOUBLE,
  aqi_avg INT, aqi_max INT,
  aqi_level VARCHAR(20),
  is_exceeded INT,
  INDEX idx_city_date (city, stat_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ADS 实时 AQI（§9.3）
DROP TABLE IF EXISTS ads_aqi_realtime;
CREATE TABLE ads_aqi_realtime (
  id INT AUTO_INCREMENT PRIMARY KEY,
  city VARCHAR(50) NOT NULL UNIQUE,
  province VARCHAR(50),
  aqi INT NOT NULL,
  level VARCHAR(20) NOT NULL,
  color VARCHAR(10),
  primary_pollutant VARCHAR(50),
  pm25 DOUBLE, pm10 DOUBLE, so2 DOUBLE, no2 DOUBLE, co DOUBLE, o3 DOUBLE,
  temp DOUBLE, humidity DOUBLE,
  health_tip VARCHAR(200),
  update_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 城市维表（全国城市 -> 省份 + 经纬度）
-- 数据由 crawler/build_city_coords.py 生成；此处不 DROP，避免重跑初始化时丢数据
CREATE TABLE IF NOT EXISTS dim_city (
  city VARCHAR(50) PRIMARY KEY,
  province VARCHAR(50),
  latitude DECIMAL(9,5),
  longitude DECIMAL(9,5)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ADS 历史趋势（§6.5）
DROP TABLE IF EXISTS ads_pm25_trend;
CREATE TABLE ads_pm25_trend (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  city VARCHAR(50),
  stat_time VARCHAR(20),
  granularity VARCHAR(10),
  pm25_avg DOUBLE, pm25_max DOUBLE,
  INDEX idx_city_gran (city, granularity),
  UNIQUE KEY uk_city_time_gran (city, stat_time, granularity)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ADS 预测结果（§6.5 / §8.3）
DROP TABLE IF EXISTS ads_prediction;
CREATE TABLE ads_prediction (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  city VARCHAR(50),
  target_time VARCHAR(20),
  pm25_actual DOUBLE,
  pm25_predicted DOUBLE,
  error DOUBLE,
  INDEX idx_city_time (city, target_time)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ADS 污染日历（§6.5 / §8.4）
DROP TABLE IF EXISTS ads_calendar;
CREATE TABLE ads_calendar (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  city VARCHAR(50),
  stat_date DATE,
  aqi_avg INT,
  level VARCHAR(20),
  color_value VARCHAR(10),
  INDEX idx_city_date (city, stat_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 模型评估指标（§9.4）
DROP TABLE IF EXISTS model_info;
CREATE TABLE model_info (
  id INT AUTO_INCREMENT PRIMARY KEY,
  model_name VARCHAR(50),
  ablation VARCHAR(30),
  rmse DOUBLE, mae DOUBLE, r2 DOUBLE, mape DOUBLE,
  params VARCHAR(500),
  train_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  is_best INT DEFAULT 0
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 特征重要性（§6.5）
DROP TABLE IF EXISTS feature_importance;
CREATE TABLE feature_importance (
  id INT AUTO_INCREMENT PRIMARY KEY,
  model_name VARCHAR(50),
  feature_name VARCHAR(50),
  importance DOUBLE,
  INDEX idx_model (model_name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 下一小时预报（供 /api/predict/next）
DROP TABLE IF EXISTS ads_forecast;
CREATE TABLE ads_forecast (
  id INT AUTO_INCREMENT PRIMARY KEY,
  city VARCHAR(50) NOT NULL UNIQUE,
  target_time VARCHAR(20),
  pm25_predicted DOUBLE,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 未来 5 天逐日 AQI 预报（CAMS 数值预报，供 /api/city/brief）
-- 与 ads_forecast（机器学习下一小时）互补；不 DROP，避免重跑 init_db 丢预报
CREATE TABLE IF NOT EXISTS ads_aqi_forecast_daily (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  city VARCHAR(50) NOT NULL,
  forecast_date DATE NOT NULL,
  pm25_mean DOUBLE,
  aqi INT,
  level VARCHAR(20),
  color VARCHAR(10),
  source VARCHAR(20) DEFAULT 'CAMS',
  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uk_city_date (city, forecast_date),
  KEY idx_date (forecast_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;


# -*- coding: utf-8 -*-
"""
历史数据导入模块 - UCI Beijing PM2.5 数据集

功能:
1. 创建数据库与表
2. 读取 UCI CSV
3. 字段映射与时间合并
4. 缺失值线性插值
5. 批量写入 MySQL

运行: python history_import.py
"""
import os
import sys
import pandas as pd
import pymysql
from pymysql.cursors import DictCursor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import MYSQL_CONFIG, UCI_CSV_PATH

# UCI 字段 -> 统一模型字段
UCI_FIELD_MAP = {
    'pm2.5': 'pm25',
    'DEWP': 'dewp',
    'TEMP': 'temp',
    'PRES': 'pres',
    'cbwd': 'cbwd',
    'Iws': 'iws',
    'Is': 'is_snow',
    'Ir': 'is_rain',
}

CITY = '北京'
SOURCE = 'UCI'


def get_connection(database=True):
    """获取数据库连接"""
    cfg = MYSQL_CONFIG.copy()
    if not database:
        cfg.pop('database')
    return pymysql.connect(**cfg, cursorclass=DictCursor)


def init_database():
    """创建数据库与 ODS 表"""
    print('[1/5] 初始化数据库...')

    # 先连 MySQL 创建库
    conn = get_connection(database=False)
    with conn.cursor() as cur:
        cur.execute(
            f"CREATE DATABASE IF NOT EXISTS {MYSQL_CONFIG['database']} "
            f"CHARACTER SET utf8mb4 COLLATE utf8mb4_general_ci"
        )
    conn.commit()
    conn.close()
    print(f"    数据库 {MYSQL_CONFIG['database']} 就绪")

    # 创建表
    conn = get_connection()
    with conn.cursor() as cur:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS ods_air_quality (
                id BIGINT AUTO_INCREMENT PRIMARY KEY,
                city VARCHAR(50) NOT NULL COMMENT '城市',
                record_time DATETIME NOT NULL COMMENT '观测时间',
                pm25 DOUBLE COMMENT 'PM2.5 μg/m3',
                pm10 DOUBLE COMMENT 'PM10 μg/m3',
                so2 DOUBLE COMMENT 'SO2 μg/m3',
                no2 DOUBLE COMMENT 'NO2 μg/m3',
                co DOUBLE COMMENT 'CO mg/m3',
                o3 DOUBLE COMMENT 'O3 μg/m3',
                aqi INT COMMENT 'AQI',
                primary_pollutant VARCHAR(50) COMMENT '首要污染物',
                temp DOUBLE COMMENT '温度 ℃',
                dewp DOUBLE COMMENT '露点 ℃',
                pres DOUBLE COMMENT '气压 hPa',
                iws DOUBLE COMMENT '风速 m/s',
                cbwd VARCHAR(10) COMMENT '风向',
                is_snow INT COMMENT '积雪小时数',
                is_rain INT COMMENT '降雨小时数',
                source VARCHAR(20) NOT NULL COMMENT '数据来源',
                is_degraded TINYINT DEFAULT 0 COMMENT '是否降级数据',
                etl_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE KEY uk_city_time_source (city, record_time, source),
                KEY idx_city (city),
                KEY idx_record_time (record_time)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='空气质量原始数据表'
        """)

        # 采集日志表
        cur.execute("""
            CREATE TABLE IF NOT EXISTS collect_log (
                id BIGINT AUTO_INCREMENT PRIMARY KEY,
                source VARCHAR(20) NOT NULL,
                city VARCHAR(50),
                status VARCHAR(20) NOT NULL,
                record_count INT DEFAULT 0,
                error_msg VARCHAR(500),
                duration_ms INT,
                collect_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='数据采集日志'
        """)
    conn.commit()
    conn.close()
    print('    数据表创建完成')


def load_csv():
    """读取并解析 UCI CSV"""
    print(f'[2/5] 读取 CSV: {UCI_CSV_PATH}')

    if not os.path.exists(UCI_CSV_PATH):
        raise FileNotFoundError(
            f'未找到数据文件: {UCI_CSV_PATH}\n'
            f'请从 https://archive.ics.uci.edu/dataset/381/beijing+pm2+5+data 下载后放置于此路径'
        )

    df = pd.read_csv(UCI_CSV_PATH)
    print(f'    原始行数: {len(df)}')

    # 合并时间字段
    df['record_time'] = pd.to_datetime(
        df[['year', 'month', 'day', 'hour']].rename(
            columns={'year': 'year', 'month': 'month', 'day': 'day', 'hour': 'hour'}
        )
    )

    # 字段重命名
    df = df.rename(columns=UCI_FIELD_MAP)

    # 补齐统一模型字段
    df['city'] = CITY
    df['source'] = SOURCE
    for col in ['pm10', 'so2', 'no2', 'co', 'o3', 'aqi', 'primary_pollutant']:
        if col not in df.columns:
            df[col] = None
    df['is_degraded'] = 0

    return df


def clean_data(df):
    """清洗: 缺失值插值、异常值剔除"""
    print('[3/5] 数据清洗...')

    missing_before = df['pm25'].isna().sum()
    print(f'    PM2.5 缺失值: {missing_before} 条 ({missing_before / len(df) * 100:.2f}%)')

    # 时序线性插值（不删除，保持时序连续性）
    numeric_cols = ['pm25', 'dewp', 'temp', 'pres', 'iws', 'is_snow', 'is_rain']
    for col in numeric_cols:
        if col in df.columns:
            df[col] = df[col].interpolate(method='linear', limit_direction='both')

    # 异常值处理
    df.loc[df['pm25'] < 0, 'pm25'] = None
    df.loc[df['pm25'] > 1000, 'pm25'] = None
    df['pm25'] = df['pm25'].interpolate(method='linear', limit_direction='both')

    missing_after = df['pm25'].isna().sum()
    print(f'    插值后缺失: {missing_after} 条')

    # 去重
    before = len(df)
    df = df.drop_duplicates(subset=['city', 'record_time', 'source'], keep='last')
    print(f'    去重: {before - len(df)} 条')

    return df


def save_to_mysql(df):
    """批量写入 MySQL"""
    print('[4/5] 写入 MySQL...')

    cols = ['city', 'record_time', 'pm25', 'pm10', 'so2', 'no2', 'co', 'o3',
            'aqi', 'primary_pollutant', 'temp', 'dewp', 'pres', 'iws',
            'cbwd', 'is_snow', 'is_rain', 'source', 'is_degraded']

    df_out = df[cols].copy()
    df_out['record_time'] = df_out['record_time'].dt.strftime('%Y-%m-%d %H:%M:%S')
    df_out = df_out.where(pd.notnull(df_out), None)

    placeholders = ', '.join(['%s'] * len(cols))
    col_str = ', '.join(cols)
    updates = ', '.join([f'{c}=VALUES({c})' for c in cols if c not in ('city', 'record_time', 'source')])

    sql = f"""
        INSERT INTO ods_air_quality ({col_str}) VALUES ({placeholders})
        ON DUPLICATE KEY UPDATE {updates}
    """

    conn = get_connection()
    batch_size = 5000
    total = 0
    try:
        with conn.cursor() as cur:
            for i in range(0, len(df_out), batch_size):
                batch = df_out.iloc[i:i + batch_size]
                values = [tuple(row) for row in batch.values]
                cur.executemany(sql, values)
                total += len(values)
                print(f'    已写入 {total}/{len(df_out)}', end='\r')
        conn.commit()
    finally:
        conn.close()

    print(f'\n    写入完成: {total} 条')


def verify():
    """验证导入结果"""
    print('[5/5] 验证...')
    conn = get_connection()
    with conn.cursor() as cur:
        cur.execute("""
            SELECT COUNT(*) AS cnt, MIN(record_time) AS min_t, MAX(record_time) AS max_t,
                   AVG(pm25) AS avg_pm25
            FROM ods_air_quality WHERE source = 'UCI'
        """)
        row = cur.fetchone()
    conn.close()

    print(f"    总记录数: {row['cnt']}")
    print(f"    时间范围: {row['min_t']}  ~  {row['max_t']}")
    print(f"    PM2.5 均值: {row['avg_pm25']:.2f} μg/m³")


def main():
    print('=' * 60)
    print('UCI 历史数据导入')
    print('=' * 60)

    init_database()
    df = load_csv()
    df = clean_data(df)
    save_to_mysql(df)
    verify()

    print('=' * 60)
    print('导入完成!')
    print('提示: UCI 数据集仅含 PM2.5, 无法计算完整 AQI。')
    print('      AQI 展示请使用和风天气/总站数据(见 realtime_collector.py)')
    print('=' * 60)


if __name__ == '__main__':
    main()

# -*- coding: utf-8 -*-
"""生成空气质量监测系统 E-R 图 (SVG)。仅用标准库。"""
import os

W, H = 1380, 980
OUT = r"E:\gingz\biyesheji\docs\ER图.svg"

# 图层配色
COLOR = {
    "DIM":   "#f59e0b",
    "ODS":   "#3b82f6",
    "DWS":   "#10b981",
    "ADS":   "#8b5cf6",
    "MODEL": "#ef4444",
}

# 实体定义: (x, y, w, h, layer, attrs)
# attrs: (name, type, flag)  flag: "PK" / "FK" / ""
ENTITIES = {
    "ods_air_quality": (40, 40, 300, 320, "ODS", [
        ("id", "BIGINT", "PK"),
        ("city", "VARCHAR(50)", "FK"),
        ("record_time", "DATETIME", ""),
        ("pm25 / pm10", "DOUBLE", ""),
        ("so2 / no2 / co / o3", "DOUBLE", ""),
        ("aqi", "INT", ""),
        ("primary_pollutant", "VARCHAR(50)", ""),
        ("temp / dewp / pres", "DOUBLE", ""),
        ("iws / cbwd", "DOUBLE/VARCHAR", ""),
        ("source", "VARCHAR(20)", ""),
        ("etl_time", "TIMESTAMP", ""),
    ]),
    "ads_aqi_realtime": (40, 380, 300, 300, "ADS", [
        ("id", "INT", "PK"),
        ("city", "VARCHAR(50)", "FK"),
        ("province", "VARCHAR(50)", ""),
        ("aqi", "INT", ""),
        ("level / color", "VARCHAR", ""),
        ("primary_pollutant", "VARCHAR(50)", ""),
        ("pm25 / pm10", "DOUBLE", ""),
        ("so2 / no2 / co / o3", "DOUBLE", ""),
        ("temp / humidity", "DOUBLE", ""),
        ("health_tip", "VARCHAR(200)", ""),
        ("update_time", "TIMESTAMP", ""),
    ]),
    "ads_pm25_trend": (40, 700, 300, 160, "ADS", [
        ("id", "BIGINT", "PK"),
        ("city", "VARCHAR(50)", "FK"),
        ("stat_time", "VARCHAR(20)", ""),
        ("granularity", "VARCHAR(10)", ""),
        ("pm25_avg / pm25_max", "DOUBLE", ""),
    ]),
    "dws_air_hourly": (380, 40, 300, 190, "DWS", [
        ("id", "BIGINT", "PK"),
        ("city", "VARCHAR(50)", "FK"),
        ("stat_hour", "DATETIME", ""),
        ("pm25_avg / pm25_max / pm25_min", "DOUBLE", ""),
        ("aqi_avg / aqi_max", "INT", ""),
        ("primary_pollutant", "VARCHAR(50)", ""),
    ]),
    "dim_city": (380, 300, 300, 120, "DIM", [
        ("city", "VARCHAR(50)", "PK"),
        ("province", "VARCHAR(50)", ""),
        ("latitude", "DECIMAL(9,5)", ""),
        ("longitude", "DECIMAL(9,5)", ""),
    ]),
    "model_info": (720, 40, 300, 210, "MODEL", [
        ("id", "INT", "PK"),
        ("model_name", "VARCHAR(50)", ""),
        ("ablation", "VARCHAR(30)", ""),
        ("rmse / mae / r2 / mape", "DOUBLE", ""),
        ("params", "VARCHAR(500)", ""),
        ("train_time", "TIMESTAMP", ""),
        ("is_best", "INT", ""),
    ]),
    "feature_importance": (720, 270, 300, 150, "MODEL", [
        ("id", "INT", "PK"),
        ("model_name", "VARCHAR(50)", "FK"),
        ("feature_name", "VARCHAR(50)", ""),
        ("importance", "DOUBLE", ""),
    ]),
    "ads_prediction": (720, 440, 300, 160, "ADS", [
        ("id", "BIGINT", "PK"),
        ("city", "VARCHAR(50)", "FK"),
        ("target_time", "VARCHAR(20)", ""),
        ("pm25_actual", "DOUBLE", ""),
        ("pm25_predicted", "DOUBLE", ""),
        ("error", "DOUBLE", ""),
    ]),
    "dws_air_daily": (1060, 40, 300, 210, "DWS", [
        ("id", "BIGINT", "PK"),
        ("city", "VARCHAR(50)", "FK"),
        ("stat_date", "DATE", ""),
        ("pm25_avg / pm25_max", "DOUBLE", ""),
        ("aqi_avg / aqi_max", "INT", ""),
        ("aqi_level", "VARCHAR(20)", ""),
        ("is_exceeded", "INT", ""),
    ]),
    "ads_forecast": (1060, 270, 300, 150, "ADS", [
        ("id", "INT", "PK"),
        ("city", "VARCHAR(50)", "FK"),
        ("target_time", "VARCHAR(20)", ""),
        ("pm25_predicted", "DOUBLE", ""),
        ("created_at", "TIMESTAMP", ""),
    ]),
    "ads_calendar": (1060, 440, 300, 160, "ADS", [
        ("id", "BIGINT", "PK"),
        ("city", "VARCHAR(50)", "FK"),
        ("stat_date", "DATE", ""),
        ("aqi_avg", "INT", ""),
        ("level / color_value", "VARCHAR", ""),
    ]),
}

# 关系: (from, to, cardinality)
RELS = [
    ("dim_city", "ods_air_quality", "1:N"),
    ("dim_city", "dws_air_hourly", "1:N"),
    ("dim_city", "dws_air_daily", "1:N"),
    ("dim_city", "ads_aqi_realtime", "1:1"),
    ("dim_city", "ads_forecast", "1:1"),
    ("dim_city", "ads_pm25_trend", "1:N"),
    ("dim_city", "ads_prediction", "1:N"),
    ("dim_city", "ads_calendar", "1:N"),
    ("model_info", "feature_importance", "1:N"),
]


def rect_center(e):
    x, y, w, h, *_ = ENTITIES[e]
    return x + w / 2, y + h / 2


def edge_point(e, tx, ty):
    x, y, w, h, *_ = ENTITIES[e]
    cx, cy = x + w / 2, y + h / 2
    dx, dy = tx - cx, ty - cy
    if dx == 0 and dy == 0:
        return cx, cy
    sx = (w / 2) / abs(dx) if dx != 0 else float("inf")
    sy = (h / 2) / abs(dy) if dy != 0 else float("inf")
    t = min(sx, sy)
    return cx + dx * t, cy + dy * t


parts = []
parts.append(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" '
             f'font-family="\'Microsoft YaHei\',\'PingFang SC\',sans-serif">')
parts.append(f'<rect x="0" y="0" width="{W}" height="{H}" fill="#ffffff"/>')
parts.append(f'<text x="{W/2}" y="28" text-anchor="middle" font-size="20" '
             f'font-weight="500" fill="#1a202c">城市空气质量监测预测系统 · 数据库 E-R 图</text>')
parts.append(f'<text x="{W/2}" y="50" text-anchor="middle" font-size="12" fill="#64748b">'
             f'数据库 air_quality（MySQL 11 表）· 维度 dim_city 为城市主键，与各事实表通过 city 关联（1:N / 1:1）</text>')

# 关系连线（先画，置于实体之下）
for f, t, card in RELS:
    cx1, cy1 = rect_center(f)
    cx2, cy2 = rect_center(t)
    sx, sy = edge_point(f, cx2, cy2)
    ex, ey = edge_point(t, cx1, cy1)
    parts.append(f'<line x1="{sx:.1f}" y1="{sy:.1f}" x2="{ex:.1f}" y2="{ey:.1f}" '
                 f'stroke="#94a3b8" stroke-width="1.5"/>')
    mx, my = (sx + ex) / 2, (sy + ey) / 2
    parts.append(f'<rect x="{mx-16:.1f}" y="{my-10:.1f}" width="32" height="18" rx="4" '
                 f'fill="#ffffff" stroke="#94a3b8" stroke-width="1"/>')
    parts.append(f'<text x="{mx:.1f}" y="{my+4:.1f}" text-anchor="middle" font-size="11" '
                 f'fill="#475569">{card}</text>')

# 实体
for name, (x, y, w, h, layer, attrs) in ENTITIES.items():
    c = COLOR[layer]
    parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" '
                 f'fill="#ffffff" stroke="{c}" stroke-width="1.5"/>')
    parts.append(f'<path d="M{x} {y+8} a8 8 0 0 1 8 -8 h{w-16} a8 8 0 0 1 8 8 v18 h-{w} z" '
                 f'fill="{c}"/>')
    parts.append(f'<text x="{x+w/2}" y="{y+22}" text-anchor="middle" font-size="13" '
                 f'font-weight="600" fill="#ffffff">{name}</text>')
    ty = y + 44
    for an, at, flag in attrs:
        if flag == "PK":
            parts.append(f'<text x="{x+14}" y="{ty:.1f}" font-size="11" font-weight="600" '
                         f'fill="#1a202c" text-decoration="underline">{an}</text>')
            parts.append(f'<text x="{x+w-14}" y="{ty:.1f}" text-anchor="end" font-size="10" '
                         f'fill="#64748b">PK</text>')
        elif flag == "FK":
            parts.append(f'<text x="{x+14}" y="{ty:.1f}" font-size="11" fill="#1a202c">{an}</text>')
            parts.append(f'<text x="{x+w-14}" y="{ty:.1f}" text-anchor="end" font-size="10" '
                         f'fill="#b45309">FK→dim_city</text>')
        else:
            parts.append(f'<text x="{x+14}" y="{ty:.1f}" font-size="11" fill="#334155">'
                         f'{an} : {at}</text>')
        ty += 18

# 图例
lx, ly = 380, 450
parts.append(f'<rect x="{lx}" y="{ly}" width="300" height="200" rx="8" fill="#f8fafc" '
             f'stroke="#cbd5e1" stroke-width="1"/>')
parts.append(f'<text x="{lx+14}" y="{ly+22}" font-size="12" font-weight="600" fill="#1a202c">图例（数据分层）</text>')
legend = [("DIM 维度层", "DIM"), ("ODS 原始层", "ODS"), ("DWS 汇总层", "DWS"),
          ("ADS 应用层", "ADS"), ("MODEL 模型层", "MODEL")]
for i, (lab, key) in enumerate(legend):
    yy = ly + 48 + i * 26
    parts.append(f'<rect x="{lx+14}" y="{yy-11}" width="16" height="16" rx="3" fill="{COLOR[key]}"/>')
    parts.append(f'<text x="{lx+38}" y="{yy+1}" font-size="11" fill="#334155">{lab}</text>')
parts.append(f'<text x="{lx+14}" y="{ly+188}" font-size="10" fill="#64748b">'
             f'下划线条目为主键(PK)；FK→dim_city 表示外键关联城市维表</text>')

# Parquet 层说明
parts.append(f'<rect x="40" y="880" width="640" height="80" rx="8" fill="#ffffff" '
             f'stroke="#94a3b8" stroke-width="1.5" stroke-dasharray="6 4"/>')
parts.append(f'<text x="56" y="906" font-size="12" font-weight="600" fill="#475569">'
             f'Parquet 文件层（非关系表，由 Spark 读写，设计文档 §6.1）</text>')
parts.append(f'<text x="56" y="928" font-size="11" fill="#64748b">'
             f'· dwd_air_quality：清洗后明细（DWD）　· dws_air_feature：模型特征宽表（DWS，滞后/滑动窗口特征）</text>')
parts.append(f'<text x="56" y="948" font-size="11" fill="#64748b">'
             f'两者不在 MySQL 中，故未列入上方关系实体；特征宽表是预测建模的核心输入。</text>')

parts.append('</svg>')

os.makedirs(os.path.dirname(OUT), exist_ok=True)
with open(OUT, "w", encoding="utf-8") as f:
    f.write("\n".join(parts))
print("written:", OUT, "bytes:", len("\n".join(parts)))

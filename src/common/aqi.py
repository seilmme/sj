# -*- coding: utf-8 -*-
"""
空气质量指数（AQI）计算 —— 严格按国标 HJ 633-2012 实现。

计算步骤：
  1. 对每一项污染物，依据其浓度限值表做分段线性插值，得到 IAQI；
  2. AQI = max(各项 IAQI)；
  3. 首要污染物 = IAQI 最大的那一项（AQI > 50 时才有）；
  4. 依据 AQI 区间给出等级、颜色与健康建议。
"""
from math import ceil

# IAQI 分级断点：0, 50, 100, 150, 200, 300, 400, 500
IAQI_LEVELS = [0, 50, 100, 150, 200, 300, 400, 500]

# 各污染物浓度限值表（C_lo, C_hi）与对应 IAQI（I_lo, I_hi）
# 单位：PM2.5/PM10/SO2/NO2/O3 为 μg/m³，CO 为 mg/m³
_BP = {
    "pm25": [(0, 35), (35, 75), (75, 115), (115, 150), (150, 250),
             (250, 350), (350, 500)],
    "pm10": [(0, 50), (50, 150), (150, 250), (250, 350), (350, 420),
             (420, 500), (500, 600)],
    "so2": [(0, 50), (50, 150), (150, 475), (475, 800), (800, 1600),
            (1600, 2100), (2100, 2620)],
    "no2": [(0, 40), (40, 80), (80, 180), (180, 280), (280, 565),
            (565, 750), (750, 940)],
    "co": [(0, 2), (2, 4), (4, 14), (14, 24), (24, 36), (36, 48), (48, 60)],
    "o3": [(0, 160), (160, 200), (200, 300), (300, 400), (400, 800),
           (800, 1000), (1000, 1200)],
}

# 中文名称（用于首要污染物展示）
CN_NAME = {
    "pm25": "PM2.5", "pm10": "PM10", "so2": "SO2", "no2": "NO2",
    "co": "CO", "o3": "O3",
}

# 等级划分：[下限, 上限(含), 等级, 颜色, 健康建议]
AQI_LEVELS = [
    (0, 50, "优", "#00e400", "空气质量令人满意，各类人群可正常活动"),
    (51, 100, "良", "#ffff00", "极少数异常敏感人群应减少户外活动"),
    (101, 150, "轻度污染", "#ff7e00",
     "儿童、老年人及心脏病、呼吸系统疾病患者减少长时间高强度户外锻炼"),
    (151, 200, "中度污染", "#ff0000",
     "儿童、老年人及心肺疾病患者避免长时间高强度户外锻炼"),
    (201, 300, "重度污染", "#99004c",
     "儿童、老年人及心肺疾病患者停留室内，停止户外运动"),
    (301, 9999, "严重污染", "#7e0023",
     "一般人群避免户外活动，敏感人群停留室内"),
]


def _iaqi_one(key, c):
    """计算单项污染物的 IAQI。c 为浓度（与限值表同单位）。"""
    if c is None or c < 0:
        return None
    for i, (clo, chi) in enumerate(_BP[key]):
        if clo <= c <= chi:
            ilo, ihi = IAQI_LEVELS[i], IAQI_LEVELS[i + 1]
            # 分段线性插值
            return (ihi - ilo) / (chi - clo) * (c - clo) + ilo
    # 超过限值表上限，按封顶 500 处理
    return 500.0


def compute_aqi(pollutants):
    """
    依据六项污染物浓度计算 AQI。

    :param pollutants: dict，键为 pm25/pm10/so2/no2/co/o3，值为浓度或 None
    :return: dict {aqi, primary_pollutant, level, color, health_tip, iaqi}
    """
    iaqi = {}
    for key in _BP:
        c = pollutants.get(key)
        v = _iaqi_one(key, c)
        if v is not None:
            iaqi[key] = v

    if not iaqi:
        return {"aqi": None, "primary_pollutant": None, "level": "无数据",
                "color": "#999999", "health_tip": "", "iaqi": {}}

    best_key = max(iaqi, key=iaqi.get)
    aqi = int(ceil(iaqi[best_key]))
    primary = CN_NAME[best_key] if aqi > 50 else None
    level, color, tip = aqi_level(aqi)
    return {
        "aqi": aqi,
        "primary_pollutant": primary,
        "level": level,
        "color": color,
        "health_tip": tip,
        "iaqi": {CN_NAME[k]: round(v, 1) for k, v in iaqi.items()},
    }


def aqi_level(aqi):
    """依据 AQI 数值返回 (等级, 颜色, 健康建议)。"""
    for lo, hi, name, color, tip in AQI_LEVELS:
        if lo <= aqi <= hi:
            return name, color, tip
    return "严重污染", "#7e0023", "一般人群避免户外活动"


def aqi_color_value(aqi):
    """返回用于前端 visualMap 的十六进制颜色。"""
    return aqi_level(aqi)[1]

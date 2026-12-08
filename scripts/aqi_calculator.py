# -*- coding: utf-8 -*-
"""
AQI 计算模块 - 严格按国标 HJ 633-2012 实现

计算流程:
1. 对每项污染物, 用分段线性插值计算 IAQI
2. AQI = max(所有 IAQI)
3. 首要污染物 = IAQI 最大的那一项 (AQI > 50 时才有)
"""
from typing import Dict, Optional, Tuple

# IAQI 分级值
IAQI_LEVELS = [0, 50, 100, 150, 200, 300, 400, 500]

# 六项污染物浓度限值 (与 IAQI_LEVELS 一一对应)
# 单位: PM2.5/PM10/SO2/NO2/O3 为 μg/m³, CO 为 mg/m³
POLLUTANT_LIMITS = {
    'pm25': [0, 35, 75, 115, 150, 250, 350, 500],
    'pm10': [0, 50, 150, 250, 350, 420, 500, 600],
    'so2':  [0, 50, 150, 475, 800, 1600, 2100, 2620],
    'no2':  [0, 40, 80, 180, 280, 565, 750, 940],
    'co':   [0, 2, 4, 14, 24, 36, 48, 60],
    'o3':   [0, 160, 200, 300, 400, 800, 1000, 1200],
}

# 污染物中文名
POLLUTANT_NAMES = {
    'pm25': 'PM2.5',
    'pm10': 'PM10',
    'so2': '二氧化硫',
    'no2': '二氧化氮',
    'co': '一氧化碳',
    'o3': '臭氧',
}

# AQI 等级划分: (下限, 上限, 等级, 类别, 颜色, 健康建议)
AQI_GRADES = [
    (0, 50, '一级', '优', '#00e400', '空气质量令人满意, 基本无空气污染, 各类人群可正常活动'),
    (51, 100, '二级', '良', '#ffff00', '空气质量可接受, 极少数异常敏感人群应减少户外活动'),
    (101, 150, '三级', '轻度污染', '#ff7e00', '易感人群症状有轻度加剧, 儿童老年人及心肺疾病患者减少长时间户外锻炼'),
    (151, 200, '四级', '中度污染', '#ff0000', '进一步加剧易感人群症状, 一般人群适量减少户外运动'),
    (201, 300, '五级', '重度污染', '#99004c', '心肺病患者症状显著加剧, 儿童老年人停留室内, 停止户外运动'),
    (301, 500, '六级', '严重污染', '#7e0023', '健康人群运动耐受力降低, 有明显强烈症状, 避免户外活动'),
]


def calc_iaqi(pollutant: str, concentration: float) -> Optional[float]:
    """
    计算单项污染物的 IAQI (分段线性插值)

    公式: IAQI = (IAQI_hi - IAQI_lo) / (C_hi - C_lo) * (C - C_lo) + IAQI_lo

    :param pollutant: 污染物代码, 如 'pm25'
    :param concentration: 污染物浓度实测值
    :return: IAQI 值, 超出范围返回 None
    """
    if pollutant not in POLLUTANT_LIMITS:
        return None
    if concentration is None or concentration < 0:
        return None

    limits = POLLUTANT_LIMITS[pollutant]

    # 超过最高限值
    if concentration > limits[-1]:
        return None

    # 找到所在浓度区间
    for i in range(len(limits) - 1):
        c_lo, c_hi = limits[i], limits[i + 1]
        if c_lo <= concentration <= c_hi:
            iaqi_lo, iaqi_hi = IAQI_LEVELS[i], IAQI_LEVELS[i + 1]
            return (iaqi_hi - iaqi_lo) / (c_hi - c_lo) * (concentration - c_lo) + iaqi_lo

    return None


def get_grade(aqi: int) -> Dict[str, str]:
    """根据 AQI 获取等级信息"""
    for low, high, level, category, color, tip in AQI_GRADES:
        if low <= aqi <= high:
            return {
                'level': level,
                'category': category,
                'color': color,
                'health_tip': tip
            }
    return {
        'level': '六级',
        'category': '严重污染',
        'color': '#7e0023',
        'health_tip': '健康人群运动耐受力降低, 避免户外活动'
    }


def calc_aqi(pollutants: Dict[str, float]) -> Dict:
    """
    计算 AQI 及首要污染物

    :param pollutants: 六项污染物浓度字典, 如
        {'pm25': 98.0, 'pm10': 145.0, 'so2': 12.0, 'no2': 45.0, 'co': 0.9, 'o3': 76.0}
        允许只传部分污染物
    :return: {
        'aqi': int,
        'primary_pollutant': str or None,
        'level': str, 'category': str, 'color': str, 'health_tip': str,
        'iaqi_detail': dict   # 各项 IAQI, 便于调试与展示
    }
    """
    iaqi_detail = {}
    for p in POLLUTANT_LIMITS:
        value = pollutants.get(p)
        if value is not None:
            iaqi = calc_iaqi(p, float(value))
            if iaqi is not None:
                iaqi_detail[p] = round(iaqi, 1)

    if not iaqi_detail:
        return {
            'aqi': None,
            'primary_pollutant': None,
            'iaqi_detail': {},
            'level': None, 'category': None, 'color': None, 'health_tip': None
        }

    aqi = int(round(max(iaqi_detail.values())))

    # 首要污染物: AQI > 50 时, IAQI 最大的那一项
    primary = None
    if aqi > 50:
        primary_code = max(iaqi_detail, key=iaqi_detail.get)
        primary = POLLUTANT_NAMES.get(primary_code, primary_code)

    result = get_grade(aqi)
    result.update({
        'aqi': aqi,
        'primary_pollutant': primary,
        'iaqi_detail': iaqi_detail
    })
    return result


# ============ 使用示例 ============
if __name__ == '__main__':
    # 示例1: 完整六项污染物
    data = {
        'pm25': 98.0,
        'pm10': 145.0,
        'so2': 12.0,
        'no2': 45.0,
        'co': 0.9,
        'o3': 76.0,
    }
    result = calc_aqi(data)
    print('=' * 50)
    print('示例1 - 完整六项污染物')
    print(f"输入: {data}")
    print(f"AQI: {result['aqi']}")
    print(f"等级: {result['category']} ({result['level']})")
    print(f"颜色: {result['color']}")
    print(f"首要污染物: {result['primary_pollutant']}")
    print(f"各项 IAQI: {result['iaqi_detail']}")
    print(f"健康建议: {result['health_tip']}")

    # 示例2: 只有 PM2.5 (UCI 数据集场景)
    print('\n' + '=' * 50)
    print('示例2 - 仅 PM2.5 (UCI 数据集场景)')
    result2 = calc_aqi({'pm25': 98.0})
    print(f"AQI(近似): {result2['aqi']}")
    print(f"等级: {result2['category']}")
    print("注意: 仅含 PM2.5 时, AQI 实际为 PM2.5 分指数, 是近似值")

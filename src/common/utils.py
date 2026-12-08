# -*- coding: utf-8 -*-
"""
公共工具函数（设计文档 §3.4 公共支撑层）

集中存放原先散落在各脚本里的小工具：
  - 类型转换：to_float / to_int（脏数据、'NA'、'—' 统一转 None）
  - 时间处理：fmt_dt / parse_dt（避免 MySQL DATE→jsonify 变成 RFC 1123）
  - 参数校验：clamp_int / pick（HTTP 查询参数的安全兜底）
  - 业务常量：season_of（季节编码，ETL 与近期管线共用）
"""
from datetime import datetime

# 采集接口/CSV 中常见的缺失值写法
NA_TOKENS = {"", "na", "n/a", "nan", "none", "null", "—", "-", "--"}

DT_FORMATS = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d")


def is_blank(v):
    """None / 空串 / 'NA' / 'nan' 等统一视为空值。"""
    if v is None:
        return True
    if isinstance(v, str):
        return v.strip().lower() in NA_TOKENS
    return False


def to_float(v, default=None):
    """尽力转 float；空值或不可转换时返回 default。"""
    if is_blank(v):
        return default
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def to_int(v, default=None):
    """尽力转 int；空值或不可转换时返回 default。"""
    if is_blank(v):
        return default
    try:
        return int(v)
    except (TypeError, ValueError):
        try:
            return int(float(v))
        except (TypeError, ValueError):
            return default


def fmt_dt(v, fmt="%Y-%m-%d %H:%M:%S"):
    """datetime → 'YYYY-MM-DD HH:MM:SS'。

    jsonify 默认把 datetime 序列化成 RFC 1123（'Tue, 20 Oct 2026 ...'），
    前端直接展示很难看，统一在此格式化；非 datetime 原样返回。
    """
    if isinstance(v, datetime):
        return v.strftime(fmt)
    return v


def parse_dt(v, formats=DT_FORMATS):
    """字符串/datetime → datetime；无法解析返回 None。"""
    if isinstance(v, datetime):
        return v
    if not isinstance(v, str):
        return None
    for f in formats:
        try:
            return datetime.strptime(v, f)
        except ValueError:
            continue
    return None


def clamp_int(v, default, lo=None, hi=None):
    """转 int 并夹到 [lo, hi]；转换失败用 default（default 同样会被夹取）。"""
    n = to_int(v, default)
    if n is None:
        n = default
    if lo is not None and n < lo:
        n = lo
    if hi is not None and n > hi:
        n = hi
    return n


def pick(value, allowed, default=None):
    """白名单取值：命中返回原值，否则返回 default。"""
    return value if value in allowed else default


def season_of(month):
    """月份 → 季节编码（1 春 / 2 夏 / 3 秋 / 4 冬），与 DWD 表口径一致。"""
    m = to_int(month, 0)
    if 3 <= m <= 5:
        return 1
    if 6 <= m <= 8:
        return 2
    if 9 <= m <= 11:
        return 3
    return 4

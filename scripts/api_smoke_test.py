# -*- coding: utf-8 -*-
"""
api_smoke_test.py —— 核心接口联调测试（10 个 API + 1 个页面路由）

判定标准（四条全过才算"通过"）：
  1) HTTP 状态码 200
  2) 业务码 code == 200
  3) data 非空（None / [] / {} 视为未通过）
  4) 业务字段与取值范围合法（见 CASES.check）

用法：
    python api_smoke_test.py [base_url] [out_json]
默认：http://127.0.0.1:5000  /tmp/api_smoke_result.json
"""
import json
import sys
import time
import urllib.parse
import urllib.request

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5000").rstrip("/")
OUT = sys.argv[2] if len(sys.argv) > 2 else "/tmp/api_smoke_result.json"
TIMEOUT = 15


def http_get(path, params=None):
    url = BASE + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    t0 = time.time()
    with urllib.request.urlopen(url, timeout=TIMEOUT) as r:
        status = r.getcode()
        raw = r.read().decode("utf-8")
    return status, raw, int((time.time() - t0) * 1000)


def is_num(v):
    return isinstance(v, (int, float)) and v == v  # 排除 NaN


# ---------------- 各接口的通过判定 ----------------
def chk_overview(d):
    assert is_num(d.get("total_records")) and d["total_records"] > 0, "total_records<=0"
    assert is_num(d.get("realtime_count")) and d["realtime_count"] > 0, "realtime_count<=0"
    assert d.get("best_model"), "best_model 为空"
    assert isinstance(d.get("calendar_years"), list) and d["calendar_years"], "calendar_years 为空"
    return f"历史 {d['total_records']:,} 条 / 在线 {d['realtime_count']} 城 / 年份 {len(d['calendar_years'])} 个"


def chk_realtime(d):
    assert isinstance(d, dict), "未返回对象（city 参数可能不匹配）"
    assert is_num(d.get("aqi")) and 0 <= d["aqi"] <= 500, "aqi 缺失或越界"
    assert d.get("level") and d.get("color"), "level/color 缺失"
    for k in ("pm25", "pm10", "so2", "no2", "co", "o3"):
        assert k in d, f"缺少污染物字段 {k}"
    return f"{d.get('city')} AQI={d['aqi']} {d['level']} 首要污染物={d.get('primary_pollutant')}"


def chk_cities(d):
    assert isinstance(d, list) and len(d) >= 300, f"城市数不足（{len(d) if isinstance(d, list) else 'N/A'}）"
    aqis = [r["aqi"] for r in d if is_num(r.get("aqi"))]
    assert aqis == sorted(aqis, reverse=True), "未按 AQI 降序"
    assert all(r.get("province") for r in d), "province 字段缺失"
    return f"{len(d)} 城，AQI 区间 {min(aqis)}~{max(aqis)}"


def chk_trend(d):
    s = d.get("series") or []
    assert len(s) >= 30, f"序列过短（{len(s)}）"
    r0 = s[0]
    assert "stat_time" in r0 and is_num(r0.get("pm25_avg")), "字段缺失"
    return f"{d.get('city')} {d.get('granularity')} 粒度 {len(s)} 个点"


def chk_predict_next(d):
    assert isinstance(d, dict), "未返回对象"
    v = d.get("pm25_predicted")
    assert is_num(v) and 0 <= v <= 1000, f"pm25_predicted 非法（{v}）"
    assert d.get("level") and d.get("health_tip"), "等级/健康提示缺失"
    assert d.get("stale") is not None and d.get("age_hours") is not None, "新鲜度标记缺失"
    return f"预测 {v} μg/m³（{d['level']}），目标 {d.get('target_time')}，滞后 {d['age_hours']}h"


def chk_compare(d):
    s = d.get("series") or []
    assert len(s) >= 10, f"序列过短（{len(s)}）"
    both = [r for r in s if is_num(r.get("pm25_actual")) and is_num(r.get("pm25_predicted"))]
    assert len(both) >= 10, "实际/预测成对数据不足"
    err = sum(abs(r["pm25_actual"] - r["pm25_predicted"]) for r in both) / len(both)
    return f"{len(s)} 个点，平均绝对误差 {err:.2f} μg/m³"


def chk_calendar(d):
    s = d.get("series") or []
    assert len(s) >= 300, f"日历点位不足（{len(s)}）"
    assert all(len(str(r.get("stat_date"))) == 10 for r in s), "stat_date 非 YYYY-MM-DD"
    lv = {r.get("level") for r in s}
    return f"{len(s)} 天，覆盖 {len(lv)} 个等级"


def chk_model_info(d):
    assert isinstance(d, list) and len(d) >= 6, f"模型组数不足（{len(d) if isinstance(d, list) else 'N/A'}）"
    assert all(is_num(r.get("r2")) for r in d), "r2 缺失"
    assert d[0]["r2"] >= d[-1]["r2"], "未按 R2 降序"
    best = [r for r in d if r.get("is_best") == 1]
    assert best, "无最优模型标记"
    return f"{len(d)} 组实验，最高 R²={d[0]['r2']}，最优 {best[0]['model_name']}"


def chk_importance(d):
    assert isinstance(d, list) and len(d) >= 10, f"特征数不足（{len(d) if isinstance(d, list) else 'N/A'}）"
    imps = [r["importance"] for r in d]
    assert imps == sorted(imps, reverse=True), "未按重要性降序"
    assert len({r["model_name"] for r in d}) == 1, "混入多个模型的特征"
    return f"{d[0]['model_name']} Top{len(d)}，首位 {d[0]['feature_name']}"


def chk_analysis(d):
    assert isinstance(d, list) and len(d) >= 300, f"城市数不足（{len(d) if isinstance(d, list) else 'N/A'}）"
    assert all(r.get("min_time") and r.get("max_time") for r in d), "时间范围缺失"
    prov = {r.get("province") for r in d if r.get("province")}
    return f"{len(d)} 城 / {len(prov)} 省"


def chk_trend_month(d):
    """月粒度专项：前端有「月」按钮，必须真有数据且无重复点。"""
    s = d.get("series") or []
    assert len(s) >= 6, f"月粒度序列过短（{len(s)}）"
    times = [str(r.get("stat_time")) for r in s]
    assert all(t.endswith("-01") for t in times), "月粒度 stat_time 非月初（应为 YYYY-MM-01）"
    assert len(set(times)) == len(times), f"月粒度存在重复点（{len(times)} 行 / {len(set(times))} 唯一）"
    return f"{d.get('city')} month 粒度 {len(s)} 个点（无重复）"


def chk_index(raw):
    assert "echarts" in raw.lower(), "首页未引用 ECharts"
    assert "<html" in raw.lower(), "非 HTML 页面"
    return "首页模板渲染正常"


CASES = [
    ("A1", "实时 AQI 详情", "/api/aqi/realtime", {"city": "北京市"}, chk_realtime, "T1 实时监测"),
    ("A2", "全国城市排行榜", "/api/aqi/cities", None, chk_cities, "T1 实时监测"),
    ("A3", "历史趋势", "/api/trend", {"city": "北京", "granularity": "day"}, chk_trend, "T2 历史分析"),
    ("A6", "污染日历", "/api/calendar", {"city": "北京", "year": "2014"}, chk_calendar, "T2 历史分析"),
    ("A4", "下一小时预测", "/api/predict/next", {"city": "北京"}, chk_predict_next, "T3 预测服务"),
    ("A5", "实际 vs 预测", "/api/predict/compare", {"city": "北京", "hours": "72"}, chk_compare, "T3 预测服务"),
    ("A7", "模型评估指标", "/api/model/info", None, chk_model_info, "T4 模型评估"),
    ("A8", "特征重要性", "/api/model/importance", None, chk_importance, "T4 模型评估"),
    ("A9", "系统总览", "/api/overview", None, chk_overview, "T5 系统支撑"),
    ("A10", "分析城市字典", "/api/cities/analysis", None, chk_analysis, "T5 系统支撑"),
]

# 同一接口的多参数补充校验（不计入 10 个接口的通过率，单独展示）
EXTRA_CASES = [
    ("A3-m", "历史趋势（月粒度）", "/api/trend",
     {"city": "北京", "granularity": "month"}, chk_trend_month, "T2 历史分析"),
]


def probe(no, name, path, params, check, typ):
    rec = {"no": no, "name": name, "path": path, "type": typ,
           "status": None, "code": None, "ms": None,
           "passed": False, "detail": ""}
    try:
        status, raw, ms = http_get(path, params)
        rec["status"], rec["ms"] = status, ms
        body = json.loads(raw)
        rec["code"] = body.get("code")
        if status != 200:
            raise AssertionError(f"HTTP {status}")
        if body.get("code") != 200:
            raise AssertionError(f"业务码 {body.get('code')}：{body.get('msg')}")
        data = body.get("data")
        if data in (None, [], {}):
            raise AssertionError(f"data 为空（msg={body.get('msg')}）")
        rec["detail"] = check(data)
        rec["passed"] = True
    except Exception as e:
        rec["detail"] = f"{type(e).__name__}: {e}"
    return rec


def run():
    rows = [probe(*c) for c in CASES]
    extras = [probe(*c) for c in EXTRA_CASES]

    # 页面路由（不计入接口通过率，单独记录）
    page = {"no": "-", "name": "首页", "path": "/", "type": "页面路由",
            "status": None, "code": None, "ms": None, "passed": False, "detail": ""}
    try:
        status, raw, ms = http_get("/")
        page.update(status=status, ms=ms)
        page["detail"] = chk_index(raw)
        page["passed"] = status == 200
    except Exception as e:
        page["detail"] = f"{type(e).__name__}: {e}"

    total = len(rows)
    ok = sum(1 for r in rows if r["passed"])
    rate = ok / total * 100
    lats = [r["ms"] for r in rows if r["ms"] is not None]

    summary = {
        "base": BASE,
        "time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "total": total, "passed": ok, "failed": total - ok,
        "pass_rate": round(rate, 1),
        "avg_ms": int(sum(lats) / len(lats)) if lats else None,
        "max_ms": max(lats) if lats else None,
        "by_type": {},
        "page": page, "rows": rows, "extras": extras,
    }
    for r in rows:
        b = summary["by_type"].setdefault(r["type"], {"total": 0, "passed": 0})
        b["total"] += 1
        b["passed"] += 1 if r["passed"] else 0

    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)

    # ---------- 控制台输出 ----------
    print("=" * 78)
    print(f"核心接口联调结果  {BASE}  {summary['time']}")
    print("=" * 78)
    print(f"{'编号':<5}{'接口':<22}{'类型':<12}{'HTTP':<6}{'耗时':<8}{'结果'}")
    for r in rows:
        print(f"{r['no']:<5}{r['path']:<22}{r['type']:<12}"
              f"{str(r['status']):<6}{str(r['ms']) + 'ms':<8}"
              f"{'PASS' if r['passed'] else 'FAIL'}")
        print(f"      └ {r['detail']}")
    print("-" * 78)
    for t, b in summary["by_type"].items():
        print(f"  {t}: {b['passed']}/{b['total']}")
    print("-" * 78)
    print(f"  页面路由 GET / : {'PASS' if page['passed'] else 'FAIL'} ({page['status']}, {page['ms']}ms)")
    for r in extras:
        print(f"  补充校验 {r['no']} {r['name']}: "
              f"{'PASS' if r['passed'] else 'FAIL'} —— {r['detail']}")
    print(f"  接口通过率：{ok}/{total} = {rate:.1f}%   平均耗时 {summary['avg_ms']}ms   最大 {summary['max_ms']}ms")
    print(f"  明细已写入：{OUT}")
    print("=" * 78)
    return 0 if (ok == total and all(e["passed"] for e in extras)) else 1


if __name__ == "__main__":
    sys.exit(run())

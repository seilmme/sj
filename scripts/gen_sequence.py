# -*- coding: utf-8 -*-
"""生成系统核心功能时序图 SVG（对应论文第4章 4.1/4.6/4.7 节）。"""
import os

W, H = 1000, 880
cols = {
    "user": 95,
    "web": 255,
    "flask": 415,
    "sched": 565,
    "source": 705,
    "mysql": 860,
}
FONT = "'Microsoft YaHei','SimHei',sans-serif"

parts = []
parts.append(f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" font-family="{FONT}">')
parts.append('<rect x="0" y="0" width="%d" height="%d" fill="#ffffff"/>' % (W, H))

# 标题
parts.append(f'<text x="{W/2}" y="34" text-anchor="middle" font-size="20" font-weight="700" fill="#1a1a1a">系统核心功能时序图</text>')
parts.append(f'<text x="{W/2}" y="54" text-anchor="middle" font-size="12" fill="#666">城市空气质量监测预测系统 · 实时监测 / 短时预测 / 后台采集</text>')

# 参与者顶部方框
actors = [
    ("user", "用户\n(浏览器)"),
    ("web", "前端\n(ECharts)"),
    ("flask", "Flask 服务\n(9 REST API)"),
    ("sched", "APScheduler\n定时调度"),
    ("source", "cnemc\n数据源"),
    ("mysql", "MySQL\n业务库"),
]
box_w, box_h, box_y = 120, 44, 66
for key, label in actors:
    cx = cols[key]
    x = cx - box_w / 2
    parts.append(f'<rect x="{x:.0f}" y="{box_y}" width="{box_w}" height="{box_h}" rx="6" fill="#E8F0FE" stroke="#4285F4" stroke-width="1.5"/>')
    lines = label.split("\n")
    for i, ln in enumerate(lines):
        ly = box_y + 18 + i * 16
        parts.append(f'<text x="{cx:.0f}" y="{ly}" text-anchor="middle" font-size="12" font-weight="600" fill="#1a3a6b">{ln}</text>')

# 生命线
life_top, life_bottom = 112, H - 40
for key, _ in actors:
    cx = cols[key]
    parts.append(f'<line x1="{cx:.0f}" y1="{life_top}" x2="{cx:.0f}" y2="{life_bottom}" stroke="#999" stroke-width="1" stroke-dasharray="5,4"/>')

# 辅助：分区标题
def section_title(y, text, color="#2b6cb0"):
    parts.append(f'<text x="20" y="{y}" font-size="14" font-weight="700" fill="{color}">{text}</text>')

# 辅助：消息（水平线 + 末端箭头 + 线上文字）
def msg(x1, x2, y, text, color="#333", dashed=False):
    dash = ' stroke-dasharray="6,4"' if dashed else ''
    parts.append(f'<line x1="{x1:.0f}" y1="{y}" x2="{x2:.0f}" y2="{y}" stroke="{color}" stroke-width="1.6"{dash}/>')
    # 箭头三角（指向 x2）
    if x2 >= x1:
        ax, d = x2, -1
    else:
        ax, d = x2, 1
    parts.append(f'<polygon points="{ax:.0f},{y-5} {ax+d*9:.0f},{y} {ax:.0f},{y+5}" fill="{color}"/>')
    # 文字居中（偏向起点一侧避免压箭头）
    tx = (x1 + x2) / 2
    parts.append(f'<text x="{tx:.0f}" y="{y-8}" text-anchor="middle" font-size="12" fill="#222">{text}</text>')

# 辅助：自调用激活（小矩形 + 折回箭头）
def self_call(cx, y, text):
    bw = 14
    parts.append(f'<rect x="{cx:.0f}" y="{y-6}" width="{bw}" height="34" fill="none" stroke="#e07b00" stroke-width="1.4"/>')
    parts.append(f'<line x1="{cx:.0f}" y1="{y}" x2="{cx+bw:.0f}" y2="{y}" stroke="#e07b00" stroke-width="1.4"/>')
    parts.append(f'<polygon points="{cx+bw:.0f},{y-5} {cx+bw-9:.0f},{y} {cx+bw:.0f},{y+5}" fill="#e07b00"/>')
    parts.append(f'<text x="{cx+bw+6:.0f}" y="{y-2}" font-size="11.5" fill="#a85b00">{text}</text>')

# 辅助：激活条（接收方 lifeline 上的窄矩形）
def activation(key, y1, y2, fill="#cfe2ff"):
    cx = cols[key]
    parts.append(f'<rect x="{cx-5:.0f}" y="{y1:.0f}" width="10" height="{y2-y1:.0f}" fill="{fill}" stroke="#7aa7e0" stroke-width="0.8"/>')

# ===== 序列 A：实时监测与历史查询 =====
section_title(140, "核心功能一：实时监测与历史查询")
y = 170
msg(cols["user"], cols["web"], y, "1 选择城市 / 打开实时监测页"); y += 30
msg(cols["web"], cols["flask"], y, '2 GET /api/aqi/realtime?city=')
activation("flask", y, y + 90); activation("mysql", y + 28, y + 60); y += 30
msg(cols["flask"], cols["mysql"], y, "3 查询 ads_aqi_realtime / dws 表"); y += 30
msg(cols["mysql"], cols["flask"], y, "4 返回 AQI / PM2.5 / 等级"); y += 30
msg(cols["flask"], cols["web"], y, "5 返回 JSON 数据"); y += 30
msg(cols["web"], cols["user"], y, "6 ECharts 渲染仪表盘/趋势/日历")

# ===== 序列 B：短时预测查询 =====
section_title(420, "核心功能二：短时预测查询（下一小时）")
y = 450
msg(cols["user"], cols["web"], y, "1 选择城市查看短时预测"); y += 30
msg(cols["web"], cols["flask"], y, '2 GET /api/predict/next?city=')
activation("flask", y, y + 90); activation("mysql", y + 28, y + 60); y += 30
msg(cols["flask"], cols["mysql"], y, "3 查询 ads_forecast / ads_prediction"); y += 30
msg(cols["mysql"], cols["flask"], y, "4 返回预测 PM2.5 / AQI"); y += 30
msg(cols["flask"], cols["web"], y, "5 返回 JSON 数据"); y += 30
msg(cols["web"], cols["user"], y, "6 ECharts 双线预测对比图")

# ===== 序列 C：后台定时实时采集 =====
section_title(700, "核心功能三：后台定时实时采集（APScheduler 驱动）")
y = 732
self_call(cols["sched"], y, "1 APScheduler 定时触发(每30min)")
activation("sched", y - 6, y + 96); y += 36
msg(cols["sched"], cols["source"], y, "2 POST GetAllAQIPublishLive", color="#b35900")
activation("source", y - 4, y + 30, fill="#ffe0b3"); y += 34
msg(cols["source"], cols["sched"], y, "3 返回 341 城 实时浓度", color="#b35900"); y += 34
msg(cols["sched"], cols["mysql"], y, "4 aggregate() 算国标 AQI 写入 ads_aqi_realtime", color="#b35900")
activation("mysql", y - 4, y + 26, fill="#ffe0b3"); y += 34
self_call(cols["sched"], y, "5 调度完成 / 更新 dim_city")

# 图例
lx, ly = 20, H - 18
parts.append(f'<text x="{lx}" y="{ly}" font-size="11" fill="#888">说明：实线箭头表示同步消息调用；橙色为后台采集链路；预测查询读取离线训练固化的 ads_forecast 表，无需实时调用模型。</text>')

parts.append('</svg>')

out = r"E:\gingz\biyesheji\docs\时序图.svg"
with open(out, "w", encoding="utf-8") as f:
    f.write("\n".join(parts))
print("written", out, os.path.getsize(out), "bytes")

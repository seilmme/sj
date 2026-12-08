// charts.js —— ECharts 图表配置构造器
// 统一走 inst()：同一 DOM 复用已有实例，避免反复刷新时重复 init
// （ECharts 会对同一 DOM 二次 init 告警并泄漏实例），刷新时 notMerge 覆盖旧配置。

function inst(dom) {
  return echarts.getInstanceByDom(dom) || echarts.init(dom);
}

const C_BLUE = "#2a8bf2";
const C_TEAL = "#10b3a3";
const C_GRID = "#eef3fa";
const C_AXIS = "#8ba0b8";

function axisStyle(extra) {
  return Object.assign({
    axisLine: { lineStyle: { color: "#dbe6f3" } },
    axisTick: { show: false },
    axisLabel: { color: C_AXIS, fontSize: 11 },
    splitLine: { lineStyle: { color: C_GRID, type: "dashed" } }
  }, extra || {});
}

const Charts = {
  gauge(dom, aqi, level, color) {
    const chart = inst(dom);
    // 指针颜色跟随等级；无数据时用中性灰
    const pointerColor = (color && color !== "#999999") ? color : "#9fb2c8";
    chart.setOption({
      series: [{
        type: "gauge", min: 0, max: 500, splitNumber: 5,
        radius: "92%",
        startAngle: 210, endAngle: -30,
        axisLine: {
          lineStyle: {
            width: 16,
            color: [[0.1, "#00c46a"], [0.2, "#f2d21b"], [0.3, "#ff8b2c"],
                    [0.4, "#f04438"], [0.6, "#9c1d5c"], [1, "#7a1029"]]
          }
        },
        axisTick: { distance: -16, length: 5, lineStyle: { color: "#fff", width: 1 } },
        splitLine: { distance: -16, length: 16, lineStyle: { color: "#fff", width: 2 } },
        axisLabel: { distance: 22, color: C_AXIS, fontSize: 11 },
        pointer: { width: 5, length: "62%", itemStyle: { color: pointerColor } },
        anchor: { show: true, size: 12, itemStyle: { color: pointerColor } },
        detail: {
          formatter: "{value}", fontSize: 38, fontWeight: "bold",
          color: "#10233f", offsetCenter: [0, "58%"]
        },
        title: { offsetCenter: [0, "82%"], fontSize: 14, color: "#6b7c93" },
        data: [{ value: aqi || 0, name: level || "暂无数据" }]
      }]
    }, true);
    return chart;
  },

  trend(dom, rows) {
    const chart = inst(dom);
    const x = rows.map(r => r.stat_time);
    const avg = rows.map(r => r.pm25_avg);
    const max = rows.map(r => r.pm25_max);
    chart.setOption({
      color: [C_BLUE, C_TEAL],
      tooltip: {
        trigger: "axis",
        backgroundColor: "rgba(16,35,63,.92)", borderWidth: 0,
        textStyle: { color: "#eaf4ff", fontSize: 12 },
        axisPointer: { type: "line", lineStyle: { color: "#b9cde6" } }
      },
      legend: { data: ["PM2.5 均值", "PM2.5 峰值"], top: 4, right: 12,
                icon: "roundRect", itemWidth: 12, itemHeight: 4,
                textStyle: { color: "#5b718c", fontSize: 12 } },
      grid: { left: 52, right: 26, top: 52, bottom: 64 },
      dataZoom: [
        { type: "inside" },
        { type: "slider", height: 20, bottom: 10, borderColor: "transparent",
          backgroundColor: "#f4f8fd", fillerColor: "rgba(42,139,242,.12)",
          handleStyle: { color: "#fff", borderColor: "#b9cde6" },
          textStyle: { color: C_AXIS, fontSize: 10 } }
      ],
      xAxis: axisStyle({ type: "category", data: x, boundaryGap: false }),
      yAxis: axisStyle({ type: "value", name: "μg/m³",
                         nameTextStyle: { color: C_AXIS, fontSize: 11 } }),
      series: [
        { name: "PM2.5 均值", type: "line", data: avg, showSymbol: false,
          smooth: true, lineStyle: { width: 2.4 },
          areaStyle: { opacity: .16,
            color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
              { offset: 0, color: C_BLUE }, { offset: 1, color: "rgba(42,139,242,0)" }])
          } },
        { name: "PM2.5 峰值", type: "line", data: max, showSymbol: false,
          smooth: true, lineStyle: { width: 2, type: "dashed" } }
      ]
    }, true);
    return chart;
  },

  compare(dom, rows) {
    const chart = inst(dom);
    const x = rows.map(r => r.target_time);
    const act = rows.map(r => r.pm25_actual);
    const pred = rows.map(r => r.pm25_predicted);
    chart.setOption({
      color: [C_BLUE, "#f2994a"],
      tooltip: {
        trigger: "axis",
        backgroundColor: "rgba(16,35,63,.92)", borderWidth: 0,
        textStyle: { color: "#eaf4ff", fontSize: 12 }
      },
      legend: { data: ["实际值", "预测值"], top: 4, right: 12,
                icon: "roundRect", itemWidth: 12, itemHeight: 4,
                textStyle: { color: "#5b718c", fontSize: 12 } },
      grid: { left: 52, right: 22, top: 50, bottom: 56 },
      dataZoom: [{ type: "inside" },
                 { type: "slider", height: 18, bottom: 8,
                   borderColor: "transparent", backgroundColor: "#f4f8fd",
                   fillerColor: "rgba(42,139,242,.12)",
                   textStyle: { color: C_AXIS, fontSize: 10 } }],
      xAxis: axisStyle({ type: "category", data: x, boundaryGap: false }),
      yAxis: axisStyle({ type: "value", name: "μg/m³",
                         nameTextStyle: { color: C_AXIS, fontSize: 11 } }),
      series: [
        { name: "实际值", type: "line", data: act, showSymbol: false,
          smooth: true, lineStyle: { width: 2.2 } },
        { name: "预测值", type: "line", data: pred, showSymbol: false,
          smooth: true, lineStyle: { width: 2, type: "dashed" } }
      ]
    }, true);
    return chart;
  },

  importance(dom, rows) {
    const chart = inst(dom);
    const names = rows.map(r => r.feature_name).reverse();
    const vals = rows.map(r => r.importance).reverse();
    chart.setOption({
      tooltip: {
        trigger: "axis", axisPointer: { type: "shadow" },
        backgroundColor: "rgba(16,35,63,.92)", borderWidth: 0,
        textStyle: { color: "#eaf4ff", fontSize: 12 }
      },
      grid: { left: 132, right: 26, top: 16, bottom: 24 },
      xAxis: axisStyle({ type: "value", splitLine: { show: false } }),
      yAxis: axisStyle({ type: "category", data: names,
                         splitLine: { show: false },
                         axisLabel: { color: "#5b718c", fontSize: 11 } }),
      series: [{
        type: "bar", data: vals, barWidth: 12,
        itemStyle: {
          borderRadius: [0, 6, 6, 0],
          color: new echarts.graphic.LinearGradient(0, 0, 1, 0, [
            { offset: 0, color: "#7fb2f8" }, { offset: 1, color: C_TEAL }])
        }
      }]
    }, true);
    return chart;
  },

  calendar(dom, rows, year) {
    const chart = inst(dom);
    const data = rows.map(r => [r.stat_date, r.aqi_avg]);
    chart.setOption({
      tooltip: {
        formatter: p => `${p.data[0]}<br/>AQI <b>${p.data[1]}</b>`,
        backgroundColor: "rgba(16,35,63,.92)", borderWidth: 0,
        textStyle: { color: "#eaf4ff", fontSize: 12 }
      },
      visualMap: {
        min: 0, max: 300, calculable: true, orient: "horizontal",
        left: "center", top: 12, itemWidth: 14, itemHeight: 130,
        textStyle: { color: C_AXIS, fontSize: 11 },
        inRange: { color: ["#00c46a", "#f2d21b", "#ff8b2c",
                           "#f04438", "#9c1d5c", "#7a1029"] }
      },
      calendar: {
        range: String(year), cellSize: ["auto", 17], top: 66,
        left: 52, right: 24, bottom: 20,
        splitLine: { lineStyle: { color: "#e7eff9" } },
        itemStyle: { color: "#fff", borderColor: "#f4f8fd", borderWidth: 2 },
        dayLabel: { color: C_AXIS, fontSize: 11 },
        monthLabel: { color: "#5b718c", fontSize: 11 },
        yearLabel: { color: "#37557a", fontSize: 12 }
      },
      series: [{
        type: "heatmap", coordinateSystem: "calendar", data: data,
        itemStyle: { borderRadius: 3 }
      }]
    }, true);
    return chart;
  }
};

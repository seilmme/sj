// ============================================================
// app.js —— 前端交互逻辑
// 模块：图表注册 / 城市选择 / 实时监测 / 趋势 / 预测 / 日历 / 公告 / 账号
// ============================================================
const API = "/api";
const CSRF = $('meta[name="csrf-token"]').attr("content") || "";
const IS_ADMIN = document.body.dataset.role === "admin";
const UID = document.body.dataset.uid || "guest";

let CITY = "北京";            // 历史/预测/日历页使用的分析城市
let RT_CITIES = [];           // 实时全国城市列表
let ANALYSIS = [];            // 分析城市列表（含近期真实数据城市与数据时间范围）
let NOTICES = [];             // 公告缓存（前台可见）
let charts = {};              // 图表实例注册表，便于 resize
let NOTICE_PAGE = 1;
const NOTICE_PAGE_SIZE = 6;

// 写操作统一带 CSRF Token；会话过期时跳登录页
$.ajaxSetup({
  beforeSend: function (xhr, settings) {
    if (!/^(GET|HEAD|OPTIONS)$/i.test(settings.type || "GET")) {
      xhr.setRequestHeader("X-CSRF-Token", CSRF);
    }
  }
});
$(document).ajaxError(function (_e, xhr) {
  if (xhr.status === 401) location.href = "/login";
});

function reg(key, chart) { charts[key] = chart; }
function resizeAll() { Object.values(charts).forEach(c => c && c.resize()); }
window.addEventListener("resize", resizeAll);

// 数值展示：空值统一 "—"；浮点最多保留 1 位小数
function fmt(n, digits) {
  if (n === null || n === undefined || n === "") return "—";
  const v = Number(n);
  if (Number.isNaN(v)) return n;
  const d = (digits === undefined) ? 1 : digits;
  return Number.isInteger(v) ? v : Number(v.toFixed(d));
}
function pad2(n) { return String(n).padStart(2, "0"); }

// HTML 转义：所有拼接进模板字符串的外部文本都必须经过它
function esc(v) {
  return String(v === null || v === undefined ? "" : v)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function fmtISO(d) {
  return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;
}

// 公告时间：今天显示 HH:mm，其它显示 MM-DD HH:mm
function fmtWhen(s) {
  if (!s) return "";
  const str = String(s);
  const d = new Date(str.replace(" ", "T"));
  if (Number.isNaN(d.getTime())) return str.slice(0, 16);
  const now = new Date();
  const sameDay = d.toDateString() === now.toDateString();
  return sameDay
    ? `${pad2(d.getHours())}:${pad2(d.getMinutes())}`
    : `${pad2(d.getMonth() + 1)}-${pad2(d.getDate())} ${pad2(d.getHours())}:${pad2(d.getMinutes())}`;
}

// ---------- 轻提示 ----------
let toastTimer = null;
function toast(msg, type) {
  const $t = $("#toast").text(msg).removeClass("ok err").addClass("show");
  if (type) $t.addClass(type);
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => $t.removeClass("show"), 2600);
}

function apiErr(xhr, fallback) {
  return (xhr && xhr.responseJSON && xhr.responseJSON.msg) || fallback || "操作失败，请稍后重试";
}

// ---------- 弹窗 ----------
function openModal(id) {
  $("#" + id).addClass("open").attr("aria-hidden", "false");
  $("body").css("overflow", "hidden");
}
function closeModal(id) {
  $("#" + id).removeClass("open").attr("aria-hidden", "true");
  if (!$(".modal.open").length) $("body").css("overflow", "");
}

// ---------- 总览：年份 + 数据资产 ----------
function fmtInt(n) {
  const v = Number(n);
  if (!Number.isFinite(v)) return "—";
  return v.toString().replace(/\B(?=(\d{3})+(?!\d))/g, ",");
}

function renderAssets(o) {
  if (!o) return;
  $("#asRecords").text(fmtInt(o.total_records));
  $("#asCities").text(fmtInt(o.realtime_count));
  const bm = o.best_model;
  if (bm && bm.r2 !== null && bm.r2 !== undefined) {
    $("#asR2").text(Number(bm.r2).toFixed(3));
    const ab = bm.ablation ? " · " + bm.ablation : "";
    $("#asModel").text((bm.model_name || "最优模型") + ab);
  } else {
    $("#asR2").text("—");
    $("#asModel").text("等待模型评估结果");
  }
  const nt = o.notice || {};
  $("#asNotice").text(fmtInt(nt.active || 0));
  $("#asNoticeSub").text("含预警 " + (nt.urgent || 0) + " 条");
}

function loadOverview() {
  $.getJSON(API + "/overview", d => {
    if (d.code !== 200) return;
    const years = (d.data.calendar_years || []).map(Number);
    const ys = $("#yearSel").empty();
    years.forEach(y => ys.append(`<option value="${y}">${y}</option>`));
    if (years.length) ys.val(Math.max(...years));
    else ys.append(`<option value="2014">2014</option>`);
    renderAssets(d.data);
  });
  loadAnalysisCities();
}

// ---------- 分析城市（省份 → 具体城市 两级联动） ----------
function loadAnalysisCities() {
  $.getJSON(API + "/cities/analysis", d => {
    if (d.code !== 200) return;
    ANALYSIS = d.data || [];
    if (!ANALYSIS.length) {
      ANALYSIS = [{ city: CITY, province: "", min_time: "",
                    max_time: "", n: 0 }];
    }
    const provinces = [...new Set(ANALYSIS.map(c => c.province || "其他"))].sort();
    const psel = $("#anaProvSel").empty();
    provinces.forEach(p => psel.append(`<option value="${esc(p)}">${esc(p)}</option>`));
    const cur = ANALYSIS.find(c => c.city === CITY);
    const prefProv = (cur && provinces.includes(cur.province))
      ? cur.province : provinces[0];
    psel.val(prefProv);
    renderAnalysisCityOptions(prefProv);
    applyRangeToInputs();
  });
}

function renderAnalysisCityOptions(prov) {
  const cities = ANALYSIS.filter(c => (c.province || "其他") === prov)
                         .map(c => c.city).sort();
  const sel = $("#citySel").empty();
  cities.forEach(c => sel.append(`<option value="${esc(c)}">${esc(c)}</option>`));
  const pref = cities.includes(CITY) ? CITY : cities[0];
  sel.val(pref);
  CITY = pref;
}

function applyRangeToInputs() {
  const cur = ANALYSIS.find(c => c.city === CITY) || {};
  const mode = $("#rangeSel").val();
  const maxD = (cur.max_time || "").slice(0, 10);
  if (!maxD) { $("#tStart").val(""); $("#tEnd").val(""); return; }
  if (mode === "recent") {
    const mx = new Date(maxD + "T00:00:00");
    $("#tStart").val(fmtISO(new Date(mx.getTime() - 29 * 86400000)));
    $("#tEnd").val(maxD);
  } else {
    $("#tStart").val((cur.min_time || "").slice(0, 10));
    $("#tEnd").val(maxD);
  }
}

// ============================================================
// 公告：顶部轮播（类天气预报）+ 速览卡 + 公告中心
// ============================================================
// 已读状态存本地（按账号隔离，换账号互不影响）
const READ_KEY = "airq_read_notice_" + UID;

function readIds() {
  try { return new Set(JSON.parse(localStorage.getItem(READ_KEY) || "[]")); }
  catch (e) { return new Set(); }
}
function saveReadIds(set) {
  try { localStorage.setItem(READ_KEY, JSON.stringify([...set])); } catch (e) { /* 隐私模式忽略 */ }
}
function isUnread(n) { return !readIds().has(String(n.id)); }

function markNoticeRead(id) {
  const s = readIds();
  if (s.has(String(id))) return;
  s.add(String(id));
  saveReadIds(s);
  updateNoticeDot();
  renderNoticeList();
}

function updateNoticeDot() {
  const n = NOTICES.filter(isUnread).length;
  $("#noticeDot").toggleClass("on", n > 0).text(n > 99 ? "99+" : String(n));
}

function loadNotices() {
  $.getJSON(API + "/notice", { limit: 100 }, d => {
    if (d.code !== 200) return;
    NOTICES = d.data || [];
    renderTicker();
    renderNoticeBoard();
    renderNoticeList();
    updateNoticeDot();
  });
}

function renderTicker() {
  const $track = $("#noticeTicker").empty();
  const list = NOTICES.slice(0, 6);
  if (!list.length) {
    $track.html(`<span class="ns-item on"><i class="ns-dot"></i>暂无公告</span>`);
    return;
  }
  list.forEach((n, i) => {
    $track.append(
      `<span class="ns-item lv-${esc(n.level)}${i === 0 ? " on" : ""}" data-id="${n.id}">`
      + `<i class="ns-dot"></i><span class="ns-text">${esc(n.title)}</span>`
      + `<span class="ns-time">${esc(n.level_text)} · ${esc(fmtWhen(n.publish_time))}</span></span>`);
  });
  $track.find(".ns-item").on("click", function () { openNotice($(this).data("id")); });
}

let tickerIdx = 0;
setInterval(() => {
  const $items = $("#noticeTicker .ns-item");
  if ($items.length < 2 || $("#noticeStrip").data("hover")) return;
  tickerIdx = (tickerIdx + 1) % $items.length;
  $items.removeClass("on").eq(tickerIdx).addClass("on");
}, 5200);
$("#noticeStrip").on("mouseenter", function () { $(this).data("hover", 1); })
  .on("mouseleave", function () { $(this).data("hover", 0); });

function renderNoticeBoard() {
  const $box = $("#noticeBoard");
  if (!NOTICES.length) { $box.html(`<div class="empty">暂无公告</div>`); return; }
  $box.html(NOTICES.slice(0, 4).map(n =>
    `<div class="nb-item lv-${esc(n.level)}${isUnread(n) ? " unread" : ""}" data-id="${n.id}">
       <span class="nb-flag"></span>
       <div class="nb-main">
         <div class="nb-title">${n.is_top ? '<span class="pin-badge">置顶</span> ' : ""}${esc(n.title)}</div>
         <div class="nb-time">${esc(n.level_text)} · ${esc(fmtWhen(n.publish_time))}</div>
       </div>
     </div>`).join(""));
  $box.find(".nb-item").on("click", function () { openNotice($(this).data("id")); });
}

// 公告中心：级别筛选 + 关键词搜索 + 分页
let noticeLevel = "all";
function filteredNotices() {
  const kw = ($("#noticeSearch").val() || "").trim().toLowerCase();
  return NOTICES.filter(n => {
    if (noticeLevel !== "all" && n.level !== noticeLevel) return false;
    if (!kw) return true;
    return (n.title + " " + n.content).toLowerCase().includes(kw);
  });
}

function renderNoticeList() {
  const rows = filteredNotices();
  const totalPages = Math.max(1, Math.ceil(rows.length / NOTICE_PAGE_SIZE));
  NOTICE_PAGE = Math.min(NOTICE_PAGE, totalPages);
  const start = (NOTICE_PAGE - 1) * NOTICE_PAGE_SIZE;
  const pageRows = rows.slice(start, start + NOTICE_PAGE_SIZE);

  const $grid = $("#noticeList");
  if (!rows.length) {
    $grid.html(`<div class="empty">没有匹配的公告</div>`);
    $("#noticePager").empty();
    return;
  }
  $grid.html(pageRows.map(n => {
    const acts = IS_ADMIN ? `
      <span class="nc-actions">
        <button class="nc-act edit" data-act="edit" data-id="${n.id}" title="编辑">
          <svg viewBox="0 0 24 24" fill="none"><path d="M14.5 5.5 18.5 9.5 9 19H5v-4z" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"/></svg>
        </button>
        <button class="nc-act del" data-act="del" data-id="${n.id}" title="删除">
          <svg viewBox="0 0 24 24" fill="none"><path d="M5 7h14M9 7V5h6v2M7 7l.8 12h8.4L17 7" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>
        </button>
      </span>` : "";
    return `<article class="notice-card lv-${esc(n.level)}${isUnread(n) ? " unread" : ""}" data-id="${n.id}">
      <div class="nc-top">
        <span class="lv-badge lv-${esc(n.level)}">${esc(n.level_text)}</span>
        ${n.is_top ? '<span class="pin-badge">置顶</span>' : ""}
        ${n.city ? `<span class="card-tag">${esc(n.city)}</span>` : ""}
      </div>
      <h3 class="nc-title">${esc(n.title)}</h3>
      <p class="nc-text">${esc(n.content)}</p>
      <div class="nc-foot">
        <span>${esc(fmtWhen(n.publish_time))}</span>
        <span>·</span>
        <span>${esc(n.publisher || "system")}</span>
        <span class="spacer"></span>
        ${acts}
      </div>
    </article>`;
  }).join(""));

  // 分页
  let pager = "";
  if (totalPages > 1) {
    pager += `<button class="page-btn" data-p="${NOTICE_PAGE - 1}" ${NOTICE_PAGE === 1 ? "disabled" : ""}>上一页</button>`;
    for (let i = 1; i <= totalPages; i++) {
      pager += `<button class="page-btn ${i === NOTICE_PAGE ? "on" : ""}" data-p="${i}">${i}</button>`;
    }
    pager += `<button class="page-btn" data-p="${NOTICE_PAGE + 1}" ${NOTICE_PAGE === totalPages ? "disabled" : ""}>下一页</button>`;
  }
  $("#noticePager").html(pager);
}

function openNotice(id) {
  const n = NOTICES.find(x => String(x.id) === String(id));
  if (!n) return;
  markNoticeRead(n.id);
  $("#mnLevel").attr("class", "lv-badge lv-" + n.level).text(n.level_text);
  $("#mnTitle").text(n.title);
  $("#mnMeta").html(`<span>发布：${esc(n.publish_time || "—")}</span>`
    + `<span>发布人：${esc(n.publisher || "system")}</span>`
    + (n.city ? `<span>范围：${esc(n.city)}</span>` : `<span>范围：全国</span>`)
    + `<span>有效期：${n.expire_time ? esc(n.expire_time) : "长期有效"}</span>`);
  $("#mnContent").html(`<p>${esc(n.content).replace(/\n/g, "</p><p>")}</p>`);
  const acts = IS_ADMIN
    ? `<button class="ghost-btn" type="button" id="mnEdit">编辑</button>`
      + `<button class="ghost-btn danger" type="button" id="mnDel">删除</button>`
      + `<button class="primary-btn" type="button" data-close="modalNotice">关闭</button>`
    : `<button class="primary-btn" type="button" data-close="modalNotice">我知道了</button>`;
  $("#mnActions").html(acts);
  $("#mnEdit").on("click", () => { closeModal("modalNotice"); openEditor(n); });
  $("#mnDel").on("click", () => removeNotice(n.id));
  openModal("modalNotice");
}

function openEditor(n) {
  $("#meId").val(n ? n.id : "");
  $("#meTitle").text(n ? "编辑公告" : "发布公告");
  $("#meNoticeTitle").val(n ? n.title : "");
  $("#meContent").val(n ? n.content : "");
  $("#meLevel").val(n ? n.level : "info");
  $("#meCity").val(n && n.city ? n.city : "");
  $("#meTop").val(n && n.is_top ? "1" : "0");
  $("#meExpire").val(n && n.expire_time ? String(n.expire_time).replace(" ", "T").slice(0, 16) : "");
  openModal("modalEditor");
  setTimeout(() => $("#meNoticeTitle").trigger("focus"), 120);
}

function saveNotice() {
  const id = $("#meId").val();
  const payload = {
    title: $("#meNoticeTitle").val(),
    content: $("#meContent").val(),
    level: $("#meLevel").val(),
    city: $("#meCity").val(),
    is_top: $("#meTop").val(),
    expire_time: $("#meExpire").val() || null,
    status: 1
  };
  if (!payload.title.trim()) { toast("请填写公告标题", "err"); return; }
  if (!payload.content.trim()) { toast("请填写公告内容", "err"); return; }
  $.ajax({
    url: API + "/notice" + (id ? "/" + id : ""),
    method: id ? "PUT" : "POST",
    contentType: "application/json",
    data: JSON.stringify(payload)
  }).done(d => {
    if (d.code !== 200) { toast(d.msg || "保存失败", "err"); return; }
    closeModal("modalEditor");
    toast(id ? "公告已更新" : "公告已发布", "ok");
    loadNotices();
  }).fail(xhr => toast(apiErr(xhr, "保存失败"), "err"));
}

function removeNotice(id) {
  if (!window.confirm("确定删除该公告？删除后不可恢复。")) return;
  $.ajax({ url: API + "/notice/" + id, method: "DELETE" })
    .done(d => {
      if (d.code !== 200) { toast(d.msg || "删除失败", "err"); return; }
      closeModal("modalNotice");
      toast("公告已删除", "ok");
      loadNotices();
    })
    .fail(xhr => toast(apiErr(xhr, "删除失败"), "err"));
}

// ---------- Tab1 实时监测（多省市） ----------
function refreshRealtime() {
  $.getJSON(API + "/aqi/cities", d => {
    if (d.code !== 200) return;
    RT_CITIES = d.data || [];
    if (!RT_CITIES.length) {
      $("#healthTip").text("暂无实时数据，请确认采集任务已运行");
      $("#pollutants").empty();
      $("#rankTable").empty();
      $("#distBar").empty();
      $("#distLegend").html(`<span class="dl">暂无数据</span>`);
      $("#distTotal").text("0");
      return;
    }
    $("#kpiCities").text(RT_CITIES.length);
    const newest = RT_CITIES.map(r => r.update_time || "").sort().pop();
    if (newest) $("#kpiTime").text(fmtWhen(newest));
    else $("#kpiTime").text("—");

    const prevProv = $("#provSel").val();
    const prevCity = $("#citySelRt").val();
    const provinces = [...new Set(RT_CITIES.map(r => r.province).filter(Boolean))].sort();
    const provSel = $("#provSel").empty();
    provinces.forEach(p => provSel.append(`<option>${esc(p)}</option>`));
    if (prevProv && provinces.includes(prevProv)) provSel.val(prevProv);
    else if (provinces.includes("北京")) provSel.val("北京");
    renderCityOptions(prevCity);
    renderRanking();
    renderAqiDist();
    const def = $("#citySelRt").val();
    if (!def) { $("#healthTip").text("该省份暂无城市实时数据"); return; }
    loadCityDetail(def);
    maybeLocate();   // 首次进入时按定位自动切换到所在城市
  });
}

function renderCityOptions(prefCity) {
  const p = $("#provSel").val();
  const cities = RT_CITIES.filter(r => r.province === p)
                         .sort((a, b) => b.aqi - a.aqi);
  const sel = $("#citySelRt").empty();
  cities.forEach(c => sel.append(`<option>${esc(c.city)}</option>`));
  const name = prefCity || CITY_RT_CURRENT;
  if (name && cities.some(c => c.city === name)) sel.val(name);
}

let CITY_RT_CURRENT = "";

function renderRanking() {
  const rows = RT_CITIES.slice().sort((a, b) => b.aqi - a.aqi);
  let head = "<thead><tr><th>排名</th><th>省份</th><th>城市</th><th>AQI</th>"
           + "<th>等级</th><th>PM2.5</th><th>首要污染物</th></tr></thead>";
  let body = "<tbody>";
  rows.forEach((r, i) => {
    const c = esc(r.color || "#1f6feb");
    body += `<tr data-city="${esc(r.city)}"><td>${i + 1}</td>`
          + `<td>${esc(r.province)}</td><td>${esc(r.city)}</td>`
          + `<td><span class="aqi-pill" style="background:${c}22;color:#20344d">`
          + `<i style="background:${c}"></i>${r.aqi}</span></td>`
          + `<td>${esc(r.level)}</td><td>${fmt(r.pm25)}</td>`
          + `<td>${esc(fmt(r.primary_pollutant))}</td></tr>`;
  });
  body += "</tbody>";
  $("#rankTable").html(head + body);
  $("#rankTable tbody tr").on("click", function () {
    const c = $(this).data("city");
    if ($("#citySelRt option[value='" + c + "']").length === 0) {
      const row = RT_CITIES.find(r => r.city === c);
      if (row) { $("#provSel").val(row.province); renderCityOptions(c); }
    }
    $("#citySelRt").val(c);
    $("#rankTable tbody tr").removeClass("sel");
    $(this).addClass("sel");
    loadCityDetail(c);
  });
}

function loadCityDetail(city) {
  if (!city) return;
  CITY_RT_CURRENT = city;
  $("#rtTag").text(city);
  $.getJSON(API + "/aqi/realtime", { city: city }, d => {
    if (d.code !== 200 || !d.data) { $("#healthTip").text("暂无该城市实时数据"); return; }
    const r = d.data;
    if (charts.gauge) charts.gauge.dispose();
    charts.gauge = Charts.gauge($("#gauge")[0], r.aqi, r.level, r.color);

    $("#kpiAqi").text(r.aqi == null ? "—" : r.aqi);
    $("#kpiLevel").text(r.level || "—");
    $("#kpiPm25").text(fmt(r.pm25));

    const items = [
      ["PM2.5", r.pm25, 250], ["PM10", r.pm10, 350], ["SO2", r.so2, 500],
      ["NO2", r.no2, 200], ["CO", r.co, 20], ["O3", r.o3, 300]
    ];
    $("#pollutants").html(items.map(([k, v, mx]) =>
      `<div class="prow"><span>${k}</span>
        <div class="bar"><i style="width:${Math.min(100, (Number(v) || 0) / mx * 100)}%"></i></div>
        <b>${fmt(v)}</b></div>`).join(""));
    $("#healthTip").html(
      `<div class="badge" style="background:${esc(r.color)}">${esc(r.level)}</div>` +
      `<div>首要污染物：${esc(fmt(r.primary_pollutant))}</div>` +
      `<div class="tip">${esc(r.health_tip || "")}</div>`);
  });
  loadBrief(city);
}

// ============================================================
// 浏览器定位 -> 自动切换到所在城市（首页实时监测）
// 只在首次进入时尝试一次，之后由用户点「定位到我」主动触发，
// 避免每 5 分钟自动刷新把用户手动选的城市冲掉。
// ============================================================
let GEO_STATE = "";   // "" 未尝试 / "tried" 已尝试 / "ok" 已定位

function maybeLocate() {
  if (GEO_STATE) return;
  GEO_STATE = "tried";
  if (!navigator.geolocation) return;      // 静默降级：保持默认城市
  navigator.geolocation.getCurrentPosition(
    pos => locateByCoord(pos.coords.latitude, pos.coords.longitude, true),
    () => { /* 用户拒绝或超时：保持默认城市，不打扰 */ },
    { enableHighAccuracy: false, timeout: 8000, maximumAge: 600000 });
}

function locateByCoord(lat, lon, silent) {
  const btn = $("#btnLocate").addClass("loading");
  $.getJSON(API + "/geo/locate", { lat: lat, lon: lon }, d => {
    btn.removeClass("loading");
    if (d.code !== 200 || !d.data) {
      if (!silent) toast(d.msg || "定位失败", "err");
      return;
    }
    applyLocatedCity(d.data, silent);
  }).fail(x => {
    btn.removeClass("loading");
    if (!silent) toast(apiErr(x, "定位失败"), "err");
  });
}

function applyLocatedCity(g, silent) {
  const city = g.city;
  if (!city) return;
  // 先切省份，再重建城市下拉，最后选中
  if (g.province && $("#provSel option").filter((_, o) => o.value === g.province).length) {
    $("#provSel").val(g.province);
  }
  renderCityOptions(city);
  if (!$("#citySelRt option").filter((_, o) => o.value === city).length) {
    if (!silent) toast(`已定位到 ${g.province || ""}${city}，但该城市暂无实时数据`, "err");
    return;
  }
  $("#citySelRt").val(city);
  GEO_STATE = "ok";
  loadCityDetail(city);
  $("#rankTable tbody tr").removeClass("sel")
    .filter(`[data-city="${city}"]`).addClass("sel");
  if (!silent) {
    toast(`已定位到 ${city}（距市中心约 ${g.distance_km} km）`, "ok");
  }
}

function requestLocate() {
  if (!navigator.geolocation) { toast("当前浏览器不支持定位", "err"); return; }
  toast("正在获取定位…");
  navigator.geolocation.getCurrentPosition(
    pos => locateByCoord(pos.coords.latitude, pos.coords.longitude, false),
    err => {
      const m = err.code === 1 ? "定位权限被拒绝，请在浏览器地址栏允许定位"
        : (err.code === 3 ? "定位超时，请重试" : "无法获取当前位置");
      toast(m, "err");
    },
    { enableHighAccuracy: true, timeout: 10000, maximumAge: 0 });
}

// ============================================================
// 城市空气质量概况：今日实况 + 过去 3 天 + 未来 3 天
// ============================================================
function dayLabel(dateStr) {
  const today = new Date(); today.setHours(0, 0, 0, 0);
  const d = new Date(dateStr + "T00:00:00");
  const diff = Math.round((d - today) / 86400000);
  if (diff === 0) return "今天";
  if (diff === -1) return "昨天";
  if (diff === 1) return "明天";
  if (diff === 2) return "后天";
  return diff < 0 ? `${-diff}天前` : `${diff}天后`;
}

function loadBrief(city) {
  if (!city) return;
  $.getJSON(API + "/city/brief", { city: city, past: 3, future: 3 }, d => {
    if (d.code !== 200 || !d.data) return;
    renderBrief(d.data);
  });
}

function renderBrief(b) {
  const t = b.today;
  $("#briefCity").html(esc(b.city)
    + (b.province ? `<em>${esc(b.province)}</em>` : ""));
  if (!t) {
    $("#briefAqi").text("—");
    $("#briefLv").text("无数据").attr("style", "");
    $("#briefText").text("该城市暂无实时监测数据。");
    $("#briefDays").empty();
    $("#briefMeta").text("");
    return;
  }
  $("#briefAqi").text(t.aqi == null ? "—" : t.aqi);
  $("#briefLv").text(t.level || "—")
    .attr("style", `background:${t.color || "#1f6feb"}22;color:#20344d;`
      + `border-color:${t.color || "#1f6feb"}55`);
  $("#briefText").text(b.summary || "");

  const arrow = b.trend === "up" ? "↑" : (b.trend === "down" ? "↓" : "→");
  const dTxt = b.delta == null ? "—" : `${arrow} ${Math.abs(b.delta)}`;
  const cmpLabel = b.compare_is_yesterday ? "较昨日"
    : (b.compare_date ? `较 ${b.compare_date.slice(5)}` : "较昨日");
  $("#briefMeta").html(
    `<span>${esc(cmpLabel)} <b>${esc(dTxt)}</b></span>`
    + `<span>首要污染物 <b>${esc(fmt(t.primary_pollutant))}</b></span>`
    + `<span>更新 <b>${esc(fmtWhen(t.update_time))}</b></span>`
    + (b.forecast_updated
      ? `<span>预报 <b>${esc(fmtWhen(b.forecast_updated))}</b>（CAMS）</span>` : ""));

  const days = b.days || [];
  if (!days.length) { $("#briefDays").empty(); return; }
  const maxV = Math.max(150, ...days.map(x => Number(x.aqi) || 0));
  const order = { past: 0, today: 1, future: 2 };
  const cells = days.slice().sort((x, y) => {
    const c = String(x.date).localeCompare(String(y.date));
    return c !== 0 ? c : order[x.kind] - order[y.kind];
  });
  $("#briefDays").html(cells.map(x => {
    const v = Number(x.aqi);
    const h = Number.isFinite(v) ? Math.max(6, Math.min(100, v / maxV * 100)) : 0;
    const color = x.color || "#b9c7d6";
    const isFuture = x.kind === "future";
    const isToday = x.kind === "today";
    const val = Number.isFinite(v) ? v : "—";
    return `<div class="bd-cell ${x.kind}${isToday ? " is-today" : ""}">`
      + `<span class="bd-day">${esc(dayLabel(x.date))}</span>`
      + `<div class="bd-bar"><i style="height:${h}%;background:${color}`
      + `${isFuture ? ";opacity:.55" : ""}"></i></div>`
      + `<b class="bd-aqi">${val}</b>`
      + `<span class="bd-lv">${esc(x.level || "—")}</span>`
      + `<span class="bd-date">${esc(String(x.date).slice(5))}</span>`
      + `</div>`;
  }).join(""));
}

// ---------- 全国 AQI 等级分布 ----------
// 色值与 common/aqi.py 的国标 AQI_LEVELS 对齐（黄色在浅底上改用深一号）
const AQI_BANDS = [
  { name: "优", color: "#00c853", max: 50 },
  { name: "良", color: "#f2c200", max: 100 },
  { name: "轻度污染", color: "#ff7e00", max: 150 },
  { name: "中度污染", color: "#ff3b30", max: 200 },
  { name: "重度污染", color: "#99004c", max: 300 },
  { name: "严重污染", color: "#7e0023", max: Infinity }
];

function bandIndex(v) {
  const i = AQI_BANDS.findIndex(b => v <= b.max);
  return i === -1 ? AQI_BANDS.length - 1 : i;
}

function renderAqiDist() {
  const total = RT_CITIES.length;
  $("#distTotal").text(total);
  const counts = AQI_BANDS.map(() => 0);
  RT_CITIES.forEach(r => {
    const v = Number(r.aqi);
    if (Number.isFinite(v)) counts[bandIndex(v)] += 1;
  });
  const sum = counts.reduce((a, b) => a + b, 0) || 1;
  $("#distBar").html(AQI_BANDS.map((b, i) => {
    const pct = counts[i] / sum * 100;
    return pct <= 0 ? "" :
      `<i style="width:${pct}%;background:${b.color}" title="${b.name} ${counts[i]} 城"></i>`;
  }).join(""));
  $("#distLegend").html(AQI_BANDS.map((b, i) =>
    `<span class="dl"><i style="background:${b.color}"></i>${b.name} `
    + `<b>${counts[i]}</b><em>${(counts[i] / sum * 100).toFixed(1)}%</em></span>`
  ).join(""));
}

// ============================================================
// 系统管理（管理员）：账号列表 / 新增 / 编辑 / 启停 / 重置密码
// ============================================================
let USERS = [];

function loadUsers() {
  $.getJSON(API + "/users", d => {
    if (d.code !== 200) { toast(d.msg || "加载账号失败", "err"); return; }
    USERS = (d.data && d.data.items) || [];
    const s = (d.data && d.data.stats) || {};
    $("#usTotal").text(fmtInt(s.total || USERS.length));
    $("#usAdmins").text(fmtInt(s.admins || 0));
    $("#usEnabled").text(fmtInt(s.enabled || 0));
    renderUsers();
  }).fail(xhr => toast(apiErr(xhr, "加载账号失败"), "err"));
}

function renderUsers() {
  const kw = ($("#userSearch").val() || "").trim().toLowerCase();
  const rows = USERS.filter(u =>
    !kw || (u.username + " " + (u.display_name || "") + " " + (u.role_text || ""))
      .toLowerCase().includes(kw));
  $("#userCount").text(`共 ${USERS.length} 个账号 · 当前显示 ${rows.length} 个`);
  if (!rows.length) {
    $("#userTable").html(
      `<tbody><tr><td colspan="7"><div class="empty">没有匹配的账号</div></td></tr></tbody>`);
    return;
  }
  let html = "<thead><tr><th>账号</th><th>角色</th><th>状态</th><th>最近登录</th>"
    + "<th>登录次数</th><th>创建时间</th><th style=\"text-align:right\">操作</th></tr></thead><tbody>";
  rows.forEach(u => {
    const isMe = u.username === UID;
    const on = Number(u.status) === 1;
    html += `<tr>
      <td><span class="uname">${esc(u.username)}${isMe ? ' <span class="pin-badge">当前</span>' : ""}
        <em>${esc(u.display_name || "—")}</em></span></td>
      <td><span class="role-badge${u.role === "admin" ? "" : " viewer"}">${esc(u.role_text)}</span></td>
      <td><span class="st-dot${on ? "" : " off"}"><i></i>${on ? "启用" : "已禁用"}</span></td>
      <td>${esc(u.last_login || "从未登录")}</td>
      <td>${fmtInt(u.login_count || 0)}</td>
      <td>${esc(String(u.created_at || "—").slice(0, 10))}</td>
      <td><span class="row-acts">
        <button class="mini-btn" data-act="edit" data-id="${u.id}">编辑</button>
        <button class="mini-btn" data-act="pwd" data-id="${u.id}">重置密码</button>
        <button class="mini-btn${on ? " danger" : ""}" data-act="toggle"
                data-id="${u.id}"${isMe ? " disabled title=\"不能禁用自己\"" : ""}>
          ${on ? "禁用" : "启用"}</button>
      </span></td></tr>`;
  });
  $("#userTable").html(html + "</tbody>");
}

function openUserEditor(u) {
  $("#muId").val(u ? u.id : "");
  $("#muTitle").text(u ? "编辑账号" : "新增账号");
  $("#muUsername").val(u ? u.username : "").prop("disabled", !!u);
  $("#muName").val(u ? (u.display_name || "") : "");
  $("#muRole").val(u ? u.role : "viewer");
  $("#muStatus").val(u ? String(u.status) : "1");
  $("#muPwdRow").toggle(!u);
  $("#muHint").text(u
    ? "登录账号不可修改；如需更换口令请使用「重置密码」。"
    : "新建账号需设置初始密码，建议首次登录后由用户自行修改。");
  $("#muMsg").text("");
  $("#muPwd").val("");
  openModal("modalUser");
  setTimeout(() => $(u ? "#muName" : "#muUsername").trigger("focus"), 120);
}

function saveUser() {
  const id = $("#muId").val();
  const $msg = $("#muMsg").text("");
  const uname = ($("#muUsername").val() || "").trim();
  const payload = {
    display_name: ($("#muName").val() || "").trim(),
    role: $("#muRole").val(),
    status: Number($("#muStatus").val())
  };
  if (!id) {
    if (!/^[A-Za-z0-9_.-]{3,20}$/.test(uname)) {
      $msg.text("登录账号需为 3-20 位字母、数字、下划线或点"); return;
    }
    const pwd = $("#muPwd").val() || "";
    if (pwd.length < 6) { $msg.text("初始密码至少 6 位"); return; }
    payload.username = uname;
    payload.password = pwd;
  }
  $.ajax({
    url: API + (id ? "/users/" + id : "/users"),
    method: id ? "PUT" : "POST",
    contentType: "application/json",
    data: JSON.stringify(payload)
  }).done(d => {
    if (d.code !== 200) { $msg.text(d.msg || "保存失败"); return; }
    closeModal("modalUser");
    toast(id ? "账号已更新" : "账号已创建", "ok");
    loadUsers();
  }).fail(xhr => $msg.text(apiErr(xhr, "保存失败")));
}

function toggleUser(u) {
  const next = Number(u.status) === 1 ? 0 : 1;
  const tip = next
    ? `确定启用账号「${u.username}」？`
    : `确定禁用账号「${u.username}」？禁用后该账号将立即无法登录。`;
  if (!window.confirm(tip)) return;
  $.ajax({
    url: API + "/users/" + u.id, method: "PUT",
    contentType: "application/json", data: JSON.stringify({ status: next })
  }).done(d => {
    if (d.code !== 200) { toast(d.msg || "操作失败", "err"); return; }
    toast(next ? "账号已启用" : "账号已禁用", "ok");
    loadUsers();
  }).fail(xhr => toast(apiErr(xhr, "操作失败"), "err"));
}

function openResetPwd(u) {
  $("#mrId").val(u.id);
  $("#mrWho").text(`账号：${u.username}（${u.display_name || "—"}）`);
  $("#mrPwd, #mrPwd2").val("");
  $("#mrMsg").text("");
  $("#modalReset").data("username", u.username);
  openModal("modalReset");
  setTimeout(() => $("#mrPwd").trigger("focus"), 120);
}

function saveResetPwd() {
  const id = $("#mrId").val();
  const p1 = $("#mrPwd").val() || "", p2 = $("#mrPwd2").val() || "";
  const $msg = $("#mrMsg").text("");
  if (p1.length < 6) { $msg.text("新密码至少 6 位"); return; }
  if (p1 !== p2) { $msg.text("两次输入的新密码不一致"); return; }
  $.ajax({
    url: API + "/users/" + id + "/password", method: "POST",
    contentType: "application/json", data: JSON.stringify({ password: p1 })
  }).done(d => {
    if (d.code !== 200) { $msg.text(d.msg || "重置失败"); return; }
    closeModal("modalReset");
    toast("密码已重置", "ok");
    loadUsers();
  }).fail(xhr => $msg.text(apiErr(xhr, "重置失败")));
}

// ============================================================
// 我的账号
// ============================================================
function openProfile() {
  $.getJSON(API + "/auth/me", d => {
    if (d.code !== 200) { toast(d.msg || "加载失败", "err"); return; }
    const u = d.data.user;
    $("#pfRole").text(u.role === "admin" ? "管理员" : "只读用户");
    $("#pfDisplay").text(u.display_name || u.username);
    $("#pfUsername").text("@" + u.username);
    $("#pfAvatar").text((u.display_name || u.username || "U").slice(0, 1));
    $("#pfRoleText").text(u.role === "admin" ? "管理员 · 可写" : "只读 · 仅浏览");
    $("#pfStatus").text(Number(u.status) === 1 ? "正常" : "已禁用");
    $("#pfLast").text(u.last_login || "—");
    $("#pfCount").text(fmtInt(u.login_count || 0) + " 次");
    $("#pfCreated").text(String(u.created_at || "—").slice(0, 16));
    $("#pfScope").text("全国 341 城");
  });
  $.getJSON(API + "/auth/mylogs", d => {
    if (d.code !== 200) return;
    let html = "<thead><tr><th>时间</th><th>IP</th><th>结果</th></tr></thead><tbody>";
    const rows = d.data || [];
    if (!rows.length) {
      html += `<tr><td colspan="3"><div class="empty">暂无登录记录</div></td></tr>`;
    } else {
      rows.forEach(r => {
        html += `<tr><td>${esc(r.login_time)}</td><td>${esc(r.ip || "—")}</td>`
          + `<td style="color:${r.success ? "#12996b" : "#d93b3b"}">`
          + `${r.success ? "成功" : "失败"}</td></tr>`;
      });
    }
    $("#pfLogs").html(html + "</tbody>");
  });
  openModal("modalProfile");
}

// ---------- Tab2 历史趋势 ----------
function refreshTrend() {
  if (!CITY) return;
  if (!$("#tStart").val() || !$("#tEnd").val()) applyRangeToInputs();
  const g = $(".seg-btn.active", "#granSeg").data("g");
  const p = { city: CITY, granularity: g };
  const s = $("#tStart").val(), e = $("#tEnd").val();
  const isHour = (g === "hour");
  if (s) p.start = s + (isHour ? " 00:00:00" : "");
  if (e) p.end = e + (isHour ? " 23:59:59" : "");
  $.getJSON(API + "/trend", p, d => {
    if (d.code !== 200) return;
    const rows = d.data.series || [];
    reg("trend", Charts.trend($("#trendChart")[0], rows));
    if (!rows.length) {
      $("#trendMeta").html(`<span>该区间暂无数据</span>`);
      return;
    }
    const vals = rows.map(r => r.pm25_avg)
                     .filter(v => v !== null && v !== undefined);
    const avg = vals.reduce((a, b) => a + b, 0) / vals.length;
    $("#trendMeta").html(
      `<span>城市：<b>${esc(CITY)}</b></span><span>数据点：<b>${rows.length}</b></span>` +
      `<span>区间：${esc(rows[0].stat_time)} ~ ${esc(rows[rows.length - 1].stat_time)}</span>` +
      `<span>PM2.5 均值：<b>${avg.toFixed(1)}</b> μg/m³</span>` +
      `<span>峰值：<b>${Math.max(...vals).toFixed(1)}</b> μg/m³</span>`);
  });
}

// ---------- Tab3 污染预测 ----------
function refreshPredict() {
  $.getJSON(API + "/predict/compare", { city: CITY, hours: 72 }, d => {
    if (d.code === 200)
      reg("compare", Charts.compare($("#compareChart")[0], d.data.series || []));
  });
  $.getJSON(API + "/model/importance", {}, d => {
    if (d.code === 200)
      reg("importance", Charts.importance($("#importanceChart")[0], d.data || []));
  });
  $.getJSON(API + "/model/info", {}, d => {
    if (d.code !== 200) return;
    const rows = d.data;
    let html = "<thead><tr><th>模型</th><th>消融组</th><th>RMSE</th><th>MAE</th>"
            + "<th>R²</th><th>MAPE%</th><th>最优</th></tr></thead><tbody>";
    rows.forEach(r => {
      html += `<tr><td>${esc(r.model_name)}</td><td>${esc(r.ablation || "—")}</td>`
            + `<td>${r.rmse}</td><td>${r.mae}</td><td>${r.r2}</td>`
            + `<td>${r.mape}</td><td>${r.is_best ? "★" : ""}</td></tr>`;
    });
    $("#modelTable").html(html + "</tbody>");
  });
  $.getJSON(API + "/predict/next", { city: CITY }, d => {
    if (d.code === 200 && d.data) {
      const r = d.data;
      const staleTip = r.stale
        ? `<div class="warn">预报已过期（目标时刻 ${esc(r.target_time)}，`
          + `距现在约 ${r.age_hours} 小时），请重跑近期数据管线 run_recent.sh 更新</div>`
        : "";
      $("#nextForecast").html(
        `<h3>下一小时 PM2.5 预测 · ${esc(CITY)}</h3>
         <div class="big">${fmt(r.pm25_predicted)}<span class="unit">μg/m³</span></div>
         <div class="f-meta">
           <span>目标时刻：${esc(r.target_time)}</span>
           <span>预测等级：${esc(r.level)}</span>
         </div>
         ${staleTip}`);
    } else {
      $("#nextForecast").html(
        `<h3>下一小时预测</h3>
         <div class="f-meta"><span>该城市暂无预报数据，请先运行近期数据管线 run_recent.sh</span></div>`);
    }
  });
}

// ---------- Tab4 污染日历 ----------
let CAL_ALL = [];

function refreshCalendar() {
  $.getJSON(API + "/calendar", { city: CITY }, d => {
    if (d.code !== 200) return;
    CAL_ALL = d.data.series || [];
    if (!CAL_ALL.length) {
      $("#calStats").html(`<span>该城市暂无日历数据</span>`);
      if (charts.calendar) { charts.calendar.dispose(); charts.calendar = null; }
      return;
    }
    const years = [...new Set(
      CAL_ALL.map(r => String(r.stat_date).slice(0, 4)))].sort();
    const ys = $("#yearSel").empty();
    years.forEach(y => ys.append(`<option value="${y}">${y}</option>`));
    const latest = years[years.length - 1];
    ys.val(latest);
    renderCalendar(latest);
  });
}

function renderCalendar(y) {
  const rows = CAL_ALL.filter(
    r => String(r.stat_date).slice(0, 4) === String(y));
  if (charts.calendar) charts.calendar.dispose();
  reg("calendar", Charts.calendar($("#calendarChart")[0], rows, y));
  const good = rows.filter(r => r.aqi_avg <= 100).length;
  const heavy = rows.filter(r => r.aqi_avg > 200).length;
  $("#calStats").html(
    `<span>城市：<b>${esc(CITY)}</b></span><span>优良天数：<b>${good}</b></span>` +
    `<span>重污染天数：<b>${heavy}</b></span><span>统计日数：<b>${rows.length}</b></span>`);
}

// ---------- Tab 切换 ----------
function switchTab(name) {
  $(".tab").removeClass("active").filter(`[data-tab=${name}]`).addClass("active");
  $(".panel").removeClass("active");
  $("#tab-" + name).addClass("active");
  // 分析范围选择器只在趋势/预测/日历页有意义（用 display 而非 visibility，
  // 否则隐藏后仍占位，窄屏会把顶栏挤成两行）
  const needScope = ["trend", "predict", "calendar"].includes(name);
  $("#scopePicker").css("display", needScope ? "flex" : "none");
  if (name === "realtime") refreshRealtime();
  if (name === "trend") refreshTrend();
  if (name === "predict") refreshPredict();
  if (name === "calendar") refreshCalendar();
  if (name === "notice") loadNotices();
  if (name === "system") loadUsers();
}

// ---------- 账号 ----------
function changePassword() {
  const oldP = $("#pwdOld").val(), n1 = $("#pwdNew").val(), n2 = $("#pwdNew2").val();
  const $msg = $("#pwdMsg");
  if (!oldP) { $msg.text("请输入原密码"); return; }
  if (!n1 || n1.length < 6) { $msg.text("新密码至少 6 位"); return; }
  if (n1 !== n2) { $msg.text("两次输入的新密码不一致"); return; }
  $.ajax({
    url: API + "/auth/password", method: "POST",
    contentType: "application/json",
    data: JSON.stringify({ old_password: oldP, new_password: n1 })
  }).done(d => {
    if (d.code !== 200) { $msg.text(d.msg || "修改失败"); return; }
    $msg.text("");
    closeModal("modalPwd");
    toast("密码已更新", "ok");
    $("#pwdOld, #pwdNew, #pwdNew2").val("");
  }).fail(xhr => $msg.text(apiErr(xhr, "修改失败")));
}

function loadLoginLogs() {
  $.getJSON(API + "/auth/logs", d => {
    if (d.code !== 200) { toast(d.msg || "仅管理员可查看登录日志", "err"); return; }
    let html = "<thead><tr><th>时间</th><th>账号</th><th>IP</th><th>结果</th></tr></thead><tbody>";
    (d.data || []).forEach(r => {
      html += `<tr><td>${esc(r.login_time)}</td><td>${esc(r.username)}</td>`
            + `<td>${esc(r.ip || "—")}</td>`
            + `<td style="color:${r.success ? "#12996b" : "#d93b3b"}">`
            + `${r.success ? "成功" : "失败"}${r.msg && r.msg !== "ok" ? " · " + esc(r.msg) : ""}</td></tr>`;
    });
    $("#logTable").html(html + "</tbody>");
    openModal("modalLogs");
  }).fail(xhr => toast(apiErr(xhr, "仅管理员可查看登录日志"), "err"));
}

// ---------- 初始化 ----------
$(function () {
  loadOverview();
  loadNotices();

  // Tab
  $(".tab").on("click", function () { switchTab($(this).data("tab")); });
  $("[data-goto]").on("click", function () { switchTab($(this).data("goto")); });

  // 趋势页控件
  $(".seg-btn", "#granSeg").on("click", function () {
    $(".seg-btn", "#granSeg").removeClass("active");
    $(this).addClass("active");
    refreshTrend();
  });
  $("#tQuery").on("click", refreshTrend);
  $("#rangeSel").on("change", () => { applyRangeToInputs(); refreshTrend(); });
  $("#yearSel").on("change", () => renderCalendar($("#yearSel").val()));

  // 分析页城市联动
  $("#anaProvSel").on("change", () => {
    renderAnalysisCityOptions($("#anaProvSel").val());
    applyRangeToInputs();
    const cur = $(".tab.active").data("tab");
    if (cur === "trend") refreshTrend();
    else if (cur === "predict") refreshPredict();
    else if (cur === "calendar") refreshCalendar();
  });
  $("#citySel").on("change", () => {
    const v = $("#citySel").val();
    if (!v) return;
    CITY = v;
    applyRangeToInputs();
    const cur = $(".tab.active").data("tab");
    if (cur === "trend") refreshTrend();
    else if (cur === "predict") refreshPredict();
    else if (cur === "calendar") refreshCalendar();
  });

  // 实时页
  $("#provSel").on("change", () => {
    renderCityOptions();
    loadCityDetail($("#citySelRt").val());
  });
  $("#citySelRt").on("change", () => loadCityDetail($("#citySelRt").val()));
  $("#btnRefreshRt").on("click", () => { refreshRealtime(); toast("已刷新实时数据"); });
  $("#btnLocate").on("click", requestLocate);

  // 公告中心
  $("#btnReloadNotice").on("click", loadNotices);
  $("#btnReadAll").on("click", () => {
    const s = readIds();
    NOTICES.forEach(n => s.add(String(n.id)));
    saveReadIds(s);
    updateNoticeDot();
    renderNoticeList();
    toast("已全部标为已读", "ok");
  });
  $("#noticeSearch").on("input", () => { NOTICE_PAGE = 1; renderNoticeList(); });
  $(".seg-btn", "#noticeSeg").on("click", function () {
    $(".seg-btn", "#noticeSeg").removeClass("active");
    $(this).addClass("active");
    noticeLevel = $(this).data("lv");
    NOTICE_PAGE = 1;
    renderNoticeList();
  });
  $("#noticeList").on("click", ".notice-card", function (e) {
    if ($(e.target).closest(".nc-act").length) return;
    openNotice($(this).data("id"));
  });
  $("#noticeList").on("click", ".nc-act", function (e) {
    e.stopPropagation();
    const id = $(this).data("id");
    if ($(this).data("act") === "edit") {
      openEditor(NOTICES.find(n => String(n.id) === String(id)));
    } else {
      removeNotice(id);
    }
  });
  $("#noticePager").on("click", ".page-btn", function () {
    const p = Number($(this).data("p"));
    if (p >= 1) { NOTICE_PAGE = p; renderNoticeList(); }
  });
  $("#btnNewNotice").on("click", () => openEditor(null));
  $("#meSave").on("click", saveNotice);

  // 系统管理
  $("#userSearch").on("input", renderUsers);
  $("#btnReloadUser").on("click", () => { loadUsers(); toast("账号列表已刷新"); });
  $("#btnNewUser").on("click", () => openUserEditor(null));
  $("#muSave").on("click", saveUser);
  $("#mrSave").on("click", saveResetPwd);
  $("#userTable").on("click", ".mini-btn", function () {
    if (this.disabled) return;
    const id = $(this).data("id");
    const u = USERS.find(x => String(x.id) === String(id));
    if (!u) return;
    const act = $(this).data("act");
    if (act === "edit") openUserEditor(u);
    else if (act === "pwd") openResetPwd(u);
    else if (act === "toggle") toggleUser(u);
  });

  // 弹窗关闭
  $(document).on("click", "[data-close]", function () { closeModal($(this).data("close")); });
  $(document).on("keydown", e => {
    if (e.key === "Escape") $(".modal.open").each((_, el) => closeModal(el.id));
  });

  // 用户菜单
  $("#userBtn").on("click", e => {
    e.stopPropagation();
    $("#userMenu").toggleClass("open");
  });
  $(document).on("click", () => $("#userMenu").removeClass("open"));
  $("#btnPwd").on("click", () => {
    $("#pwdMsg").text("");
    $("#pwdOld, #pwdNew, #pwdNew2").val("");
    $("#userMenu").removeClass("open");
    openModal("modalPwd");
  });
  $("#pwdSave").on("click", changePassword);
  $("#btnLogs").on("click", () => {
    $("#userMenu").removeClass("open");
    loadLoginLogs();
  });
  $("#btnProfile").on("click", () => {
    $("#userMenu").removeClass("open");
    openProfile();
  });
  $("#pfPwd").on("click", () => {
    closeModal("modalProfile");
    $("#pwdMsg").text("");
    $("#pwdOld, #pwdNew, #pwdNew2").val("");
    openModal("modalPwd");
  });

  // 默认进入实时页
  switchTab("realtime");

  // 实时页每 5 分钟自动刷新
  setInterval(() => { if ($("#tab-realtime").hasClass("active")) refreshRealtime(); }, 300000);
  // 公告每 3 分钟刷新
  setInterval(loadNotices, 180000);

  // 时钟
  function tick() {
    const d = new Date();
    const wd = "日一二三四五六"[d.getDay()];
    $("#clock span").text(`${pad2(d.getMonth() + 1)}-${pad2(d.getDate())} 周${wd} `
      + `${pad2(d.getHours())}:${pad2(d.getMinutes())}:${pad2(d.getSeconds())}`);
  }
  tick();
  setInterval(tick, 1000);
});

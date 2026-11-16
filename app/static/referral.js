L.Control.Zoom.mergeOptions({zoomInTitle: "放大地图", zoomOutTitle: "缩小地图"});
/* RuralDoc referral demo: public catalog + deterministic local API, no dispatch. */
"use strict";
const $ = (id) => document.getElementById(id);
const offlineElement = $("referral-offline-data");
const offlineData = offlineElement ? JSON.parse(offlineElement.textContent) : null;
const escapeHtml = (value) => String(value ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const iconHospital = '<svg viewBox="0 0 24 24"><path d="M5 21V5h14v16M2 21h20M9 9h6M12 6v6M9 21v-5h6v5"/></svg>';
let catalog, hospitals, origins, currentResult = null, selectedHospital = null, selectedCase = null;
let map, geoLayer, markers, routes, labels, mapMode = "all", requestId = 0, pendingController;

function sourceLink(id, extra = "") {
  const s = catalog.sources[id];
  return s ? `<a class="source-link" href="${escapeHtml(s.url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(s.title)} ↗<small>${escapeHtml(s.date || "原文未明确日期")} · ${escapeHtml(s.kind)}${extra}${offlineData ? " · 查看原文需联网" : ""}</small></a>` : "";
}
function toast(text) { $("toast").textContent = text; $("toast").hidden = false; clearTimeout(toast.timer); toast.timer = setTimeout(() => { $("toast").hidden = true; }, 2800); }
function getPatient() { return {origin_id:$("origin").value, condition:$("condition").value, severity:$("severity").value, age: Number($("age").value), pregnant:$("pregnant").checked, red_flags:[...document.querySelectorAll("#redFlags input:checked")].map(n => n.value)}; }

function initForm() {
  $("hospitalCount").innerHTML = `${catalog.hospitals.length} <em>家</em>`;
  $("caseCount").innerHTML = `${catalog.cases.length} <em>类</em>`;
  $("origin").innerHTML = catalog.origins.map(o => `<option value="${o.id}">${escapeHtml(o.name)}</option>`).join("");
  $("condition").innerHTML = catalog.conditions.map(c => `<option value="${c.id}">${escapeHtml(c.name)}</option>`).join("");
  $("redFlags").innerHTML = catalog.red_flags.map(f => `<label class="flag-label"><input type="checkbox" value="${f.id}">${escapeHtml(f.name)}</label>`).join("");
  $("caseGrid").innerHTML = catalog.cases.map(c => `<button type="button" class="case-card" data-case="${c.id}" aria-pressed="false"><span class="case-initial">${c.initial}</span><span><span class="case-name">${escapeHtml(c.name)}</span><span class="case-sub">${escapeHtml(c.subtitle)}</span></span></button>`).join("");
  $("caseGrid").addEventListener("click", event => { const button = event.target.closest("[data-case]"); if (button) selectCase(button.dataset.case); });
  $("patientForm").addEventListener("input", markDirty);
  $("patientForm").addEventListener("change", markDirty);
  $("patientForm").addEventListener("submit", event => { event.preventDefault(); generate(); });
  $("recommendBtn").disabled = false;
}

function selectCase(id) {
  const c = catalog.cases.find(item => item.id === id);
  if (!c) return;
  selectedCase = c.id;
  for (const key of ["origin_id", "condition", "severity", "age"]) document.querySelector(`[name="${key}"]`).value = c[key];
  $("pregnant").checked = c.pregnant;
  document.querySelectorAll("#redFlags input").forEach(input => { input.checked = c.red_flags.includes(input.value); });
  $("caseDescription").textContent = c.description;
  document.querySelectorAll("[data-case]").forEach(b => { b.classList.toggle("selected", b.dataset.case === id); b.setAttribute("aria-pressed", String(b.dataset.case === id)); });
  generate();
}

function markDirty() {
  if (pendingController) pendingController.abort();
  requestId++;
  currentResult = null;
  selectedCase = null;
  $("recommendBtn").disabled = false;
  $("recommendBtn").innerHTML = '<svg viewBox="0 0 20 20"><path d="M3 10h12m-4-4 4 4-4 4"/></svg>重新生成建议';
  $("exportBtn").disabled = true;
  $("formError").hidden = true;
  $("urgency").textContent = "条件已修改";
  $("urgency").className = "status-pill";
  $("result").innerHTML = '<div class="dirty-banner">患者条件已修改，请重新生成转诊建议。</div><div class="placeholder">新方案生成后，将同步更新地图与候选医院。</div>';
  $("caseDescription").textContent = "自定义模拟患者。当前已修改地区、病情或风险条件，请核对表单后生成建议；疾病类别由演示者选择，不由系统诊断。";
  document.querySelectorAll("[data-case]").forEach(b => { b.classList.remove("selected"); b.setAttribute("aria-pressed", "false"); });
  updateMap();
}

async function generate() {
  if (!$("patientForm").reportValidity()) return;
  if (pendingController) pendingController.abort();
  pendingController = new AbortController();
  const id = ++requestId;
  currentResult = null;
  $("exportBtn").disabled = true;
  $("formError").hidden = true;
  $("recommendBtn").disabled = true;
  $("recommendBtn").textContent = "正在匹配医疗资源…";
  $("result").innerHTML = '<div class="placeholder">正在结合风险、公开能力与区域位置生成候选…</div>';
  $("urgency").textContent = "正在生成";
  $("urgency").className = "status-pill";
  updateMap();
  try {
    let result;
    if (offlineData) result = window.RuralDocReferral.recommend(catalog, getPatient());
    else {
      const response = await fetch("/api/referral/recommend", {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(getPatient()), signal:pendingController.signal});
      result = await response.json();
      if (!response.ok) throw new Error(result.error || "请核对年龄、孕产状态与疾病场景是否一致。");
    }
    if (id !== requestId) return;
    currentResult = result;
    renderResult();
    selectHospital(result.initial.hospital_id, false);
    updateMap();
    $("exportBtn").disabled = false;
  } catch (error) {
    if (error.name === "AbortError" || id !== requestId) return;
    $("formError").textContent = error.message || "生成失败，请稍后重试。";
    $("formError").hidden = false;
    $("result").innerHTML = '<div class="placeholder">未生成方案，请检查患者条件后重试。</div>';
    $("urgency").textContent = "需要核对";
  } finally {
    if (id === requestId) {
      $("recommendBtn").disabled = false;
      $("recommendBtn").innerHTML = '<svg viewBox="0 0 20 20"><path d="M3 10h12m-4-4 4 4-4 4"/></svg>生成转诊建议';
    }
  }
}

function renderResult() {
  const r = currentResult;
  $("urgency").textContent = r.urgency;
  $("urgency").className = `status-pill${r.emergency ? " emergency" : ""}`;
  $("result").innerHTML = `<div class="result-title"><svg viewBox="0 0 20 20"><path d="m4 10 4 4 8-9"/></svg><h3>${escapeHtml(r.headline)}</h3></div>
    <p class="action-text ${r.emergency ? "urgent-action" : ""}">${escapeHtml(r.action)}</p>
    <div class="care-path">${r.steps.map((step, index) => `<div class="care-step"><div class="care-step-num">${index + 1}</div><div><span class="care-step-title">${escapeHtml(step.title)}</span>${step.hospital_id ? `<button class="hospital-link" data-hospital="${step.hospital_id}">${escapeHtml(hospitals[step.hospital_id].name)} ↗</button>` : ""}<p>${escapeHtml(step.description)}</p></div></div>`).join("")}</div>
    <div class="candidate-heading">${r.emergency ? "公开资料支持的专科候选" : "可比较的就诊候选"}<span>结合公开能力、分级需求与区域距离</span></div>
    ${r.candidates.map((c, index) => `<div class="candidate-row" role="button" tabindex="0" data-hospital="${c.hospital_id}" aria-label="查看${escapeHtml(hospitals[c.hospital_id].name)}"><span class="candidate-rank">${String(index+1).padStart(2,"0")}</span><div><span class="candidate-name">${escapeHtml(hospitals[c.hospital_id].name)}</span><div class="candidate-meta">${escapeHtml(c.distance_label)} · ${escapeHtml(hospitals[c.hospital_id].level)}</div></div><span class="candidate-label">${c.specialty_documented ? "科室 / 中心有资料" : "综合初评"}</span></div>`).join("")}
    ${!r.candidates.length ? '<p class="action-text">本轮资料不足，暂无专科候选；请联系临床团队协调。</p>' : ""}
    <details class="rule-detail"><summary>查看推荐依据、未纳入原因与限制</summary><p>${escapeHtml(r.logic)}</p><p>首诊候选依据：</p><ul>${r.initial.reasons.map(x => `<li>${escapeHtml(x)}</li>`).join("")}</ul>${sourceLink(r.initial.evidence_source)}
      ${r.target && r.needs_transfer ? `<p>上转候选依据：</p><ul>${r.target.reasons.map(x => `<li>${escapeHtml(x)}</li>`).join("")}</ul>${sourceLink(r.target.evidence_source)}` : ""}
      <ul>${r.notes.map(x => `<li>${escapeHtml(x)}</li>`).join("")}</ul>
      ${r.excluded.length ? `<p>未纳入专科候选：${r.excluded.map(e => escapeHtml(hospitals[e.hospital_id].short_name)).join("、")}。未确认相应能力，不等于医院不能开展。</p>` : ""}
      ${r.clinical_sources.map(s => sourceLink(s)).join("")}
    </details><div class="detail-actions"><button id="focusPath">在地图上聚焦本次转诊范围 ↗</button></div>`;
  $("result").querySelectorAll("[data-hospital]").forEach(node => {
    node.addEventListener("click", () => selectHospital(node.dataset.hospital));
    if (node.tagName !== "BUTTON") node.addEventListener("keydown", e => { if (e.key === "Enter" || e.key === " ") {e.preventDefault(); selectHospital(node.dataset.hospital);} });
  });
  $("focusPath").addEventListener("click", focusPath);
}

function selectHospital(id, pan = true) {
  if (!hospitals[id]) return;
  selectedHospital = id;
  renderHospital();
  updateMap();
  if (pan && map) {
    const origin = origins[hospitals[id].origin_id];
    map.setView([origin.lat, origin.lng], Math.max(map.getZoom(), 7), {animate:!matchMedia("(prefers-reduced-motion: reduce)").matches});
  }
}

function renderHospital() {
  const h = hospitals[selectedHospital];
  const clinical = Object.keys(h.capabilities).filter(key => key !== "basic" && key !== "emergency");
  $("hospitalDetail").innerHTML = `<div class="hospital-overview"><div class="hospital-emblem">${iconHospital}</div><h3>${escapeHtml(h.name)}</h3><div class="hospital-tags"><span>${escapeHtml(h.level)}</span><span>${escapeHtml(h.region)}</span><span>公立综合医院</span></div><p class="hospital-summary">${escapeHtml(h.summary)}</p><div class="hospital-address"><svg viewBox="0 0 16 16"><path d="M13 6c0 4-5 8-5 8S3 10 3 6a5 5 0 0 1 10 0Z"/><circle cx="8" cy="6" r="1.5"/></svg><span>${escapeHtml(h.address)}</span></div><div class="capacity-state"><strong>○ 接诊状态 · 待医院确认</strong><p>空床、值班团队、设备运行状态尚未接入实时数据。<br>地图点位为市 / 县城锚点，非院区导航位置。</p></div></div>
    <div class="detail-section"><h4>公开能力线索<span>点击标签查看来源 ↗</span></h4><div class="capability-chips">${(clinical.length ? clinical : ["basic", "emergency"]).map(cap => `<a href="${escapeHtml(catalog.sources[h.capabilities[cap]].url)}" target="_blank" rel="noopener noreferrer" title="公开资料线索，具体能力待确认">${escapeHtml(catalog.capability_labels[cap])}</a>`).join("")}</div>${h.departments.length ? `<div class="detail-row"><span>科室</span><div>${h.departments.map(escapeHtml).join("、")}</div></div>` : '<p class="hospital-note">本轮未取得完整的新近科室表，未据医院等级推断全部专科能力。</p>'}</div>
    <div class="detail-section"><h4>医院规模与设施<span>历史公开资料</span></h4><div class="detail-row"><span>床位</span><div>${h.beds ? `${h.beds.value} 张 · ${escapeHtml(h.beds.label)}<small>${escapeHtml(h.beds.period)}；不代表可用空床</small>` : '未取得可靠的新近数据<small>不使用估算值填充</small>'}</div></div><div class="detail-row"><span>设施</span><div>${h.equipment.length ? h.equipment.map(escapeHtml).join("、") : "尚待补充"}<small>${escapeHtml(h.equipment_note)}</small></div></div><div class="detail-row"><span>转诊电话</span><div>待接收医院提供<small>急危重症请通过120调度</small></div></div><p class="hospital-note">${escapeHtml(h.data_note)}</p></div>
    <div class="detail-section"><h4>资料要点</h4><ul>${h.facts.map(x => `<li>${escapeHtml(x)}</li>`).join("")}</ul></div>
    <div class="detail-section"><h4>转诊前待确认<span class="pending-tag">待接入</span></h4><ul class="unknown-list">${h.unknowns.map(x => `<li>${escapeHtml(x)}</li>`).join("")}</ul></div>
    <div class="detail-section"><h4>资料来源<span>整理于 ${catalog.reviewed_at}</span></h4>${h.sources.map(s => sourceLink(s)).join("")}${h.address_source && !h.sources.includes(h.address_source) ? sourceLink(h.address_source) : ""}</div>
    <div class="detail-actions"><button id="showHospitalPosition">定位至所在市 / 县城 ↗</button></div>`;
  $("showHospitalPosition").addEventListener("click", () => selectHospital(h.id));
}

async function initMap() {
  if (!window.L) { $("map").innerHTML = '<div class="placeholder">本地地图库未加载。请检查 /static/vendor/leaflet.js。医院列表和转诊建议仍可使用。</div>'; return; }
  map = L.map("map", {zoomControl:false, attributionControl:true, minZoom:4, maxZoom:10, scrollWheelZoom:false, maxBounds:[[20,65],[42,110]], maxBoundsViscosity:.7});
  L.control.zoom({position:"bottomright"}).addTo(map);
  map.attributionControl.setPrefix(false);
  map.attributionControl.addAttribution('<a href="https://geo.datav.aliyun.com/areas_v3/bound/540000_full.json" target="_blank" rel="noopener">区域边界：DataV</a> · 点位示意');
  markers = L.layerGroup().addTo(map); routes = L.layerGroup().addTo(map); labels = L.layerGroup().addTo(map);
  map.setView([31.6,88.6],5);
  try {
    let data;
    if (offlineData) data = offlineData.boundary;
    else {
      const response = await fetch("/static/tibet-prefectures.geojson");
      if (!response.ok) throw new Error("boundary missing");
      data = await response.json();
    }
    const colors = ["#d8e3c8", "#e1e8d4", "#d2dfc0", "#dce6cc", "#d1dfc0", "#e2e9d6", "#dce4cb"];
    geoLayer = L.geoJSON(data, {style:feature => ({color:"#b0c19a", weight:1, fillColor:colors[data.features.indexOf(feature) % colors.length], fillOpacity:.86}), onEachFeature(feature, layer) {
      const p = feature.properties;
      layer.bindTooltip(p.name, {sticky:true});
      const xy = p.centroid || p.center;
      if (xy) L.marker([xy[1],xy[0]],{interactive:false, icon:L.divIcon({className:"region-label", html:escapeHtml(p.name), iconSize:[90,24],iconAnchor:[45,12]})}).addTo(labels);
    }}).addTo(map);
    geoLayer.bringToBack();
    resetMap();
  } catch (_) {
    toast("区域边界载入失败，保留医院地理点位。");
    map.fitBounds([[27.5,78.2],[35.7,99.2]],{padding:[28,35]});
  }
  updateMap();
  new ResizeObserver(() => {
    map.invalidateSize({pan:false});
    if (!geoLayer) return;
    if (mapMode === "candidates" && currentResult) focusPath();
    else resetMap();
  }).observe($("map"));
}

function updateMap() {
  if (!map || !markers) return;
  markers.clearLayers(); routes.clearLayers();
  const r = currentResult;
  const candidateIds = new Set(r ? [r.initial.hospital_id, ...r.candidates.map(c => c.hospital_id)] : []);
  const visible = catalog.hospitals.filter(h => mapMode === "all" || !r || candidateIds.has(h.id) || h.id === selectedHospital);
  const groups = Object.groupBy ? Object.groupBy(visible, h => h.origin_id) : visible.reduce((a,h) => ((a[h.origin_id] ||= []).push(h),a),{});
  for (const [originId, group] of Object.entries(groups)) {
    const origin = origins[originId];
    const tier = Math.max(...group.map(h => h.tier));
    const isSelected = group.some(h => h.id === selectedHospital);
    const isInitial = r && group.some(h => h.id === r.initial.hospital_id);
    const marker = L.marker([origin.lat,origin.lng], {title:group.map(h => h.name).join("、"), icon:L.divIcon({className:"hospital-pin", html:`<span class="pin tier-${tier}${isSelected ? " is-selected" : ""}${isInitial ? " is-initial" : ""}">${group.length > 1 ? group.length : "+"}</span>`,iconSize:[25,25],iconAnchor:[12,12]}), zIndexOffset:isSelected ? 1000 : 100}).addTo(markers);
    marker.bindTooltip(group.map(h => escapeHtml(h.name)).join("<br>") + "<br><small>市 / 县城示意位置</small>",{direction:"top",offset:[0,-14]});
    if (group.length === 1) marker.on("click", () => selectHospital(group[0].id, false));
    else {
      const content = document.createElement("div");
      content.textContent = `${origin.region} · 同城医院`;
      group.forEach(h => { const button = document.createElement("button"); button.className="popup-hospital"; button.textContent = `${h.name} ↗`; button.addEventListener("click", () => { map.closePopup(); selectHospital(h.id, false); }); content.appendChild(button); });
      marker.bindPopup(content);
    }
    const cityName = origin.name.split(" · ").pop();
    L.marker([origin.lat,origin.lng],{interactive:false, icon:L.divIcon({className:"map-city-label",html:escapeHtml(cityName),iconSize:[90,18],iconAnchor:[-15,5]})}).addTo(markers);
  }
  if (r) {
    const initial = origins[hospitals[r.initial.hospital_id].origin_id];
    const points = [[r.origin.lat,r.origin.lng],[initial.lat,initial.lng]];
    if (r.target && r.needs_transfer) {
      const target = origins[hospitals[r.target.hospital_id].origin_id];
      points.push([target.lat,target.lng]);
    }
    if (points.some(p => p[0] !== points[0][0] || p[1] !== points[0][1])) {
      L.polyline(points,{color:"#ab8d52",weight:2.2,dashArray:"6 6",opacity:.85,className:"route-line"}).bindTooltip("转诊关系示意 · 非道路路线").addTo(routes);
    }
    L.marker([r.origin.lat,r.origin.lng], {interactive:false, icon:L.divIcon({className:"origin-pin",html:'<span class="origin-dot"></span>',iconSize:[11,11],iconAnchor:[-9,18]}),zIndexOffset:1200}).addTo(routes);
  }
}

function resetMap() { if (!map) return; map.stop(); map.invalidateSize(); if (geoLayer) map.fitBounds(geoLayer.getBounds(), {paddingTopLeft:[25,50],paddingBottomRight:[30,60],animate:false}); }
function focusPath() {
  if (!map || !currentResult) return;
  map.stop();
  const points = [currentResult.origin,origins[hospitals[currentResult.initial.hospital_id].origin_id]];
  if (currentResult.target) points.push(origins[hospitals[currentResult.target.hospital_id].origin_id]);
  map.fitBounds(points.map(p => [p.lat,p.lng]), {padding:[65,80],maxZoom:8,animate:false});
  if (window.innerWidth <= 820) $("mapHeading").scrollIntoView({behavior:"smooth",block:"start"});
}

function openInfo() {
  const offlineHelp = offlineData ? `<h3>离线使用与转发</h3><p>这是完整的单文件离线版。将这个 HTML 文件直接复制或作为文件发送给对方；接收方保存后用 Chrome、Edge、Firefox 或 Safari 等现代浏览器打开，无需安装、启动服务或输入密钥。</p><p>地图、病例、医院档案、推荐规则和方案导出都在本机运行，不发送患者条件。医院来源的摘要已内置，打开来源网站原文需联网。聊天软件的文件预览可能不执行脚本，建议下载后用电脑浏览器打开。</p>` : "";
  $("infoContent").innerHTML = offlineHelp + `<h3>这份 Demo 包含什么</h3><p>${catalog.hospitals.length} 家真实医疗机构的公开资料，${catalog.cases.length} 类虚构患者场景。资料整理于 ${catalog.reviewed_at}，整理日期不代表医院实时能力已核验。</p>
    <h3>推荐规则</h3><ol><li>危险表现、危重状态与疑似急性胸痛 / 卒中优先进入急救路径，用户选择“轻度”也不能降低风险。</li><li>只将有公开科室或中心线索的医院列入专科候选。未确认不等于不存在。</li><li>轻症优先本地综合初评；需要跨区域专科诊治时，先当地初评、会诊与确认接收，再讨论上转。</li><li>急救首诊候选及其他候选仅在已收录的10家机构内比较。没有计算治疗获益、抢救时间窗、山路通行、救护车或航空转运，因此不能证明“最优医院”。</li></ol>
    <h3>地图与距离</h3><p>${escapeHtml(catalog.position_note)}行政中心来自 DataV 地理数据，未进行医院地址地理编码；同城医院共用点位。底图为本地保存的行政区矢量边界，无在线地图密钥依赖。所有连线表示建议关系，不能据此规划转运。</p>
    <h3>公开信息与未知信息</h3><table><thead><tr><th>字段</th><th>Demo 中的处理</th></tr></thead><tbody><tr><td>医院等级 / 科室 / 历史规模</td><td>保留来源、历史时点与局限；旧等级以新公告更新</td></tr><tr><td>空床、排班、设备运行、接诊电话</td><td>缺少可靠实时来源时显示“待确认”</td></tr><tr><td>医生团队、溶栓、取栓、PCI等具体救治</td><td>中心建成不等于当日可开展，转诊前单独确认</td></tr><tr><td>患者与严重程度</td><td>全部模拟，病情类别由演示者预设</td></tr></tbody></table>
    <h3>后续接口位置</h3><p>医院档案与公开能力使用独立数据文件；推荐由独立规则模块返回结构化方案。后续可分别接入医院主数据及真实坐标、床位与排班、道路时效、院前急救和接收确认。当前演示不发送转诊申请。</p>
    <h3>临床使用边界</h3><p>这是未经临床验证的研究演示。真实患者需由当地医生与120核实风险、可用资源、交通及接收安排。急危重症不能等待网页匹配或自行长途转运。</p>
    <h3>完整资料索引</h3>${Object.keys(catalog.sources).map(id => sourceLink(id)).join("")}
    <p><a href="https://geo.datav.aliyun.com/areas_v3/bound/540000_full.json" target="_blank" rel="noopener noreferrer">地图边界：阿里云 DataV 地理数据 ↗</a> · <a href="https://leafletjs.com/" target="_blank" rel="noopener noreferrer">交互地图：Leaflet 1.9.4 ↗</a></p>`;
  $("infoDialog").showModal();
}

function exportPlan() {
  if (!currentResult) return;
  const r = currentResult;
  const ids = new Set([r.initial.hospital_id, ...r.candidates.map(c=>c.hospital_id)]);
  if (r.target) ids.add(r.target.hospital_id);
  const bundle = {exported_at:new Date().toISOString(),demo_only:true,catalog_version:catalog.version,patient:getPatient(),scenario_id:selectedCase,recommendation:r,
    hospitals:[...ids].map(id=>hospitals[id]),sources:catalog.sources,position_note:catalog.position_note};
  const url = URL.createObjectURL(new Blob([JSON.stringify(bundle,null,2)],{type:"application/json;charset=utf-8"}));
  const link = document.createElement("a"); link.href = url; link.download = `RuralDoc-西藏转诊演示-${catalog.reviewed_at}.json`; document.body.appendChild(link); link.click(); link.remove(); setTimeout(()=>URL.revokeObjectURL(url),1000);
  toast("已导出方案、医院资料与来源（JSON）");
}

async function start() {
  try {
    if (offlineData) catalog = offlineData.catalog;
    else {
      const response = await fetch("/api/referral/catalog");
      if (!response.ok) throw new Error("医院数据载入失败，请确认 FastAPI 服务正在运行。");
      catalog = await response.json();
    }
    hospitals = Object.fromEntries(catalog.hospitals.map(h=>[h.id,h]));
    origins = Object.fromEntries(catalog.origins.map(o=>[o.id,o]));
    initForm();
    await initMap();
    $("showAll").addEventListener("click", () => setMapMode("all"));
    $("showCandidates").addEventListener("click", () => {setMapMode("candidates"); if(currentResult) focusPath();});
    $("resetMap").addEventListener("click",resetMap);
    ["mapInfo","sourcesBtn","railSources"].forEach(id=>$(id).addEventListener("click",openInfo));
    $("railHospitals").addEventListener("click",()=>{$("hospitalHeading").scrollIntoView({behavior:"smooth",block:"start"}); $("hospitalSearch").focus();});
    $("closeDialog").addEventListener("click",()=>$("infoDialog").close());
    $("infoDialog").addEventListener("click",e=>{if(e.target===$("infoDialog")){const r=e.target.getBoundingClientRect();if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)e.target.close();}});
    $("exportBtn").addEventListener("click",exportPlan);
    $("hospitalSearch").addEventListener("input",()=>{
      const query = $("hospitalSearch").value.trim();
      $("searchResults").hidden = !query;
      if (!query) return;
      const hits = catalog.hospitals.filter(h=>`${h.name} ${h.region} ${h.departments.join(" ")} ${Object.keys(h.capabilities).map(k=>catalog.capability_labels[k]).join(" ")}`.includes(query));
      $("searchResults").innerHTML = hits.length ? hits.map(h=>`<button data-search-hospital="${h.id}">${escapeHtml(h.name)}<br><small>${escapeHtml(h.region)} · ${escapeHtml(h.level)}</small></button>`).join("") : "<p>未找到匹配医院，可尝试地区或科室名称。</p>";
      $("searchResults").querySelectorAll("button").forEach(b=>b.addEventListener("click",()=>{selectHospital(b.dataset.searchHospital); $("searchResults").hidden=true; $("hospitalSearch").value="";}));
    });
    selectCase("case-trauma");
  } catch(error) { $("loadError").textContent = error.message || "演示载入失败，请刷新重试。"; $("loadError").hidden = false; }
}
function setMapMode(mode) {mapMode=mode;$("showAll").classList.toggle("selected",mode==="all");$("showCandidates").classList.toggle("selected",mode==="candidates");$("showAll").setAttribute("aria-pressed",String(mode==="all"));$("showCandidates").setAttribute("aria-pressed",String(mode==="candidates")); updateMap();}
start();

L.Control.Zoom.mergeOptions({zoomInTitle: "放大地图", zoomOutTitle: "缩小地图"});
/* Source-backed geography in the existing workbench. No third-party runtime requests. */
let realRoads = null;
let realRoadPromise = null;
let realPreviewSequence = 0;

function realPreviewKey() {
  return JSON.stringify([state.draft?.origin_source, state.draft?.origin_coord, state.draft?.needs || []]);
}

function realOriginUnsaved() {
  if (!state.view || state.draft?.referral_mode !== "real") return false;
  return state.view.patient.referral_mode !== "real" || state.view.patient.origin_source !== state.draft.origin_source || JSON.stringify(state.view.patient.origin_coord) !== JSON.stringify(state.draft.origin_coord);
}

function routeBlockReason() {
  if (state.data.desktop?.profile !== "clinic") return "";
  const origin=state.draft.origin_coord;
  if (!origin || !["clinic","visit"].includes(state.draft.origin_source)) return "尚未核实本次接诊起点";
  const [s,w,n,e]=state.data.geography.bounds;
  if (origin[0]<s || origin[0]>n || origin[1]<w || origin[1]>e) return "起点在当前路网范围外";
  if (realOriginUnsaved()) return "请确认并保存本次起点";
  return "";
}

async function ensureRealPreview() {
  if (routeBlockReason()) return;
  const key = realPreviewKey();
  if (state.realRouteData?.key === key || state.realLoadingKey === key || state.realErrorKey === key) return;
  const sequence = ++realPreviewSequence;
  state.realLoadingKey = key;
  try {
    const result = await api("/geography/preview", {
      origin_coord: state.draft.origin_coord,
      origin_source: state.draft.origin_source || "unverified",
      needs: state.draft.needs || [],
    });
    if (sequence !== realPreviewSequence || key !== realPreviewKey()) return;
    state.realRouteData = { ...result, key };
    state.realError = null;
    state.realErrorKey = null;
  } catch (error) {
    if (sequence !== realPreviewSequence) return;
    state.realError = error.message;
    state.realErrorKey = key;
  } finally {
    if (sequence === realPreviewSequence) {
      state.realLoadingKey = null;
      if (state.tab === "hospitals" && state.draft?.referral_mode === "real") render();
    }
  }
}

function setRealOrigin(coord) {
  if (busy() || dialogueLocked()) {
    toast("请等待当前研判或问诊结束后修改起点。", true);
    return;
  }
  const [south, west, north, east] = state.data.geography.bounds;
  if (coord[0] < south || coord[0] > north || coord[1] < west || coord[1] > east) {
    toast("所选位置超出已下载的林芝城区路网。", true);
    return;
  }
  state.draft.origin_source = "visit";
  state.draft.origin_coord = coord.map((x) => Number(x.toFixed(7)));
  state.realRouteData = null;
  state.realErrorKey = null;
  state.realError = null;
  render();
}

function selectedRealHospital() {
  const rows = state.realRouteData?.key === realPreviewKey() ? state.realRouteData.hospitals : [];
  return rows.find((item) => item.id === state.selectedTarget) || rows[0];
}

function renderRealHospitals() {
  const geo = state.data.geography;
  if (!geo?.available) return '<div class="map-empty">真实路网资料未就绪，请检查本地数据文件。</div>';
  const key = realPreviewKey();
  const rows = state.realRouteData?.key === key ? state.realRouteData.hospitals : [];
  const selected = selectedRealHospital();
  const unsaved = !state.view || realOriginUnsaved();
  const locked = busy() || dialogueLocked();
  const reason=routeBlockReason(), clinic=state.data.desktop?.profile==="clinic";
  if (reason) {
    const chosen=state.draft.origin_source==="visit" && state.draft.origin_coord && unsaved;
    return `<div class="origin-notice"><h3>${h(reason)}</h3>
      <p>未计算距离、路线或院区顺序。可直接登记联系情况，或在下方林芝八一城区地图点击实际起点。</p>
      ${chosen?`<p>本次坐标 · WGS84 ${h(state.draft.origin_coord.join(", "))}</p><button class="button primary" data-action="save-origin" ${locked?"disabled":""}>核实并保存本次起点</button>`:""}
      ${locked?'<p>问诊或研判结束后可修改起点。</p>':""}
      <span class="hint">转诊协调记录位于地图下方。</span>
      </div><section class="quiet-map"><div id="hospitalMap" aria-label="选择实际起点"></div></section>`;
  }
  queueMicrotask(ensureRealPreview);
  return `<div class="map-heading"><div><p>${h(geo.region)} · ${geo.hospital_count} 家医院 · ${state.draft.origin_source==="visit"?"本次指定起点":clinic?"诊所已核实起点":"练习示例起点"}</p></div><div class="map-heading-actions"><button class="text-button" data-edit-origin ${locked ? "disabled" : ""}>${state.editingOrigin ? "结束起点调整" : "调整接诊起点"}</button><button class="text-button" data-nav="clinic" data-edit-patient>调整服务需求</button></div></div>
  ${state.editingOrigin ? `<section class="origin-editor" aria-label="调整接诊起点"><div><p>点击已收录城区内的道路附近，设置接诊起点。</p><span class="hint">WGS84：${state.draft.origin_coord.map((x) => Number(x).toFixed(6)).join(", ")}</span></div><div class="origin-editor-actions">${clinic?"":'<button class="button secondary" data-action="reset-origin">恢复示例起点</button>'}<button class="button primary" data-action="save-origin" ${locked ? "disabled" : ""}>保存到病历</button></div></section>` : ""}
  <div class="quiet-map-layout">
    <aside class="hospital-picker" aria-label="候选医院">${state.realErrorKey === key ? `<p class="map-empty" role="alert">${h(state.realError)}</p><button class="text-button" data-retry-route>重新计算路线</button>` : !rows.length ? '<p class="map-empty" role="status">正在按真实道路计算路线…</p>' : rows.map((item) => `<button class="hospital-option" data-map-target="${h(item.id)}" aria-pressed="${selected?.id === item.id}"><strong>${h(item.name)}</strong><span class="hospital-distance">${item.distance_km === null ? "道路路径待核实" : item.distance_km.toFixed(2) + " km · 道路里程"}</span><span>${item.documented_match_count ? `${item.documented_match_count} 项所需服务有公开线索` : "所需服务待核实"}</span></button>`).join("")}<button class="text-button" data-detail="hospital" ${selected ? "" : "disabled"}>医院资料与地图来源 ↗</button></aside>
    <section class="quiet-map" aria-label="真实道路与转诊路线"><div id="hospitalMap" aria-label="林芝城区道路地图"></div><div class="map-footnote"><span>● 接诊起点 · 绿色实线为道路路线</span><span>虚线接驳需核实 · 道路快照</span></div></section>
  </div>
  <div class="route-summary" aria-live="polite"><span>${selected ? `${h(selected.name)} · ${selected.minutes === null ? "行驶时间待核实" : "估算行驶 " + Math.ceil(selected.minutes) + " 分钟"} · 等待时间未知` : "选择医院后查看路线"}</span><span class="route-pending">当次接收、路况与院区入口待确认</span></div>
  <div class="route-actions"><div>${unsaved ? `<button class="text-button" data-action="save-origin" ${locked ? "disabled" : ""}>${state.view ? "起点有修改 · 保存到病历" : "保存本次接诊与起点"}</button>` : '<span class="hint">接诊起点已保存</span>'}${state.view?.plan && !state.view.plan.executed_at && (state.view.plan.stale || realOriginUnsaved()) ? '<p class="route-pending">病历或资源已变化，原方案需要重新规划。</p>' : ""}</div><button class="button primary" data-detail="contact" ${selected ? "" : "disabled"}>查看联系清单 →</button></div>`;
}

function renderRealHospitalDetails() {
  const selected = selectedRealHospital();
  if (!selected) return '<p class="hint">请先在真实地图中选择一家候选医院。</p>';
  const geo = state.data.geography;
  return `<p class="detail-lead">${h(selected.name)}</p><p>${h(selected.level)} · ${h(selected.address)}</p><p>${h(selected.department_summary)}</p><p class="route-pending">当次接收及所需服务需联系确认。</p><hr><h3>经过道路</h3><p>${h(selected.route.road_names?.join(" → ") || selected.route.reason)}</p>${selected.route.status === "found" ? `<p class="hint">起点至道路约 ${Math.round(selected.route.origin_snap_km * 1000)} 米，路网终点至院区中心约 ${Math.round(selected.route.hospital_snap_km * 1000)} 米；这些接驳距离未计入道路里程和估时。</p>` : ""}<p class="hint">估时按道路类型假定速度计算，未包含实时拥堵、天气和院内等待。</p><hr><h3>资料来源</h3><p class="hint">${h(selected.address_note)} ${h(selected.coordinate_note)}</p><p><a href="${h(selected.coordinate_source)}" target="_blank" rel="noreferrer">OpenStreetMap 院区位置 ↗</a></p>${selected.sources.map((s) => `<p><a href="${h(s.url)}" target="_blank" rel="noreferrer">${h(s.title)} · ${h(s.date)} ↗</a></p>`).join("")}<p class="hint">道路下载于 ${h(geo.downloaded_at)}。${h(geo.routing_limitations)}</p>`;
}

async function drawRealMap() {
  const geo = state.data.geography;
  if (!geo?.available || !$("#hospitalMap")) return;
  const map = L.map("hospitalMap", { preferCanvas: true, attributionControl: true });
  state.map = map;
  map.attributionControl.addAttribution('<a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">© OpenStreetMap contributors · ODbL</a>');
  const picking=routeBlockReason();
  const origin = !picking || (state.draft.origin_source==="visit" && realOriginUnsaved()) ? state.draft.origin_coord : null;
  const rows = state.realRouteData?.key === realPreviewKey() ? state.realRouteData.hospitals : geo.hospitals;
  const selected = rows.find((x) => x.id === state.selectedTarget) || rows[0];
  const boundPoints = [...(origin?[origin]:[]), ...rows.map((x) => x.coord), ...(selected?.route?.points || [])];
  map.fitBounds(boundPoints, { padding: [45, 45], maxZoom: 15 });
  const [s, w, n, e] = geo.bounds;
  L.rectangle([[s, w], [n, e]], { weight: 1, color: "#8fa99e", fill: false, dashArray: "6 5", interactive: false }).addTo(map);
  const drawRoads = (data) => {
    if (state.map !== map) return;
    const layer = L.geoJSON(data, { style: (f) => ({ color: /primary|trunk|motorway/.test(f.properties.highway) ? "#b6b5a5" : "#c8d0cb", weight: /primary|trunk|motorway/.test(f.properties.highway) ? 4 : 2, opacity: .8 }) });
    layer.eachLayer((l) => { if (l.feature.properties.name) l.bindTooltip(h(l.feature.properties.name), { sticky: true }); });
    layer.addTo(map).bringToBack();
    if (selected?.route?.status === "found") {
      L.polyline(selected.route.points, { color: "#216d59", weight: 5, opacity: .95, interactive: false }).addTo(map);
      L.polyline([origin, selected.route.origin_road_coord], { color: "#b2772b", weight: 2, dashArray: "5 6", interactive: false }).addTo(map);
      L.polyline([selected.route.hospital_road_coord, selected.coord], { color: "#b2772b", weight: 2, dashArray: "5 6", interactive: false }).addTo(map);
    }
  };
  if (origin) L.circleMarker(origin, { radius: 8, color: "white", fillColor: "#b2772b", fillOpacity: 1, weight: 3 })
    .addTo(map).bindTooltip("接诊起点", { permanent: true, direction: "bottom" });
  rows.forEach((item) => {
    L.circleMarker(item.coord, { radius: item.id === selected?.id ? 10 : 7, color: "white", fillColor: "#216d59", fillOpacity: 1, weight: 3, bubblingMouseEvents: false })
      .addTo(map).bindTooltip(h(item.name), { permanent: true, direction: "top" })
      .on("click", (event) => { L.DomEvent.stopPropagation(event); state.selectedTarget = item.id; render(); });
  });
  if (state.editingOrigin || picking) map.on("click", (event) => setRealOrigin([event.latlng.lat, event.latlng.lng]));
  try {
    if (!realRoads) {
      realRoadPromise ||= api("/geography/roads").catch((error) => { realRoadPromise = null; throw error; });
      realRoads = await realRoadPromise;
    }
    drawRoads(realRoads);
  } catch (error) {
    if (state.map === map) toast("道路背景加载失败：" + error.message, true);
  }
}

document.addEventListener("keydown", (event) => {
  if (["Enter", " "].includes(event.key) && event.target.matches(".real-map-layout [data-map-target]")) {
    event.preventDefault(); event.target.click();
  }
});

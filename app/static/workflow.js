/* 单任务页面与流程导航。临床判断、风险锁和写入校验仍由服务端负责。 */
const FLOW_STEPS = [
  ["intake", "接诊记录"], ["interview", "问诊补充"],
  ["review", "医生复核"], ["plan", "处置建议"], ["referral", "转诊安排"],
];

function currentPage() {
  if (state.tab === "clinic") return state.clinicStep === "record" ? "intake" : state.clinicStep;
  return state.tab === "hospitals" ? "referral" : state.tab;
}

function resumePage(view) {
  if (view.care?.mode === "manual" || view.care?.status === "completed") return "tasks";
  if (view.patient?.dialogue_guard?.status === "red_flag" && view.plan?.disposition !== "emergency") return "interview";
  if (view.referrals?.length) return "referral";
  if (view.plan || ["queued", "running", "failed"].includes(view.run?.state)) return "plan";
  if (["ready", "needs_review", "reviewed"].includes(view.dialogue?.status) && !view.dialogue.legacy_policy) return "review";
  return view.dialogue ? "interview" : "intake";
}

function canVisit(page) {
  if (["home", "records", "resources", "profiles", "followups"].includes(page)) return true;
  if (["workspace", "facts", "tasks", "careplan", "profile"].includes(page)) return !!state.view;
  if (page === "intake") return !!state.draft;
  if (page === "interview") return !!state.view;
  if (page === "review") return !!state.view?.dialogue && state.view.dialogue.status !== "active";
  if (page === "plan") return !!state.view && (!!state.view.plan || !!state.view.run || state.view.dialogue?.status === "reviewed" || state.view.patient.dialogue_guard?.status === "red_flag");
  if (page === "referral") return !!state.view;
  return false;
}

function routeUrl(page) {
  return "#/" + page + ((FLOW_STEPS.some(([id]) => id === page) || ["workspace","facts","tasks","careplan","profile"].includes(page)) && state.view ? "?case=" + encodeURIComponent(state.view.patient.id) : "");
}

function intakeKey(id = null) { return "ruraldocDraft:" + (id || "new"); }

function readIntakeDraft(id = null) {
  try {
    const saved = JSON.parse(sessionStorage.getItem(intakeKey(id)) || sessionStorage.getItem("ruraldocDraft") || "null");
    return saved?.id === id ? saved : null;
  } catch { return null; }
}

function rememberDraft() {
  if (!state.draft) return;
  const id = state.view?.patient.id || null;
  try { sessionStorage.setItem(intakeKey(id), JSON.stringify({id, revision: state.view?.patient.revision, draft: state.draft})); }
  catch { /* 会话存储不可用时保留当前页输入。 */ }
  if (typeof queueCareDraft === "function") queueCareDraft(intakeKey(id), {id, revision: state.view?.patient.revision, draft: state.draft});
}

function restoreDraft(id = null, revision) {
  const saved = readIntakeDraft(id);
  if (saved && saved.revision === revision) state.draft = saved.draft;
}

function unfinishedIntake() {
  const draft = readIntakeDraft()?.draft;
  return draft && (draft.name_alias?.trim() || draft.text?.trim() || draft.age !== "" && draft.age != null) ? draft : null;
}

function resumeIntake() {
  const draft = unfinishedIntake();
  newIntake(false);
  if (draft) state.draft = draft;
  navigate("intake");
}

function navigate(page, replace = false) {
  if (!canVisit(page)) { toast("请先完成前面的接诊步骤。", true); return; }
  if (typeof workspaceCaptureForm === "function") workspaceCaptureForm();
  state.loadGeneration=(state.loadGeneration || 0)+1;
  rememberDraft();
  closeDetail();
  $("#historyDialog").close();
  state.tab = ["intake", "interview", "review", "plan"].includes(page) ? "clinic" : page === "referral" ? "hospitals" : page;
  state.clinicStep = page === "intake" ? "record" : page;
  history[replace || location.hash === routeUrl(page) ? "replaceState" : "pushState"](null, "", routeUrl(page));
  render();
  window.scrollTo({top: 0, behavior: "instant"});
  $("#screenHeading")?.focus({preventScroll: true});
}

async function restoreRoute() {
  const [path, query = ""] = location.hash.replace(/^#\//, "").split("?");
  const page = path || "home";
  const id = new URLSearchParams(query).get("case");
  if (id && id !== state.view?.patient.id) {
    if (!state.data.encounters.some(p => p.id === id)) { navigate("home", true); toast("这份接诊记录已不存在。", true); return; }
    await loadPatient(id, page, true);
    return;
  }
  if (page === "intake" && !state.draft) {
    newIntake(false);
    restoreDraft();
  }
  navigate(canVisit(page) ? page : state.view ? resumePage(state.view) : "home", true);
}

function newIntake(show = true) {
  if (typeof workspaceCaptureForm === "function") workspaceCaptureForm();
  state.loadGeneration=(state.loadGeneration || 0)+1;
  rememberDraft();
  clearTimeout(state.dialoguePoll);
  state.view = null;
  state.chatDraft = "";
  state.safetyDraft = {};
  state.selectedTarget = null;
  state.realRouteData = null;
  const clinic=state.data.desktop?.profile==="clinic", location=clinic?state.data.desktop.origin_coord:null;
  state.draft = {intake_mode:clinic && !state.data.model_configured?"manual":"guided", origin_source:location?"clinic":"unverified",name_alias: "", age: "", sex: "未知", text: "", needs: [], urgency: "routine", transport: "unknown", pregnancy_status: "unknown", scenario_id: "general", referral_mode: "real", origin_coord: clinic?location || null:state.data.geography.default_origin};
  localStorage.removeItem("plusPatient");
  if (show) navigate("intake");
}

function flowHeader(page, title, description) {
  const index = FLOW_STEPS.findIndex(([id]) => id === page);
  return `<nav class="flow-steps" aria-label="本次接诊进度">${FLOW_STEPS.map(([id, label], i) => `<button data-route="${id}" ${canVisit(id) ? "" : "disabled"} ${id === page ? 'aria-current="step"' : ""}><span class="step-number">${i + 1}</span>${label}</button>`).join("")}</nav><div class="screen-heading"><p class="eyebrow">本次接诊 · 第 ${index + 1} 步</p><h1 id="screenHeading" tabindex="-1">${title}</h1><p>${description}</p></div>`;
}

function renderHome() {
  const patients = state.data.encounters.slice(0, 4);
  const draft = unfinishedIntake();
  return `<section class="home-screen"><div class="home-intro"><p class="eyebrow">基层接诊工作台</p><h1 id="screenHeading" tabindex="-1">从一次接诊开始</h1><p>记录患者情况，逐步完成问诊、复核和处置。</p>${draft ? '<button class="button primary" data-action="resume-intake">继续未完成的接诊 →</button><button class="text-button" id="newCase">另建一份接诊</button>' : '<button class="button primary" id="newCase">新建接诊 <span aria-hidden="true">→</span></button><button class="text-button" data-detail="examples">先用示例体验</button>'}</div><section class="recent-section"><div class="section-line"><h2>最近接诊</h2>${patients.length ? '<button class="text-button" data-route="records">全部记录 →</button>' : ""}</div>${patientRows(patients) || '<p class="quiet-empty">暂无接诊记录。新建后，记录会保存在这里。</p>'}</section></section>`;
}

function patientRows(patients) {
  const labels = {active: "问诊中", needs_review: "待医生接管", reviewed: "已复核", ready: "待复核", red_flag: "危险信号"};
  return patients.map(p => `<button class="record-row" data-patient="${h(p.id)}"><span class="record-person"><strong>${h(p.name_alias)}</strong><small>${h(p.sex)} · ${p.age} 岁</small></span><span class="record-status ${p.dialogue_guard?.status === "red_flag" ? "risk-critical" : ""}">${labels[p.dialogue_guard?.status] || "已建档"}</span><time>${date(p.created_at)}</time><span aria-hidden="true">→</span></button>`).join("");
}

function renderRecords() {
  return `<section class="records-screen directory"><div class="section-line"><h1 id="screenHeading" tabindex="-1">接诊记录</h1><button class="button primary" id="newCase">${rdIcon("plus",17)}新建接诊</button></div>
    <label class="queue-find" for="recordSearch">${rdIcon("search",17)}<span class="sr-only">查找患者</span><input id="recordSearch" type="search" placeholder="输入患者代称" value="${h(state.recordSearch || "")}"></label><div id="recordResults">${patientRows(state.data.encounters.filter(p => p.name_alias.includes(state.recordSearch || ""))) || '<p class="quiet-empty">没有匹配的记录。</p>'}</div></section>`;
}

function renderReviewScreen() {
  if (typeof localOnly==="function" && localOnly()) return '<p class="hint">本机记录模式下，使用现场复核保存本次评估。</p>'+careButton("quick-review","现场复核");
  const session = state.view?.dialogue;
  if (!session || session.status === "active") return `<div class="notice">问诊仍在进行，请先完成信息收集或交由医生接管。</div><button class="button primary" data-route="interview">返回问诊</button>`;
  if (session.status === "red_flag") return `<div class="notice critical">已发现危险信号，请先由现场医护评估。</div><button class="button danger-button" data-action="run">生成急救协调记录</button>`;
  if (session.legacy_policy || session.base_revision !== state.view.patient.revision) return `<div class="notice">病历或规则已更新，请基于当前资料重新问诊。</div><button class="button primary" data-route="interview">返回问诊</button>`;
  if (session.stop_reason === "scope_mismatch") return `<div class="notice">主诉尚待核实，请医生检查接诊记录后重新问诊。</div><button class="button primary" data-route="intake">返回接诊记录</button>`;
  if (session.status === "reviewed") return `<section class="task-card"><span class="status-label">记录已确认</span><h2>可以生成处置建议了</h2><p>系统将结合病历、医学资料和诊所资源整理建议，供医生确认。</p><button class="text-button" data-detail="summary">查看已确认的记录</button><div class="task-actions"><button class="button primary" data-action="run" ${busy() ? "disabled" : ""}>生成处置建议</button></div></section>`;
  return `<section class="task-card"><form id="reviewForm">${dialogueReviewFields()}<div class="task-actions"><button type="button" class="text-button" data-detail="conversation">查看原始问答</button><button type="button" class="button primary" data-action="review-and-run">确认记录并生成建议</button></div></form></section>`;
}

function renderDisposition() {
  const plan = state.view?.plan;
  if (busy()) return `<section class="task-card waiting-state" role="status"><span class="loading-dot"></span><h2>正在整理处置建议</h2><p>完成后会自动显示结果。你可以留在这里等待。</p><small>${state.mode === "fixture" ? "本地回放" : "正在调用 DeepSeek"}</small></section>`;
  if (state.view?.run?.state === "failed" || state.view?.run?.state === "superseded") return `<section class="task-card"><h2>本次建议未生成</h2><p class="notice">${h(state.view.run.error)}</p><button class="button primary" data-action="run">重新尝试</button></section>`;
  if (!plan) return `<section class="task-card"><h2>问诊记录已准备好</h2><p>生成建议后，由医生确认下一步处置。</p><button class="button primary" data-action="run">生成处置建议</button></section>`;
  const critical = state.view.patient.dialogue_guard?.status === "red_flag";
  if (critical && plan.disposition !== "emergency") return `<div class="notice critical">旧常规方案已停用，需由现场医护评估。</div><button class="button danger-button" data-action="run">生成急救协调记录</button>`;
  const stale = (plan.stale || realOriginUnsaved()) && !plan.executed_at;
  const disabled = stale || dialogueBlocked();
  const ref = state.view.referrals?.[0];
  let action = "";
  if (stale) action = '<button class="button primary" data-action="replan">重新核实并生成建议</button>';
  else if (["refer", "emergency"].includes(plan.disposition)) action = '<button class="button primary" data-route="referral">查看医院与转诊安排 →</button>';
  else if (plan.disposition === "local" && plan.status === "draft") action = `<button class="button primary" data-action="approve" ${disabled ? "disabled" : ""}>医生确认本地处置</button>`;
  else if (plan.disposition === "local" && plan.status === "approved" && !plan.executed_at) action = `<button class="button primary" data-action="local" ${disabled ? "disabled" : ""}>记录本地处置</button>`;
  else if (plan.executed_at || ref?.status === "completed") action = '<button class="button primary" data-route="home">完成并返回首页</button>';
  else action = '<button class="button primary" data-route="intake">补充患者信息</button>';
  if (plan.actions && plan.disposition === "local" && !stale) action = '<button class="button primary" data-route="tasks">进入任务执行 →</button>';
  const missing = plan.rag?.missing_information || [];
  return `<section class="task-card disposition-card"><span class="status-label ${critical ? "risk-critical" : ""}">${plan.executed_at ? "本次处置已记录" : plan.status === "approved" ? "医生已确认" : "请医生确认"}</span><h2>${h(plan.headline)}</h2>${["refer", "emergency"].includes(plan.disposition) ? `<p class="transport-note">转运要求：${h({medical_transport:"医疗转运",ordinary:"普通交通",unknown:"待医生确认"}[plan.transport] || "待医生确认")}</p>` : ""}${stale ? '<p class="notice">病历或资源已变化，原建议需要重新核实。</p>' : ""}<p>${h(state.view.run?.mode === "fixture" ? "请结合现场评估确认处置与转运安排。" : plan.rag?.summary || "请结合现场评估确认处置与转运安排。")}</p>${plan.local?.length ? `<div class="availability-list">${plan.local.map(item => `<div><span>${h(item.name)}</span><span>${h(statusText[item.status])}</span></div>`).join("")}</div>` : ""}${missing.length ? `<div class="notice"><strong>仍需核实</strong><ul>${missing.map(x => `<li>${h(x)}</li>`).join("")}</ul></div>` : ""}<div class="supporting-links"><button class="text-button" data-detail="assessment">查看候选病情与依据</button><button class="text-button" data-detail="timeline">查看处理记录</button></div><div class="task-actions"><button class="text-button" data-route="review">返回复核</button>${action}</div></section>`;
}

function currentReferral() {
  const refs = [...(state.view?.referrals || [])].sort((a, b) => (b.created_at || "").localeCompare(a.created_at || ""));
  return refs.find(ref => ["requested", "accepted", "departed", "arrived"].includes(ref.status)) || refs.find(ref => ref.plan_id === state.view?.plan?.id);
}

function renderReferralActions() {
  const plan = state.view?.plan;
  if (state.view?.patient.referral_mode === "real") return `<section class="care-contract"><h2>转诊协调进展</h2><p class="hint">联系医院后记录接收条件、有效时间和转运核实结果。</p>${careButton("referral-new","新建转诊协调","","button primary")}<div class="care-spaced">${state.view.care.tasks.filter(t=>t.kind==="referral" || t.rejected_task_id).map(t=>careTaskRow(t)).join("")}</div></section>`;
  if (!plan) return "";
  const ref = currentReferral();
  if (ref) return renderReferral(ref);
  if (plan.disposition === "emergency") return '<div class="notice critical">请由现场医护协调急救。此处只展示医院与道路资料，尚未联系医院或安排车辆。</div>';
  if (plan.disposition !== "refer") return '<p class="hint">当前方案未要求转诊。地图供医生查阅。</p>';
  const ready = plan.hospitals.filter(item => item.status === "ready");
  const disabled = busy() || plan.stale || dialogueBlocked() || realOriginUnsaved();
  if (!ready.length) return '<div class="notice">医院当次接收和服务条件尚待核实，当前不能发起模拟转诊。</div>';
  return `<section class="referral-confirm"><label class="label" for="targetHospital">确认拟转诊院区</label><select id="targetHospital" ${disabled || plan.status === "approved" ? "disabled" : ""}>${ready.map(item => `<option value="${h(item.id)}" ${(state.selectedTarget || plan.target_id) === item.id ? "selected" : ""}>${h(item.name)}</option>`).join("")}</select><p class="hint">接收回执为本机模拟记录，不会向真实医院发送申请。</p><button class="button primary" data-action="${plan.status === "approved" ? "refer" : "approve"}" ${disabled ? "disabled" : ""}>${plan.status === "approved" ? "建立模拟转诊记录" : "医生确认转诊方案"}</button></section>`;
}

window.addEventListener("hashchange", () => { if (state.data && location.hash !== routeUrl(currentPage())) restoreRoute().catch(error => toast(error.message, true)); });

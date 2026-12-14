const state = {
  data: null,
  view: null,
  draft: null,
  tab: "home",
  clinicStep: "record",
  detail: null,
  editingOrigin: false,
  mode: localStorage.getItem("plusMode") || "live",
  map: null,
  poll: null,
  selectedTarget: null,
  dialoguePoll: null,
  chatDraft: "",
  safetyDraft: {},
};
const statusText = {
  available: "已核实可用",
  unavailable: "不可用",
  unknown: "待核实",
  reachable: "道路可达",
  unreachable: "道路中断",
  ready: "可联系确认",
  pending: "条件待核实",
  excluded: "暂不适宜",
  requested: "等待接收",
  accepted: "已确认接收",
  rejected: "暂不能接收",
  cancelled: "已取消",
  departed: "转运途中",
  arrived: "已到院",
  completed: "流程已关闭",
};
const channelText = {
  kg: "医学知识",
  local_cases: "历史病例",
  huaxi_cases: "外部专家经验",
};
const $ = (selector) => document.querySelector(selector);
const h = (value) =>
  String(value ?? "").replace(
    /[&<>"']/g,
    (char) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        char
      ],
  );
const date = (value) =>
  value
    ? new Date(value).toLocaleString("zh-CN", {
        month: "2-digit",
        day: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
      })
    : "—";
const busy = () => ["queued", "running"].includes(state.view?.run?.state);
const options = (values, current) =>
  values
    .map(
      (value) =>
        `<option value="${h(value)}" ${value === current ? "selected" : ""}>${h(statusText[value] || value)}</option>`,
    )
    .join("");

async function api(path, body, method = body === undefined ? "GET" : "POST") {
  const response = await fetch("/api/v1" + path, {
    method,
    headers:
      body === undefined
        ? {}
        : {
            "Content-Type": "application/json",
            "Idempotency-Key": crypto.randomUUID(),
          },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const result = await response.json();
  if (!response.ok) {
    const detail = Array.isArray(result.detail)
      ? result.detail.map((item) => item.msg).join("；")
      : result.detail;
    throw new Error(result.error || detail || "操作未完成，请重试。");
  }
  return result;
}

let toastTimer;
function toast(message, error = false) {
  const node = $("#toast");
  node.textContent = message;
  node.className = error ? "error" : "";
  node.style.display = "block";
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    node.style.display = "none";
  }, 5000);
}

async function refreshData() {
  state.data = await api("/bootstrap");
  await desktopBootstrap();
  restoreServerDrafts();
  $("#patientCount").textContent = state.data.encounters.length;
  $("#mobilePatientPicker").innerHTML =
    '<option value="">选择已保存病例</option>' +
    state.data.encounters
      .map(
        (patient) =>
          `<option value="${patient.id}" ${state.view?.patient.id === patient.id ? "selected" : ""}>${h(patient.name_alias)} · ${patient.age}岁 · v${patient.revision}</option>`,
      )
      .join("");
  $("#patientList").innerHTML = state.data.encounters.length
    ? state.data.encounters
        .map(
          (patient) => `
    <button class="patient-item ${state.view?.patient.id === patient.id ? "active" : ""}" data-patient="${patient.id}">
      ${h(patient.name_alias)} <small>${patient.age}岁 · ${h(patient.sex)} · v${patient.revision}</small>
    </button>`,
        )
        .join("")
    : '<p class="hint" style="padding:10px">载入场景后建立首份病历。</p>';
}

async function loadPatient(id, requestedPage, replace = false) {
  workspaceCaptureForm();
  const generation=state.loadGeneration=(state.loadGeneration || 0)+1;
  const view=await api("/encounters/" + id);
  if(generation!==state.loadGeneration) return;
  workspaceCaptureForm();
  clearTimeout(state.dialoguePoll);
  state.chatDraft = "";
  state.safetyDraft = {};
  state.view = view;
  state.draft = { ...state.view.patient };
  state.selectedTarget = state.view.plan?.target_id || null;
  localStorage.setItem("plusPatient", id);
  restoreDraft(id, state.view.patient.revision);
  state.realRouteData = null;
  state.editingOrigin = false;
  $("#historyDialog").close();
  await refreshData();
  if(generation!==state.loadGeneration) return;
  navigate(requestedPage && canVisit(requestedPage) ? requestedPage : "workspace", replace);
  if (view.patient.intake_mode==="quick" && view.dialogue?.status==="active" && ["workspace","interview"].includes(currentPage())) {
    await handleCare({dataset:{care:"quick-review",id:""}});
  }
  if (busy()) pollRun();
  if (state.view.dialogue?.pending_turn) pollDialogue();
}

function loadScenario(id) {
  if (!state.data.scenarios?.length) return;
  workspaceCaptureForm();
  state.loadGeneration=(state.loadGeneration || 0)+1;
  clearTimeout(state.dialoguePoll);
  state.chatDraft = "";
  state.safetyDraft = {};
  const scenario =
    state.data.scenarios.find((item) => item.id === id) ||
    state.data.scenarios[0];
  state.view = null;
  state.clinicStep = "record";
  state.editingOrigin = false;
  state.selectedTarget = null;
  state.draft = {
    ...scenario,
    scenario_id: scenario.id,
    needs: [...scenario.needs],
    referral_mode: "real",
    origin_coord: state.data.geography?.default_origin || null,
  };
  state.realRouteData = null;
  localStorage.removeItem("plusPatient");
  $("#mobilePatientPicker").value = "";
  document.querySelectorAll(".patient-item.active").forEach((item) => item.classList.remove("active"));
  navigate("intake");
}

function readPatient() {
  const form = $("#patientForm");
  if (!form || busy() || dialogueLocked()) {
    const {
      name_alias,
      age,
      sex,
      text,
      urgency,
      transport,
      needs,
      scenario_id,
      pregnancy_status = "unknown",
    } = state.draft;
    return {
      name_alias,
      age,
      sex,
      text,
      urgency,
      transport,
      needs,
      scenario_id,
      pregnancy_status,
      patient_id: state.draft.patient_id || null,
      referral_mode: state.draft.referral_mode || "demo",
      intake_mode: state.draft.intake_mode || "guided",
      origin_source: state.draft.origin_source || "unverified",
      origin_coord: state.draft.origin_coord || null,
    };
  }
  const data = new FormData(form);
  return {
    name_alias: data.get("name_alias"),
    patient_id: state.draft.patient_id || null,
    age: data.get("age") === "" ? "" : Number(data.get("age")),
    sex: data.get("sex"),
    pregnancy_status: data.get("pregnancy_status") || "unknown",
    text: data.get("text"),
    urgency: data.get("urgency"),
    transport: data.get("transport"),
    needs: data.getAll("needs"),
    scenario_id: state.draft.scenario_id || "custom",
    intake_mode: data.get("intake_mode") || state.draft.intake_mode || "guided",
    origin_source: state.draft.origin_source || "unverified",
    referral_mode: state.draft.referral_mode || "demo",
    origin_coord: state.draft.origin_coord || null,
  };
}

async function savePatient() {
  const generation=state.loadGeneration || 0;
  const form = $("#patientForm");
  if (form && !form.reportValidity()) throw new Error("请填写完整的患者信息。");
  const patient = readPatient();
  const old = state.view?.patient;
  const comparable = (value, key) =>
    JSON.stringify(
      key === "needs"
        ? [...(value || [])].sort()
        : key === "pregnancy_status"
          ? value || "unknown"
          : value,
    );
  const changed =
    !old ||
    Object.keys(patient).some(
      (key) => comparable(patient[key], key) !== comparable(old[key], key),
    );
  if (!changed) return old;
  const result = old
    ? await api(`/encounters/${old.id}/revisions`, {
        ...patient,
        expected_revision: old.revision,
      })
    : await api("/encounters", patient);
  const view=await api("/encounters/" + result.id);
  if(generation!==(state.loadGeneration || 0) || state.view?.patient.id!==old?.id) {await refreshData();render();return result;}
  state.view = view;
  state.draft = { ...result };
  if (!old) {
    await clearCareDraft(intakeKey());
    if(generation!==(state.loadGeneration || 0)) return result;
    sessionStorage.removeItem(intakeKey());
    sessionStorage.removeItem("ruraldocDraft");
  }
  rememberDraft();
  localStorage.setItem("plusPatient", result.id);
  await refreshData();
  return result;
}

async function startRun(reuse = false) {
  if (localOnly()) throw new Error("当前为本机记录模式，请在诊所设置启用模型服务，或转为人工处置。");
  if (busy()) throw new Error("当前研判仍在进行，请等待结果。");
  if (dialogueBlocked())
    throw new Error("请先处理问诊停止原因，并由医生复核摘要。");
  const generation=state.loadGeneration || 0;
  const patient = await savePatient();
  if(state.view?.patient.id!==patient.id || generation!==(state.loadGeneration || 0)) return;
  const run = await api("/runs", {
    encounter_id: patient.id,
    expected_revision: patient.revision,
    mode: state.mode,
    reuse_rag: reuse,
  });
  if(state.view?.patient.id!==patient.id || generation!==(state.loadGeneration || 0)) return;
  state.view.run = run;
  navigate("plan");
  pollRun();
}

function pollRun() {
  clearTimeout(state.poll);
  const id = state.view?.run?.id;
  if (!id) return;
  state.poll = setTimeout(async () => {
    try {
      const run = await api("/runs/" + id);
      if (state.view?.run?.id !== id) return;
      state.view.run = run;
      if (["queued", "running"].includes(run.state)) {
        if (workspacePages.has(currentPage())) render();
        pollRun();
      } else {
        const owner=state.view.patient.id;
        const view=await api("/encounters/" + owner);
        if(state.view?.patient.id!==owner || state.view?.run?.id!==id) return;
        state.view = view;
        state.selectedTarget = state.view.plan?.target_id;
        await refreshData();
        render();
        toast(
          run.state === "ready"
            ? "综合方案已生成，请复核证据与处置条件。"
            : run.error,
          run.state !== "ready",
        );
      }
    } catch (error) {
      toast(error.message, true);
    }
  }, 1600);
}

function closeDetail() {
  $("#detailDialog").close();
  $("#detailContent").innerHTML = "";
  state.detail = null;
}

function openDetail(key) {
  state.detail = key;
  renderDetail();
  if (!$("#detailDialog").open) $("#detailDialog").showModal();
}

function renderDetail() {
  const p = state.draft || {};
  const contents = {
    summary: ["病历摘要", () => `<p class="detail-lead">${h(p.name_alias)} · ${h(p.sex)} · ${p.age} 岁</p><p class="preserve-lines">${h(p.text)}</p><hr><p>紧迫程度：${h({routine:"常规",urgent:"尽快评估",emergency:"急救协调",unknown:"待确认"}[p.urgency])}</p><p>转运要求：${h({ordinary:"普通交通",medical_transport:"医疗转运",unknown:"待确认"}[p.transport])}</p><p class="hint">${h(state.view?.patient.dialogue_guard?.status === "red_flag" ? "已触发危险信号，请立即由现场医护评估，常规鉴别已停止。" : "患者信息及风险状态需医生复核。")}</p><div class="detail-actions"><button class="button secondary" data-route="intake">编辑接诊记录</button><button class="text-button" id="exportCase" ${state.view ? "" : "disabled"}>导出病历</button></div>`],
    examples: ["选择一个演示病例", () => `<p class="hint">示例仅用于体验。选择后会新建一份接诊草稿。</p><div class="example-list">${state.data.scenarios.map(item => `<button class="example-option" data-example="${h(item.id)}"><strong>${h(item.name)}</strong><span>${h(item.goal)}</span></button>`).join("")}</div>`],
    decision: ["判断依据与核对结果", () => `${renderDecisionContext()}${renderIndependentReview(state.view?.plan)}${state.view?.plan?renderRag():""}`],
    "record-history": ["病历修订记录", () => (state.view?.care.fact_changes || []).map(c=>`<article class="care-history"><strong>${h(c.after.label)}</strong><p>${date(c.at)} · ${h(c.actor)}</p><p>原记录：${h(c.before?.value || "未记录")}</p><p>修订后：${h(c.after.value)} · ${h(careLabels[c.after.status])}</p></article>`).join("") || careEmpty("尚无逐项修订记录")],
    conversation: ["完整问答记录", () => renderConversation()],
    interviewInfo: ["问诊信息与规则", () => renderInterviewInfo()],
    assessment: ["候选病情与依据", () => renderRag()],
    evidence: ["研判依据", () => renderEvidence() || '<p class="hint">完成研判后，在这里查看候选病情对应的来源与适用条件。</p>'],
    timeline: ["病历时间线", () => renderTimeline() || '<p class="hint">保存接诊后，操作与状态更新将在这里保留。</p>'],
    hospital: ["医院资料与路线", () => renderRealHospitalDetails()],
    contact: ["联系前核实", () => `<p class="detail-lead">${h(selectedRealHospital()?.name || "请先选择候选医院")}</p><ul class="contact-list"><li>核实对应科室与所需检查是否可以安排。</li><li>确认当次接收状态、就诊时间与实际院区入口。</li><li>由医生确认患者稳定性、运输方式与随行要求。</li><li>核实实时道路、天气和车辆条件。</li></ul><p class="hint">当前没有医院接收接口；本页未向真实医院发送申请。</p><button class="button secondary" data-nav="clinic" data-open-plan>查看处置方案与本机记录</button>`],
    settings: ["工作台设置", () => `<div class="field"><label class="label" for="mode">研判模式</label><select id="mode" ${busy() || dialogueLocked() ? "disabled" : ""}><option value="live" ${state.mode === "live" ? "selected" : ""}>DeepSeek 真实调用</option><option value="fixture" ${state.mode === "fixture" ? "selected" : ""}>本地检索回放</option></select><p class="hint">${state.data.model_configured ? h(state.data.model) + " · 非思考模式" : "真实模型尚未配置"}</p></div>${careButton("trial","记录本次医生试用","","text-button")}${careButton("trials","查看医生试用记录","","text-button")}<details><summary>问诊覆盖范围</summary><div class="coverage-grid">${(state.data.specialty_packs || []).map((item) => `<div><strong>${h(item.name)}</strong><p class="hint">${h(item.complaints.join("、"))}</p></div>`).join("")}</div></details><hr><p class="hint">本机数据库保存病历与状态。重置会清空演示记录。</p><button class="button secondary" id="resetDemo">重置演示数据</button>`],
    about: ["数据与使用范围", () => `<p>地图使用林芝城区真实医院位置与 OpenStreetMap 道路快照，可计算已收录道路的路径。</p><p>患者、诊所库存及接收回执为演示记录；医院当次接收、实时路况和车辆调度需另外确认。</p><p>候选病情与处置方案供医生复核，当前系统未经临床验证。经验库本轮暂不纳入主工作流。</p><p class="hint">版本 v${h(state.data.version)}</p>`],
  };
  const entry = state.data.desktop && ["settings", "about"].includes(state.detail)
    ? ["RuralDoc 设置与使用范围", () => renderDesktopSettings(state.detail === "about")]
    : contents[state.detail] || contents.summary;
  $("#detailTitle").textContent = entry[0];
  $("#detailContent").innerHTML = entry[1]();
}

function render() {
  workspaceCaptureForm();
  const active=document.activeElement;
  const focus=active?.id && active.closest("#mainContent") ? {id:active.id,start:active.selectionStart,end:active.selectionEnd,owner:document.getElementById("mainContent").dataset.owner}:null;
  const expanded=[...document.querySelectorAll("#mainContent details[open]")].map(e=>e.querySelector("summary")?.textContent);
  if (state.map) {state.map.remove();state.map=null;}
  $(".page-title").hidden=true;
  $("#workspaceQueue").innerHTML=renderWorkspaceQueue();
  $("#patientContext").innerHTML=renderWorkspaceIdentity();
  $("#patientContext").hidden=!$("#patientContext").innerHTML;
  const renderers={
    home:()=>renderWorkspaceHome(),followups:()=>renderWorkspaceHome(true),records:renderRecords,
    profiles:renderCareProfiles,
    resources:()=>`<section class="resource-screen record-sheet"><div class="section-line"><h1 id="screenHeading" tabindex="-1">诊所资源</h1>${state.view?'<button class="text-button" data-route="workspace">返回本次接诊</button>':""}</div>${renderResources()}</section>`,
  };
  const patientPage=workspacePages.has(currentPage());
  document.body.dataset.page=currentPage();
  document.body.classList.toggle("case-open",patientPage);
  $("#mainContent").innerHTML=patientPage?renderWorkspace():(renderers[state.tab] || renderers.home)();
  $("#mainContent").dataset.owner=state.view?.patient.id || "new";
  workspaceRestoreForm();
  if(focus?.owner===$("#mainContent").dataset.owner) {
    const target=document.getElementById(focus.id);
    if(target) {target.focus({preventScroll:true});if(typeof focus.start==="number" && ["text","search","textarea"].includes(target.type)) target.setSelectionRange(focus.start,focus.end);}
    document.querySelectorAll("#mainContent details").forEach(e=>{if(expanded.includes(e.querySelector("summary")?.textContent)) e.open=true;});
  }
  document.body.classList.toggle("intake-new",!state.view);
  applyLayout();
  if (patientPage) $("[data-current]").setAttribute("aria-current","page"); else $("[data-current]").removeAttribute("aria-current");
  const globalPage=patientPage?"workspace":currentPage()==="records"?"home":currentPage();
  document.querySelectorAll('.app-header-actions [data-route]').forEach(button=>{
    if(button.dataset.route===globalPage) button.setAttribute('aria-current','page');else button.removeAttribute('aria-current');
  });
  if(state.tab==="hospitals") drawMap();
  if($("#detailDialog").open) renderDetail();
}

function renderPatientEditor() {
  const p = state.draft;
  const locked = busy() || dialogueLocked();
  const choices = (items, current) => items.map(([value, label]) => `<option value="${value}" ${current === value ? "selected" : ""}>${label}</option>`).join("");
  return `<section class="task-card">${locked ? '<p class="notice">当前记录已进入问诊或研判。需补充、纠正主诉时，请在问诊中说明。</p>' : ""}<form id="patientForm"><fieldset ${locked ? "disabled" : ""}>
    <div class="identity-fields"><div class="field"><label class="label" for="patientName">患者代称</label><input id="patientName" name="name_alias" required maxlength="40" autocomplete="off" placeholder="例如：张女士" value="${h(p.name_alias)}"></div><div class="field"><label class="label" for="patientAge">年龄</label><input id="patientAge" name="age" required type="number" min="0" max="120" value="${h(p.age)}"></div><div class="field"><label class="label" for="patientSex">性别</label><select id="patientSex" name="sex">${options(["未知", "男", "女"], p.sex)}</select></div></div>
    <div class="field"><label class="label" for="patientText">主诉与就诊经过</label><textarea id="patientText" name="text" required minlength="5" maxlength="6000" placeholder="记录患者原话，包括什么时候开始、哪里不舒服，以及已有检查。">${h(p.text)}</textarea></div>
    <details class="optional-fields"><summary>${rdIcon("plus",16)}补充信息 <span>检查需求、妊娠状态与转运要求</span></summary><div class="field"><label class="label" for="pregnancyStatus">妊娠 / 产后状态</label><select id="pregnancyStatus" name="pregnancy_status">${choices([["unknown","尚未确认"],["not_applicable","不适用"],["not_pregnant","已确认未怀孕"],["possible","可能怀孕"],["pregnant","怀孕"],["postpartum","产后 / 哺乳期"]],p.pregnancy_status || "unknown")}</select></div><div class="field-row"><div class="field"><label class="label" for="patientUrgency">紧迫程度</label><select id="patientUrgency" name="urgency">${choices([["routine","常规"],["urgent","尽快评估"],["emergency","急救协调"],["unknown","待确认"]],p.urgency)}</select></div><div class="field"><label class="label" for="patientTransport">转运要求</label><select id="patientTransport" name="transport">${choices([["unknown","待确认"],["ordinary","普通交通"],["medical_transport","医疗转运"]],p.transport)}</select></div></div><p class="label">医生确认的服务需求</p><p class="hint">可在复核时再确认。勾选内容用于资源匹配。</p><div class="needs">${state.data.resources.map(item => `<label class="check"><input type="checkbox" name="needs" value="${h(item.id)}" ${p.needs.includes(item.id) ? "checked" : ""}>${h(item.name.replace("（模拟品规）", ""))}</label>`).join("")}</div></details>
    ${state.view?"":intakeChoices(p)}</fieldset><div class="task-actions"><button type="button" class="text-button" data-route="home">返回工作台</button><button type="submit" class="button primary" ${busy() ? "disabled" : ""}>${state.view?"保存接诊记录":intakeSubmitLabel(p.intake_mode)}</button></div></form></section>`;
}

function renderRag() {
  if (state.view?.patient.dialogue_guard?.status === "red_flag")
    return '<section class="panel"><div class="panel-head"><h2>常规鉴别已停止</h2><span class="chip danger-chip">危险信号优先</span></div><div class="panel-body">先由现场医护评估与协调急救，不再继续生成普通候选病情。</div></section>';
  const run = state.view?.run;
  const rag = state.view?.plan?.rag;
  const validationIssues = run?.error_details?.attempts?.at(-1)?.issues || [];
  const stepIndex =
    {
      queued: 0,
      patient: 0,
      retrieve: 1,
      model: 1,
      model_repair: 1,
      rag: 1,
      resources: 2,
      done: 3,
    }[run?.step] ?? -1;
  const trace = ["患者状态", "MedRAGPlus", "资源与路径", "综合方案"]
    .map(
      (label, i) =>
        `<div class="trace-step ${i < stepIndex || run?.state === "ready" ? "done" : i === stepIndex ? "current" : ""}">${label}</div>`,
    )
    .join("");
  let body;
  if (busy())
    body = `<div class="empty busy"><span class="empty-symbol">◌</span>${h(run.trace?.at(-1)?.title || "正在准备患者信息…")}<br>${run.mode === "fixture" ? "正在完成本地检索与资源核实。" : "真实模型调用可能需要数十秒。"}</div>`;
  else if (run?.state === "failed" || run?.state === "superseded")
    body = `<div class="error-box">${h(run.error)}${
      validationIssues.length
        ? `<details><summary>查看校验原因</summary><ul>${validationIssues
            .slice(0, 5)
            .map((issue) => `<li>${h(issue.detail)}</li>`)
            .join("")}</ul></details>`
        : ""
    }<br>可重试，或在设置中切换本地检索回放。</div>`;
  else if (!rag)
    body =
      '<div class="empty"><span class="empty-symbol">⌘</span>载入病例并启动总控研判<br>这里将展示候选病情及可核查的证据。</div>';
  else
    body = `<div class="summary">${h(rag.summary)}</div>${rag.candidates.map((item, i) => `<div class="candidate"><span class="rank">${i + 1}</span><div><div class="candidate-title">${h(item.name)}</div><p>${h(item.reason)}</p></div><button class="evidence-link" data-evidence="${h(item.evidence_ids[0])}">${item.evidence_ids.length} 条证据 ↗</button></div>`).join("")}${rag.missing_information.length ? `<div class="missing">待核实事项<ul>${rag.missing_information.map((item) => `<li>${h(item)}</li>`).join("")}</ul></div>` : ""}`;
  return `<section class="panel"><div class="panel-head"><h2>研判摘要与待鉴别方向</h2><button class="text-button" data-detail="evidence">查看依据 ↗</button></div>${busy() ? `<div class="trace">${trace}</div>` : ""}${body}</section>`;
}

function renderReferral(ref) {
  const actions = {
    requested: [
      ["accept", "模拟接收确认"],
      ["reject", "暂不能接收"],
      ["cancel", "取消申请"],
    ],
    accepted: [
      ["depart", "记录出发"],
      ["cancel", "取消申请"],
    ],
    departed: [["arrive", "记录到院回执"]],
    arrived: [["complete", "关闭转诊流程"]],
    completed: [],
    rejected: [["replan", "重新选择去向"]],
    cancelled: [["replan", "重新选择去向"]],
  };
  const stored = state.data.experiences.some(
    (item) => item.referral_id === ref.id,
  );
  return `<div class="ref-card"><div class="ref-top"><h3>${h(ref.hospital_name)}</h3><span class="chip ${ref.status === "rejected" ? "amber" : ""}">${statusText[ref.status]}</span></div><p>模拟申请 ${h(ref.id.slice(-8))}${ref.accepted_until ? " · 接收有效至 " + date(ref.accepted_until) : ""}</p><div class="plan-actions">${(actions[ref.status] || []).map(([action, label]) => `<button class="button ${action === "cancel" || action === "reject" ? "secondary" : "primary"} small-button" data-action="${action}" ${action === "experience" && stored ? "disabled" : ""}>${action === "experience" && stored ? "经验已入库" : label}</button>`).join("")}</div></div>`;
}

function renderEvidence() {
  const rag = state.view?.plan?.rag;
  if (!rag?.evidence.length) return "";
  return `<section class="evidence-section" id="evidenceSection"><div class="section-title"><h2>检索证据</h2><p>${rag.channels.map((item) => `${channelText[item.name]} ${item.count}`).join(" · ")}</p></div><div class="evidence-grid">${rag.evidence
    .map(
      (item) =>
        `<article class="evidence-card" id="e-${h(item.id)}"><span class="chip ${item.channel === "kg" ? "blue" : ""}">${channelText[item.channel]}</span><h3 style="margin-top:9px">${h(item.title)}</h3><div class="source">${h(item.source_label || (item.synthetic ? "已审核的模拟经验" : "现有 DermNet 医学参考资料"))}</div><p>${h(item.presentation)}</p><details><summary>查看判断与适用条件</summary><p>${h(item.judgment)}</p><p>${h(item.management)}</p><p>${h(item.preconditions)}</p>${
          item.graph_facts?.length
            ? `<p class="hint">知识图谱相关事实</p><ul>${item.graph_facts
                .slice(0, 6)
                .map((fact) => `<li>${h(fact.target)}</li>`)
                .join("")}</ul>`
            : ""
        }${/^https?:\/\//.test(item.source_url) ? `<p><a href="${h(item.source_url)}" target="_blank" rel="noreferrer">查看原始来源 ↗</a></p>` : ""}</details></article>`,
    )
    .join("")}</div></section>`;
}

function renderTimeline() {
  if (!state.view?.timeline.length) return "";
  return `<section class="panel timeline"><div class="panel-head"><h2>病历时间线</h2><span class="chip">${state.view.timeline.length} 条记录</span></div>${state.view.timeline.map((event) => `<div class="timeline-item"><time>${date(event.at)}</time><div><strong>${h(event.title)}</strong><p>${h(event.detail)}</p></div></div>`).join("")}</section>`;
}

function renderResources() {
  return `<div class="resource-tools"><label class="queue-find" for="resourceSearch">${rdIcon("search",17)}<span class="sr-only">查找药品、检查或设备</span><input id="resourceSearch" type="search" placeholder="查找药品、检查或设备" value="${h(state.resourceSearch || "")}"></label>
    <button class="button primary" data-verify-stock>${rdIcon("all",17)}批量核对资源</button></div><div id="resourceResults">${renderResourceRows()}</div><details class="resource-barcode practice-only"><summary>按药品条码查询</summary><label class="label" for="barcode">药品条码</label><input id="barcode" placeholder="例如 6901234567892" inputmode="numeric"><button class="button secondary" data-action="barcode">查询模拟商品库</button><p class="hint" id="barcodeResult">查询结果经核对后维护库存。</p></details>`;
}

function renderResourceRows() {
  const rows = state.data.resources.filter(item => item.name.includes(state.resourceSearch || ""));
  return rows.map(item => `<details class="resource-row" name="resource" data-resource-card="${h(item.id)}"><summary><span>${h(item.name)}</span><span class="stock-quantity">${item.verified_at && item.status!=="unknown" && new Date(item.expires_at)>new Date()?h(item.quantity)+" "+h(item.unit):""}</span><span class="resource-state" data-stock-state="${new Date(item.expires_at)<=new Date()?"unknown":h(item.status)}">${!item.verified_at?"尚未核实":new Date(item.expires_at)<=new Date()?"已过期 · 待核实":h(statusText[item.status])}</span></summary><div class="resource-editor"><p class="hint">${item.verified_at?"核实于 "+date(item.verified_at):"尚未核实"}</p><div class="field-row"><div><label class="label" for="status-${h(item.id)}">可用状态</label><select id="status-${h(item.id)}" class="res-status">${options(["available", "unavailable", "unknown"], item.status)}</select></div><div><label class="label" for="quantity-${h(item.id)}">数量 / ${h(item.unit)}</label><input id="quantity-${h(item.id)}" class="res-qty" type="number" min="0" max="100000" value="${item.quantity}"></div></div><div class="task-actions"><button class="text-button practice-only" data-resource-expire="${h(item.id)}">模拟信息过期</button><button class="button primary" data-resource-save="${h(item.id)}">核实并保存</button></div></div></details>`).join("") || '<p class="quiet-empty">没有匹配的资源。</p>';
}

function renderHospitals() {
  if (state.draft?.referral_mode === "real") return renderRealHospitals();
  const plan = state.view?.plan;
  const hospitals =
    plan?.hospitals ||
    state.data.hospitals.map((item) => ({
      ...item,
      status: "pending",
      reasons: ["完成患者研判后匹配所需能力"],
      total_minutes: item.minutes + item.wait_minutes,
    }));
  return `<section class="panel" style="padding:18px;margin-bottom:16px"><p>当前历史病例仍使用模拟院区。</p><button class="button primary small-button" data-action="real-geography">改用真实医院与道路</button></section><div class="map-layout"><section class="panel"><div class="panel-head"><h2>模拟转诊路径</h2><span class="chip">河谷基层诊所</span></div><div class="map-wrap"><div id="hospitalMap"></div><div class="map-label">虚构院区与模拟线路 · 不用于实际导航</div></div></section><section class="panel hospital-choices">${hospitals.map((item) => `<div class="hospital-choice ${(state.selectedTarget || plan?.target_id) === item.id ? "selected" : ""}" data-map-target="${item.id}"><h3>${h(item.name)}</h3><p>${h(item.level)}</p><div class="time">${item.total_minutes}<small>分钟 · 行驶与等待合计</small></div><span class="chip ${item.status === "excluded" ? "amber" : ""}">${statusText[item.status]}</span><p>${h(item.reasons.length ? item.reasons.join("；") : "所需服务与当前条件完整，可联系确认。")}</p></div>`).join("")}</section></div>
    <details class="legacy-conditions"><summary>调整模拟院区与交通条件</summary><section class="panel"><div class="panel-head"><h2>模拟条件</h2>${state.view ? '<button class="button primary small-button" data-action="replan">重新规划</button>' : ""}</div><div class="table-wrap"><table class="hospital-table"><thead><tr><th>院区 / 服务</th><th>接诊条件</th><th>道路</th><th>运输条件</th><th>行驶分钟</th><th>等待分钟</th><th></th></tr></thead><tbody>${state.data.hospitals.map((item) => `<tr data-hospital-row="${item.id}"><td><div class="name">${h(item.name)}</div><small>${item.services.map((id) => h(state.data.resources.find((x) => x.id === id)?.name.replace("（模拟品规）", ""))).join("、")}</small></td><td><select class="h-intake">${options(["available", "unavailable", "unknown"], item.intake)}</select></td><td><select class="h-road">${options(["reachable", "unreachable", "unknown"], item.road)}</select></td><td><select class="h-transport">${options(["available", "unavailable", "unknown"], item.transport)}</select></td><td><input class="h-minutes" type="number" min="1" max="1440" value="${item.minutes}"></td><td><input class="h-wait" type="number" min="0" max="1440" value="${item.wait_minutes}"></td><td><button class="button secondary small-button" data-hospital-save="${item.id}">保存</button></td></tr>`).join("")}</tbody></table></div></section></details>`;
}

function drawMap() {
  if (state.draft?.referral_mode === "real") return drawRealMap();
  const map = L.map("hospitalMap", {
    zoomControl: true,
    attributionControl: false,
  });
  state.map = map;
  const clinic = state.data.clinic.coord;
  L.circleMarker(clinic, {
    radius: 9,
    color: "#214e3d",
    fillColor: "#214e3d",
    fillOpacity: 1,
    weight: 3,
  })
    .addTo(map)
    .bindTooltip("河谷基层诊所", { permanent: true, direction: "bottom" });
  const selected = state.selectedTarget || state.view?.plan?.target_id;
  const bounds = [clinic];
  state.data.hospitals.forEach((item) => {
    const active = item.id === selected;
    L.polyline(item.route_points, {
      color: active ? "#437b59" : "#a9bbae",
      weight: active ? 4 : 2,
      dashArray: active ? "" : "6 7",
    }).addTo(map);
    L.circleMarker(item.coord, {
      radius: active ? 9 : 7,
      fillColor: active ? "#437b59" : "#829a87",
      color: "white",
      fillOpacity: 1,
      weight: 3,
    })
      .addTo(map)
      .bindTooltip(item.name, { permanent: true, direction: "top" })
      .on("click", () => {
        state.selectedTarget = item.id;
        render();
      });
    bounds.push(item.coord);
  });
  map.fitBounds(bounds, { padding: [70, 55] });
}

function renderExperiences() {
  const imported = state.data.external_evidence || [];
  const entries = [...imported, ...state.data.experiences];
  const intro = `<section class="panel" style="padding:24px;margin-bottom:20px"><div class="panel-head" style="padding:0"><div><h2>让外部经验进入研判</h2><p class="hint" style="margin-top:8px">分别保存初诊表现、专家判断、处理方式和适用条件。录入后重新启动总控研判，即可参与检索。</p></div><button class="button primary" data-action="external">录入外部经验</button></div><p class="hint" style="margin-top:12px">本机已录入 ${imported.length} 条外部经验 · 已审核 ${state.data.experiences.length} 条转诊反馈 · 预置专家经验均为模拟示例</p></section>`;
  if (!entries.length)
    return (
      intro +
      '<div class="data-empty"><h2>经验库已准备就绪</h2><p style="margin-top:12px">录入外部经验，或完成模拟到院回执并审核经验入库。<br>新增内容将用于后续接诊的独立检索。</p></div>'
    );
  return (
    intro +
    `<div class="experience-grid">${entries.map((item) => `<article class="panel experience-card"><span class="chip">${item.channel === "huaxi_cases" ? "外部经验" : "转诊反馈"} · 模拟病例</span><h3 style="margin-top:12px">${h(item.title)}</h3><p><strong>初诊表现</strong><br>${h(item.presentation)}</p><p><strong>判断与处理</strong><br>${h(item.judgment)}<br>${h(item.management)}</p><p class="hint">${h(item.preconditions || item.hospital_name)} · ${date(item.created_at)}</p>${item.encounter_id ? `<button class="button secondary small-button" style="margin-top:15px" data-patient="${item.encounter_id}">查看来源病历 ↗</button>` : ""}</article>`).join("")}</div>`
  );
}

function openExternalEvidence() {
  $("#confirmDialog").textContent = "保存记录";
  $("#dialogTitle").textContent = "录入模拟外部经验";
  $("#dialogFields").innerHTML =
    `<p class="dialog-note">填写用于演示的经验资料。界面将标记为模拟经验，不声称来自真实医院。</p><div class="field"><label class="label" for="extTitle">经验标题</label><input id="extTitle" required minlength="2" maxlength="100"></div><div class="field"><label class="label" for="extPresentation">初诊表现（用于相似病例检索）</label><textarea id="extPresentation" required minlength="10" maxlength="3000"></textarea></div><div class="field"><label class="label" for="extCode">支持的候选病种</label><select id="extCode">${Object.entries(
      state.data.diseases,
    )
      .map(([code, label]) => `<option value="${code}">${h(label)}</option>`)
      .join("")}</select></div>${[
      ["Judgment", "专家判断"],
      ["Management", "处理方式"],
      ["Preconditions", "适用条件与限制"],
    ]
      .map(
        ([field, label]) =>
          `<div class="field"><label class="label" for="ext${field}">${label}</label><textarea id="ext${field}" required minlength="5" maxlength="1000"></textarea></div>`,
      )
      .join("")}`;
  dialogAction = async () => {
    await api("/knowledge/external", {
      title: $("#extTitle").value,
      presentation: $("#extPresentation").value,
      codes: [$("#extCode").value],
      judgment: $("#extJudgment").value,
      management: $("#extManagement").value,
      preconditions: $("#extPreconditions").value,
    });
    await refreshData();
    render();
  };
  $("#actionDialog").showModal();
}

let dialogAction;
function openNote(action) {
  $("#confirmDialog").textContent = "保存记录";
  const ref = currentReferral();
  const titles = {
    accept: "录入模拟接收确认",
    reject: "记录暂不能接收",
    cancel: "取消本次申请",
    depart: "记录转运出发",
    arrive: "记录到院回执",
    complete: "关闭转诊流程",
    experience: "审核并保存转诊经验",
    local: "记录本地处置与随访",
    reset: "重置演示数据",
  };
  const defaults = {
    accept: "模拟接收方已确认可接诊，请按约定时间到院。",
    reject: "接收方当前无法安排所需服务，请联系其他院区。",
    cancel: "本次申请取消，重新核实患者情况与去向。",
    depart: "已复核接收期限、患者信息与运输条件，开始模拟转运。",
    arrive: "已收到模拟到院回执，接收方完成接诊交接。",
    complete: "模拟转诊流程已完成，后续信息已记录。",
    experience: "患者已完成专科接诊，补充检查结果与后续处理建议已回传。",
    local: "已完成基层检查与皮肤护理指导，安排复诊并记录症状变化。",
  };
  $("#dialogTitle").textContent = titles[action];
  if (action === "reset")
    $("#dialogFields").innerHTML =
      '<p class="dialog-note">将清空此 Demo 的患者、转诊、经验与操作记录，并恢复模拟资源初始值。</p>';
  else
    $("#dialogFields").innerHTML =
      `<p class="dialog-note">${action === "experience" ? "初诊描述将用于检索，后续反馈单独保存。" : "此操作保存到本机模拟病历，不向真实医院发送申请。"}</p>${["accept", "reject", "arrive"].includes(action) ? '<div class="field"><label class="label">联系人</label><input id="dialogContact" value="演示接收方" required></div>' : ""}${action === "accept" ? '<div class="field"><label class="label">接收有效期 / 分钟</label><input id="dialogMinutes" type="number" min="1" max="120" value="30" required></div>' : ""}${
        action === "experience"
          ? `<div class="field"><label class="label">反馈诊断</label><select id="dialogDiagnosis"><option value="">尚未确认，保留原候选</option>${Object.entries(
              state.data.diseases,
            )
              .map(
                ([code, label]) =>
                  `<option value="${code}">${h(label)}</option>`,
              )
              .join("")}</select></div>`
          : ""
      }<div class="field"><label class="label">${action === "experience" ? "后续诊疗反馈" : "记录内容"}</label><textarea id="dialogNote" required minlength="${action === "experience" ? 5 : 2}">${defaults[action]}</textarea></div>`;
  dialogAction = async () => {
    if (action === "reset") {
      await api("/demo/reset", {});
      state.view = null;
      localStorage.removeItem("plusPatient");
      await refreshData();
      state.draft = null;
      for (const key of Object.keys(sessionStorage)) {
        if (key.startsWith("ruraldocDraft") || key.startsWith("ruraldocInput:")) sessionStorage.removeItem(key);
      }
      navigate("home");
      return;
    }
    const note = $("#dialogNote").value;
    if (action === "local")
      await api("/care-executions", { plan_id: state.view.plan.id, note });
    else if (action === "experience")
      await api("/experiences", {
        referral_id: ref.id,
        diagnosis_code: $("#dialogDiagnosis").value || null,
        outcome: note,
      });
    else
      await api(`/referrals/${ref.id}/events`, {
        action,
        expected_version: ref.version,
        note,
        contact: $("#dialogContact")?.value || "演示医生",
        valid_minutes: Number($("#dialogMinutes")?.value || 30),
      });
    state.view = await api("/encounters/" + state.view.patient.id);
    await refreshData();
    render();
  };
  $("#actionDialog").showModal();
}

async function perform(action) {
  if (action === "resume-intake") {
    resumeIntake();
  } else if (action === "intake-next") {
    const generation=state.loadGeneration || 0;
    const creating=!state.view;
    const patient=await savePatient();
    if(state.view?.patient.id!==patient.id || generation!==(state.loadGeneration || 0)) return;
    const session = state.view.dialogue;
    if (creating && patient.intake_mode==="quick" && session?.status==="active") {
      navigate("workspace");
      await handleCare({dataset:{care:"quick-review",id:""}});
      return;
    }
    if (!creating || patient.intake_mode==="manual" || session?.status==="red_flag" || localOnly()) {
      navigate("workspace"); return;
    }
    if (!session || (session.status !== "red_flag" && (session.legacy_policy || session.base_revision !== state.view.patient.revision))) await handleDialogue("dialogue-start");
    if(state.view?.patient.id===patient.id) navigate("interview");
  } else if (action === "review-and-run") {
    if (!$("#reviewForm").reportValidity()) return;
    const generation=state.loadGeneration || 0;
    const owner=await submitDialogueReview();
    if(state.view?.patient.id!==owner || generation!==(state.loadGeneration || 0)) return;
    await startRun();
  } else if (action === "report-risk") {
    openRiskReport();
  } else if (action === "real-geography") {
    if (busy() || dialogueLocked()) throw new Error("请等待当前研判或问诊结束后切换地图。");
    state.draft.referral_mode = "real";
    state.draft.origin_coord = state.data.desktop?.profile==="clinic"?state.data.desktop.origin_coord || null:state.data.geography?.default_origin || null;
    state.draft.origin_source=state.data.desktop?.origin_coord && state.data.desktop.profile==="clinic"?"clinic":"unverified";
    state.realRouteData = null;
    render();
  } else if (action === "save-origin") {
    const desiredTab = state.tab;
    await savePatient();
    state.editingOrigin = false;
    state.tab = desiredTab;
    render();
    toast("接诊起点已写入患者版本；重新规划即可使用这一起点。");
  } else if (action === "reset-origin") {
    if (state.data.desktop?.profile==="clinic") return;
    setRealOrigin(state.data.geography.default_origin);
    state.draft.origin_source="unverified";render();
  } else if (action.startsWith("dialogue-")) {
    await handleDialogue(action);
  } else if (action === "external") {
    openExternalEvidence();
  } else if (action === "save") {
    await savePatient();
    render();
    toast("患者信息已保存。");
  } else if (action === "run" || action === "replan")
    await startRun(action === "replan");
  else if (action === "approve") {
    const plan = state.view.plan;
    await api(`/plans/${plan.id}/approval`, {
      expected_version: plan.version,
      target_id: $("#targetHospital")?.value || plan.target_id,
      comment: "演示医生已复核患者信息、证据及资源条件。",
    });
    state.view = await api("/encounters/" + state.view.patient.id);
    render();
    toast("方案已确认。");
  } else if (action === "refer") {
    await api("/referrals", { plan_id: state.view.plan.id });
    state.view = await api("/encounters/" + state.view.patient.id);
    render();
    toast("模拟申请已建立，等待接收确认。");
  } else if (action === "barcode") {
    const value = $("#barcode").value.trim();
    if (!value) throw new Error("请输入条码。");
    const result = await api("/catalog/barcode/" + encodeURIComponent(value));
    $("#barcodeResult").textContent = result.product
      ? `${result.product.name} · 当前 ${result.product.quantity} ${result.product.unit}`
      : {
          invalid: "条码格式或校验位错误。",
          not_found: "模拟商品库未命中，可维护下方库存。",
        }[result.status];
  } else openNote(action);
}

document.addEventListener("input", (event) => {
  if (event.target.closest("#patientForm") && !busy()) {
    state.draft = readPatient();
    if (event.target.name==="intake_mode") {
      $("#patientForm [type=submit]").textContent=intakeSubmitLabel(state.draft.intake_mode);
      $("#workspaceAssistant").outerHTML=renderWorkspaceAssistant();
    }
    rememberDraft();
  }
  if (event.target.id === "resourceSearch") {
    state.resourceSearch = event.target.value;
    $("#resourceResults").innerHTML = renderResourceRows();
  }
  if (event.target.id === "recordSearch") {
    state.recordSearch = event.target.value;
    $("#recordResults").innerHTML = patientRows(state.data.encounters.filter(p => p.name_alias.includes(state.recordSearch))) || '<p class="quiet-empty">没有匹配的记录。</p>';
  }
});
document.addEventListener("change", (event) => {
  if (event.target.id === "mobilePatientPicker" && event.target.value)
    loadPatient(event.target.value).catch((error) =>
      toast(error.message, true),
    );
  if (event.target.id === "scenario") loadScenario(event.target.value);
  if (event.target.id === "mode") {
    state.mode = event.target.value;
    localStorage.setItem("plusMode", state.mode);
  }
  if (event.target.id === "targetHospital")
    state.selectedTarget = event.target.value;
});
document.addEventListener("click", async (event) => {
  const button = event.target.closest("button,[data-map-target]");
  if (!button || button.disabled) return;
  if (button.id === "confirmDialog") return;
  try {
    if (handleRounds(button)) return;
    if (button.hasAttribute("data-verify-stock")) {openStockReview();return;}
    if (button.dataset.care) { await handleCare(button); return; }
    if (button.dataset.route) { navigate(button.dataset.route); return; }
    if (button.dataset.example) { loadScenario(button.dataset.example); return; }
    if (button.dataset.tab || button.dataset.nav) {
      const target = button.dataset.tab || button.dataset.nav;
      navigate(button.hasAttribute("data-open-plan") ? "plan" : ({clinic:"intake",hospitals:"referral"}[target] || target));
      return;
    }
    if (button.hasAttribute("data-history")) { navigate("records"); return; }
    if (button.hasAttribute("data-close-history")) { $("#historyDialog").close(); return; }
    if (button.dataset.detail) { openDetail(button.dataset.detail); return; }
    if (button.hasAttribute("data-close-detail")) { closeDetail(); return; }
    if (button.dataset.step) { navigate(button.dataset.step === "record" ? "intake" : button.dataset.step); return; }
    if (button.hasAttribute("data-edit-origin")) { state.editingOrigin = !state.editingOrigin; render(); return; }
    if (button.hasAttribute("data-retry-route")) { state.realErrorKey = null; render(); return; }
    if (button.dataset.patient) {
      await loadPatient(button.dataset.patient,button.dataset.resume);
      return;
    }
    if (button.dataset.evidence) {
      openDetail("evidence");
      document
        .getElementById("e-" + button.dataset.evidence)
        ?.scrollIntoView({ behavior: "smooth", block: "center" });
      return;
    }
    if (button.dataset.mapTarget) {
      state.selectedTarget = button.dataset.mapTarget;
      render();
      return;
    }
    if (button.id === "newCase" || button.hasAttribute("data-new-case")) {
      newIntake();
      return;
    }
    if (button.id === "resetDemo") {
      openNote("reset");
      return;
    }
    if (button.id === "exportCase") {
      window.location.href =
        "/api/v1/encounters/" + state.view.patient.id + "/export";
      return;
    }
    if (button.id === "closeDialog" || button.id === "cancelDialog") {
      $("#actionDialog").close();
      return;
    }
    button.disabled = true;
    if (button.dataset.resourceSave || button.dataset.resourceExpire) {
      const id = button.dataset.resourceSave || button.dataset.resourceExpire;
      const item = state.data.resources.find((x) => x.id === id);
      const card = document.querySelector(`[data-resource-card="${id}"]`);
      await api("/resources/" + id, {
        expected_version: item.version,
        status: card.querySelector(".res-status").value,
        quantity: Number(card.querySelector(".res-qty").value),
        expire: Boolean(button.dataset.resourceExpire),
      });
      if (state.view)
        state.view = await api("/encounters/" + state.view.patient.id);
      await refreshData();
      render();
      toast("资源已更新，当前患者可重新规划。");
    } else if (button.dataset.hospitalSave) {
      const id = button.dataset.hospitalSave;
      const item = state.data.hospitals.find((x) => x.id === id);
      const row = document.querySelector(`[data-hospital-row="${id}"]`);
      await api("/hospitals/" + id, {
        expected_version: item.version,
        intake: row.querySelector(".h-intake").value,
        road: row.querySelector(".h-road").value,
        transport: row.querySelector(".h-transport").value,
        minutes: Number(row.querySelector(".h-minutes").value),
        wait_minutes: Number(row.querySelector(".h-wait").value),
      });
      if (state.view)
        state.view = await api("/encounters/" + state.view.patient.id);
      await refreshData();
      render();
      toast("院区与交通条件已保存。");
    } else if (button.dataset.action) await perform(button.dataset.action);
  } catch (error) {
    toast(error.message, true);
  } finally {
    if (button.isConnected && button.id !== "confirmDialog")
      button.disabled = false;
  }
});

document.addEventListener("submit", async (event) => {
  if (event.target.id !== "patientForm") return;
  event.preventDefault();
  const button = event.target.querySelector('[type="submit"]');
  if (button.disabled) return;
  button.disabled = true;
  try { await perform("intake-next"); }
  catch (error) { toast(error.message, true); }
  finally { if (button.isConnected) button.disabled = false; }
});

$("#actionForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  $("#confirmDialog").disabled = true;
  try {
    await dialogAction();
    $("#actionDialog").close();
    toast("记录已保存。");
  } catch (error) {
    toast(error.message, true);
  } finally {
    $("#confirmDialog").disabled = false;
  }
});

(async () => {
  try {
    $("#mainContent").innerHTML =
      '<div class="loading">正在加载本机工作台…</div>';
    initChrome();
    await loadLayout();
    await refreshData();
    await restoreRoute();
  } catch (error) {
    $("#mainContent").innerHTML =
      `<div class="error-box">${h(error.message)}</div>`;
  }
})();

const state = {
  data: null,
  view: null,
  draft: null,
  tab: "hospitals",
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

async function loadPatient(id) {
  clearTimeout(state.dialoguePoll);
  state.chatDraft = "";
  state.safetyDraft = {};
  state.view = await api("/encounters/" + id);
  state.draft = { ...state.view.patient };
  state.selectedTarget = state.view.plan?.target_id || null;
  localStorage.setItem("plusPatient", id);
  state.tab = "hospitals";
  state.clinicStep = "record";
  state.editingOrigin = false;
  $("#historyDialog").close();
  await refreshData();
  render();
  if (busy()) pollRun();
  if (state.view.dialogue?.pending_turn) pollDialogue();
}

function loadScenario(id) {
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
  render();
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
      referral_mode: state.draft.referral_mode || "demo",
      origin_coord: state.draft.origin_coord || null,
    };
  }
  const data = new FormData(form);
  return {
    name_alias: data.get("name_alias"),
    age: data.get("age") === "" ? "" : Number(data.get("age")),
    sex: data.get("sex"),
    pregnancy_status: data.get("pregnancy_status") || "unknown",
    text: data.get("text"),
    urgency: data.get("urgency"),
    transport: data.get("transport"),
    needs: data.getAll("needs"),
    scenario_id: state.draft.scenario_id || "custom",
    referral_mode: state.draft.referral_mode || "demo",
    origin_coord: state.draft.origin_coord || null,
  };
}

async function savePatient() {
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
  state.view = await api("/encounters/" + result.id);
  state.draft = { ...result };
  localStorage.setItem("plusPatient", result.id);
  await refreshData();
  return result;
}

async function startRun(reuse = false) {
  if (busy()) throw new Error("当前研判仍在进行，请等待结果。");
  if (dialogueBlocked())
    throw new Error("请先处理问诊停止原因，并由医生复核摘要。");
  const patient = await savePatient();
  const run = await api("/runs", {
    encounter_id: patient.id,
    expected_revision: patient.revision,
    mode: state.mode,
    reuse_rag: reuse,
  });
  state.view.run = run;
  state.tab = "clinic";
  state.clinicStep = "review";
  render();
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
        if (state.tab === "clinic") render();
        pollRun();
      } else {
        state.view = await api("/encounters/" + state.view.patient.id);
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

function renderPatientContext() {
  const patient = state.draft;
  if (!patient) return "";
  const needs = (patient.needs || []).map((id) => state.data.resources.find((r) => r.id === id)?.name || id);
  const risk = patient.urgency === "emergency" || state.view?.patient.dialogue_guard?.status === "red_flag";
  const demographics = patient.age === "" || patient.age == null ? "基本信息待补充" : `${h(patient.sex)} · ${patient.age} 岁`;
  return `<div class="patient-identity"><strong>${h(patient.name_alias)}</strong><span>${demographics}</span><span class="patient-needs">${needs.length ? "服务需求：" + h(needs.join("、")) : "服务需求待医生确认"}</span></div><div class="patient-context-actions"><button class="text-button ${risk ? "risk-critical" : ""}" data-detail="summary">${risk ? "危险信号 · 请立即由医生接管" : "查看病历摘要 ↗"}</button><button class="text-button" data-nav="clinic" data-edit-patient>编辑接诊</button></div>`;
}

function renderClinic() {
  const steps = [["record", "接诊记录"], ["interview", "问诊与补充"], ["review", "研判复核"], ["plan", "处置方案"]];
  const content = {record: renderPatientEditor, interview: renderDialogue, review: renderRag, plan: renderPlan};
  const step = content[state.clinicStep] ? state.clinicStep : "record";
  return `<section class="clinic-workspace"><nav class="clinic-steps" aria-label="接诊步骤">${steps.map(([key, label]) => `<button class="text-button ${step === key ? "active" : ""}" data-step="${key}" aria-current="${step === key ? "step" : "false"}">${label}</button>`).join("")}</nav>${content[step]()}${["interview", "review"].includes(step) ? `<div class="clinic-next"><button class="text-button" data-detail="settings">${state.mode === "fixture" ? "本地检索回放" : "DeepSeek 真实调用"}</button><button class="button primary" data-action="run" ${busy() || dialogueBlocked() ? "disabled" : ""}>${busy() ? "研判进行中…" : "生成研判摘要"}</button>${state.view?.plan ? '<button class="button secondary" data-step="plan">查看处置方案 →</button>' : ""}</div>` : ""}<div class="clinic-footer"><button class="text-button" data-detail="timeline">病历时间线</button><button class="text-button" id="exportCase" ${state.view ? "" : "disabled"}>导出病历 ↗</button></div></section>`;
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
  const p = state.draft;
  const contents = {
    summary: ["病历摘要", () => `<p class="detail-lead">${h(p.name_alias)} · ${h(p.sex)} · ${p.age} 岁</p><p class="preserve-lines">${h(p.text)}</p><hr><p>紧迫程度：${h({routine:"常规",urgent:"尽快评估",emergency:"急救协调",unknown:"待确认"}[p.urgency])}</p><p>转运要求：${h({ordinary:"普通交通",medical_transport:"医疗转运",unknown:"待确认"}[p.transport])}</p><p class="hint">${h(state.view?.patient.dialogue_guard?.status === "red_flag" ? "已触发危险信号，请立即由现场医护评估，常规鉴别已停止。" : "患者信息及风险状态需医生复核。")}</p><div class="detail-actions"><button class="button secondary" data-nav="clinic">编辑接诊记录</button><button class="text-button" id="exportCase" ${state.view ? "" : "disabled"}>导出病历</button></div>`],
    evidence: ["研判依据", () => renderEvidence() || '<p class="hint">完成研判后，在这里查看候选病情对应的来源与适用条件。</p>'],
    timeline: ["病历时间线", () => renderTimeline() || '<p class="hint">保存接诊后，操作与状态更新将在这里保留。</p>'],
    hospital: ["医院资料与路线", () => renderRealHospitalDetails()],
    contact: ["联系前核实", () => `<p class="detail-lead">${h(selectedRealHospital()?.name || "请先选择候选医院")}</p><ul class="contact-list"><li>核实对应科室与所需检查是否可以安排。</li><li>确认当次接收状态、就诊时间与实际院区入口。</li><li>由医生确认患者稳定性、运输方式与随行要求。</li><li>核实实时道路、天气和车辆条件。</li></ul><p class="hint">当前没有医院接收接口；本页未向真实医院发送申请。</p><button class="button secondary" data-nav="clinic" data-open-plan>查看处置方案与本机记录</button>`],
    settings: ["工作台设置", () => `<div class="field"><label class="label" for="mode">研判模式</label><select id="mode" ${busy() || dialogueLocked() ? "disabled" : ""}><option value="live" ${state.mode === "live" ? "selected" : ""}>DeepSeek 真实调用</option><option value="fixture" ${state.mode === "fixture" ? "selected" : ""}>本地检索回放</option></select><p class="hint">${state.data.model_configured ? h(state.data.model) + " · 非思考模式" : "真实模型尚未配置"}</p></div><details><summary>问诊覆盖范围</summary><div class="coverage-grid">${(state.data.specialty_packs || []).map((item) => `<div><strong>${h(item.name)}</strong><p class="hint">${h(item.complaints.join("、"))}</p></div>`).join("")}</div></details><hr><p class="hint">本机数据库保存病历与状态。重置会清空演示记录。</p><button class="button secondary" id="resetDemo">重置演示数据</button>`],
    about: ["数据与使用范围", () => `<p>地图使用林芝城区真实医院位置与 OpenStreetMap 道路快照，可计算已收录道路的路径。</p><p>患者、诊所库存及接收回执为演示记录；医院当次接收、实时路况和车辆调度需另外确认。</p><p>候选病情与处置方案供医生复核，当前系统未经临床验证。经验库本轮暂不纳入主工作流。</p><p class="hint">版本：v0.2.0 · 2026-11-16</p>`],
  };
  const entry = contents[state.detail] || contents.summary;
  $("#detailTitle").textContent = entry[0];
  $("#detailContent").innerHTML = entry[1]();
}

function render() {
  if (state.map) {
    state.map.remove();
    state.map = null;
  }
  const titles = {
    clinic: [
      "接诊与研判",
      "总控调用医学证据与本地资源，形成可追溯的处置方案。",
    ],
    resources: [
      "诊所资源",
      "核实当次药品、检查与设备，观察资源变化如何影响处置。",
    ],
    hospitals: [
      "医院与交通",
      "按公开服务线索与道路里程比较院区，查看路线和待确认条件。",
    ],
    experience: [
      "经验库",
      "保留初诊表现与后续反馈，为下一次接诊提供可追溯参考。",
    ],
  };
  $("#pageTitle").textContent = titles[state.tab][0];
  $("#pageDescription").textContent = titles[state.tab][1];
  $(".page-title").hidden = ["clinic", "hospitals"].includes(state.tab);
  $("#patientContext").innerHTML = renderPatientContext();
  document
    .querySelectorAll(".nav-button")
    .forEach((button) =>
      button.classList.toggle("active", button.dataset.tab === state.tab),
    );
  const renderers = {
    clinic: renderClinic,
    resources: renderResources,
    hospitals: renderHospitals,
    experience: renderExperiences,
  };
  $("#mainContent").innerHTML = renderers[state.tab]();
  if (state.tab === "hospitals") drawMap();
  if ($("#detailDialog").open) renderDetail();
}

function renderPatientEditor() {
  const p = state.draft || state.data.scenarios[0];
  const corrected = Boolean(state.view?.dialogue?.retired_facts?.length);
  const scenario =
    !corrected &&
    state.data.scenarios.find((item) => item.id === (p.scenario_id || p.id));
  return `
    <section class="panel"><div class="panel-head"><h2>患者信息</h2><span class="chip">${state.view ? "v" + state.view.patient.revision : "新接诊"}</span></div>
      <div class="panel-body"><div class="field"><label class="label" for="scenario">演示场景</label><select class="scenario-select" id="scenario" ${busy() ? "disabled" : ""}>${!scenario ? '<option value="" selected disabled>当前自定义主诉</option>' : ""}${state.data.scenarios.map((item) => `<option value="${item.id}" ${scenario?.id === item.id ? "selected" : ""}>${h(item.name)}</option>`).join("")}</select><p class="hint">${h(corrected ? "主诉已经纠正，后续问诊和检索使用当前有效信息。" : scenario?.goal || "可自行编辑患者描述和医生确认的需求。")}</p></div>
      <form id="patientForm"><fieldset ${busy() || dialogueLocked() ? "disabled" : ""} style="border:0;padding:0;margin:0">
        <div class="field-row"><div class="field"><label class="label">患者代称</label><input name="name_alias" required maxlength="40" value="${h(p.name_alias)}"></div><div class="field"><label class="label">年龄</label><input name="age" required type="number" min="0" max="120" value="${p.age}"></div></div>
        <div class="field"><label class="label">性别</label><select name="sex">${options(["男", "女", "未知"], p.sex)}</select></div>
        <div class="field"><label class="label" for="pregnancyStatus">妊娠 / 产后状态</label><select id="pregnancyStatus" name="pregnancy_status">${[
          ["unknown", "尚未确认"],
          ["not_applicable", "不适用"],
          ["not_pregnant", "已确认未怀孕"],
          ["possible", "可能怀孕"],
          ["pregnant", "怀孕"],
          ["postpartum", "产后 / 哺乳期"],
        ]
          .map(
            ([value, label]) =>
              `<option value="${value}" ${(p.pregnancy_status || "unknown") === value ? "selected" : ""}>${label}</option>`,
          )
          .join("")}</select></div>
        <div class="field"><label class="label">转诊地图</label><p class="hint">${p.referral_mode === "real" ? "林芝真实医院与道路 · 接诊起点可在地图调整" : "历史病例使用模拟院区，可在医院与交通页改用真实地图"}</p><button type="button" class="button secondary small-button" data-nav="hospitals">查看医院与接诊起点</button></div>
        <div class="field"><label class="label">症状与就诊描述</label><textarea name="text" required minlength="5" maxlength="6000">${h(p.text)}</textarea><p class="hint">${h(state.data.dialogue_policy.scope_notice)}</p></div>
        <div class="field"><label class="label">医生确认的服务需求</label><p class="hint">${h(p.needs.map((id) => state.data.resources.find((r) => r.id === id)?.name || id).join("、") || "尚未选择；问诊复核时可确认建议检查。")}</p><details><summary>选择检查或药品（已选 ${p.needs.length} 项）</summary><div class="needs">${state.data.resources.map((item) => `<label class="check"><input type="checkbox" name="needs" value="${item.id}" ${p.needs.includes(item.id) ? "checked" : ""}>${h(item.name.replace("（模拟品规）", ""))}</label>`).join("")}</div></details><p class="hint">勾选内容作为资源匹配条件，不自动开药。</p></div>
        <div class="field-row"><div class="field"><label class="label">紧迫程度</label><select name="urgency">${[
          ["routine", "常规"],
          ["urgent", "尽快评估"],
          ["emergency", "急救协调"],
          ["unknown", "待确认"],
        ]
          .map(
            ([v, l]) =>
              `<option value="${v}" ${p.urgency === v ? "selected" : ""}>${l}</option>`,
          )
          .join(
            "",
          )}</select></div><div class="field"><label class="label">转运要求</label><select name="transport">${[
          ["ordinary", "普通交通"],
          ["medical_transport", "医疗转运"],
          ["unknown", "待确认"],
        ]
          .map(
            ([v, l]) =>
              `<option value="${v}" ${p.transport === v ? "selected" : ""}>${l}</option>`,
          )
          .join("")}</select></div></div>
      </fieldset></form><div class="form-actions"><button class="button secondary" data-action="save" ${busy() || dialogueLocked() ? "disabled" : ""}>保存病历</button><button class="button primary" data-step="interview">继续问诊 →</button></div>
      </div></section>`;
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

function renderPlan() {
  const plan = state.view?.plan;
  if (
    state.view?.patient.dialogue_guard?.status === "red_flag" &&
    plan?.disposition !== "emergency"
  )
    return '<section class="panel"><div class="panel-head"><h2>转入急救协调</h2></div><div class="panel-body">旧常规方案已停用。请使用上方急救协调入口记录交接。</div></section>';
  if (!plan)
    return '<section class="panel"><div class="panel-head"><h2>总控处置方案</h2><span class="chip">等待研判</span></div><div class="empty">结合诊所能力与院区交通条件生成方案。</div></section>';
  const disabled = busy() || plan.stale || dialogueBlocked() || realOriginUnsaved();
  const ready = plan.hospitals.filter((item) => item.status === "ready");
  const ref = state.view.referrals[0];
  const activeRef =
    ref &&
    ["requested", "accepted", "departed", "arrived"].includes(ref.status);
  const showStale = (plan.stale || realOriginUnsaved()) && !plan.executed_at;
  return `<section class="panel"><div class="panel-head"><h2>总控处置方案</h2><span class="chip ${showStale ? "amber" : ""}">${plan.executed_at ? "本地处置已记录" : showStale ? "需要刷新" : plan.status === "approved" ? "医生已确认" : "待医生复核"}</span></div>
    ${showStale ? `<div class="stale">${realOriginUnsaved() ? "接诊起点已修改，请保存后重新规划。" : "患者、资源或时间有效性已变化，请重新规划。"}</div>` : ""}
    <div class="plan-box"><div class="plan-heading"><span class="plan-icon">${plan.disposition === "refer" ? "↗" : plan.disposition === "local" ? "✓" : "?"}</span><div><h3>${h(plan.headline)}</h3><p>方案基于患者 v${plan.revision} · ${date(plan.created_at)}</p></div></div>
    <div class="resource-tags">${plan.local.map((item) => `<span class="resource-tag ${item.status}">${h(item.name.replace("（模拟品规）", ""))} · ${statusText[item.status]}</span>`).join("")}</div>
    ${plan.disposition === "refer" ? `<label class="label">拟联系院区</label><select id="targetHospital" ${plan.status === "approved" || disabled ? "disabled" : ""}>${ready.length ? ready.map((item) => `<option value="${item.id}" ${(state.selectedTarget || plan.target_id) === item.id ? "selected" : ""}>${h(item.name)} · 约 ${item.total_minutes} 分钟</option>`).join("") : '<option value="">暂无条件完整的候选</option>'}</select><p class="hint">${plan.transport === "medical_transport" ? "按医疗转运要求协调车辆。" : "按医生确认的交通要求安排。"}具体患者接收由下方回执确认。</p>` : ""}
    <div class="plan-actions">
      <button class="button secondary small-button" data-action="replan" ${busy() ? "disabled" : ""}>重新核实资源与规划</button>
      <button class="button secondary small-button" data-nav="hospitals">查看医院与路径</button>
      ${plan.status === "draft" && ["local", "refer"].includes(plan.disposition) ? `<button class="button primary small-button" data-action="approve" ${disabled || (plan.disposition === "refer" && !ready.length) ? "disabled" : ""}>医生确认方案</button>` : ""}
      ${plan.status === "approved" && plan.disposition === "local" ? `<button class="button primary small-button" data-action="local" ${disabled || plan.executed_at ? "disabled" : ""}>${plan.executed_at ? "已记录本地处置" : "记录本地处置"}</button>` : ""}
      ${plan.status === "approved" && plan.disposition === "refer" && !activeRef ? `<button class="button primary small-button" data-action="refer" ${disabled ? "disabled" : ""}>发起模拟转诊</button>` : ""}
    </div>${ref ? renderReferral(ref) : ""}</div></section>`;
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
    arrived: [
      ["experience", "审核经验入库"],
      ["complete", "关闭转诊流程"],
    ],
    completed: [["experience", "审核经验入库"]],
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
  return `<div class="panel barcode"><h3>药品条码查询</h3><input id="barcode" placeholder="例如 6901234567892" inputmode="numeric"><button class="button secondary" data-action="barcode">查询模拟商品库</button><span class="hint" id="barcodeResult">查询结果经核对后维护库存。</span></div>
    <div class="resource-grid">${state.data.resources.map((item) => `<section class="panel resource-card" data-resource-card="${item.id}"><span class="chip ${item.status === "unavailable" ? "amber" : ""}">${item.kind === "medicine" ? "药品库存" : "检查与服务"}</span><h3 style="margin-top:12px">${h(item.name)}</h3><p class="hint">核实于 ${date(item.verified_at)} · ${new Date(item.expires_at) > new Date() ? "当前有效" : "已过期，将按未知处理"}</p><div class="field-row"><div><label class="label">可用状态</label><select class="res-status">${options(["available", "unavailable", "unknown"], item.status)}</select></div><div><label class="label">数量 / ${h(item.unit)}</label><input class="res-qty" type="number" min="0" max="100000" value="${item.quantity}"></div></div><div class="foot"><button class="button primary small-button" data-resource-save="${item.id}">核实并保存</button><button class="button secondary small-button" data-resource-expire="${item.id}">模拟信息过期</button></div></section>`).join("")}</div>`;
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
    <section class="panel"><div class="panel-head"><h2>调整模拟院区与交通条件</h2>${state.view ? '<button class="button primary small-button" data-action="replan">重新规划</button>' : ""}</div><div class="table-wrap"><table class="hospital-table"><thead><tr><th>院区 / 服务</th><th>接诊条件</th><th>道路</th><th>运输条件</th><th>行驶分钟</th><th>等待分钟</th><th></th></tr></thead><tbody>${state.data.hospitals.map((item) => `<tr data-hospital-row="${item.id}"><td><div class="name">${h(item.name)}</div><small>${item.services.map((id) => h(state.data.resources.find((x) => x.id === id)?.name.replace("（模拟品规）", ""))).join("、")}</small></td><td><select class="h-intake">${options(["available", "unavailable", "unknown"], item.intake)}</select></td><td><select class="h-road">${options(["reachable", "unreachable", "unknown"], item.road)}</select></td><td><select class="h-transport">${options(["available", "unavailable", "unknown"], item.transport)}</select></td><td><input class="h-minutes" type="number" min="1" max="1440" value="${item.minutes}"></td><td><input class="h-wait" type="number" min="0" max="1440" value="${item.wait_minutes}"></td><td><button class="button secondary small-button" data-hospital-save="${item.id}">保存</button></td></tr>`).join("")}</tbody></table></div></section>`;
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
  const ref = state.view?.referrals[0];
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
      state.tab = "clinic";
      loadScenario("general");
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
  if (action === "real-geography") {
    if (busy() || dialogueLocked()) throw new Error("请等待当前研判或问诊结束后切换地图。");
    state.draft.referral_mode = "real";
    state.draft.origin_coord = state.data.geography?.default_origin || null;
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
    setRealOrigin(state.data.geography.default_origin);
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
  if (event.target.closest("#patientForm") && !busy())
    state.draft = readPatient();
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
    if (button.dataset.tab || button.dataset.nav) {
      closeDetail();
      if (button.hasAttribute("data-open-plan")) state.clinicStep = "plan";
      if (button.dataset.nav === "clinic" && !button.hasAttribute("data-open-plan")) state.clinicStep = "record";
      state.tab = button.dataset.tab || button.dataset.nav;
      render();
      window.scrollTo({ top: 0, behavior: "instant" });
      return;
    }
    if (button.hasAttribute("data-history")) { $("#historyDialog").showModal(); return; }
    if (button.hasAttribute("data-close-history")) { $("#historyDialog").close(); return; }
    if (button.dataset.detail) { openDetail(button.dataset.detail); return; }
    if (button.hasAttribute("data-close-detail")) { closeDetail(); return; }
    if (button.dataset.step) { state.clinicStep = button.dataset.step; render(); return; }
    if (button.hasAttribute("data-edit-origin")) { state.editingOrigin = !state.editingOrigin; render(); return; }
    if (button.hasAttribute("data-retry-route")) { state.realErrorKey = null; render(); return; }
    if (button.dataset.patient) {
      await loadPatient(button.dataset.patient);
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
    if (button.id === "newCase") {
      closeDetail();
      state.tab = "clinic";
      loadScenario("general");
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
    await refreshData();
    const saved = localStorage.getItem("plusPatient");
    if (saved && state.data.encounters.some((item) => item.id === saved))
      await loadPatient(saved);
    else loadScenario("general");
  } catch (error) {
    $("#mainContent").innerHTML =
      `<div class="error-box">${h(error.message)}</div>`;
  }
})();

/* One encounter canvas. Clinical permissions and version checks remain on the server. */
const workspacePages = new Set(["workspace", "intake", "interview", "review", "plan", "facts", "tasks", "careplan", "profile", "referral"]);
const workspaceClinicalActions = new Set(["fact-new", "fact-edit", "quick-review", "task-new", "referral-new", "task-event", "task-review", "careplan-new", "careplan-edit", "action-review", "history-import", "mode", "close"]);

function workspaceNext(view) {
  if (!view) return {kind:"intake", title:"先记下患者的情况", text:"保存基本信息和患者原话后，在这里继续问诊。"};
  const {patient:p, dialogue:d, plan, run, care={}}=view;
  const critical=p.dialogue_guard?.status === "red_flag";
  if (critical) return {kind:"critical", title:"请现场医护立即接管", text:"已发现危险信号，常规问诊已停止。", action:plan?.disposition==="emergency"&&!plan.stale?"referral":"run"};
  if (care.status === "completed") return {kind:"closed", title:"本次接诊已结束", text:"病历和执行记录已保留，未完成的长期随访仍可继续。"};
  if (care.mode === "manual") return {kind:"manual", title:"由医生继续处置", text:"在病历中补充现场所见，按实际情况安排检查、处置或随访。"};
  if (["queued","running"].includes(run?.state)) return {kind:"running", title:"正在整理建议", text:"病历仍可查阅，结果完成后会自动更新。"};
  if (d?.status === "active" && !d.legacy_policy && d.base_revision===p.revision) return {kind:"interview", title:"继续补充信息"};
  const conflict=(care.agent_state?.dialogue_conflicts || [])[0];
  const unconfirmed=(care.facts || []).find(f=>!f.confirmed || f.status==="conflicting");
  if (conflict) return {kind:"fact", title:"有一项记录需要核实", text:"新回答与已确认记录不同，请核实实际情况。", id:conflict.field};
  if (d && (d.legacy_policy || d.base_revision!==p.revision)) return {kind:"review-current", title:"请核实更新后的病历", text:"资料或问诊规则已变化。请完成现场复核，再生成当前建议。"};
  if (["ready","needs_review"].includes(d?.status)) return {kind:"review", title:d.status==="needs_review"?"问诊已交给医生":"请医生核实问诊记录", text:"核对记录、风险和服务需求后，继续制定处置安排。"};
  if (unconfirmed) return {kind:"fact", title:"有新资料待医生核实", text:unconfirmed.label, id:unconfirmed.id};
  if (plan?.stale) return {kind:"stale", title:"原建议需要重新核实", text:"病历、资源或规则已变化，原来的核对结果仅保留作历史记录。", needsReview:["active","ready","needs_review"].includes(p.dialogue_guard?.status)};
  if (["failed","superseded"].includes(run?.state)) return {kind:"failed", title:"建议尚未生成", text:run.error || "本次整理未完成，可重新尝试。"};
  if (plan && ["blocked","unavailable"].includes(plan.agent_review?.status)) return {kind:"blocked", title:"建议仍有待处理的问题", text:plan.agent_review.error || plan.agent_review.findings?.find(f=>f.severity==="blocking")?.message || "查看核对结果，补充相关事实后重新生成建议。"};
  if (plan) return {kind:"plan", title:plan.actions?.some(a=>a.status==="proposed")?"确认下一步处置":"继续跟进执行情况", text:plan.headline};
  if (d?.status==="reviewed" || p.dialogue_guard?.status==="reviewed") return {kind:"generate", title:"病历已复核", text:"结合当前记录和诊所资源，整理供医生确认的处置建议。"};
  return {kind:"start", title:"接诊记录已保存", text:"从风险核实开始，逐项补充本次就诊信息。"};
}

function workspaceQueueRows() {
  const patients=activeVisits().filter(p=>p.name_alias.includes(state.queueSearch || ""));
  if (!patients.length) return `<p class="queue-empty">${rdIcon("people",25)}${state.queueSearch?"没有匹配的接诊":"暂无进行中的接诊"}</p>`;
  return patients.map(p=>{
    const selected=p.id===state.view?.patient.id, info=visitState(p);
    return `<button class="queue-patient ${selected?"selected":""}" data-patient="${h(p.id)}" data-resume="${info.resume}" ${selected?'aria-current="true"':""}>
      <span class="queue-person"><strong>${h(p.name_alias)}</strong><small>${h(p.sex)} · ${h(p.age)} 岁</small></span>
      <span class="queue-status ${info.rank===0?"risk-critical":""}">${h(info.label)}</span><time>${date(p.created_at)}</time></button>`;
  }).join("");
}

function renderWorkspaceQueue() {
  return `<div class="queue-heading"><strong>接诊队列</strong><span>${activeVisits().length}</span></div>
    <button class="button secondary queue-new" data-new-case>${rdIcon("plus",17)}新建接诊</button>
    <label class="queue-find" for="queueSearch">${rdIcon("search",16)}<span class="sr-only">查找患者代称</span>
      <input id="queueSearch" type="search" placeholder="搜索患者" value="${h(state.queueSearch || "")}"></label>
    <div id="queueResults">${workspaceQueueRows()}</div>
    <div class="queue-bottom"><button class="text-button" data-route="records">${rdIcon("clock",16)}全部接诊记录</button>
    <button class="text-button" data-care="actor">${rdIcon("person",16)}${h(state.data.care?.clinician.name || "本机医生")}</button></div>`;
}

function renderWorkspaceIdentity() {
  if (!workspacePages.has(currentPage())) return "";
  const p=state.view?.patient || state.draft;
  if (!p) return "";
  const page=currentPage(), section=["tasks","careplan","referral"].includes(page)?"tasks":page==="profile"?"profile":"workspace";
  return `<div class="workspace-patient-head"><div class="patient-avatar" aria-hidden="true">${rdIcon(state.view?"person":"addPerson",23)}</div><div><h1 id="screenHeading" tabindex="-1">${h(state.view?p.name_alias:"新建接诊")}</h1><p>${state.view?h(p.sex)+" · "+h(p.age)+" 岁":p.patient_id?"复诊 · 已关联患者档案":p.scenario_id && !["general","custom"].includes(p.scenario_id)?"练习病例":"填写本次就诊信息"}${state.view?"<span>本次接诊 · "+date(p.created_at)+"</span>":""}</p></div><div class="patient-head-status">${state.view?careBadge(state.view.patient.dialogue_guard?.status==="red_flag"?"危险信号 · 待处置":state.view.care.status==="completed"?"接诊已结束":state.view.care.mode==="manual"?"人工处置":"接诊中",state.view.patient.dialogue_guard?.status==="red_flag"):careBadge("草稿")}<button class="text-button mobile-assistant" data-workspace="assistant">查看助手</button><button class="text-button mobile-queue" data-history>切换患者</button></div></div>${state.view?`<nav class="workspace-tabs" aria-label="当前患者">${[["workspace","本次接诊"],["tasks","安排与随访"],["profile","历次记录"]].map(([route,label])=>`<button data-route="${route}" ${section===route?'aria-current="page"':""}>${label}${route==="tasks"?` <span>${state.view.care.tasks.filter(t=>!careDone(t)).length}</span>`:""}</button>`).join("")}<button class="text-button" data-detail="summary">导出与摘要</button></nav>`:""}`;
}

function workspaceFacts(view) {
  const facts=[...(view.care?.facts || [])];
  const ids=new Set(facts.map(f=>f.id));
  for (const [id,f] of Object.entries(view.dialogue?.facts || {})) {
    if (ids.has(id)) continue;
    facts.push({id,label:view.dialogue.fields?.[id]?.label || id,value:f.quote || "尚未记录",status:f.status,source:"patient",confirmed:false,fromDialogue:true});
  }
  return facts;
}

function renderWorkspaceRecord() {
  const view=state.view, p=view.patient, facts=workspaceFacts(view);
  const canonicalChief=facts.find(f=>["complaint","chief_complaint"].includes(f.id));
  const rows=facts.filter(f=>!["complaint","chief_complaint"].includes(f.id));
  const conflicts=(view.care.agent_state?.dialogue_conflicts || []).map(x=>`<div class="record-conflict"><strong>${h(agentFactLabel(x.field))} · 记录冲突</strong><p>原记录 · ${h(x.confirmed.quote)}</p><p>新回答 · ${h(x.proposed.quote)}</p>${careButton("fact-edit","核实差异",x.field,"text-button")}</div>`).join("");
  return `<section class="record-sheet"><div class="section-line"><h2>本次病历</h2>${careButton("fact-new","＋ 补充记录","","text-button")}</div>${conflicts}<div class="chief-complaint"><div class="record-label">主诉与就诊经过${canonicalChief?careButton("fact-edit","修订",canonicalChief.id,"text-button"):""}</div><p class="preserve-lines">${h(canonicalChief?.value || p.text)}</p><small>${canonicalChief?h(careFactStatus(canonicalChief)):"接诊时录入"}</small></div><dl class="workspace-facts">${rows.map(f=>`<div class="workspace-fact ${f.status==="conflicting"?"fact-conflict":!f.confirmed || f.status==="unknown"?"fact-pending":"fact-verified"}"><dt>${h(f.label)}</dt><dd><p class="preserve-lines">${h(f.value)}</p><small>${h(f.fromDialogue?"问答提取 · 待医生核实":(careLabels[f.source] || f.source)+" · "+careFactStatus(f))}${f.fromDialogue && f.status==="unknown"?" · 未知":""}</small></dd><div>${careButton("fact-edit",f.confirmed?"修订":"核实",f.id,"text-button")}</div></div>`).join("") || '<div class="empty-record">问诊中收集到的信息会记录在这里，也可以直接补充现场所见。</div>'}</dl><div class="record-links"><button class="text-button" data-detail="conversation">原始问答</button><button class="text-button" data-detail="record-history">修订记录</button><button class="text-button" data-detail="timeline">操作记录</button>${currentPage()!=="intake"?'<button class="text-button" data-route="intake">基本信息</button>':""}</div></section>`;
}

function renderWorkspaceActions() {
  const plan=state.view.plan;
  if (!plan?.actions?.length) return "";
  const stale=plan.stale;
  return `<section class="record-sheet" id="workspaceActions"><div class="section-line"><h2>${stale?"此前处置建议":"处置安排"}</h2><button class="text-button" data-detail="decision">判断与依据</button></div>${stale?'<p class="section-note">${h(plan.stale_reason || "资料已变化。")}以下建议与核对结果作为历史保留，需重新生成后确认。</p>':""}${plan.change_note?`<p class="section-note">${h(plan.change_note)}</p>`:""}${plan.actions.map(a=>`<article class="workspace-action"><div><strong>${h(a.title)}</strong><p>${h(a.reason || a.conditions.join("；"))}</p>${a.review_note?`<small>医生记录：${h(a.review_note)}</small>`:""}</div>${a.status==="proposed"&&!stale?careButton("action-review",a.kind==="verify"?"记录核实":agentActionBlocked(plan,a)?"查看待处理项":"确认安排",a.id,"text-button"):careBadge(({accepted:"已确认",verified:"已核实",dismissed:"暂不采用",proposed:"需重新核实"})[a.status] || a.status,stale)}</article>`).join("")}</section>`;
}

function assistantHeading(view) {
  const status=view?.care.mode==="manual"?"人工处置":localOnly()?"本机记录":(view?.dialogue?.mode || view?.run?.mode || state.mode)==="fixture"?"本地回放":"辅助接诊";
  return `<div class="assistant-heading"><span class="assistant-symbol">${rdIcon("spark",21)}</span><strong>接诊助手</strong><span class="assistant-presence">${status}</span></div>`;
}

function intakeAssistant() {
  const mode=state.draft?.intake_mode || "guided";
  const next={quick:["现场复核","逐项核实风险和服务需求，保留不确定项。"],manual:["手动记录","医生补充记录，系统保留本机风险提示。"],guided:["引导问诊","根据已记录的内容，逐步补充需要核实的信息。"]};
  const steps=[["记录主诉","按患者原话记录症状、持续时间和已有检查。"],next[mode] || next.guided,["安排后续","记录处置、转诊或随访安排。"]];
  return `<aside class="workspace-assistant intake-help" id="workspaceAssistant" aria-label="接诊助手">
    ${assistantHeading(null)}
    <ol>${steps.map(([title,detail],index)=>`<li><span>${index+1}</span><div><h3>${title}</h3><p>${detail}</p></div></li>`).join("")}</ol>
    ${state.data.desktop?.profile==="clinic"?'<div class="intake-tip">不清楚的信息可以保留为未知。</div>':`<button class="case-example" data-detail="examples">${rdIcon("guide")}选择练习病例${rdIcon("right",16)}</button>`}
  </aside>`;
}

function renderWorkspaceAssistant() {
  const next=workspaceNext(state.view), view=state.view, button=(label,attrs)=>`<button class="button primary" ${attrs}>${label}</button>`;
  if (!view) return intakeAssistant();
  let body="";
  if (next.kind==="interview" && view.patient.intake_mode==="quick") body=`<div class="assistant-next"><h2>快速接诊</h2><p>请逐项核实本次风险，保留所有未知情况。</p>${state.workspaceForm?.intent?.care==="quick-review" && state.workspaceForm.owner===view.patient.id?"":careButton("quick-review","现场复核","","button primary")}</div>`;
  else if (localOnly() && ["start","interview","generate","failed","stale","review"].includes(next.kind)) body=`<div class="assistant-next"><h2>本机接诊</h2><p>未启用云端模型。当前记录已保留，可由医生继续处置。</p>${careButton("mode","转为人工处置","","button primary")}<button class="text-button" data-detail="settings">配置模型</button></div>`;
  else if (next.kind==="interview") body=renderDialogue();
  else {
    const ctas={
      critical:()=>localOnly() || view.care.mode==="manual"?button("查看转诊安排",'data-route="referral"'):button(next.action==="referral"?"查看转诊安排":"生成急救协调记录",next.action==="referral"?'data-route="referral"':'data-action="run"'),
      closed:()=>careButton("close","恢复本次接诊","","button secondary"),
      manual:()=>careButton("task-new","安排接诊任务","","button primary"),
      fact:()=>careButton("fact-edit","核实这项记录",next.id,"button primary"),
      "review-current":()=>careButton("quick-review","完成现场复核","","button primary"),
      review:()=>currentPage()==="review"?'<p class="hint">完成本页复核表单后，即可提交并生成建议。</p>':button("核实问诊记录",'data-route="review"'),
      stale:()=>next.needsReview?careButton("quick-review","核实当前记录","","button primary"):button("重新生成建议",'data-action="replan"'),
      failed:()=>button("重新生成建议",'data-action="run"'),
      blocked:()=>button("查看待处理问题",'data-detail="decision"')+(view.plan.agent_review?.status==="unavailable"?button("重新研判",'data-action="run"'):""),
      plan:()=>button(view.plan.actions?.some(a=>a.status==="proposed")?"查看待确认安排":"记录执行进展",view.plan.actions?.some(a=>a.status==="proposed")?'data-workspace="actions"':'data-route="tasks"'),
      generate:()=>button("生成处置建议",'data-action="run"'),
      start:()=>button("开始问诊",'data-action="dialogue-start"'),
    };
    body=`<div class="assistant-next ${next.kind==="critical"?"critical":""}" role="status"><span class="assistant-kicker">${next.kind==="critical"?"优先处理":next.kind==="running"?"正在处理":"当前事项"}</span><h2>${h(next.title)}</h2><p>${h(next.text)}</p>${next.kind==="critical"?(view.dialogue?.red_flags || []).map(hit=>`<p class="risk-detail"><strong>${h(riskEvidenceLabel(hit))}</strong><br>${h(hit.quote==="填写者本轮明确选择：present"?"填写者本轮报告存在此危险信号。":hit.quote)}</p>`).join(""):""}${ctas[next.kind]?.() || ""}</div>`;
  }
  const d=view?.dialogue, last=d?.messages?.filter(m=>m.role==="assistant").at(-1);
  const gaps=d?.decision_state?.gaps || [], tasks=(view?.care.tasks || []).filter(t=>!careDone(t));
  return `<aside class="workspace-assistant" id="workspaceAssistant" aria-label="接诊助手">${assistantHeading(view)}${body}${renderCaseDesk(view)}${next.kind==="interview"&&last?.purpose?`<details class="assistant-details"><summary>为什么问这一项</summary><p>${h(last.purpose)}</p></details>`:""}<div class="assistant-context">${gaps.length?`<button class="text-button" data-detail="decision">查看 ${gaps.length} 项待核实信息</button>`:""}${tasks.length?`<button class="text-button" data-route="tasks">${tasks.length} 项安排正在跟进</button>`:""}<button class="text-button" data-detail="decision">判断依据与核对结果</button></div><div class="assistant-secondary">${!["critical","closed"].includes(next.kind) && !(localOnly() && (view.care.mode==="manual" || body.includes("配置模型")))?careButton("mode",view.care.mode==="manual"?"恢复辅助接诊":"转为人工处置","","text-button"):""}${view.dialogue && !["critical","closed"].includes(next.kind) && (next.kind!=="interview" || view.patient.intake_mode==="quick" || localOnly())?'<button class="text-button risk-critical" data-action="report-risk">报告危险信号</button>':""}</div></aside>`;
}

function renderWorkspaceTasks() {
  const tasks=careOrder(state.view.care.tasks), plans=state.view.care.care_plans;
  return `<section class="record-sheet"><div class="section-line"><h2>安排与随访</h2>${careButton("task-new","＋ 新增任务","","button primary")}</div><div class="workspace-toolbar">${careButton("referral-new","建立转诊协调","","text-button")}<button class="text-button" data-route="referral">医院与路线</button>${careButton("close",state.view.care.status==="completed"?"恢复接诊":"结束本次接诊","","text-button")}</div><div class="workspace-task-list">${tasks.map(t=>careTaskRow(t)).join("") || careEmpty("尚无任务。记录检查、处置和跟进安排后，在这里更新进展。")}</div></section><section class="record-sheet"><div class="section-line"><h2>长期照护</h2>${careButton("careplan-new","＋ 建立计划","","text-button")}</div>${plans.map(p=>`<article class="workspace-action"><div><strong>${h(p.goal)}</strong><p>${h(p.monitoring)}</p><small>${h(careLabels[p.status])} · 每 ${p.interval_days} 天 · 下次 ${date(p.next_at)}</small>${p.review_state==="needs_review"?`<p class="section-note">新结果待复核：${h(p.review_reason)} · 建议时间 ${date(p.proposed_next_at)}</p>`:""}</div>${careButton("careplan-edit",p.status==="completed"?"查看":"调整计划",p.id,"text-button")}</article>`).join("") || careEmpty("按患者需要建立目标、监测内容和随访间隔。")}</section>`;
}

function renderWorkspaceHistory() {
  const p=state.view.patient, visits=state.data.encounters.filter(v=>v.patient_id===p.patient_id);
  return `<section class="record-sheet"><div class="section-line"><h2>历次接诊</h2>${careButton("return-visit","建立复诊","","button primary")}</div>${patientRows(visits)}${renderHistoricalContext()}</section>`;
}

function renderWorkspace() {
  const page=currentPage();
  let record;
  if (!state.view) record=`<section class="record-sheet new-record"><div class="section-line"><h2>${rdIcon("visits",21)}接诊记录</h2><span class="hint">${rdIcon("manual",15)}草稿自动保存</span></div>${renderPatientEditor()}</section>`;
  else if (page==="referral") record=`<section class="record-sheet workspace-referral"><div class="section-line"><h2>医院与转诊安排</h2><button class="text-button" data-route="tasks">返回安排</button></div>${renderHospitals()}${renderReferralActions()}</section>`;
  else if (["tasks","careplan"].includes(page)) record=renderWorkspaceTasks();
  else if (page==="profile") record=renderWorkspaceHistory();
  else record=`${page==="intake"?`<section class="record-sheet"><div class="section-line"><h2>基本信息</h2><button class="text-button" data-route="workspace">返回病历</button></div>${renderPatientEditor()}</section>`:""}${page==="review"?`<section class="record-sheet"><div class="section-line"><h2>核实问诊记录</h2><button class="text-button" data-route="workspace">返回病历</button></div>${renderReviewScreen()}</section>`:""}${renderWorkspaceRecord()}${renderWorkspaceActions()}`;
  return `<div class="workspace-grid ${page==="referral"?"workspace-map-view":""}"><div class="workspace-record" id="workspaceRecord">${renderWorkspaceForm()}${record}<p class="draft-status" id="careDraftStatus" role="status">${h(state.careDraftMessage || "记录保存在本机工作站")}</p></div><div id="splitter" role="separator" tabindex="0" aria-label="调整接诊助手宽度" aria-orientation="vertical" aria-valuemin="24" aria-valuemax="55"></div>${renderWorkspaceAssistant()}</div>`;
}

/* Drafts are scoped to encounter, revision and the edited entity version. */
function workspaceFormKey(intent, view) {
  const entity=[...(view.care.tasks || []),...(view.care.care_plans || []),...(view.plan?.actions || [])].find(x=>x.id===intent.id);
  return ["workspaceDraft",view.patient.id,view.patient.revision,intent.care,intent.id || "new",entity?.version || (intent.care==="action-review"?view.plan?.version:0) || 0].join(":");
}

function workspaceCaptureForm() {
  const form=state.workspaceForm, node=$("#workspaceForm");
  if (!form || !node || node.dataset.key!==form.key || form.saving) return;
  form.values=[...node.querySelectorAll("input,select,textarea")].map(e=>({id:e.id,name:e.name,value:e.value,checked:e.checked,type:e.type}));
  const content={values:form.values,updated_at:Date.now()};
  try {sessionStorage.setItem(form.key,JSON.stringify(content));} catch { /* Keep the in-memory copy. */ }
  if (state.view?.patient.id===form.owner && state.view.patient.revision===form.revision) queueCareDraft(form.key,content);
}

function workspaceOpenForm(title,html,submit,label) {
  workspaceCaptureForm();
  const intent=state.workspaceIntent, view=state.view, key=workspaceFormKey(intent,view);
  let saved;try {saved=JSON.parse(sessionStorage.getItem(key) || "null");} catch {saved=null;}
  // Reopened risk/approval forms always require fresh confirmations.
  const sensitive=new Set(["quick-review","action-review","task-review","history-import","mode","close"]);
  const values=(saved?.values || []).filter(v=>(!sensitive.has(intent.care) || v.type==="textarea") && !(intent.care==="task-event" && ["checkbox","radio"].includes(v.type)));
  state.workspaceForm={title,html,submit,label,key,owner:view.patient.id,revision:view.patient.revision,values,intent:{...intent},saving:false};
  $("#actionDialog").close();$("#dialogFields").innerHTML="";
  closeDetail();render();
  $("#workspaceEditor")?.scrollIntoView({block:"start",behavior:"smooth"});
  $("#workspaceForm input, #workspaceForm textarea, #workspaceForm select")?.focus({preventScroll:true});
}

function renderWorkspaceForm() {
  const f=state.workspaceForm;
  if (!f || f.owner!==state.view?.patient.id) return "";
  const stale=workspaceFormKey(f.intent,state.view)!==f.key;
  return `<section class="workspace-editor" id="workspaceEditor"><div class="section-line"><h2>${h(f.title)}</h2><button class="text-button" data-workspace="close-form">收起</button></div>${stale?'<p class="notice">记录已更新，当前草稿保留供参考。请收起后重新打开此项，再核实并提交。</p>':""}<form id="workspaceForm" data-key="${h(f.key)}"><fieldset ${stale||f.saving?"disabled":""}>${f.html}</fieldset>${f.submit?`<div class="editor-actions"><span>仅保存到 ${h(state.view.patient.name_alias)} 的本次接诊</span><button type="submit" class="button primary" ${stale||f.saving?"disabled":""}>${f.saving?"正在保存…":h(f.label)}</button></div>`:""}</form></section>`;
}

function workspaceRestoreForm() {
  const f=state.workspaceForm, node=$("#workspaceForm");
  if (!f || !node || node.dataset.key!==f.key) return;
  for (const e of node.querySelectorAll("input,select,textarea")) {
    const v=f.values.find(v=>e.id?v.id===e.id:v.name===e.name&&v.value===e.value);
    if (!v) continue;
    if (["checkbox","radio"].includes(e.type)) e.checked=v.checked;else e.value=v.value;
  }
  if ($("#ceStatus")) careEventFields();
  if ($("#ctKind")) updateHospitalFields();
}

async function workspaceSubmitForm() {
  const f=state.workspaceForm;
  if (!f || f.saving || f.owner!==state.view?.patient.id || workspaceFormKey(f.intent,state.view)!==f.key) return;
  workspaceCaptureForm();f.saving=true;
  clearTimeout(careDraftTimers.get(f.key));careDraftTimers.delete(f.key);
  const submit=$("#workspaceForm [type=submit]");if(submit) {submit.disabled=true;submit.textContent="正在保存…";}
  try {
    await f.submit();
    sessionStorage.removeItem(f.key);await clearCareDraft(f.key);
    if(state.workspaceForm===f) {state.workspaceForm=null;render();}
    toast("记录已保存。");
  } catch(error) {toast(error.message,true);}
  finally {f.saving=false;if(state.workspaceForm===f) render();}
}

document.addEventListener("input",event=>{
  if(event.target.closest("#workspaceForm")) workspaceCaptureForm();
  if(event.target.id==="queueSearch") {state.queueSearch=event.target.value;$("#queueResults").innerHTML=workspaceQueueRows();}
});
document.addEventListener("change",event=>{if(event.target.closest("#workspaceForm")) workspaceCaptureForm();});
document.addEventListener("submit",event=>{if(event.target.id==="workspaceForm") {event.preventDefault();workspaceSubmitForm();}});
document.addEventListener("click",event=>{
  const button=event.target.closest("[data-workspace]");if(!button) return;
  const action=button.dataset.workspace;
  if(action==="close-form") {workspaceCaptureForm();state.workspaceForm=null;render();}
  if(action==="assistant") $("#workspaceAssistant")?.scrollIntoView({behavior:"smooth",block:"start"});
  if(action==="actions") {if(!$("#workspaceActions")) navigate("workspace");$("#workspaceActions")?.scrollIntoView({behavior:"smooth",block:"start"});}
});

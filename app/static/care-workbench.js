/* Continuous care stays in the existing doctor workbench; mutations use server versions. */
const careLabels = {pending:"待安排",in_progress:"执行中",waiting:"等待结果",completed:"已完成",cancelled:"已取消",contacted:"已联系",accepted:"确认接收",rejected:"暂不接收",departed:"转运途中",arrived:"已到院",check:"检查",treatment:"处置",review:"复核",referral:"转诊",followup:"随访",active:"进行中",paused:"已暂停",known:"已记录",absent:"明确未见",unknown:"未知",conflicting:"待解决冲突",patient:"患者陈述",clinician:"医生记录",family:"家属反馈",result:"检查结果"};
const careDone = t => ["completed","cancelled","rejected"].includes(t.status);
const carePatient = id => state.data.encounters.find(p => p.id === id);
const careOpen = () => (state.data.care?.tasks || []).filter(t => !careDone(t));
const careDue = t => t.due_at && new Date(t.due_at).getTime() < Date.now();
const careOrder = tasks => [...tasks].sort((a,b) => Number(careDone(a))-Number(careDone(b)) || Number(!careDue(a))-Number(!careDue(b)) || (a.due_at || "9999").localeCompare(b.due_at || "9999"));
const careTitle = (title,sub) => `<div class="screen-heading"><p class="eyebrow">医生工作台 · 持续照护</p><h1 id="screenHeading" tabindex="-1">${h(title)}</h1><p>${h(sub)}</p></div>`;
const careButton = (action,label,id="",classes="button secondary") => `<button type="button" class="${classes}" data-care="${action}" data-id="${h(id)}">${h(label)}</button>`;
const careEmpty = text => `<p class="quiet-empty">${h(text)}</p>`;
const careBadge = (text,warning=false) => `<span class="care-badge ${warning?"attention":""}">${h(text)}</span>`;
const careFactStatus = f => f.confirmed && f.status==="unknown"?"医生确认仍未知":`${f.confirmed?"医生已确认":"待医生核实"} · ${careLabels[f.status] || "未记录"}`;
const careOpt = (items,selected) => Object.entries(items).map(([k,v])=>`<option value="${h(k)}" ${k===selected?"selected":""}>${h(v)}</option>`).join("");
const careInput = (id,label,value="",type="text",extra="") => `<div class="field"><label class="label" for="${id}">${h(label)}</label><input id="${id}" type="${type}" value="${h(value)}" ${extra}></div>`;
const careText = (id,label,value="",extra='required minlength="2" maxlength="3000"') => `<div class="field"><label class="label" for="${id}">${h(label)}</label><textarea id="${id}" ${extra}>${h(value)}</textarea></div>`;
const careSelect = (id,label,items,selected) => `<div class="field"><label class="label" for="${id}">${h(label)}</label><select id="${id}" required>${careOpt(items,selected)}</select></div>`;
const careValue = id => $("#"+id).value.trim();
function careLocal(value) { const d = new Date(value || Date.now()+3600000); return new Date(d.getTime()-d.getTimezoneOffset()*60000).toISOString().slice(0,16); }
function careISO(id) { const v=careValue(id); return v?new Date(v).toISOString():null; }

function renderCareHome() {
  const all=careOpen(), filter=state.careFilter || "all";
  const items=careOrder(all.filter(t=>filter==="all" || (filter==="overdue"?careDue(t):t.kind===filter)));
  const draft=unfinishedIntake();
  return `<section class="care-screen"><div class="care-welcome"><div><p class="eyebrow">${h(state.data.care?.clinician.name || "本机医生")} · 今日工作</p><h1 id="screenHeading" tabindex="-1">接诊之后，继续跟进</h1><p>检查回报、处置进度和随访安排，集中在这里处理。</p></div><div>${draft?'<button class="button primary" data-action="resume-intake">继续接诊草稿 →</button>':'<button class="button primary" id="newCase">新建接诊 →</button>'}<button class="text-button" data-detail="examples">使用演示病例</button></div></div><div class="care-stats">${[["all","待办事项",all.length],["overdue","已到跟进时间",all.filter(careDue).length],["check","等待检查",all.filter(t=>t.kind==="check").length],["followup","随访任务",all.filter(t=>t.kind==="followup").length]].map(([key,label,count])=>`<button data-care="filter" data-id="${key}" aria-pressed="${filter===key}"><span>${label}</span><strong>${count}</strong></button>`).join("")}</div><div class="care-columns"><section><div class="section-line"><h2>待办事项</h2><select id="careFilter" aria-label="筛选待办类型">${careOpt({all:"全部任务",overdue:"已到跟进时间",check:"检查",treatment:"处置",review:"待复核",referral:"转诊",followup:"随访"},filter)}</select></div>${items.map(t=>careTaskRow(t,true)).join("") || careEmpty("当前没有此类待办。接诊中建立的任务会出现在这里。")}</section><aside class="care-side"><div class="section-line"><h2>最近接诊</h2><button class="text-button" data-route="records">全部</button></div>${patientRows(state.data.encounters.slice(0,5)) || careEmpty("暂无接诊记录")}${careButton("actor","记录人："+(state.data.care?.clinician.name || "本机医生"),"","text-button")}<p class="hint">草稿保存到本机服务，可在同一工作站恢复。</p><span id="careDraftStatus" class="hint" role="status">${h(state.careDraftMessage || "")}</span></aside></div></section>`;
}

function careTaskRow(t,withPatient=false) {
  const p=carePatient(t.encounter_id);
  return `<article class="care-task ${careDone(t)?"done":""}"><div class="care-task-top"><span class="care-task-kind">${h(careLabels[t.kind])}</span>${careBadge(careLabels[t.status],careDue(t)&&!careDone(t))}</div><h3>${h(t.title)}</h3>${withPatient?`<p class="hint">${h(p?.name_alias || "患者")} · ${h(p?.sex || "")} · ${h(p?.age || "")} 岁</p>`:""}<p class="hint">${h(t.owner)} · ${t.due_at?date(t.due_at)+(careDue(t)&&!careDone(t)?" · 已到跟进时间":""):"尚未设置跟进时间"}</p>${t.hospital_name?`<p>接收院区：${h(t.hospital_name)}</p>`:""}${t.note?`<p class="care-note">${h(t.note)}</p>`:""}${t.valid_until?`<p class="hint">接收有效至 ${date(t.valid_until)} · ${h(t.contact)}</p>`:""}<div class="care-row-actions">${careButton("task-event",careDone(t)?"查看过程":"记录进展",t.id,"text-button")}${withPatient?careButton("open-tasks","进入接诊",t.encounter_id,"text-button"):""}${t.result_fact_id?careButton("open-facts","核实结果",t.encounter_id,"text-button"):""}</div>${renderTaskReviewNote(t)}</article>`;
}

function carePatientNav() {
  if (!state.view) return "";
  return `<nav class="care-patient-nav" aria-label="患者工作区">${[[resumePage(state.view),"接诊流程"],["facts","患者事实"],["tasks","任务进展"],["careplan","长期照护"],["profile","患者档案"]].map(([page,label])=>`<button class="text-button" data-route="${page}" ${currentPage()===page?'aria-current="page"':""}>${label}</button>`).join("")}<span class="care-nav-mode">${state.view.care.mode==="manual"?"人工处置":"辅助接诊"} · ${state.view.care.status==="completed"?"本次接诊已结束":"接诊中"}</span></nav>`;
}

function careModeNotice() {
  const p=state.view.patient;
  const critical=p.dialogue_guard?.status==="red_flag";
  return `<div class="care-mode ${critical?"critical":""}"><div><strong>${critical?"已触发危险信号，请现场医护接管":state.view.care.mode==="manual"?"医生正在人工处置":"由医生确认下一步行动"}</strong><p class="hint">${state.view.care.mode==="manual"?"可以继续记录检查、处置、转诊和随访。自动研判已停止。":"自动问诊遇到未覆盖或未知情况时，可切换人工处置，继续完成接诊。"}</p></div>${careButton("mode",state.view.care.mode==="manual"?"恢复辅助接诊":"切换人工处置","","text-button")}</div>`;
}

function renderCareTasks() {
  const tasks=state.view.care.tasks;
  return `<section class="care-screen">${careTitle("推进本次接诊","逐项安排、执行和记录结果；尚未完成的事项保留负责人和跟进时间。")}${careModeNotice()}<div class="care-toolbar">${careButton("task-new","新增任务","","button primary")}${careButton("referral-new","建立转诊协调")}${careButton("close",state.view.care.status==="completed"?"恢复本次接诊":"结束本次接诊")}</div><div class="care-task-grid">${careOrder(tasks).map(t=>careTaskRow(t)).join("") || careEmpty("还没有任务。可以新增检查、处置、复核或随访事项。")}</div><details class="care-history"><summary>本次接诊的操作记录</summary>${renderTimeline()}</details></section>`;
}

function renderCareFacts() {
  const facts=state.view.care.facts;
  const gaps=state.view.dialogue?.decision_gaps || [];
  return `<section class="care-screen">${careTitle("核实患者事实","逐项更正记录并保留来源。修改后，相关建议需重新核实。")}${careModeNotice()}<div class="care-toolbar">${careButton("fact-new","补充一项事实","","button primary")}${careButton("quick-review","完成现场复核")}</div>${gaps.length?`<details class="care-history"><summary>当前决策还缺少 ${gaps.length} 项信息</summary>${gaps.map(g=>`<p><strong>${h(g.label)}</strong> · ${h(g.reason)}${g.deferred?"（患者已表示不清楚，保留未知）":""}</p>`).join("")}</details>`:""}<div class="care-facts">${facts.map(f=>`<article class="care-fact"><div><div class="section-line"><h3>${h(f.label)}</h3>${careBadge(careFactStatus(f),!f.confirmed || ["unknown","conflicting"].includes(f.status))}</div><p class="preserve-lines">${h(f.value)}</p><p class="hint">${h(careLabels[f.source] || f.source)} · ${date(f.observed_at)} · ${f.scope==="history"?"长期背景":"本次接诊"} · v${f.version}</p></div>${careButton("fact-edit",f.confirmed?"修订":"核实",f.id,"text-button")}</article>`).join("")}</div><details class="care-history"><summary>修订记录（${state.view.care.fact_changes.length}）</summary>${state.view.care.fact_changes.map(c=>`<article><p><strong>${h(c.after.label)}</strong> · ${date(c.at)} · ${h(c.actor)}</p><p>原记录：${h(c.before?.value || "未记录")}</p><p>修订后：${h(c.after.value)} · ${h(careLabels[c.after.status])}</p><p class="hint">病历更新到 v${c.revision}，下次研判使用修订内容。</p></article>`).join("") || careEmpty("尚无逐项修订记录")}</details></section>`;
}

function renderCarePlans() {
  return `<section class="care-screen">${careTitle("长期照护计划","记录患者目标、监测内容和复查间隔，由医生代录患者及家属反馈。")}${careButton("careplan-new","建立照护计划","","button primary")}<div class="care-task-grid care-spaced">${state.view.care.care_plans.map(p=>`<article class="care-task"><div class="section-line"><h2>${h(p.goal)}</h2>${careBadge(careLabels[p.status])}</div><p>${h(p.population)}</p><p class="preserve-lines">${h(p.monitoring)}</p><p class="hint">${h(p.owner)} · 每 ${p.interval_days} 天复查 · 下次 ${date(p.next_at)}</p><p class="hint">完成随访后自动建立下一次任务；新反馈进入待复核事实。</p>${careButton("careplan-edit",p.status==="completed"?"查看计划":"调整计划",p.id,"text-button")}</article>`).join("") || careEmpty("尚未建立长期照护计划。频次和目标由医生根据实际情况填写。")}</div></section>`;
}

function renderCareProfiles() {
  const profiles=state.data.care?.profiles || [];
  const q=state.profileSearch || "";
  return `<section class="care-screen directory">
    <div class="section-line"><h1 id="screenHeading" tabindex="-1">患者档案</h1>
    <button class="button primary" data-new-case>${rdIcon("plus",17)}新建接诊</button></div>
    <label class="queue-find" for="profileSearch">${rdIcon("search",17)}<span class="sr-only">查找患者代称</span>
    <input type="search" id="profileSearch" placeholder="查找患者代称" value="${h(q)}"></label>${profiles.filter(p=>p.name_alias.includes(q)).map(p=>{
    const visits=state.data.encounters.filter(e=>e.patient_id===p.id);
    const tasks=careOpen().filter(t=>t.patient_id===p.id);
    return `<button class="record-row" data-care="profile-open" data-id="${h(visits[0]?.id)}"><span class="person-emblem">${rdIcon("person")}</span><span class="record-person"><strong>${h(p.name_alias)}</strong><small>${h(p.sex)} · ${visits.length} 次接诊</small></span><span class="record-status">${tasks.length?tasks.length+" 项待办":"暂无待办"}</span><time>最近接诊 · ${date(visits[0]?.created_at)}</time>${rdIcon("right",16)}</button>`;
  }).join("") || careEmpty("暂无匹配的患者档案")}</section>`;
}

function renderCareProfile() {
  const patient=state.view.patient;
  const visits=state.data.encounters.filter(p=>p.patient_id===patient.patient_id);
  const tasks=(state.data.care?.tasks || []).filter(t=>t.patient_id===patient.patient_id);
  return `<section class="care-screen">${careTitle(patient.name_alias+"的连续记录","复诊会关联同一份患者档案；历史接诊和任务继续保留。")}${careButton("return-visit","为此患者建立复诊","","button primary")}<div class="care-columns care-spaced"><section><h2>历次接诊</h2>${patientRows(visits)}</section><section><h2>持续跟进事项</h2>${careOrder(tasks.filter(t=>!careDone(t))).map(t=>careTaskRow(t,true)).join("") || careEmpty("没有未完成的跨次接诊任务")}</section></div></section>`;
}

function renderCareActions(plan) {
  if (!plan?.actions) return "";
  const summary=plan.decision_summary;
  return `<section class="care-contract"><h2>确认前看这三件事</h2><div class="care-summary"><div><h3>为什么这样考虑</h3><p>${h(summary.reason)}</p></div><div><h3>资源缺口</h3><p>${h(summary.resource_gaps.join("、") || "已确认需求未发现资源缺口")}</p></div><div><h3>仍然未知</h3><p>${h(summary.unknowns.join("；") || "本次模型未列出额外未知项，仍需现场核实")}</p></div></div><h2>逐项确认行动</h2><p class="hint">检查和处置可分别确认，进入任务后记录实际进度。新增服务需求后请重新规划。</p>${plan.actions.map(a=>`<article class="care-action"><div><h3>${h(a.title)} ${a.blocking?careBadge("先核实",true):""}</h3><p class="hint">${h(a.reason || a.conditions.join("；"))}</p>${a.evidence_ids.length?`<div class="care-evidence">${a.evidence_ids.map(id=>`<button class="text-button" data-evidence="${h(id)}">依据 ${h(id)}</button>`).join("")}</div>`:""}${a.review_note?`<p>医生记录：${h(a.review_note)}</p>`:""}</div><div>${a.status==="proposed"&&!plan.stale?careButton("action-review",a.kind==="verify"?"记录核实情况":"确认或暂不采用",a.id,"text-button"):careBadge(({accepted:"已确认",verified:"已核实",dismissed:"暂不采用",proposed:"需重新规划"})[a.status] || a.status)}</div></article>`).join("")}<div class="care-toolbar"><button class="button primary" data-route="tasks">查看并执行任务 →</button>${careButton("mode","转人工处置","","text-button")}</div></section>`;
}

function careDialog(title,html,submit,label="保存记录") {
  if (typeof workspaceOpenForm === "function" && state.view && workspacePages.has(currentPage()) && workspaceClinicalActions.has(state.workspaceIntent?.care)) return workspaceOpenForm(title,html,submit,label);
  $("#dialogTitle").textContent=title;
  $("#dialogFields").innerHTML=html;
  $("#confirmDialog").textContent=label;
  $("#confirmDialog").hidden=!submit;
  dialogAction=submit || (async()=>{});
  $("#actionDialog").showModal();
}
async function careReload(page=currentPage(), owner=state.view?.patient.id) {
  if(owner && state.view?.patient.id===owner) await loadPatient(owner,page,true);
  else {await refreshData();render();}
}

function openCareFact(id) {
  const p=state.view.patient, f=state.view.care.facts.find(f=>f.id===id) || (id && state.view.dialogue?.facts?.[id] ? {id,label:state.view.dialogue.fields?.[id]?.label || id,value:state.view.dialogue.facts[id].quote,status:state.view.dialogue.facts[id].status,source:"patient",scope:"encounter"}:null);
  const templates=state.view.care.fact_templates || {};
  const picker=f?"":careSelect("cfKey","事实类别",{"":"其他补充",...Object.fromEntries(Object.entries(templates).filter(([k])=>!state.view.care.facts.some(f=>f.id===k)).map(([k,v])=>[k,v.label]))},"");
  careDialog(f?"核实与修订事实":"补充患者事实",`<p class="hint">保留原记录与来源；更正主诉后，需要重新确认服务需求。</p>${picker}${careInput("cfLabel","事实名称",f?.label || "","text",'required maxlength="100"')}${careText("cfValue","实际情况 / 原话",f?.value || "",'required maxlength="3000"')}${careSelect("cfStatus","当前状态",{known:"已记录",absent:"明确未见",unknown:"尚不清楚",conflicting:"记录存在冲突"},f?.status || "known")}${careSelect("cfSource","信息来源",{clinician:"医生现场记录",patient:"患者陈述",family:"家属反馈",result:"检查结果"},f?.source || "clinician")}${careSelect("cfScope","使用范围",{encounter:"本次接诊",history:"长期背景，如既往史 / 过敏史"},f?.scope || "encounter")}${careInput("cfTime","观察或核实时间",careLocal(new Date().toISOString()),"datetime-local","required")}`,async()=>{
    await api(`/care/encounters/${p.id}/facts`,{expected_revision:p.revision,fact_id:f?.id || careValue("cfKey") || null,label:careValue("cfLabel"),value:careValue("cfValue"),status:careValue("cfStatus"),source:careValue("cfSource"),scope:careValue("cfScope"),observed_at:careISO("cfTime")});
    await careReload("facts",p.id);
  },"确认事实并保存");
}

function openCareQuickReview() {
  const p=state.view.patient;
  const flags=state.data.dialogue_policy.red_flags.filter(f=>state.view.care.required_risks.includes(f.id));
  careDialog("完成现场复核",`<p class="hint">已在现场获取的信息可直接复核。未知项继续保留；风险和服务需求由医生逐项确认。</p>${flags.map(f=>careSelect("cqRisk-"+f.id,f.label,{"":"请选择",absent:"已核实未见",present:"发现信号",unknown:"目前不能确认"},"")).join("")}<h3>确认所需检查与服务</h3>${careNeedChoices()}${careText("cqNote","现场评估与未解决事项","",'required minlength="5" maxlength="3000"')}<label class="check"><input id="cqConfirm" type="checkbox" required>我已核实当前事实、风险状态与服务需求</label>`,async()=>{
    await api(`/care/encounters/${p.id}/quick-review`,{expected_revision:p.revision,confirmed:$("#cqConfirm").checked,note:careValue("cqNote"),safety:Object.fromEntries(flags.map(f=>[f.id,careValue("cqRisk-"+f.id)])),needs:[...document.querySelectorAll('[name="cqNeed"]:checked')].map(n=>n.value)});
    await careReload("facts",p.id);
  },"保存复核结果");
}

function careNeedChoices() {
  const selected=state.view.patient.needs;
  const relevant=new Set([...selected,...(state.view.care.suggested_needs || []),...(state.view.dialogue?.suggested_needs || [])]);
  const choice=r=>`<label class="check"><input type="checkbox" name="cqNeed" value="${h(r.id)}" ${selected.includes(r.id)?"checked":""}>${h(r.name)}</label>`;
  return `<div class="needs">${state.data.resources.filter(r=>relevant.has(r.id)).map(choice).join("") || '<p class="hint">尚未确认服务需求，可展开下方列表选择。</p>'}</div><details class="care-history"><summary>其他检查与服务</summary><div class="needs">${state.data.resources.filter(r=>!relevant.has(r.id)).map(choice).join("")}</div></details>`;
}

function openCareTask(kind="check") {
  const p=state.view.patient;
  const hospitals=state.data.geography.hospitals || [];
  careDialog("安排接诊任务",`${careSelect("ctKind","任务类型",{check:"检查",treatment:"处置",review:"复核",referral:"转诊协调",followup:"随访"},kind)}${careInput("ctTitle","任务内容","","text",'required minlength="2" maxlength="160"')}${careInput("ctOwner","负责人",state.data.care.clinician.name,"text",'required maxlength="80"')}${careInput("ctDue","安排或下次跟进时间",careLocal(),"datetime-local","required")}<div id="ctHospitalField" ${kind!=="referral"?"hidden":""}>${careSelect("ctHospital","拟联系的真实院区",{"":"请选择",manual:"手工登记接收单位",...Object.fromEntries(hospitals.map(h=>[h.id,h.name]))},"")}${careInput("ctManual","接收单位名称（仅手工登记时填写）","","text",'maxlength="120"')}<p class="hint">未收录的院区可手工登记，不参与距离估算。请自行联系接收方。</p></div>${careText("ctNote","执行条件 / 注意事项","",'maxlength="3000"')}`,async()=>{
    await api(`/care/encounters/${p.id}/tasks`,{expected_revision:p.revision,kind:careValue("ctKind"),title:careValue("ctTitle"),owner:careValue("ctOwner"),due_at:careISO("ctDue"),note:careValue("ctNote"),hospital_id:careValue("ctKind")==="referral" && careValue("ctHospital")!=="manual"?careValue("ctHospital") || null:null,manual_hospital:careValue("ctKind")==="referral" && careValue("ctHospital")==="manual"?careValue("ctManual"):""});
    await careReload("tasks",p.id);
  });
  updateHospitalFields();
}

function updateHospitalFields() {
  const referral=careValue("ctKind")==="referral";
  $("#ctHospitalField").hidden=!referral;
  $("#ctHospital").required=referral;
  const manual=referral && careValue("ctHospital")==="manual";
  $("#ctManual").required=manual;
  $("#ctManual").closest(".field").hidden=!manual;
}

function openCareTaskEvent(id) {
  const t=(state.data.care.tasks || []).find(t=>t.id===id);
  if(!t) throw new Error("任务已变化，请刷新。");
  const history=`<details class="care-history"><summary>已记录的进展（${t.events.length}）</summary>${t.events.map(e=>`<p><strong>${h(careLabels[e.status])}</strong> · ${date(e.at)} · ${h(e.actor)}<br>${h(e.note)}</p>`).join("") || careEmpty("尚未记录进展")}</details>`;
  if(careDone(t)) {careDialog(t.title,history,null);return;}
  const standard={pending:["in_progress","waiting","completed","cancelled"],in_progress:["waiting","completed","cancelled"],waiting:["in_progress","completed","cancelled"]};
  const referral={pending:["contacted","cancelled"],contacted:["accepted","rejected","cancelled"],accepted:["departed","contacted","cancelled"],departed:["arrived"],arrived:["completed"]};
  const steps=((t.kind==="referral"?referral:standard)[t.status] || []).filter(s=>!t.rejected_task_id || s!=="cancelled");
  const labels={...careLabels,contacted:t.status==="accepted"?"重新联系确认":"已联系 / 待回复",completed:["check","followup"].includes(t.kind)?"录入结果 / 完成此次随访":"记录完成"};
  const medicine=state.data.resources.find(r=>r.id===t.resource_id)?.kind==="medicine";
  careDialog(t.title,`${t.rejected_task_id?`<p>${h(t.note)}</p>`:""}${history}${careSelect("ceStatus","记录当前进展",Object.fromEntries(steps.map(s=>[s,labels[s]])),steps[0])}${careText("ceNote",t.rejected_task_id?"重新协调结果与患者去向（完成前必填）":["check","followup"].includes(t.kind)?"检查结果 / 随访反馈 / 进展说明":"实际执行、联系结果与条件核实")}${careInput("ceDue","下次跟进时间",careLocal(t.due_at),"datetime-local")}<div id="ceReceipt" hidden>${careInput("ceContact","接收方联系人","","text",'maxlength="120"')}${careInput("ceUntil","本次接收确认有效至",careLocal(),"datetime-local")}</div><label id="ceTransport" class="check" hidden><input type="checkbox" id="ceTransportConfirm">医生已核实患者情况及转运条件</label>${medicine?careInput("ceQuantity","实际使用数量（完成处置时填写）","","number",'min="1" max="100000"'):""}${["check","followup"].includes(t.kind)?careSelect("ceSource","结果 / 反馈来源",{result:"检查报告",clinician:"医生观察",patient:"患者反馈",family:"家属反馈"},t.kind==="followup"?"family":"result"):""}`,async()=>{
    const updatedTask=await api(`/care/tasks/${t.id}/events`,{expected_version:t.version,status:careValue("ceStatus"),note:careValue("ceNote"),due_at:careISO("ceDue"),contact:careValue("ceContact"),valid_until:careISO("ceUntil"),transport_confirmed:$("#ceTransportConfirm").checked,source:$("#ceSource")?.value || "result",quantity:medicine&&careValue("ceQuantity")?Number(careValue("ceQuantity")):null});
    if(state.view?.patient.id===t.encounter_id && updatedTask.encounter_id!==t.encounter_id) await loadPatient(updatedTask.encounter_id,"tasks");
    else await careReload("tasks",t.encounter_id);
  });
  careEventFields();
}
function careEventFields() {
  const status=careValue("ceStatus");
  $("#ceReceipt").hidden=status!=="accepted";
  $("#ceContact").required=$("#ceUntil").required=status==="accepted";
  $("#ceTransport").hidden=status!=="departed";
  $("#ceTransportConfirm").required=status==="departed";
  $("#ceDue").required=["waiting","contacted"].includes(status);
  if($("#ceQuantity")) $("#ceQuantity").required=status==="completed";
}

function openCarePlan(id) {
  const patient=state.view.patient, plan=state.view.care.care_plans.find(p=>p.id===id);
  const fields=`${careInput("cpGoal","照护目标",plan?.goal || "","text",'required minlength="2" maxlength="160"')}${!plan?careInput("cpPopulation","照护对象与背景（如慢病、老人或特殊人群）","","text",'required minlength="2" maxlength="120"'):""}${careText("cpMonitor","需要监测的内容与复查安排",plan?.monitoring || "")}${careInput("cpInterval","复查间隔（天）",plan?.interval_days || "","number",'required min="1" max="3650"')}${careInput("cpNext","下一次随访时间",careLocal(plan?.proposed_next_at || plan?.next_at),"datetime-local","required")}${!plan?careInput("cpOwner","负责人",state.data.care.clinician.name,"text",'required maxlength="80"'):careSelect("cpStatus","计划状态",{active:"继续执行",paused:"暂停随访",completed:"结束计划"},plan.status)}${plan?careText("cpNote","调整原因 / 结项说明"):""}${careSelect("cpBasis","复查时间如何计算",{completion:"从实际完成时间计算间隔",fixed:"按固定日程，迟做时保留原节奏"},plan?.schedule_basis || "completion")}`;
  careDialog(plan?"调整照护计划":"建立长期照护计划",fields,plan?.status==="completed"?null:async()=>{
    const values={goal:careValue("cpGoal"),monitoring:careValue("cpMonitor"),interval_days:Number(careValue("cpInterval")),next_at:careISO("cpNext"),schedule_basis:careValue("cpBasis")};
    if(plan) await api(`/care/care-plans/${plan.id}`,{...values,expected_version:plan.version,note:careValue("cpNote"),status:careValue("cpStatus")});
    else await api(`/care/encounters/${patient.id}/care-plans`,{...values,expected_revision:patient.revision,population:careValue("cpPopulation"),owner:careValue("cpOwner")});
    await careReload("careplan",patient.id);
  });
}

async function handleCare(button) {
  const id=button.dataset.id, action=button.dataset.care;
  state.workspaceIntent={care:action,id};
  if(action==="task-review" || action==="history-import") return handleAgentCare(button);
  if(action==="filter") {state.careFilter=id;render();return;}
  if(["open-tasks","open-facts","profile-open"].includes(action)) {await loadPatient(id,{"open-tasks":"tasks","open-facts":"facts","profile-open":"profile"}[action]);return;}
  if(action==="fact-new" || action==="fact-edit") {openCareFact(id);return;}
  if(action==="quick-review") {openCareQuickReview();return;}
  if(action==="task-new" || action==="referral-new") {openCareTask(action==="referral-new"?"referral":"check");return;}
  if(action==="task-event") {
    const task=(state.data.care.tasks || []).find(t=>t.id===id);
    if(!task) throw new Error("任务已变化，请刷新。");
    if(state.view?.patient.id!==task.encounter_id || !workspacePages.has(currentPage())) await loadPatient(task.encounter_id,"tasks");
    if(state.view?.patient.id===task.encounter_id) openCareTaskEvent(id);
    return;
  }
  if(action==="careplan-new" || action==="careplan-edit") {openCarePlan(id);return;}
  if(action==="action-review") {openCareAction(id);return;}
  if(action==="return-visit") {const p={...state.view.patient};newIntake(false);Object.assign(state.draft,{patient_id:p.patient_id,name_alias:p.name_alias,sex:p.sex,age:p.age});navigate("intake");return;}
  if(action==="actor") {const actor=state.data.care.clinician;careDialog("设置本机记录人",careInput("coName","医生姓名 / 代称",actor.name,"text",'required minlength="2" maxlength="80"')+'<p class="hint">此名称用于本机操作记录。当前工作站共用数据库。</p>',async()=>{await api("/care/clinician",{expected_version:actor.version,name:careValue("coName")});await refreshData();render();});return;}
  if(action==="mode" || action==="close") {
    const p=state.view.patient, mode=state.view.care.mode==="manual"?"assisted":"manual", status=state.view.care.status==="completed"?"active":"completed";
    careDialog(action==="mode"?(mode==="manual"?"切换人工处置":"恢复辅助接诊"):(status==="active"?"恢复本次接诊":"结束本次接诊"),`<p class="hint">${action==="mode"?"原问答和事实继续保留。恢复辅助接诊后需要重新复核。":"未完成任务需填写负责人和跟进时间；长期照护计划将继续运行。"}</p>${careText("cmNote","医生记录")}`,async()=>{await api(`/care/encounters/${p.id}/${action==="mode"?"mode":"status"}`,{expected_revision:p.revision,note:careValue("cmNote"),...(action==="mode"?{mode}:{status})});await careReload("tasks",p.id);});return;
  }
  if(action==="trial") {openCareTrial();return;}
  if(action==="trials") {const report=await api("/care/trials");closeDetail();careDialog("医生试用记录",`<p>已记录 ${report.count} 次试用，${report.completed} 次完成场景，关键错误共 ${report.critical_errors} 次。</p><p class="hint">这里保存医生实际试用观察；离线测试结果在项目验收报告中单独记录。</p>${report.trials.map(t=>`<article class="care-history"><h3>${h(t.scenario)} · ${h(t.variant)}</h3><p>${date(t.recorded_at)} · ${h(t.actor)} · 耗时 ${t.duration_seconds} 秒</p><p>重复提问 ${t.repeated_questions} 次 · 关键错误 ${t.critical_errors} 次 · ${t.completed?"场景完成":"未完成"}</p><p>${h(t.note)}</p></article>`).join("") || careEmpty("暂无医生试用记录。")}`,null);return;}
}

function openCareTrial() {
  if(!state.view) {toast("先打开一次接诊，再记录可用性试用结果。",true);return;}
  const p=state.view.patient;
  closeDetail();
  careDialog("记录医生试用结果",`${careInput("cuScenario","试用场景","","text",'required minlength="2" maxlength="160"')}${careInput("cuVariant","测试版本 / 对照组","v"+state.data.version,"text",'required maxlength="80"')}${careInput("cuDuration","实际完成耗时（秒）","","number",'required min="0" max="86400"')}${careInput("cuRepeated","重复提问次数","","number",'required min="0" max="1000"')}${careInput("cuErrors","关键错误次数","","number",'required min="0" max="1000"')}${careSelect("cuCorrection","医生修订是否传入后续判断",{"":"请选择",yes:"已核实传入",no:"未传入或未验证"},"")}${careSelect("cuCompleted","是否完成场景",{"":"请选择",yes:"完成",no:"未完成"},"")}${careText("cuNote","观察记录与问题")}`,async()=>{await api("/care/trials",{encounter_id:p.id,scenario:careValue("cuScenario"),variant:careValue("cuVariant"),duration_seconds:Number(careValue("cuDuration")),repeated_questions:Number(careValue("cuRepeated")),critical_errors:Number(careValue("cuErrors")),corrections_applied:careValue("cuCorrection")==="yes",completed:careValue("cuCompleted")==="yes",note:careValue("cuNote")});});
}

/* Debounced versioned drafts. A conflict preserves the local copy and never overwrites a newer server draft. */
const careDraftTimers=new Map(), careDraftChains=new Map(), careDraftVersions=new Map(), careDraftFailed=new Set();
function restoreServerDrafts() {
  for(const d of state.data.care?.drafts || []) {
    if(!careDraftVersions.has(d.id)) careDraftVersions.set(d.id,d.version);
    if(!Object.keys(d.content).length) continue;
    if(d.encounter_id && carePatient(d.encounter_id)?.revision!==d.base_revision) continue;
    if(!sessionStorage.getItem(d.id)) sessionStorage.setItem(d.id,JSON.stringify(d.content));
  }
}
function queueCareDraft(key,content) {
  if(!state.data?.care || careDraftFailed.has(key)) return;
  clearTimeout(careDraftTimers.get(key));
  const p=state.view?.patient;
  const payload={encounter_id:p?.id || null,base_revision:p?.revision || null,content:JSON.parse(JSON.stringify(content))};
  careDraftTimers.set(key,setTimeout(()=>{
    careDraftTimers.delete(key);
    const job=(careDraftChains.get(key) || Promise.resolve()).then(async()=>{
      if(careDraftFailed.has(key)) return;
      // A just-saved edit can supersede a pending draft before the debounce fires.
      // Keep that draft locally, but do not send it against the newer revision.
      const current=payload.encounter_id && carePatient(payload.encounter_id);
      const visible=state.view?.patient;
      if(payload.encounter_id && ((current && current.revision!==payload.base_revision) || (visible?.id===payload.encounter_id && visible.revision!==payload.base_revision))) return;
      try {
        const saved=await api("/care/drafts/"+encodeURIComponent(key),{...payload,expected_version:careDraftVersions.get(key) || 0});
        careDraftVersions.set(key,saved.version);state.careDraftMessage="草稿已保存到本机服务";
      } catch(error) {careDraftFailed.add(key);state.careDraftMessage="服务端草稿未保存，当前输入仍在浏览器中。";toast(error.message,true);}
      const node=$("#careDraftStatus");if(node) node.textContent=state.careDraftMessage;
    });careDraftChains.set(key,job);
  },600));
}
async function clearCareDraft(key) {
  clearTimeout(careDraftTimers.get(key));careDraftTimers.delete(key);
  await (careDraftChains.get(key) || Promise.resolve());
  const current=(state.data.care?.drafts || []).find(d=>d.id===key);
  if(!careDraftVersions.has(key) && !current) return;
  try {const saved=await api("/care/drafts/"+encodeURIComponent(key),{expected_version:careDraftVersions.get(key) || current.version,content:{}});careDraftVersions.set(key,saved.version);} catch { /* A conflict keeps the newer server draft. */ }
}

document.addEventListener("change",event=>{
  if(event.target.id==="careFilter") {state.careFilter=event.target.value;render();}
  if(["ctKind","ctHospital"].includes(event.target.id)) updateHospitalFields();
  if(event.target.id==="ceStatus") careEventFields();
  if(event.target.id==="cfKey" && event.target.value) $("#cfLabel").value=state.view.care.fact_templates[event.target.value].label;
});
document.addEventListener("input",event=>{
  if(event.target.id==="profileSearch") {state.profileSearch=event.target.value;const start=event.target.selectionStart;render();$("#profileSearch").focus();$("#profileSearch").setSelectionRange(start,start);}
});
document.getElementById("actionDialog").addEventListener("close",()=>{document.getElementById("confirmDialog").hidden=false;});

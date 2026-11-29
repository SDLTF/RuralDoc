/* Patient-facing wording stays clinical; server state controls all permissions. */
const agentPhaseNames = {intake:"了解本次问题",focused:"针对性核实",handoff:"整理并交给医生"};
const agentAcquisition = {patient:"继续询问",record:"查阅记录",measurement:"现场检查或测量",clinician_review:"医生核实"};

function agentFactLabel(id) {
  return state.view?.care?.facts?.find(f=>f.id===id)?.label || state.view?.dialogue?.fields?.[id]?.label || id;
}

function agentReviewReason(reason) {
  return ({patient_review_required:"先完成当前患者记录与风险复核",encounter_closed:"本次接诊已结束",medical_context_changed:"医学依据、规则或模型配置已变化",care_goals_changed:"长期照护目标或安排已变化",agent_review_required:"来源方案的独立复核尚待处理",unresolved_action_dependencies:"行动所需信息尚未核实",patient_context:"患者基本信息、风险或服务需求已变化",plan_missing:"来源方案已不可用"})[reason] || "事实已变化："+agentFactLabel(reason);
}

function renderDecisionContext() {
  const s=state.view?.care?.agent_state, d=state.view?.dialogue?.decision_state;
  if(!s) return "";
  const gaps=d?.gaps || [], conflicts=s.dialogue_conflicts || [];
  return `<section class="decision-panel"><div class="section-line"><h2>当前判断与待核实信息</h2>${careBadge(agentPhaseNames[d ? (state.view.dialogue?.status === "active" ? d.phase : "handoff") : ""] || "医生维护的患者记录")}</div>${conflicts.map(x=>`<div class="notice"><strong>需要核实：${h(x.field)}</strong><p>已确认：${h(x.confirmed.quote)}</p><p>新回答：${h(x.proposed.quote)}</p>${careButton("fact-edit","核实这项冲突",x.field,"text-button")}</div>`).join("")}${d?.hypotheses?.length?`<details><summary>${d.stale || state.view.dialogue?.legacy_policy?"此前候选及依据（资料已变化，需重新判断）":"当前候选及依据（待医生判断）"}</summary>${d.hypotheses.map(x=>`<article><h3>${h(x.name)}</h3><p>${h(x.rationale)}</p><p class="hint">支持事实：${h(x.supporting_fact_ids.map(agentFactLabel).join("、") || "待补充")} · 反对事实：${h(x.opposing_fact_ids.map(agentFactLabel).join("、") || "尚未列出")}</p></article>`).join("")}</details>`:""}${gaps.length?`<div class="decision-gaps">${gaps.map(g=>`<article><strong>${h(g.label)}</strong> ${careBadge(agentAcquisition[g.acquisition] || g.acquisition,g.deferred)}<p>${h(g.reason)}</p>${g.affected_candidates?.length?`<p class="hint">关联候选：${h(g.affected_candidates.join("、"))}</p>`:""}${g.action_ids?.length?`<p class="hint">关联行动：${h(g.action_ids.map(id=>state.data.resources.find(r=>r.id===id)?.name || id).join("、"))}</p>`:""}${g.deferred?`<p class="hint">${h(g.fallback)}</p>`:""}</article>`).join("")}</div>`:'<p class="hint">目前没有已生成的问诊缺口清单；事实及风险由医生核实。</p>'}</section>`;
}

function renderHistoricalContext() {
  const history=state.view?.care?.agent_state?.history || [];
  if(!history.length) return "";
  return `<section class="decision-panel"><h2>历次接诊中的长期背景</h2><p class="hint">请核实是否仍然适用，再纳入本次接诊。历史症状不会自动当作当前表现。</p>${history.map((f,i)=>`<article class="care-action"><div><h3>${h(f.label)} ${f.has_changes?careBadge("历次记录有变化",true):""}</h3><p>${h(f.value)}</p><p class="hint">${date(f.observed_at)} · ${h(careLabels[f.source])} · ${h(careFactStatus(f))}</p>${f.previous_records.length?`<details><summary>查看此前 ${f.previous_records.length} 条记录</summary>${f.previous_records.map(x=>`<p>${date(x.observed_at)}：${h(x.value)}</p>`).join("")}</details>`:""}</div>${careButton("history-import","核实并纳入本次",String(i),"text-button")}</article>`).join("")}</section>`;
}

function renderIndependentReview(plan) {
  const review=plan?.agent_review;
  if(!review) return "";
  const blocked=["blocked","unavailable"].includes(review.status);
  if(plan.stale) return `<section class="decision-panel"><h2>此前核对结果 · 资料已变化</h2><p>原结果不适用于当前病历，请重新生成建议后核对。</p>${(review.findings || []).map(x=>`<p>${h(x.message)}</p>`).join("")}</section>`;
  return `<section class="decision-panel ${blocked?"review-blocked":""}"><h2>${blocked?"方案仍有待处理的复核问题":"方案条件已完成系统核对"}</h2><p class="hint">${review.mode==="rules"?"本地回放使用规则检查。":"已单独检查事实、证据与行动条件。"}最终处置由医生确认。</p>${review.error?`<p>${h(review.error)}</p>`:""}${review.findings.map(x=>`<article><strong>${h(x.severity==="blocking"?"先处理":"请关注")} · ${h(x.target_id)}</strong><p>${h(x.message)}</p></article>`).join("")}<details><summary>查看行动前置条件</summary>${plan.actions.filter(a=>a.kind!=="verify").map(a=>{const missing=plan.actions.filter(x=>(a.blocked_by || []).includes(x.id)&&x.status!=="verified");return `<p><strong>${h(a.title)}</strong>：${h(missing.length?missing.map(x=>x.title).join("；"):"未发现关联的阻断项，仍需医生确认适用条件")}</p>`;}).join("")}</details></section>`;
}

function renderTaskReviewNote(t) {
  return `${t.requires_review?`<div class="task-review-note"><strong>行动条件需要重新确认</strong><p>患者记录或执行条件发生了变化。</p>${careButton("task-review","核对变化并重新确认",t.id,"text-button")}</div>`:""}${t.schedule_review&&!careDone(t)?'<p class="task-review-note">此时间为待医生确认的后续安排；请先复核新反馈并调整照护计划。</p>':""}`;
}

async function openTaskReconfirmation(id){
  let task=(state.data.care.tasks || []).find(t=>t.id===id);
  if(!task) return;
  const owner=task.encounter_id;
  await loadPatient(owner,"tasks");
  if(state.view?.patient.id!==owner) return;
  task=state.view.care.tasks.find(t=>t.id===id);
  const p=state.view.patient;
  const reasons=(task.review_reasons || []).map(r=>`<li>${h(agentReviewReason(r))}</li>`).join("");
  careDialog("重新确认行动条件",`<p>${h(task.title)}</p>${reasons?`<ul>${reasons}</ul>`:""}<p class="hint">请核实最新事实、风险、资源及此行动的适用条件。辅助接诊需要先完成患者复核。</p>${careText("atNote","核实结果与继续执行的理由","",'required minlength="5" maxlength="3000"')}${state.view.care.mode==="manual"?'<label class="check"><input type="checkbox" id="atManual" required>已查看当前风险及未知项，由医生人工决定继续此任务</label>':""}`,async()=>{
    await api(`/care/tasks/${id}/review`,{expected_version:task.version,expected_revision:p.revision,note:careValue("atNote"),manual:Boolean($("#atManual")?.checked)});
    await careReload("tasks",p.id);
  },"确认并保留原任务");
}

async function handleAgentCare(button){
  const {care:action,id}=button.dataset;
  if(action==="task-review") return openTaskReconfirmation(id);
  if(action==="history-import"){
    const patient=state.view.patient, f=state.view.care.agent_state.history[Number(id)];
    careDialog("核实历史背景",`<p><strong>${h(f.label)}</strong></p><p>${h(f.value)}</p><p class="hint">历史记录将以医生本次核实的状态纳入，并保留原来源。需要更正内容时，纳入后逐项修订。</p>${careText("ahNote","本次核实记录","",'required minlength="5" maxlength="3000"')}`,async()=>{
      await api(`/care/encounters/${patient.id}/history`,{expected_revision:patient.revision,source_encounter_id:f.encounter_id,source_revision:f.encounter_revision,fact_id:f.id,note:careValue("ahNote")});
      await careReload("facts",patient.id);
    });return;
  }
  return false;
}

function agentActionBlocked(plan, action) {
  return ["blocked","unavailable"].includes(plan.agent_review?.status) || Boolean((action.unresolved_fact_ids || []).length) || plan.actions.some(a=>(action.blocked_by || []).includes(a.id)&&a.status!=="verified");
}

// Present previous work before allowing an explicit repeat.
function openCareAction(id){
  const owner=state.view.patient.id;
  const plan=state.view.plan, action=plan.actions.find(a=>a.id===id);
  const blocked=agentActionBlocked(plan,action);
  const choices=action.kind==="verify"?{verified:"已核实并补充患者事实",...(action.blocking?{}:{dismissed:"本次暂不采用"})}:{accepted:action.kind==="consider_service"?"加入服务需求，再重新规划":"确认并关联执行任务",dismissed:"本次暂不采用"};
  if(blocked && action.kind!=="verify") delete choices.accepted;
  const previous=(state.view.care.tasks || []).filter(t=>t.status==="completed"&&action.resources.includes(t.resource_id));
  const repeats=previous.length?careSelect("caRepeat","已有执行记录；确需重复时请选择原任务",Object.fromEntries([["","不重复执行"],...previous.map(t=>[t.id,t.title+" · "+date(t.updated_at || t.created_at)])]),""):"";
  careDialog(action.title,`<p class="hint">${h(action.conditions.join("；"))}</p>${blocked?'<p class="notice">此行动的关联事实、缺口或独立复核尚待处理。处理后重新生成建议，或由医生转人工处置。</p>':""}${careSelect("caDecision","医生决定",choices,Object.keys(choices)[0])}${repeats}${careText("caNote","核实结果、适用条件或不采用的理由")}`,async()=>{
    await api(`/care/plans/${plan.id}/actions/${id}`,{expected_version:plan.version,decision:careValue("caDecision"),note:careValue("caNote"),repeat_of:$("#caRepeat")?.value || null});
    await careReload(action.kind==="verify"?"facts":"plan",owner);
  });
};

const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');

function fixture(){
  const c=vm.createContext({
    state:{data:{resources:[],care:{tasks:[]}},view:{patient:{id:'enc-current',revision:4},care:{agent_state:{history:[],dialogue_conflicts:[]},tasks:[],care_plans:[]}}},
    h:v=>String(v??'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('"','&quot;'),
    date:v=>v,careBadge:v=>`<span>${v}</span>`,careLabels:{clinician:'医生'},careFactStatus:()=>'',
    careButton:(action,label,id)=>`<button data-care="${action}" data-id="${id}">${label}</button>`,
    renderCareFacts:()=>'<div class="care-facts"></div>',renderCareProfile:()=>'<div class="care-columns"></div>',
    renderCareActions:()=>'',careTaskRow:()=>'<article></article>',renderCarePlans:()=>'',renderDialogue:()=>'<p>当前问题</p>',
    handleCare:async()=>{},openCareAction(){},openCarePlan(){},careDone:t=>['completed','cancelled'].includes(t.status),
    careText:()=>'',careSelect:()=>'',careValue:()=> '医生已核实此记录当前仍适用。',$:()=>null,
    careReload:async()=>{},api:async(url,body)=>{c.calls.push({url,body});},calls:[],
    careDialog:(title,html,action)=>{c.dialog={title,html,action};},
    loadPatient:async(id,page)=>{c.loaded=[id,page];c.state.view={patient:{id,revision:7},care:{mode:'assisted',tasks:[{id:'task-1',version:9,title:'待确认行动'}]}};},
  });
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../app/static/agent-workbench.js'),'utf8'),c);
  return c;
}

test('当前候选、缺口目的与医生确认冲突都显示，并转义模型文字',()=>{
  const c=fixture();
  c.state.view.care.agent_state.dialogue_conflicts=[{field:'history',confirmed:{quote:'原确认'},proposed:{quote:'新回答<script>'}}];
  c.state.view.dialogue={status:'active',decision_state:{phase:'focused',hypotheses:[{name:'候选<script>',rationale:'判断依据',supporting_fact_ids:['skin'],opposing_fact_ids:[]}],gaps:[{label:'病程',kind:'action',acquisition:'measurement',reason:'需要客观信息<script>'}]}};
  const html=c.renderDecisionContext();
  assert.match(html,/针对性核实/);assert.match(html,/现场检查或测量/);assert.match(html,/核实这项冲突/);
  assert.match(html,/&lt;script>/);assert.doesNotMatch(html,/<script>/);
});

test('首页重新确认先载入任务患者，再提交最新患者及任务版本',async()=>{
  const c=fixture();c.state.data.care.tasks=[{id:'task-1',encounter_id:'enc-target'}];
  await c.openTaskReconfirmation('task-1');await c.dialog.action();
  assert.deepEqual(c.loaded,['enc-target','tasks']);
  assert.equal(c.calls[0].body.expected_revision,7);assert.equal(c.calls[0].body.expected_version,9);
  assert.equal(c.calls[0].body.manual,false);
});

test('历史确认携带原接诊版本，不能无提示导入当前记录',async()=>{
  const c=fixture();
  c.state.view.care.agent_state.history=[{id:'medications',encounter_id:'enc-old',encounter_revision:3,label:'用药史',value:'历史记录<script>',previous_records:[]}];
  assert.match(c.renderHistoricalContext(),/核实并纳入本次/);
  assert.equal(c.calls.length,0);
  await c.handleAgentCare({dataset:{care:'history-import',id:'0'}});await c.dialog.action();
  assert.match(c.calls[0].url,/enc-current/);assert.equal(c.calls[0].body.source_revision,3);
  assert.equal(c.calls[0].body.source_encounter_id,'enc-old');
});

test('独立复核失败保留明确阻断原因，待复核安排不会伪装成已确认',()=>{
  const c=fixture();
  assert.match(c.renderIndependentReview({agent_review:{status:'unavailable',mode:'independent_model',error:'服务不可用',findings:[]},actions:[]}),/复核问题/);
  const html=c.renderTaskReviewNote({requires_review:true,schedule_review:true,status:'pending',id:'t'});
  assert.match(html,/重新确认/);assert.match(html,/待医生确认/);
});

test('新增资料终止问诊后显示交接，旧候选不作为当前判断呈现',()=>{
  const c=fixture();
  c.state.view.dialogue={status:'needs_review',decision_state:{phase:'focused',stale:true,hypotheses:[{name:'此前候选',rationale:'旧解释',supporting_fact_ids:[],opposing_fact_ids:[]}],gaps:[]}};
  assert.match(c.renderDecisionContext(),/整理并交给医生/);
  assert.match(c.renderDecisionContext(),/资料已变化，需重新判断/);
  delete c.state.view.dialogue;
  assert.match(c.renderDecisionContext(),/医生维护的患者记录/);
});

const {test} = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const source=readFileSync(path.join(__dirname,'../app/static/care-workbench.js'),'utf8');

function fixture() {
  const stored=new Map(), timers=new Map();let seq=0;
  const c=vm.createContext({
    state:{view:{patient:{id:'current-case',revision:2}},data:{encounters:[{id:'current-case',revision:2}],care:{drafts:[],tasks:[]}}},
    sessionStorage:{getItem:k=>stored.get(k),setItem:(k,v)=>stored.set(k,v)},
    document:{addEventListener(){},getElementById:()=>({addEventListener(){}})},
    setTimeout:fn=>{timers.set(++seq,fn);return seq;},clearTimeout:id=>timers.delete(id),
    $:()=>null,toast(){},h:v=>String(v ?? '').replaceAll('"','&quot;').replaceAll('<','&lt;'),date:v=>v,
    Date,Promise,URLSearchParams,loadPatient:async(id,page)=>{c.loaded=[id,page];},
    api:async(path,body)=>{c.calls.push({path,body});return {version:body.expected_version+1};},
    calls:[],
  });
  vm.runInContext(source,c);
  vm.runInContext(readFileSync(path.join(__dirname,'../app/static/agent-workbench.js'),'utf8'),c);
  c.stored=stored;c.timers=timers;
  c.fire=()=>{const values=[...timers.values()];timers.clear();values.forEach(fn=>fn());};
  c.flush=()=>vm.runInContext('Promise.all([...careDraftChains.values()])',c);
  return c;
}

test('首页结果复核打开任务所属患者，不能沿用其他患者上下文',async()=>{
  const c=fixture();
  const html=c.careTaskRow({id:'task-a',kind:'review',title:'核实结果',encounter_id:'result-case',result_fact_id:'result-a',status:'pending',owner:'医生'},true);
  assert.match(html,/data-care="open-facts" data-id="result-case"/);
  await c.handleCare({dataset:{care:'open-facts',id:'result-case'}});
  assert.deepEqual(c.loaded,['result-case','facts']);
});

test('随访反馈归入新接诊时跟随结果，已切换到其他患者时保持当前上下文',async()=>{
  for(const switched of [false,true]) {
    const c=fixture();let save;
    c.state.data.resources=[];
    c.state.data.care.tasks=[{id:'task-a',encounter_id:'current-case',kind:'followup',status:'pending',version:1,events:[]}];
    const values={ceStatus:{value:'completed'},ceNote:{value:'家属反馈已收集，等待医生核实'},ceDue:{value:''},ceContact:{value:''},ceUntil:{value:''},ceTransportConfirm:{checked:false},ceReceipt:{},ceTransport:{},ceSource:{value:'family'}};
    c.$=selector=>values[selector.slice(1)] || null;
    c.careDialog=(title,html,submit)=>{save=submit;};
    c.api=async()=>{if(switched) c.state.view.patient.id='another-case';return {encounter_id:'followup-case'};};
    c.careReload=async(page,owner)=>{c.reloaded=[page,owner];};
    c.openCareTaskEvent('task-a');await save();
    if(switched) {assert.equal(c.loaded,undefined);assert.equal(c.state.view.patient.id,'another-case');assert.deepEqual(c.reloaded,['tasks','current-case']);}
    else assert.deepEqual(c.loaded,['followup-case','tasks']);
  }
});

test('服务端旧版本草稿不会注入当前病历，当前版本可恢复',()=>{
  const c=fixture();
  c.state.data.care.drafts=[
    {id:'old',version:1,encounter_id:'current-case',base_revision:1,content:{text:'过期内容'}},
    {id:'valid',version:2,encounter_id:'current-case',base_revision:2,content:{text:'当前草稿'}},
  ];
  c.restoreServerDrafts();
  assert.equal(c.stored.has('old'),false);
  assert.equal(JSON.parse(c.stored.get('valid')).text,'当前草稿');
});

test('正式记录更新后，旧版本延迟草稿保留本地且不再发往服务端',async()=>{
  const c=fixture();c.queueCareDraft('old-revision',{text:'尚未提交的旧草稿'});
  c.state.view.patient.revision=3;c.fire();await c.flush();
  assert.equal(c.calls.length,0);
});

test('连续自动保存顺序提交并使用上一轮返回版本，切换患者不会串写',async()=>{
  const c=fixture();let release;
  c.api=async(path,body)=>{
    c.calls.push({path,body});
    if(c.calls.length===1) await new Promise(resolve=>{release=resolve;});
    return {version:body.expected_version+1};
  };
  const data={draft:{text:'第一轮'}};
  c.queueCareDraft('key',data);c.fire();
  await Promise.resolve();
  data.draft.text='第二轮';
  c.queueCareDraft('key',data);c.fire();
  c.state.view={patient:{id:'other-case',revision:9}};
  release();await c.flush();
  assert.deepEqual(c.calls.map(x=>x.body.expected_version),[0,1]);
  assert.deepEqual(c.calls.map(x=>x.body.encounter_id),['current-case','current-case']);
  assert.deepEqual(c.calls.map(x=>x.body.content.draft.text),['第一轮','第二轮']);
});

test('草稿发生版本冲突后保留本地输入并停止自动覆盖',async()=>{
  const c=fixture();
  c.stored.set('key',JSON.stringify({draft:{text:'医生正在填写的内容'}}));
  c.api=async()=>{c.calls.push(1);throw new Error('版本冲突');};
  c.queueCareDraft('key',{draft:{text:'当前输入'}});c.fire();await c.flush();
  c.queueCareDraft('key',{draft:{text:'更多输入'}});c.fire();await c.flush();
  assert.equal(c.calls.length,1);
  assert.match(c.stored.get('key'),/医生正在填写/);
  assert.match(c.state.careDraftMessage,/未保存/);
});

test('正式保存前取消尚未发送的草稿，避免清除后再次生成旧草稿',async()=>{
  const c=fixture();
  c.queueCareDraft('new-intake',{draft:{text:'已提交'}});
  await c.clearCareDraft('new-intake');
  c.fire();await c.flush();
  assert.equal(c.calls.length,0);
});

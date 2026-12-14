const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');
const read=name=>fs.readFileSync(path.join(__dirname,'../app/static',name),'utf8');

function fixture() {
  const stored=new Map(), elements=new Map(), listeners={};
  const c=vm.createContext({
    state:{data:{encounters:[],resources:[],care:{tasks:[],drafts:[]}},view:{patient:{id:'a',revision:2,dialogue_guard:{status:'reviewed'}},care:{facts:[],tasks:[],care_plans:[],agent_state:{history:[]}},dialogue:null}},
    document:{addEventListener:(key,fn)=>{listeners[key]=fn;},getElementById:()=>({addEventListener(){}})},
    sessionStorage:{getItem:k=>stored.get(k),setItem:(k,v)=>stored.set(k,v),removeItem:k=>stored.delete(k)},
    localStorage:{setItem(){},removeItem(){}},setTimeout,clearTimeout,
    $:s=>elements.get(s) || null,Date,Promise,
    h:v=>String(v??'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('"','&quot;'),date:v=>v,
    toast:msg=>c.messages.push(msg),messages:[],render:()=>{c.renders++;},renders:0,
    careReload:async()=>{},refreshData:async()=>{},closeDetail(){},currentPage:()=> 'workspace',
    careDraftTimers:new Map(),queueCareDraft:(key,content)=>c.queued.push({key,content}),queued:[],clearCareDraft:async key=>c.cleared.push(key),cleared:[],
  });
  vm.runInContext(read('workspace.js'),c);
  vm.runInContext(read('rounds.js'),c);
  c.stored=stored;c.elements=elements;
  return c;
}

test('危险信号优先于人工模式、旧建议和运行中状态',()=>{
  const c=fixture(), v=c.state.view;
  v.patient.dialogue_guard.status='red_flag';v.care.mode='manual';v.run={state:'running'};v.plan={stale:true,agent_review:{status:'passed'}};
  assert.equal(c.workspaceNext(v).kind,'critical');assert.equal(c.workspaceNext(v).action,'run');
  v.plan={disposition:'emergency',stale:false};assert.equal(c.workspaceNext(v).action,'referral');
});

test('旧建议即使此前独立复核通过也只能重新核实，不能显示当前通过',()=>{
  const c=fixture();c.state.view.plan={stale:true,agent_review:{status:'passed',findings:[]},actions:[]};
  assert.equal(c.workspaceNext(c.state.view).kind,'stale');
  vm.runInContext(read('agent-workbench.js'),c);
  const html=c.renderIndependentReview(c.state.view.plan);
  assert.match(html,/资料已变化/);assert.doesNotMatch(html,/已完成系统核对/);
});

test('有效问诊持续进行；规则或病历变化后转现场复核',()=>{
  const c=fixture(),v=c.state.view;
  v.dialogue={status:'active',base_revision:2};v.care.facts=[{id:'complaint',confirmed:false}];
  assert.equal(c.workspaceNext(v).kind,'interview');
  v.care.facts=[];v.dialogue.legacy_policy=true;
  assert.equal(c.workspaceNext(v).kind,'review-current');
});

test('问答提取与已确认事实并列时保留医生版本，未知仍是未知',()=>{
  const c=fixture(),v=c.state.view;
  v.care.facts=[{id:'course',value:'医生确认原文',confirmed:true,status:'known'}];
  v.dialogue={fields:{course:{label:'病程'},history:{label:'既往史'}},facts:{course:{quote:'模型新文字',status:'known'},history:{quote:'不清楚',status:'unknown'}}};
  const facts=c.workspaceFacts(v);
  assert.equal(facts.length,2);assert.equal(facts[0].value,'医生确认原文');assert.equal(facts[0].confirmed,true);
  assert.equal(facts[1].status,'unknown');assert.equal(facts[1].confirmed,false);
});

test('问诊交接后进入统一复核，不要求先把初始主诉单独确认一遍',()=>{
  const c=fixture(),v=c.state.view;
  v.dialogue={status:'needs_review',base_revision:2};v.care.facts=[{id:'complaint',confirmed:false}];
  assert.equal(c.workspaceNext(v).kind,'review');
  v.care.agent_state.dialogue_conflicts=[{field:'history'}];
  assert.equal(c.workspaceNext(v).kind,'fact');
  assert.equal(c.workspaceNext(v).id,'history');
});

test('页内草稿按患者、病历版本和任务版本隔离；不能提交过期表单',async()=>{
  const c=fixture(), intent={care:'task-event',id:'t'};c.state.view.care.tasks=[{id:'t',version:4}];
  const key=c.workspaceFormKey(intent,c.state.view);
  let submitted=0;
  c.state.workspaceForm={key,intent,owner:'a',revision:2,saving:false,submit:async()=>submitted++};
  c.state.view.care.tasks[0].version=5;
  assert.notEqual(c.workspaceFormKey(intent,c.state.view),key);await c.workspaceSubmitForm();assert.equal(submitted,0);
  c.state.view.patient.id='b';await c.workspaceSubmitForm();assert.equal(submitted,0);
  c.state.view.patient.id='a';c.state.view.patient.revision=3;
  assert.notEqual(c.workspaceFormKey(intent,c.state.view),key);
});

test('后台重绘前保留输入，恢复字段值和复选框状态',()=>{
  const c=fixture(), input={id:'note',name:'',value:'尚未提交的现场记录',type:'textarea'},check={id:'confirmed',name:'',value:'on',checked:true,type:'checkbox'};
  const node={dataset:{key:'draft-a'},querySelectorAll:()=>[input,check]};
  c.elements.set('#workspaceForm',node);
  c.state.workspaceForm={key:'draft-a',owner:'a',revision:2,values:[],saving:false};
  c.workspaceCaptureForm();input.value='';check.checked=false;c.workspaceRestoreForm();
  assert.equal(input.value,'尚未提交的现场记录');assert.equal(check.checked,true);assert.equal(c.queued.length,1);
  assert.match(c.stored.get('draft-a'),/尚未提交的现场记录/);
});

test('保存完成前切换患者或打开另一个表单，旧响应不能清空新编辑',async()=>{
  const c=fixture();let finish;
  const intent={care:'fact-edit',id:'history'},key=c.workspaceFormKey(intent,c.state.view);
  c.state.workspaceForm={key,intent,owner:'a',revision:2,saving:false,submit:()=>new Promise(resolve=>{finish=resolve;})};
  const request=c.workspaceSubmitForm();
  c.state.view.patient={id:'b',revision:1};
  const fresh={key:'draft-b',owner:'b'};c.state.workspaceForm=fresh;
  finish();await request;
  assert.equal(c.state.workspaceForm,fresh);assert.equal(c.state.view.patient.id,'b');assert.equal(c.renders,0);
  assert.deepEqual(c.cleared,[key]);
});

test('快速切换患者时较慢的旧请求不能覆盖新患者',async()=>{
  const c=fixture(), pending={};
  c.api=url=>new Promise(resolve=>{pending[url]=resolve;});c.restoreDraft=()=>{};c.canVisit=()=>true;c.navigate=page=>{c.lastPage=page;};c.busy=()=>false;
  c.elements.set('#historyDialog',{close(){}});
  const main=read('workbench.js');vm.runInContext(main.slice(main.indexOf('async function loadPatient('),main.indexOf('function loadScenario(')),c);
  const old=c.loadPatient('old'),fresh=c.loadPatient('new');
  pending['/encounters/new']({patient:{id:'new',revision:1}});await fresh;
  pending['/encounters/old']({patient:{id:'old',revision:1}});await old;
  assert.equal(c.state.view.patient.id,'new');assert.equal(c.lastPage,'workspace');
});

test('重新打开复核表单恢复文字说明，但要求重新选择风险与确认框',()=>{
  const c=fixture(),intent={care:'quick-review',id:''};c.state.workspaceIntent=intent;
  const key=c.workspaceFormKey(intent,c.state.view);
  c.stored.set(key,JSON.stringify({values:[{id:'cqNote',type:'textarea',value:'尚待完成的复核说明'},{id:'cqRisk-a',type:'select-one',value:'absent'},{id:'cqConfirm',type:'checkbox',checked:true}]}));
  c.elements.set('#actionDialog',{close(){}});c.elements.set('#dialogFields',{innerHTML:''});
  c.workspaceOpenForm('复核','',async()=>{},'保存');
  assert.equal(c.state.workspaceForm.values.length,1);
  assert.equal(c.state.workspaceForm.values[0].id,'cqNote');
});

test('复核响应返回时即使已切换患者，也只刷新原问诊所属记录',async()=>{
  const c=fixture();let finish;
  c.state.view.dialogue={id:'session-a',status:'ready',version:3};
  c.inputKey=()=> 'review-a';c.elements.set('#dialogueReviewConfirm',{checked:true});c.elements.set('#dialogueReviewNote',{value:'已复核'});
  c.document.querySelectorAll=()=>[];
  c.api=()=>new Promise(resolve=>{finish=resolve;});c.refreshDialogue=async id=>{c.refreshed=id;};
  const source=read('dialogue.js');vm.runInContext(source.slice(source.indexOf('async function submitDialogueReview()'),source.indexOf('async function handleDialogue(')),c);
  const pending=c.submitDialogueReview();c.state.view={patient:{id:'b',revision:8}};finish();
  assert.equal(await pending,'a');assert.equal(c.refreshed,'a');assert.equal(c.state.view.patient.id,'b');
});

test('生成建议的迟到响应不能写进后来选中的患者',async()=>{
  const c=fixture();let finish,started;
  const requested=new Promise(resolve=>{started=resolve;});
  c.busy=()=>false;c.dialogueBlocked=()=>false;c.savePatient=async()=>({id:'a',revision:2});
  c.api=()=>new Promise(resolve=>{finish=resolve;started();});c.navigate=()=>assert.fail('不应跳转其他患者');c.pollRun=()=>assert.fail('不应对其他患者启动轮询');
  const source=read('workbench.js');vm.runInContext(source.slice(source.indexOf('async function startRun('),source.indexOf('function pollRun()')),c);
  const pending=c.startRun();await requested;
  c.state.view={patient:{id:'b',revision:4}};finish({id:'run-a',state:'queued'});await pending;
  assert.equal(c.state.view.patient.id,'b');assert.equal(c.state.view.run,undefined);
});

test('未授权云端服务的诊所会在生成建议之前停止',async()=>{
  const c=fixture();
  c.state.data.desktop={profile:'clinic'};
  c.state.data.model_configured=false;
  c.api=()=>assert.fail('离线模式不应生成云端请求');
  const source=read('workbench.js');
  vm.runInContext(source.slice(source.indexOf('async function startRun('),source.indexOf('function pollRun()')),c);
  await assert.rejects(c.startRun(),/本机记录模式/);
});

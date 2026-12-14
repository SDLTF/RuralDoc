const assert = require("node:assert/strict");
const {test} = require("node:test");
const vm = require("node:vm");
const fs = require("node:fs");
const path = require("node:path");

function fixture() {
  const c = {
    state:{data:{encounters:[],care:{tasks:[],clinician:{name:"测试"}}}},
    document:{addEventListener(){},getElementById(){return {addEventListener(){}};}},
    window:{addEventListener(){}}, Date, h:String, date:String, unfinishedIntake:()=>null,
    agentFactLabel:k=>k
  };
  vm.createContext(c);
  for (const file of ["care-workbench","workspace","rounds"]) {
    vm.runInContext(fs.readFileSync(path.join(__dirname,`../app/static/${file}.js`),"utf8"),c);
  }
  return c;
}

test("open visits survive empty task filters, red flags lead, closed visits leave the queue",()=>{
  const c=fixture();
  c.state.data.encounters=["active","ready","red_flag","reviewed"].map((status,i)=>({
    id:String(i),created_at:"2026-12-01",dialogue_guard:{status},name_alias:"合成"+i,care_status:i===3?"completed":"active"
  }));
  const groups=c.workGroups();
  assert.deepEqual(Array.from(groups[1].visits,x=>x.id),["2","1","0"]);
  assert.equal(groups[0].visits.length,1);
  assert.match(c.renderWorkspaceHome(),/3 次接诊未结束，0 项任务/);
  assert.doesNotMatch(c.workspaceQueueRows(),/合成3/);
});

test("today includes overdue followups through local midnight, rejection is visible after visit closes",()=>{
  const c=fixture(), now=new Date(2026,11,14,11);
  c.state.data.care.tasks=[
    ...[13,14,15].map(day=>({kind:"followup",status:"pending",due_at:new Date(2026,11,day,16).toISOString()})),
    {kind:"review",rejected_task_id:"t",status:"pending"},
    {kind:"referral",status:"rejected"},
    {kind:"check",status:"waiting"}
  ];
  const groups=c.workGroups(now);
  assert.equal(groups[3].tasks.length,2);
  assert.equal(groups[0].tasks[0].rejected_task_id,"t");
  assert.equal(groups[2].tasks.length,1);
  assert.equal(groups[4].tasks.length,5);
});

test("local lookup isolates patient histories, flags conflicts and never promotes unknown facts",()=>{
  const c=fixture(), data=c.state.data;
  const patient={id:"now",patient_id:"P",created_at:"2026-12-14",needs:[],text:"本次主诉"};
  const view={patient,care:{facts:[{id:"x",label:"既往史",confirmed:true,status:"unknown",value:"未知"}],
    agent_state:{dialogue_conflicts:[{field:"x",confirmed:{quote:"原话甲"},proposed:{quote:"新回答乙"}}]}}};
  data.encounters=[1,2,3,4].map(n=>({...patient,id:String(n),text:"历史"+n,created_at:`2026-11-0${n}`}));
  data.encounters.push({...patient,id:"other",patient_id:"B",created_at:"2026-12-12",text:"其他患者"});
  data.care.tasks=[{patient_id:"B",title:"其他患者",status:"pending"}];
  const before=JSON.stringify({view,data});
  assert.match(c.recordAnswer("最近三次",view,data),/历史4[\s\S]*历史3[\s\S]*历史2/);
  assert.doesNotMatch(c.recordAnswer("最近三次",view,data),/其他患者|历史1/);
  const summary=c.recordAnswer("交接摘要",view,data);
  assert.match(summary,/原话甲.*新回答乙/);
  assert.match(summary,/医生已核实 · 暂无/);
  assert.doesNotMatch(summary,/其他患者/);
  assert.equal(JSON.stringify({view,data}),before);
});

test("clinic without a configured service defaults to manual intake",()=>{
  const c=fixture();
  c.state.data.desktop={profile:"clinic"};
  const form=c.intakeChoices({});
  assert.match(form,/value="manual" checked/);
  assert.match(form,/value="guided" +disabled/);
  assert.doesNotMatch(form,/value="quick" +disabled/);
});

test("home shows practice examples only in practice and a single primary action",()=>{
  const c=fixture(), data=c.state.data;
  data.scenarios=[{id:"tinea",name:"示例甲 · 模拟病例"}];
  data.desktop={profile:"practice"};
  const home=c.renderWorkspaceHome();
  assert.match(home,/data-example="tinea"/);
  assert.equal(home.match(/data-new-case/g).length,1);
  assert.doesNotMatch(home,/data-action="resume-intake"/);
  data.desktop.profile="clinic";
  const clinic=c.renderWorkspaceHome();
  assert.doesNotMatch(clinic,/data-example|示例甲|练习病例/);
  assert.match(clinic,/本机记录模式/);
  assert.match(clinic,/尚未核实/);
  data.desktop.origin_coord=[93,29];
  data.model_configured=true;
  assert.match(c.renderWorkspaceHome(),/已设置诊所起点[\s\S]*已启用诊所模型服务/);
});

test("a saved intake becomes the primary shortcut and each filter has its own empty state",()=>{
  const c=fixture();
  c.unfinishedIntake=()=>({id:"demo"});
  c.state.roundFilter="results";
  const home=c.renderWorkspaceHome();
  assert.match(home,/class="button primary" data-action="resume-intake"/);
  assert.match(home,/class="button secondary" data-new-case/);
  assert.match(home,/data-round="results" aria-pressed="true"/);
  assert.match(home,/暂无待回结果/);
  assert.doesNotMatch(c.renderWorkspaceHome(true),/class="round-filters"|class="home-aside"/);
});

function themeFixture(saved) {
  const c=fixture(), buttons=["dawn","lake","pine"].map(palette=>({
    dataset:{palette},setAttribute(key,value){this[key]=String(value);}
  }));
  c.document.documentElement={dataset:{}};
  c.document.querySelectorAll=selector=>selector==="[data-palette]"?buttons:[];
  c.localStorage={
    getItem:key=>key==="rounds-layout"?JSON.stringify(saved):null,
    setItem:(key,value)=>{assert.equal(key,"rounds-layout");saved=JSON.parse(value);}
  };
  return {c,buttons,read:()=>saved,theme:()=>c.document.documentElement.dataset.theme};
}

test("upgrades and unknown palette names fall back to dawn without changing saved widths",async()=>{
  for(const palette of [undefined,"removed"]){
    const {c,buttons,theme,read}=themeFixture({widths:{tasks:33},compact:true,palette});
    await c.loadLayout();
    assert.equal(theme(),"dawn");
    assert.equal(buttons[0]["aria-pressed"],"true");
    assert.equal(c.handleRounds(buttons[1]),true);
    assert.equal(theme(),"lake");
    assert.deepEqual(buttons.map(b=>b["aria-pressed"]),["false","true","false"]);
    assert.deepEqual(read(),{widths:{tasks:33},compact:true,palette:"lake"});
  }
});

test("desktop restores the local palette and changing color does not rebuild the work area",async()=>{
  const {c,buttons,theme}=themeFixture({});
  let saved={widths:{interview:42},palette:"pine",large:true};
  c.window.ruraldocDesktop={info:async()=>({layout:saved}),saveLayout:async prefs=>{saved=JSON.parse(JSON.stringify(prefs));}};
  c.render=()=>assert.fail("palette switch rendered the work area");
  await c.loadLayout();
  assert.equal(theme(),"pine");
  c.handleRounds(buttons[0]);
  assert.equal(theme(),"dawn");
  assert.deepEqual(saved,{widths:{interview:42},palette:"dawn",large:true});
});

test("palette text colors keep contrast on the corresponding backgrounds",()=>{
  const css=fs.readFileSync(path.join(__dirname,"../app/static/palette.css"),"utf8");
  const swatches={}, luminance=hex=>{
    const parts=hex.match(/../g).map(channel=>{
      const s=parseInt(channel,16)/255;
      return s<=0.04045?s/12.92:((s+0.055)/1.055)**2.4;
    });
    return parts[0]*0.2126+parts[1]*0.7152+parts[2]*0.0722;
  };
  const palettes=css.split(":root").slice(1);
  assert.equal(palettes.length,3);
  for(const block of palettes){
    for(const [,key,hex] of block.matchAll(/--([a-z-]+):#([0-9a-f]{6});/g)) swatches[key]=luminance(hex);
    swatches.white=1;
    const pairs=[["ink","canvas"],["muted","white"],["green","white"],["green","green-soft"],
      ["agent","white"],["agent-end","white"],["agent","agent-soft"],["aqua","aqua-soft"],
      ["blue","blue-soft"],["plum","plum-soft"],["rail-detail","rail-top-color"],["rail-detail","rail-base"],
      ["queue-ink","queue-action"]];
    for(const [fg,bg] of pairs){
      const [min,max]=[swatches[fg],swatches[bg]].sort((a,b)=>a-b);
      assert.ok((max+0.05)/(min+0.05)>=4.5,block.split("{")[0]+" "+fg+" / "+bg);
    }
  }
});

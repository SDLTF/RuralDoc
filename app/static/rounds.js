// Shared inline icon set. Only static, app-owned paths can be rendered here.
const rdPaths={
  home:"M3 4h7v7H3zM14 4h7v7h-7zM3 15h7v6H3zM14 15h7v6h-7z",
  visit:"M5 3H3v6a5 5 0 0010 0V3h-2M8 14v1a6 6 0 0012 0v-3m-2-2a2 2 0 104 0 2 2 0 10-4 0M5 2v2m6-2v2",
  people:"M3 21v-2a5 5 0 015-5h3a5 5 0 015 5v2M5 7a4 4 0 108 0 4 4 0 10-8 0M16 3a4 4 0 010 8m2 3a5 5 0 014 5v2",
  today:"M5 5h14q2 0 2 2v12q0 2-2 2H5q-2 0-2-2V7q0-2 2-2zM7 3v4m10-4v4M3 10h18M9 15l2 2 4-4",
  box:"M3 7l9-5 9 5v10l-9 5-9-5zM3 7l9 5 9-5m-9 5v10M7.5 4.5l9 5",
  display:"M3 6h4m4 0h10M3 18h10m4 0h4M7 4h4v4H7zM13 16h4v4h-4z",
  panel:"M4 4h16q2 0 2 2v12q0 2-2 2H4q-2 0-2-2V6q0-2 2-2zM9 4v16",
  type:"M3 6V4h13v2M9.5 4v16M6 20h7M15 11h7m-3.5 0v9",
  compact:"M3 9h18M3 15h18M12 2v4m-2-2 2 2 2-2m-2 18v-4m-2 2 2-2 2 2",
  reset:"M3 4v6h6M3.5 10a9 9 0 118 11 9 9 0 01-8-6",
  settings:"M10 2h4l.6 2.7 2 .9L19 4.3l2.3 3.5-1.8 2.1.1 2.4 2.2 1.6-1.6 4-2.8-.5-1.9 1.4L15 22h-5l-.6-2.9-2.1-1.3-2.6.6-2.3-4 2.2-2-.1-2.3L2.7 8l2.2-3.6 2.6 1.2 2-.9zM8.5 12a3.5 3.5 0 107 0 3.5 3.5 0 10-7 0",
  priority:"M10.3 4.4a2 2 0 013.4 0l8 14A1.8 1.8 0 0120 21H4a1.8 1.8 0 01-1.7-2.6zM12 10v4m0 3v.1",
  visits:"M9 5H6a2 2 0 00-2 2v13q0 2 2 2h12q2 0 2-2V7a2 2 0 00-2-2h-3M9 3h6v4H9zM8 12h8m-8 4h5",
  results:"M8 3h8m-6 0v7l-6 9q-1 2 2 2h12q3 0 2-2l-6-9V3M8 15h8",
  all:"M9 6h12M9 12h12M9 18h12M2 6l1 1 2-3M2 12l1 1 2-3M2 18l1 1 2-3",
  search:"M3 10a7 7 0 1014 0 7 7 0 10-14 0M15 15l6 6",
  arrow:"M4 12h16m-6-6 6 6-6 6",right:"M9 5l7 7-7 7",plus:"M5 12h14M12 5v14",
  clock:"M3 12a9 9 0 1018 0 9 9 0 10-18 0m9-5v5l3 2",
  person:"M4 21v-2a5 5 0 015-5h6a5 5 0 015 5v2M8 7a4 4 0 108 0 4 4 0 10-8 0",
  addPerson:"M3 21v-2a5 5 0 015-5h4a5 5 0 015 5v2M6 7a4 4 0 108 0 4 4 0 10-8 0M16 9h6m-3-3v6",
  guide:"M12 6Q7 3 2 5v14q5-2 10 1 5-3 10-1V5q-5-2-10 1v14",
  clinic:"M4 21V5q0-2 2-2h12q2 0 2 2v16M10 21v-5h4v5M9 9h6m-3-3v6M2 21h20",
  route:"M3 19a2 2 0 104 0 2 2 0 10-4 0m4 0h10a3.5 3.5 0 000-7H7a3.5 3.5 0 010-7h10m0 0a2 2 0 104 0 2 2 0 10-4 0",
  guided:"M5 4H19Q22 4 22 7V15Q22 18 19 18H10L4 22V18Q2 18 2 15V7Q2 4 5 4M7 9h10M7 13h6",
  quick:"M14 2L4 14h7l-1 8 10-13h-7z",
  manual:"M3 21l5-1 13-13-4-4L4 16zM14 6l4 4M12 21h9",
  spark:"M10 3C11 10 11 11 18 12C11 13 11 14 10 21C9 14 9 13 2 12C9 11 9 10 10 3ZM19 2v6m-3-3h6m-3 11v4m-2-2h4",
  check:"M5 12l4 4 10-10",
  pin:"M5 10a7 7 0 1114 0c0 5-7 12-7 12S5 15 5 10m5 0a2 2 0 104 0 2 2 0 10-4 0"
};
function rdIcon(name,size=19) {
  return `<svg class="rd-icon" aria-hidden="true" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="${rdPaths[name] || ""}"/></svg>`;
}
function initChrome(){
  document.querySelectorAll("[data-glyph]").forEach(el=>el.insertAdjacentHTML("afterbegin",rdIcon(el.dataset.glyph)));
  const menu=$(".view-picker");
  document.addEventListener("click",event=>{
    if (!menu.contains(event.target)) menu.open=false;
  });
  document.addEventListener("keydown",event=>{
    if (event.key==="Escape" && menu.open) {menu.open=false;menu.querySelector("summary").focus();}
  });
}

// Queue and dashboard share the same visit ordering. Tasks outlive the visit.
function localOnly() {
  return state.data.desktop?.profile==="clinic" && !state.data.model_configured;
}

function visitState(p) {
  const status=p.dialogue_guard?.status;
  if (p.care_status==="completed") return {rank:9,label:"已结束",resume:"tasks"};
  if (status==="red_flag" || p.urgency==="emergency") return {rank:0,label:"危险信号",resume:"workspace"};
  if (p.urgency==="urgent" || p.dialogue_guard?.reason==="clinical_assessment") return {rank:0,label:"尽快评估",resume:"workspace"};
  if (p.work_mode==="manual") return {rank:3,label:"人工处置",resume:"tasks"};
  if (status==="needs_review") return {rank:1,label:"待接管",resume:"workspace"};
  if (status==="ready") return {rank:2,label:"待复核",resume:"review"};
  if (status==="active") return {rank:3,label:p.intake_mode==="quick"?"现场复核":"问诊中",resume:"interview"};
  if (status==="reviewed") return {rank:4,label:"已复核",resume:"workspace"};
  return {rank:5,label:"已建档",resume:"workspace"};
}

function activeVisits() {
  return (state.data.encounters || []).filter(p=>p.care_status!=="completed")
    .sort((a,b)=>visitState(a).rank-visitState(b).rank || b.created_at.localeCompare(a.created_at));
}

function workGroups(now=new Date()) {
  const end=new Date(now);
  end.setHours(24,0,0,0);
  const visits=activeVisits(), tasks=careOrder(careOpen());
  const urgent=visits.filter(p=>visitState(p).rank===0);
  const priority=tasks.filter(t=>t.rejected_task_id || t.requires_review || t.result_fact_id ||
    t.status==="accepted" && t.valid_until && Date.parse(t.valid_until)<=now.getTime() ||
    t.due_at && Date.parse(t.due_at)<=now.getTime());
  priority.sort((a,b)=>Number(!!b.rejected_task_id)-Number(!!a.rejected_task_id));
  return [
    {key:"priority",label:"优先处理",visits:urgent,tasks:priority},
    {key:"visits",label:"未完成接诊",visits,tasks:[]},
    {key:"results",label:"等待结果",visits:[],tasks:tasks.filter(t=>t.kind==="check" || t.status==="waiting" || t.status==="contacted" || t.result_fact_id)},
    {key:"today",label:"今日随访",visits:[],tasks:tasks.filter(t=>t.kind==="followup" && t.due_at && Date.parse(t.due_at)<end.getTime())},
    {key:"all",label:"全部待办",visits:[],tasks}
  ];
}

function visitRow(p) {
  const info=visitState(p);
  return `<button class="visit-row ${info.rank===0?"urgent":""}" data-patient="${h(p.id)}" data-resume="${info.resume}">
    <span class="person-emblem">${rdIcon("person")}</span>
    <span><strong>${h(p.name_alias)}</strong><small>${h(p.sex)} · ${h(p.age)} 岁</small></span>
    <span class="visit-text">${h(p.text)}</span><time>${date(p.created_at)}</time>
    <b>${info.label} ${rdIcon("right",15)}</b></button>`;
}

function homeAside(clinic) {
  const {desktop,care,scenarios=[]}=state.data;
  const samples=[
    ["tinea","route","练习检查与转诊协调"],
    ["eczema","visit","练习本地处置与随访"],
    ["incomplete","guided","练习补充问诊"]
  ];
  const examples=samples.map(([id,icon,description])=>{
    const example=scenarios.find(s=>s.id===id);
    return example?[icon,example.name.split(" · ")[0],description,`data-example="${h(example.id)}"`]:null;
  }).filter(Boolean);
  const rows=clinic ? [
    ["person","本机记录人",care.clinician.name,'data-care="actor"'],
    ["box","诊所资源","核对药品、检查和设备",'data-route="resources"'],
    ["pin","转诊起点",desktop?.origin_coord?"已设置诊所起点":"尚未核实",'data-detail="settings"']
  ]:examples;
  return `<aside class="home-aside"><div class="section-line"><h2>${rdIcon(clinic?"clinic":"guide",21)}${clinic?"诊所信息":"练习病例"}</h2>
    <button class="text-button" data-detail="${clinic?"settings":"examples"}">${clinic?"设置":"查看全部"}${rdIcon("right",14)}</button></div>
    ${rows.map(([icon,name,sub,attr])=>`<button class="home-shortcut" ${attr}>
      <span class="case-icon">${rdIcon(icon,21)}</span><span><strong>${h(name)}</strong><small>${h(sub)}</small></span>
      ${rdIcon("right",16)}</button>`).join("")}
    <p class="aside-note">${rdIcon(clinic?"display":"guide",16)}${clinic?localOnly()?"本机记录模式 · 云端问诊未启用":"已启用诊所模型服务":"仅供练习，使用合成病例和本地回放。"}</p>
  </aside>`;
}

function emptyQueue(message,icon="visits") {
  return `<div class="empty-queue"><span>${rdIcon(icon,40)}<b>${rdIcon("check",16)}</b></span><h3>${h(message)}</h3></div>`;
}

function renderWorkspaceHome(ongoing=false) {
  const groups=workGroups(), count=g=>g.visits.length+g.tasks.length;
  const selected=ongoing?"all":state.roundFilter;
  const current=groups.find(g=>g.key===selected) || groups.find(count) || groups[0];
  const draft=unfinishedIntake(), clinic=state.data.desktop?.profile==="clinic";
  const empty=!groups.some(count);
  const tasks=ongoing?current.tasks.filter(t=>!state.careFilter || state.careFilter==="all" ||
    (state.careFilter==="overdue"?careDue(t):t.kind===state.careFilter)):current.tasks;
  const status=empty?"当前没有未完成接诊或待跟进任务。":`${groups[1].visits.length} 次接诊未结束，${groups[4].tasks.length} 项任务待跟进。`;
  const today=new Date().toLocaleDateString("zh-CN",{month:"long",day:"numeric",weekday:"long"}).replace("星期","　星期");
  const noItems={priority:"暂无优先事项",visits:"暂无未完成的接诊",results:"暂无待回结果",today:"今日暂无待随访患者",all:"暂无待办事项"};
  const emptyMessage=ongoing?"当前筛选下没有待办":empty&&!selected?"暂无待办事项":noItems[current.key];
  const emptyTip=ongoing?"检查结果、转诊进展和随访安排会显示在这里。":empty?"新建接诊后，需要跟进的事项会显示在这里。":"可以切换上方分类查看其他工作。";
  const create=draft?'<button class="button primary" data-action="resume-intake">继续接诊草稿'+rdIcon("arrow",17)+'</button><button class="button secondary" data-new-case>新建接诊</button>':
    '<button class="button primary" data-new-case>'+rdIcon("plus",19)+'新建接诊</button>';
  return `<section class="workspace-home daily ${ongoing?"continuity":""}">
    <div class="day-banner">
      <div class="day-meta">${rdIcon("today",16)}${h(today)}<i></i><button data-care="actor" title="设置本机记录人">${h(state.data.care.clinician.name)}${rdIcon("manual",13)}</button></div>
      <h1 id="screenHeading" tabindex="-1">${ongoing?"持续照护":"今日工作台"}</h1>
      <div class="day-actions">${create}<p>${h(status)}</p></div>
    </div>
    ${ongoing?"":`<div class="round-filters" aria-label="筛选工作">${groups.map(g=>`<button class="${g.key==="priority" && count(g)?"urgent":""}" data-round="${g.key}" aria-pressed="${g===current}">
          <span class="metric-symbol">${rdIcon(g.key,21)}</span><span>${g.label}</span><strong>${count(g)}</strong></button>`).join("")}</div>`}
    <div class="day-body">
      <section class="record-sheet inbox">
        <div class="section-line"><h2>${rdIcon(ongoing?"all":current.key,21)}${ongoing?"照护任务":current.label}</h2>
          ${ongoing?`<select id="careFilter" aria-label="筛选任务">${careOpt({all:"全部任务",overdue:"已到跟进时间",check:"检查",treatment:"处置",review:"复核",referral:"转诊",followup:"随访"},state.careFilter || "all")}</select>`:
            `<button class="text-button" data-route="records">全部接诊记录${rdIcon("right",14)}</button>`}</div>
        ${current.visits.map(visitRow).join("")}${tasks.map(t=>careTaskRow(t,true)).join("")}
        ${current.visits.length+tasks.length?"":`<div class="no-items">${emptyQueue(emptyMessage,"visits")}<p>${emptyTip}</p></div>`}
      </section>
      ${ongoing?"":homeAside(clinic)}
    </div></section>`;
}

function intakeSubmitLabel(mode) {
  return mode==="manual"?"保存并手动记录":mode==="quick"?"保存并现场复核":"保存并开始问诊";
}

function intakeChoices(p) {
  const modes=[["guided","引导问诊","按回答逐步追问"],["quick","快速接诊","直接逐项核实风险"],["manual","手动记录","由医生安排后续"]];
  const selected=localOnly() && !["manual","quick"].includes(p.intake_mode)?"manual":p.intake_mode || "guided";
  return `<div class="label">接诊方式</div><div class="intake-options" role="radiogroup" aria-label="接诊方式">${modes.map(([key,label,detail])=>`<label>
    <input type="radio" name="intake_mode" value="${key}" ${key===selected?"checked":""} ${key==="guided"&&localOnly()?"disabled":""}>
    ${rdIcon(key,20)}<span>${label}<small>${detail}</small></span></label>`).join("")}</div>
    ${localOnly()?'<p class="hint">当前未启用云端模型。可做现场复核和手动记录，或前往诊所设置密钥与授权。</p>':""}`;
}

function reviewSummary(view) {
  const r=view.plan?.agent_review;
  const result={reviewed:"复核已完成",blocked:"有阻断项",unavailable:"复核未完成"};
  const method=r?.mode==="rules"?"本地规则":r?.separate_model?"另用复核模型":"同模型另一次调用";
  return !r?"尚无方案复核记录":`${view.plan.stale?"历史结果 · ":""}${method}${r.model?" "+r.model:""} · ${result[r.status] || "待核实"}`;
}

function recordAnswer(query,view,data) {
  const p=view.patient, s=view.care.agent_state || {}, facts=workspaceFacts(view);
  const questions=(s.gaps || []).map(g=>g.label+(g.reason?" · "+g.reason:""));
  const changes=(s.dialogue_conflicts || []).map(c=>`${agentFactLabel(c.field)} · 原记录「${c.confirmed.quote}」 新回答「${c.proposed.quote}」`);
  const allTasks=(data.care.tasks || []).filter(t=>t.patient_id===p.patient_id && !careDone(t));
  const taskText=t=>`${t.title} · ${careLabels[t.status] || "待跟进"} · ${t.owner || "未指派"} · ${t.due_at?date(t.due_at):"未排期"}`;
  const unresolved=facts.filter(f=>!f.confirmed || ["unknown","conflicting"].includes(f.status)).map(f=>f.label+" · "+careFactStatus(f));
  const confirmed=facts.filter(f=>f.confirmed && !["unknown","conflicting"].includes(f.status)).map(f=>f.label+" · "+f.value);
  const lines=(items,fallback)=>items.length?items.join("\n"):fallback;
  if (/交接|交班|摘要/.test(query)) return [
    `${p.name_alias} · ${p.sex} · ${p.age} 岁 · ${visitState(p).label}`,`本次主诉（录入） · ${p.text}`,
    `医生已核实 · ${confirmed.join("，") || "暂无"}`,`待核实 · ${[...unresolved,...questions,...changes].join("，") || "暂无已列出的项目"}`,
    `方案 · ${reviewSummary(view)}`,`此患者待办\n${lines(allTasks.map(taskText),"未记录待办")}`].join("\n");
  if (/历史|历次|三次|3次|前几次|上次|复诊/.test(query)) {
    const visits=data.encounters.filter(x=>x.patient_id===p.patient_id && x.id!==p.id && x.created_at<p.created_at)
      .sort((a,b)=>b.created_at.localeCompare(a.created_at)).slice(0,3);
    return lines(visits.map(x=>`${date(x.created_at)} · 既往录入\n${x.text}`),"本机没有本次接诊之前的就诊记录。");
  }
  if (/冲突|矛盾/.test(query)) return lines([...changes,...facts.filter(f=>f.status==="conflicting").map(f=>`${f.label} · ${f.value}`)],"当前没有标记为冲突的记录。");
  if (/变化|改变|失效|重算|依据|为什么/.test(query)) {
    const plan=view.plan;
    const last=view.dialogue?.messages?.filter(m=>m.role==="assistant").at(-1);
    return lines([plan?.stale?plan.stale_reason || "既有方案需重新核实":null,plan?.change_note,last?.purpose,
      ...(plan?.agent_review?.findings || []).map(x=>x.message),...changes].filter(Boolean),"未记录具体变化原因，可查阅下方的判断依据和操作记录。");
  }
  if (/资源|缺货|设备|库存/.test(query)) {
    const names={available:"已登记可用",unavailable:"不可用",unknown:"待核实"};
    return lines(p.needs.map(id=>{
      const item=data.resources.find(x=>x.id===id);
      const current=item && Date.parse(item.expires_at)>Date.now();
      return `${item?.name || id} · ${current && item.quantity>0?names[item.status] || "待核实":current && item.status!=="unknown"?"不可用":"待重新核实"}`;
    }),"尚未确认服务需求，无法判断资源缺口。");
  }
  if (/随访|待办|转诊|跟进|任务/.test(query)) return lines(allTasks.filter(t=>/随访/.test(query)?t.kind==="followup":/转诊/.test(query)?t.kind==="referral" || t.rejected_task_id:true).map(taskText),"没有匹配的未完成任务。");
  if (/检查|结果|报告/.test(query)) return lines(allTasks.filter(t=>t.kind==="check" || t.result_fact_id).map(taskText),"未找到待完成检查或待复核结果。");
  if (/缺|核实|追问|未知/.test(query)) return lines([...changes,...questions,...unresolved],"暂无已记录的待核实项，风险仍需医生判断。");
  if (/掌握|已知|确认/.test(query)) return lines(confirmed,"尚无医生已确认且明确的事实。");
  return "本地查询支持病历、历史、冲突、检查、资源、随访和交接摘要。请换个问法或点选上方问题。";
}

function renderCaseDesk(view) {
  const facts=workspaceFacts(view), s=view.care.agent_state || {};
  const known=facts.filter(f=>f.confirmed && !["unknown","conflicting"].includes(f.status));
  const questions=["还缺什么","最近三次","记录冲突","待查结果","资源缺口","待办随访","为什么变化","交接摘要"];
  const next=s.gaps?.[0], guard=view.patient.dialogue_guard?.status;
  return `<section class="case-desk"><strong>病历核对</strong>
    <p>医生已确认 ${known.length} 项 · 待核实或未知 ${facts.length-known.length} 项</p>
    ${next && !["red_flag","reviewed"].includes(guard) && view.care.mode!=="manual" && view.care.status!=="completed"?`<p>${h(next.label)} · ${h(next.reason || "需进一步核实")}</p>`:""}
    ${view.plan?`<p>${h(reviewSummary(view))}</p>`:""}
    <details><summary>问病历 · 本机查询</summary><p class="hint">只读本机记录，不调用模型。请核实后再交接。</p>
    <div class="case-shortcuts">${questions.map(q=>`<button type="button" data-ask="${q}">${q}</button>`).join("")}</div>
    <form id="caseQuery"><input id="caseQuestion" maxlength="160" aria-label="查询本机病历" placeholder="还有哪些待办？"><button class="text-button" type="submit">查询</button></form>
    <div id="caseAnswer" role="status"></div></details></section>`;
}

let layoutPrefs={widths:{}};
const paletteNames=["dawn","lake","pine"];
function applyPalette() {
  const palette=paletteNames.includes(layoutPrefs.palette)?layoutPrefs.palette:"dawn";
  document.documentElement.dataset.theme=palette;
  document.querySelectorAll("[data-palette]").forEach(button=>{
    button.setAttribute("aria-pressed",button.dataset.palette===palette);
  });
}
const phaseWidths={interview:39,plan:35,tasks:28};
async function loadLayout() {
  try {
    const saved=window.ruraldocDesktop?(await window.ruraldocDesktop.info()).layout:JSON.parse(localStorage.getItem("rounds-layout"));
    if (saved?.widths) layoutPrefs=saved;
  } catch {  }
  applyPalette();
}
function saveLayout() {
  if (window.ruraldocDesktop) window.ruraldocDesktop.saveLayout(layoutPrefs).catch(()=>toast("未能保存布局",true));
  else try {localStorage.setItem("rounds-layout",JSON.stringify(layoutPrefs));} catch {}
}
function layoutPhase() {
  return ["tasks","careplan","profile"].includes(currentPage())?"tasks":state.view?.plan || ["review","plan"].includes(currentPage())?"plan":"interview";
}
function applyLayout() {
  const phase=layoutPhase(), width=layoutPrefs.widths[phase] || (!state.view?32:phaseWidths[phase]);
  document.body.style.setProperty("--assistant-width",width+"%");
  $("#splitter")?.setAttribute("aria-valuenow",Math.round(width));
  for (const key of ["collapsed","large","compact"]) {
    document.body.classList.toggle("layout-"+key,!!layoutPrefs[key]);
    document.querySelectorAll(`[data-layout="${key}"]`).forEach(b=>b.setAttribute("aria-pressed",!!layoutPrefs[key]));
  }
  $("#spaceName").textContent=state.data.desktop?.profile==="clinic"?state.data.desktop.clinic_name+(localOnly()?" · 离线记录":" · 诊所"):"练习空间";
  $("#queueToggle span").textContent=layoutPrefs.collapsed?"展开队列":"收起队列";
}
function queryRecord(q) {
  $("#caseQuestion").value=q;
  $("#caseAnswer").textContent=recordAnswer(q,state.view,state.data);
}
function handleRounds(button) {
  const {round,ask,layout,palette}=button.dataset;
  if (paletteNames.includes(palette)) {
    layoutPrefs.palette=palette;
    applyPalette();
    saveLayout();
    return true;
  }
  if (round) { state.roundFilter=round; render(); return true; }
  if (ask) { queryRecord(ask); return true; }
  if (layout) {
    if (layout==="reset") layoutPrefs={widths:{},palette:layoutPrefs.palette};
    else layoutPrefs[layout]=!layoutPrefs[layout];
    applyLayout(); saveLayout(); state.map?.invalidateSize(); return true;
  }
  if (button.hasAttribute("data-current")) {
    if (state.view) navigate("workspace");
    else if (unfinishedIntake()) resumeIntake();
    else newIntake();
    return true;
  }
  if (button.dataset.route==="home") state.roundFilter=null;
  return false;
}
function resizeAssistant(value) {
  layoutPrefs.widths[layoutPhase()]=Math.min(55,Math.max(24,value));
  applyLayout();
}
document.addEventListener("submit",event=>{
  if (event.target.id!=="caseQuery") return;
  event.preventDefault();queryRecord($("#caseQuestion").value.trim());
});
document.addEventListener("pointerdown",event=>{
  const bar=event.target.closest("#splitter");
  if (!bar) return;
  const bounds=bar.parentElement.getBoundingClientRect();
  bar.setPointerCapture(event.pointerId);
  bar.onpointermove=e=>resizeAssistant((bounds.right-e.clientX)/bounds.width*100);
  bar.onlostpointercapture=()=>{bar.onpointermove=null;saveLayout();};
});
document.addEventListener("keydown",event=>{
  if (event.target.id!=="splitter" || !["ArrowRight","ArrowLeft"].includes(event.key)) return;
  event.preventDefault();
  resizeAssistant(Number(event.target.getAttribute("aria-valuenow"))+(event.key==="ArrowLeft"?2:-2));
  saveLayout();
});

function openStockReview() {
  const resources=state.data.resources;
  const rows=resources.map((r,i)=>`<div class="stock-line" data-stock="${i}">
    <label><input type="checkbox" class="stock-checked">${h(r.name)} / ${h(r.unit)}</label>
    <select aria-label="${h(r.name)}状态">${options(["available","unavailable","unknown"],r.status)}</select>
    <input type="number" min="0" max="100000" value="${r.quantity}" aria-label="${h(r.name)}数量"></div>`).join("");
  careDialog("批量核对诊所资源",`<p>逐项核实并勾选，只更新勾选的项目。未勾选的变更不会保存。</p>${rows}`,async()=>{
    const checks=[...document.querySelectorAll("[data-stock]")].filter(row=>row.querySelector(".stock-checked").checked).map(row=>{
      const r=resources[Number(row.dataset.stock)];
      return {id:r.id,expected_version:r.version,status:row.querySelector("select").value,quantity:row.querySelector("input[type=number]").valueAsNumber};
    });
    if (!checks.length) throw new Error("请先选择已核对的项目。");
    await api("/resources/batch-check",{checks});
    if (state.view) state.view=await api("/encounters/"+state.view.patient.id);
    await refreshData(); render();
  },"保存勾选的资源");
}

// Offline visual regression fixture. Launch with desktop/node_modules/electron/dist/electron.exe desktop/tests/visual-smoke.cjs
const {app,BrowserWindow,ipcMain}=require("electron");
const fs=require("node:fs");
const path=require("node:path");
const crypto=require("node:crypto");
const {spawn}=require("node:child_process");
const {once}=require("node:events");
const {setTimeout:wait}=require("node:timers/promises");
const root=path.resolve(__dirname,"../..");
const output=path.join(root,"var","visual-review");
fs.mkdirSync(output,{recursive:true});
const profile=fs.mkdtempSync(path.join(output,"sample-"));
app.setPath("userData",path.join(profile,"client"));
app.commandLine.appendSwitch("force-device-scale-factor","1");
app.disableHardwareAcceleration();
let child, win, url;
const token=crypto.randomBytes(32).toString("hex");
const log=(...args)=>fs.appendFileSync(path.join(output,"result.log"),args.join(" ")+"\n");
const check=async expression=>win.webContents.executeJavaScript(expression);
const ready=async expr=>{
  for(let i=0;i<100;i++){try{if(await check('Boolean('+expr+')'))return;}catch{}await wait(75);}
  throw Error(`Missing ${expr}: `+await check("document.body.innerText.slice(0,240)"));
};
async function shot(name,width=1366,height=808){
  win.setContentSize(width,height);
  await wait(200);
  const picture=await win.webContents.capturePage();
  fs.writeFileSync(path.join(output,name+".png"),picture.toPNG());
  if (name.startsWith("intake") && await check("document.querySelector('#patientForm [type=submit]').getBoundingClientRect().bottom>innerHeight")) throw Error(`Submit below fold at ${name}`);
  const spills=await check(`Array.from(document.querySelectorAll("main,.workspace-grid,.record-sheet,.app-header,.day-body,.round-filters,.assistant-heading,.intake-options,.workspace-queue,.section-line,.workspace-tabs,.workspace-patient-head,.workspace-content,.view-picker,.header-tools,button")).filter(el=>el.clientWidth && el.scrollWidth>el.clientWidth+2 && !el.closest(".visit-text")).map(x=>[x.className,x.scrollWidth-x.clientWidth])`);
  log(name, JSON.stringify(spills));
  if(spills.length) throw Error(`Overflow at ${name}`);
}
async function run(){
  fs.writeFileSync(path.join(output,"result.log"),"");
  const packaged=process.argv.includes("--packaged-service");
  const dist=path.join(root,"releases","windows",require("../package.json").version,"win-unpacked","resources","backend");
  child=spawn(packaged?path.join(dist,"RuralDocService.exe"):path.join(root,".venv-desktop","Scripts","python.exe"),
    packaged?[]:[path.join(root,"desktop","service.py")],
    {cwd:root,windowsHide:true,env:{...process.env,RURALDOC_DATA_DIR:profile,RURALDOC_PROFILE:"practice",
      DEEPSEEK_API_KEY:"",RURALDOC_DESKTOP_TOKEN:token,PYTHONUTF8:"1"}});
  child.stderr.on("data",s=>log(s.toString().slice(0,300)));
  const [line]=await once(child.stdout,"data");
  url="http://127.0.0.1:"+JSON.parse(line.toString()).port;
  let layout;
  ipcMain.handle("desktop:info",()=>({profile:"practice",layout}));
  ipcMain.handle("desktop:layout",(_,values)=>{layout=values;});
  win=new BrowserWindow({show:false,width:1366,height:808,frame:false,
    webPreferences:{offscreen:true,backgroundThrottling:false,preload:path.join(root,"desktop","preload.cjs"),sandbox:true,contextIsolation:true}});
  win.webContents.session.webRequest.onBeforeSendHeaders((r,cb)=>{
    if(new URL(r.url).origin!==url)return cb({cancel:true});
    r.requestHeaders["x-ruraldoc-token"]=token;cb({requestHeaders:r.requestHeaders});
  });
  win.webContents.on("console-message",(_,d)=>{if(d.level==="error")log(d.message)});
  for(let i=0;i<80;i++){
    try{if((await fetch(url+"/desktop/status",{headers:{"x-ruraldoc-token":token}})).ok)break;}catch{}
    await wait(120);
  }
  await win.loadURL(url+"/desktop");
  await ready("!document.querySelector('#firstRun').hidden");
  await shot("welcome");
  await check("document.querySelector('#configure').click()");
  await shot("setup",1050,690);
  await check("document.querySelector('#backToStart').click()");
  win.setContentSize(1366,808);
  await check(`document.querySelector('#tryAck').click();document.querySelector('#tryFirst').click()`);
  await ready("document.querySelector('.day-banner')");
  async function palette(name){
    await check(`document.querySelector('.view-picker').open=true;document.querySelector('[data-palette="${name}"]').click();document.querySelector('.view-picker').open=false`);
    await ready(`document.documentElement.dataset.theme==='${name}' && document.querySelector('[data-palette="${name}"]').getAttribute('aria-pressed')==='true'`);
  }
  await shot("home");
  await check("document.querySelector('.view-picker summary').click()");
  await shot("palette");
  await palette("lake");
  await shot("home-lake");
  if(layout?.palette!=="lake") throw Error("Theme preference was not saved");
  await win.loadURL(url+"/workbench");
  await ready("document.querySelector('.day-banner') && document.documentElement.dataset.theme==='lake'");
  await palette("pine");
  await shot("home-pine");
  await palette("dawn");
  await shot("home-small",1050,690);
  await check(`document.querySelector('[data-example="tinea"]').click()`);
  await ready("document.querySelector('#patientForm')");
  await shot("intake");
  await check("window.initialForm=document.querySelector('#patientForm');window.originalText=document.querySelector('#patientText').value");
  for(const theme of ["lake","pine"]){
    await palette(theme);
    await shot("intake-"+theme);
    if(!await check("window.initialForm===document.querySelector('#patientForm') && window.originalText===document.querySelector('#patientText').value"))throw Error("Draft changed during palette switch");
  }
  await check("document.querySelector('[data-layout=reset]').click()");
  await wait(150);
  if(layout?.palette!=="pine") throw Error("Layout reset cleared the theme");
  await palette("dawn");
  await shot("intake-small",1050,690);
  await check(`document.querySelector('[data-layout="large"]').click()`);
  await shot("large",1120,720);
  await check(`document.querySelector('[data-layout="reset"]').click();document.querySelector('[value="quick"]').click();document.querySelector('#patientForm').requestSubmit()`);
  await ready("document.querySelector('#cqNote')");
  await shot("quick");
  await check(`document.querySelector('[data-route="home"]').click()`);
  await ready("document.querySelector('.visit-row')");
  await shot("queue");
  await shot("wide",1440,920);
  await check(`document.querySelector('[data-example="eczema"]').click();document.querySelector('#patientForm').requestSubmit()`);
  await ready("document.querySelector('.interview-card')");
  await shot("interview");
  for (const theme of ["lake","pine"]){
    await palette(theme);
    await shot("interview-"+theme);
  }
  await palette("dawn");
  await shot("interview-small",1090,690);
  // Choose three distinct states in this synthetic case, leave the form unsubmitted.
  const riskStyles=`Array.from(document.querySelectorAll('.risk-option input:checked+span'),el=>{
    const s=getComputedStyle(el);return [s.color,s.backgroundColor,s.borderColor].join("/");
  })`;
  await check(`['present','absent','unknown'].forEach((v,i)=>document.querySelectorAll('.risk-choice-row')[i].querySelector('[value='+v+']').click())`);
  await wait(220);
  const colors=await check(riskStyles);
  if(new Set(colors).size!==3)throw Error("Risk options lack distinct styling");
  for(const theme of ["lake","pine","dawn"]){
    await palette(theme);
    await wait(210);
    if(JSON.stringify(await check(riskStyles))!==JSON.stringify(colors))throw Error("Theme changed risk answer styles or selections");
  }
  await check(`document.querySelector('[data-route="profiles"]').click()`);
  await shot("profiles");
  await check(`document.querySelector('[data-route="resources"]').click()`);
  await shot("resources");
  log("passed");
}
app.whenReady().then(async()=>{
  let code=0;
  try{await run();}catch(e){code=1;log(String(e.stack));}
  finally{
    if(child && child.exitCode===null){child.stdin.end();await Promise.race([once(child,"exit"),wait(5000)]);}
    win?.destroy();app.exit(code);
  }
});

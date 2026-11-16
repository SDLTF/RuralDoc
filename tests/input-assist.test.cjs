const {test} = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const source = readFileSync(path.join(__dirname, '../app/static/input-assist.js'), 'utf8');
const dialogueSource = readFileSync(path.join(__dirname, '../app/static/dialogue.js'), 'utf8');

function fixture() {
  const storage = new Map();
  const session = {id:'dialog-a',version:1,base_revision:2,status:'active',current_field:'course',messages:[{id:'question-a',role:'assistant',text:'什么时候开始，最近有什么变化？'}]};
  const c = vm.createContext({
    state:{view:{patient:{id:'case-a'},dialogue:session}}, Date,
    document:{addEventListener() {}},
    sessionStorage:{getItem:k=>storage.get(k),setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)},
    $:()=>({innerHTML:''}), h:value=>String(value ?? ''),
  });
  vm.runInContext(source,c);
  return c;
}

test('点选回答只生成待提交草稿，互斥选项替换并保留补充原话', () => {
  const c=fixture();
  c.replyDraft().text='下午更明显';
  const choose=index=>c.chooseReply({dataset:{answerGroup:'onset',answerIndex:index},hasAttribute:()=>false});
  choose(0);
  assert.equal(c.composeReply(),'今天开始；下午更明显');
  choose(1);
  assert.equal(c.composeReply(),'大约3天前开始；下午更明显');
  assert.equal(c.state.view.dialogue.messages.length,1);
  assert.equal(c.state.view.dialogue.version,1);
});

test('同一问题的未提交输入可恢复，不会串到下一问题或其他患者', () => {
  const c=fixture();
  const key=c.inputKey('reply');
  c.writeInputDraft(key,{text:'还没写完',choices:{},safety:{}});
  assert.equal(c.replyDraft().text,'还没写完');
  c.state.replyKey=null;
  assert.equal(c.replyDraft().text,'还没写完');
  c.state.view.dialogue.messages.push({id:'question-b',role:'assistant',text:'还有其他不适吗？'});
  assert.equal(c.replyDraft().text,'');
  c.state.view.patient.id='case-b';
  assert.equal(c.replyDraft().text,'');
});

test('复核草稿绑定版本，超过三十分钟的输入不恢复风险结论', () => {
  const c=fixture();
  const key=c.inputKey('review');
  c.writeInputDraft(key,{note:'人工核实中',safety:{airway:'absent'}});
  c.state.view.dialogue.version++;
  assert.equal(c.readInputDraft(c.inputKey('review')),null);
  c.sessionStorage.setItem(key,JSON.stringify({at:Date.now()-31*60*1000,value:{note:'尚未提交的备注',safety:{airway:'absent'}}}));
  assert.equal(c.readInputDraft(key).note,'尚未提交的备注');
  assert.equal(Object.keys(c.readInputDraft(key).safety).length,0);
});

test('仅提供当前问题提到的维度，不用“没有”概括复合问题', () => {
  const c=fixture();
  const session=c.state.view.dialogue;
  session.messages[0].text='这些症状持续多久？';
  assert.equal(c.answerGroups(session).length,1);
  session.current_field='medications';
  session.messages[0].text='有没有已知药物过敏？';
  assert.equal(c.answerGroups(session)[0].id,'allergy');
  assert.equal(c.answerGroups(session).length,1);
});

test('已有原话可以复用，纠正主诉后不再使用被撤回的内容', () => {
  const c=fixture();
  const session=c.state.view.dialogue;
  session.messages.unshift({id:'initial',role:'user',initial:true,text:'咳嗽3天。'});
  assert.equal(c.previousAnswer(session).text,'咳嗽3天');
  session.messages.push({id:'correction',role:'user',text:'我说的是手臂痒，开始时间不清楚。'});
  session.active_from='correction';
  assert.ok(!c.previousAnswer(session)?.text.includes('咳嗽'));
  session.deferred_fields={course:{quote:'不清楚'}};
  assert.equal(c.previousAnswer(session),null);
});

test('不清楚替换未提交的点选答案，保留用户额外输入', () => {
  const c=fixture();
  c.replyDraft().choices={onset:'今天开始'};
  c.chooseReply({dataset:{},hasAttribute:name=>name==='data-answer-unknown'});
  assert.equal(c.composeReply(),'不清楚');
  assert.equal(Object.keys(c.replyDraft().choices).length,1);
});

test('其他问题里提前提供的用药原话也可以带入，不必重新输入', () => {
  const c=fixture();
  const session=c.state.view.dialogue;
  session.current_field='medications';
  session.messages.unshift({id:'initial',role:'user',initial:true,text:'咳嗽。'});
  session.messages.push({id:'answer',role:'user',answers_field:'features_respiratory',text:'干咳。上周口服过感冒药。'});
  assert.equal(c.previousAnswer(session).text,'上周口服过感冒药');
});

function riskFixture(safety) {
  const c=fixture();
  vm.runInContext(dialogueSource,c);
  c.state.data={dialogue_policy:{red_flags:[{id:'airway'},{id:'consciousness'}]}};
  c.state.view.dialogue.required_risks=['airway','consciousness'];
  c.state.view.dialogue.safety={airway:'unasked',consciousness:'unasked'};
  c.document.querySelectorAll=()=>[];
  c.replyDraft().safety=safety;
  c.refreshDialogue=async()=>{};
  return c;
}

test('发现一个危险信号即可上报，不要求先完成剩余排查', async () => {
  const c=riskFixture({airway:'present'});
  let sent;
  c.api=async(path,body)=>{sent=body;};
  await c.handleDialogue('dialogue-send');
  assert.equal(sent.safety.airway,'present');
  assert.equal(sent.safety.consciousness,undefined);
});

test('仅排除部分风险时不能把未选择项默认为未见', async () => {
  const c=riskFixture({airway:'absent'});
  c.api=async()=>assert.fail('不完整的排查不应提交为完成');
  await assert.rejects(()=>c.handleDialogue('dialogue-send'),/请逐项核实/);
  assert.equal(c.replyDraft().safety.consciousness,undefined);
});

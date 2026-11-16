const {test} = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const source = readFileSync(path.join(__dirname, '../app/static/workflow.js'), 'utf8');

function fixture() {
  const values = new Map();
  const context = vm.createContext({
    state: {tab: 'home', data: {encounters: [], geography: {default_origin: [29, 94]}}},
    sessionStorage: {getItem: k => values.get(k), setItem: (k,v) => values.set(k,v), removeItem: k => values.delete(k)},
    localStorage: {removeItem() {}}, clearTimeout() {},
    window: {addEventListener() {}, scrollTo() {}},
    history: {replaceState(a,b,url) {context.location.hash=url;}, pushState(a,b,url) {context.location.hash=url;}},
    location: {hash: '#/home'}, URLSearchParams,
    $: () => ({close() {}, focus() {}}),
    toast() {}, closeDetail() {}, render() {},
  });
  vm.runInContext(source, context);
  return context;
}

test('新建接诊不预填演示病情，刷新可恢复未保存的草稿', async () => {
  const c = fixture();
  c.newIntake();
  assert.equal(c.state.draft.text, '');
  assert.equal(c.state.draft.age, '');
  assert.equal(c.canVisit('interview'), false);
  c.state.draft.text = '测试草稿，不用于诊疗';
  c.state.draft.name_alias = '草稿';
  c.rememberDraft();
  c.state.draft = null;
  await c.restoreRoute();
  assert.equal(c.state.draft.text, '测试草稿，不用于诊疗');
  assert.equal(c.currentPage(), 'intake');
});

test('旧版本或其他患者的草稿不会覆盖当前病历', () => {
  const c = fixture();
  c.state.view = {patient: {id: 'case-a', revision: 1}};
  c.state.draft = {text: '未保存的旧版本'};
  c.rememberDraft();
  c.state.draft = {text: '服务端新版本'};
  c.restoreDraft('case-a', 2);
  assert.equal(c.state.draft.text, '服务端新版本');
  c.restoreDraft('case-b', 1);
  assert.equal(c.state.draft.text, '服务端新版本');
});

test('问诊未结束时不开放复核或常规建议；未知风险进入人工复核', () => {
  const c = fixture();
  c.state.view = {patient: {id:'a'}, dialogue: {status:'active'}};
  assert.equal(c.canVisit('review'), false);
  assert.equal(c.canVisit('plan'), false);
  assert.equal(c.resumePage(c.state.view), 'interview');
  c.state.view.dialogue.status = 'needs_review';
  assert.equal(c.canVisit('review'), true);
  assert.equal(c.canVisit('plan'), false);
  assert.equal(c.resumePage(c.state.view), 'review');
  c.state.view.dialogue.status = 'reviewed';
  assert.equal(c.canVisit('plan'), true);
});

test('危险信号优先于旧方案，已有转诊回到安排页', () => {
  const c = fixture();
  const view = {patient:{dialogue_guard:{status:'red_flag'}}, plan:{disposition:'local'}, referrals:[{}]};
  assert.equal(c.resumePage(view), 'interview');
  view.plan.disposition = 'emergency';
  assert.equal(c.resumePage(view), 'referral');
});

test('刷新带病例的步骤链接会恢复同一病例；失效链接回首页', async () => {
  const c = fixture();
  c.state.data.encounters = [{id:'case-a'}];
  c.location.hash = '#/referral?case=case-a';
  let loaded;
  c.loadPatient = async (...args) => {loaded=args;};
  await c.restoreRoute();
  assert.deepEqual(loaded, ['case-a','referral',true]);
  c.location.hash = '#/review?case=missing';
  await c.restoreRoute();
  assert.equal(c.location.hash, '#/home');
});

test('重新规划后已关闭的旧转诊不会遮住新方案的确认入口', () => {
  const c = fixture();
  c.state.view = {plan:{id:'new'}, referrals:[{plan_id:'old',status:'rejected'}]};
  assert.equal(c.currentReferral(), undefined);
  c.state.view.referrals.push({plan_id:'new',status:'requested'});
  assert.equal(c.currentReferral().plan_id, 'new');
});

test('不同患者的接诊草稿分别保存，首页可继续未完成的接诊', () => {
  const c=fixture();
  c.newIntake();
  c.state.draft.name_alias='尚未保存';
  c.state.draft.text='需要继续填写';
  c.rememberDraft();
  c.state.view={patient:{id:'a',revision:1}};
  c.state.draft={text:'患者甲的修改'};
  c.rememberDraft();
  c.state.view={patient:{id:'b',revision:1}};
  c.state.draft={text:'患者乙的修改'};
  c.rememberDraft();
  c.restoreDraft('a',1);
  assert.equal(c.state.draft.text,'患者甲的修改');
  c.state.view=null;
  c.state.draft=null;
  c.resumeIntake();
  assert.equal(c.state.draft.text,'需要继续填写');
  assert.equal(c.currentPage(),'intake');
});

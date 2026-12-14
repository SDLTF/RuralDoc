'use strict';
const byId = id => document.getElementById(id);
let saved;
window.ruraldocDesktop?.info().then(({layout})=>{
  if (["lake","pine"].includes(layout?.palette)) document.documentElement.dataset.theme=layout.palette;
}).catch(()=>{});
function notice(text, error = false) { byId('notice').textContent = text; byId('notice').classList.toggle('error', error); }
async function request(path, body) {
  const response = await fetch('/desktop/' + path, body === undefined ? {} : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || '请检查填写内容后重试。');
  return data;
}
function applySettings(s) {
  saved = s;
  byId('firstRun').hidden = !!s.acknowledged || !!s.recovery_needed;
  byId('setupForm').hidden = !byId('firstRun').hidden;
  byId('backToWork').hidden = byId('spaces').hidden = !s.acknowledged;
  byId('backToStart').hidden = true;
  byId('setupTitle').textContent = byId('firstRun').hidden?'诊所设置':'欢迎使用 RuralDoc';
  byId('support').open = !!s.acknowledged || !!s.recovery_needed;
  byId('reviewModel').value = s.review_model || '';
  byId('latitude').value = s.origin_coord?.[0] ?? '';
  byId('longitude').value = s.origin_coord?.[1] ?? '';
  byId('verifyOrigin').checked = !!s.origin_coord;
  if (s.origin_coord) byId('originSettings').open = true;
  byId('profileLabel').textContent = `${s.profile === 'clinic' ? '诊所空间' : '练习空间'} · v${s.version}`;
  byId('clinicName').value = s.clinic_name || '我的诊所';
  byId('baseUrl').value = s.base_url || 'https://api.deepseek.com';
  byId('model').value = s.model || 'deepseek-flash';
  byId('cloudConsent').checked = !!s.cloud_consent;
  byId('acknowledged').checked = !!s.acknowledged;
  byId('keyStatus').textContent = s.configured ? '密钥已安全保存' : '尚未设置密钥';
  if (s.recovery_needed) notice('当前账户无法读取旧配置，请重新填写。病历数据保留。', true);
}
byId('backToStart').onclick = () => {
  byId('setupForm').hidden = true;
  byId('firstRun').hidden = false;
  byId('backToStart').hidden = true;
  byId('setupTitle').textContent = '欢迎使用 RuralDoc';
  notice('');
  byId('configure').focus();
};
byId('configure').onclick = () => {
  notice('');
  byId('backToStart').hidden = false;
  byId('setupTitle').textContent = '设置我的诊所';
  byId('firstRun').hidden = true;
  byId('setupForm').hidden = false;
  byId('acknowledged').checked = byId('tryAck').checked;
  byId('clinicName').focus();
};
byId('tryFirst').onclick = async () => {
  if (!byId('tryAck').checked) { byId('tryAck').focus(); return notice('请先确认医生试用范围。', true); }
  byId('tryFirst').disabled = true;
  try {
    applySettings(await request('settings', {clinic_name:'我的诊所', acknowledged:true}));
    byId('practice').click();
  } catch (error) {notice(error.message, true);} finally {byId('tryFirst').disabled=false;}
};
for (const field of ['latitude','longitude']) byId(field).oninput = () => {byId('verifyOrigin').checked = false;};
byId('setupForm').addEventListener('submit', async event => {
  event.preventDefault(); byId('save').disabled = true;
  try {
    const coords = ['latitude','longitude'].map(id => byId(id).value);
    if (coords.some(Boolean) && (!coords.every(Boolean) || !byId('verifyOrigin').checked)) {
      byId('originSettings').open = true;
      throw new Error('请填写并核实完整坐标，或清空两项。');
    }
    const s = await request('settings', { origin_coord:coords.every(Boolean) ? coords.map(Number) : null,
      review_model:byId('reviewModel').value.trim(), clinic_name: byId('clinicName').value.trim(), api_key: byId('apiKey').value.trim(),
      clear_key: byId('clearKey').checked, base_url: byId('baseUrl').value.trim(), model: byId('model').value.trim(),
      cloud_consent: byId('cloudConsent').checked, acknowledged: byId('acknowledged').checked });
    byId('apiKey').value = ''; byId('clearKey').checked = false; applySettings(s); notice('设置已保存。选择下方的数据空间开始使用。');
  } catch (error) { notice(error.message, true); } finally { byId('save').disabled = false; }
});
byId('toggleKey').addEventListener('click', () => { const input = byId('apiKey'); input.type = input.type === 'password' ? 'text' : 'password'; byId('toggleKey').textContent = input.type === 'password' ? '显示密钥' : '隐藏密钥'; });
byId('testModel').addEventListener('click', async () => {
  byId('testModel').disabled = true; notice('正在验证已保存的连接，不发送患者信息…');
  try { notice((await request('test-model', {})).message); } catch (error) { notice(error.message, true); }
  finally { byId('testModel').disabled = false; }
});
for (const profile of ['practice', 'clinic']) byId(profile).addEventListener('click', async () => {
  if (!saved?.acknowledged) return notice('请先确认试用范围并保存设置。', true);
  if (saved.profile === profile) { location.href = '/workbench'; return; }
  const result = await window.ruraldocDesktop.switchProfile(profile);
  if (result.error) notice(result.error, true);
});
for (const [id, method] of [['backup','backup'],['restore','restore'],['guide','guide'],['folder','dataFolder'],['updates','updates']]) {
  byId(id).addEventListener('click', async () => {
    byId(id).disabled = true;
    try { const result = await window.ruraldocDesktop[method](); if (result?.message || result?.error) notice(result.error || result.message, !!result.error); }
    catch { notice('操作未完成，请重试。', true); } finally { byId(id).disabled = false; }
  });
}
request('status').then(applySettings).catch(error => notice(error.message, true));

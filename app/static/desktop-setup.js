'use strict';
const byId = id => document.getElementById(id);
let saved;
function notice(text, error = false) { byId('notice').textContent = text; byId('notice').classList.toggle('error', error); }
async function request(path, body) {
  const response = await fetch('/desktop/' + path, body === undefined ? {} : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || '请检查填写内容后重试。');
  return data;
}
function applySettings(s) {
  saved = s;
  byId('profileLabel').textContent = `${s.profile === 'clinic' ? '诊所空间' : '练习空间'} · v${s.version}`;
  byId('clinicName').value = s.clinic_name || '我的诊所';
  byId('baseUrl').value = s.base_url || 'https://api.deepseek.com';
  byId('model').value = s.model || 'deepseek-flash';
  byId('cloudConsent').checked = !!s.cloud_consent;
  byId('acknowledged').checked = !!s.acknowledged;
  byId('keyStatus').textContent = s.configured ? '密钥已安全保存' : '尚未设置密钥';
  if (s.recovery_needed) notice('当前账户无法读取旧配置，请重新填写。病历数据保留。', true);
}
byId('setupForm').addEventListener('submit', async event => {
  event.preventDefault(); byId('save').disabled = true;
  try {
    const s = await request('settings', { clinic_name: byId('clinicName').value.trim(), api_key: byId('apiKey').value.trim(),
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
  if (profile === 'clinic' && (!saved.configured || !saved.cloud_consent)) return notice('进入诊所空间前，请保存模型密钥并确认云端调用。', true);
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

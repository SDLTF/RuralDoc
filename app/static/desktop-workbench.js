async function desktopBootstrap() {
  if (!window.ruraldocDesktop) return;
  const response = await fetch('/desktop/status');
  if (!response.ok) throw new Error('桌面设置读取失败');
  const info = await response.json();
  if (!info.acknowledged) { location.replace('/desktop'); return; }
  state.data.desktop = info;
  state.mode = info.profile === 'clinic' ? 'live' : 'fixture';
  state.data.clinic.name = info.clinic_name;
  document.body.classList.toggle('clinic-profile', info.profile === 'clinic');
  const footer = document.querySelector('.app-footer span');
  if (footer) footer.textContent = `${info.profile === 'clinic' ? info.clinic_name + ' · 诊所空间' : '练习空间 · 合成病例 / 本地回放'} · v${info.version} 医生试用版`;
}
function renderDesktopSettings(about = false) {
  const info = state.data.desktop;
  return `<div class="field"><p class="detail-lead">${h(info.clinic_name)} · ${info.profile === 'clinic' ? '诊所空间' : '练习空间'}</p><p>${info.profile === 'clinic' ? '病历保存在本机。' : '当前使用合成病例和本地回放，不调用云端模型。'}</p>${info.profile==="clinic"?`<p>${localOnly()?"本机记录 · 云端问诊未启用":`问诊模型 ${h(info.model)} · ${info.review_model && info.review_model!==info.model?"另用 "+h(info.review_model)+" 复核":"同一模型另行复核"}`}</p><p>${info.origin_coord?"已设置诊所转诊起点（WGS84） "+h(info.origin_coord.join(", ")):"诊所转诊起点尚未核实"}</p>`:""}<p class="hint">候选病情与处置建议由医生复核。医院接收、转运和随访由诊所自行联系落实。当前系统未经临床验证，地图仅覆盖已收录的林芝城区。</p><a href="/desktop" class="button primary">设置、备份与数据空间</a></div>${careButton('trial','记录本次医生试用','','text-button')}${careButton('trials','查看医生试用记录','','text-button')}<p class="hint">Windows v${h(info.version)} · 诊所试用版 · 单机使用</p>`;
}

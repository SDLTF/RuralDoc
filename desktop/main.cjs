'use strict';
const { app, BrowserWindow, Menu, ipcMain, dialog, shell, session } = require('electron');
const path = require('node:path');
const fs = require('node:fs/promises');
const { spawn } = require('node:child_process');
const crypto = require('node:crypto');
const { pathToFileURL } = require('node:url');
const { sameOrigin, externalUrl, profileName } = require('./security.cjs');

const dataDir = path.resolve(process.env.RURALDOC_DESKTOP_DATA || path.join(process.env.LOCALAPPDATA || app.getPath('appData'), 'RuralDoc'));
app.setPath('userData', dataDir);
const loadingUrl = pathToFileURL(path.join(__dirname, 'loading.html')).href;
let win, child, origin = '', token = '', profile = 'practice', quitting = false, stopping = false, changing = false;
const prefsPath = path.join(dataDir, 'preferences.json');
let prefs = {};
const pause = ms => new Promise(resolve => setTimeout(resolve, ms));
let pendingPrefs = Promise.resolve();
function savePrefs() {
  pendingPrefs = pendingPrefs.catch(() => {}).then(async () => {
    await fs.writeFile(prefsPath + '.tmp', JSON.stringify(prefs));
    await fs.rename(prefsPath + '.tmp', prefsPath);
  });
  return pendingPrefs;
}
function serviceSpec(extra = []) {
  const executable = app.isPackaged ? path.join(process.resourcesPath, 'backend', 'RuralDocService.exe') : path.join(__dirname, '..', '.venv-desktop', 'Scripts', 'python.exe');
  const args = app.isPackaged ? extra : [path.join(__dirname, 'service.py'), ...extra];
  const env = { ...process.env, RURALDOC_DATA_DIR: dataDir, RURALDOC_PROFILE: profile, RURALDOC_DESKTOP_TOKEN: token, PYTHONUTF8: '1' };
  delete env.DEEPSEEK_API_KEY; delete env.DEEPSEEK_BASE_URL; delete env.DEEPSEEK_MODEL;
  return { executable, args, env };
}
async function localFetch(route, options = {}) {
  return fetch(origin + route, { ...options, headers: { ...options.headers, 'x-ruraldoc-token': token }, signal: AbortSignal.timeout(15000) });
}
async function stopService() {
  const old = child;
  child = null; origin = ''; stopping = true;
  if (old && old.exitCode === null) {
    const ended = new Promise(resolve => old.once('exit', resolve));
    old.stdin.end('shutdown\n');
    await Promise.race([ended, pause(5000)]);
    if (old.exitCode === null) { old.kill(); await Promise.race([ended, pause(3000)]); }
  }
  stopping = false;
}
async function showFailure() {
  if (!quitting && win && !win.isDestroyed()) await win.loadURL(loadingUrl + '?failed=1');
}
async function startService() {
  token = crypto.randomBytes(32).toString('hex');
  const spec = serviceSpec();
  child = spawn(spec.executable, spec.args, { env: spec.env, windowsHide: true, stdio: ['pipe', 'pipe', 'pipe'] });
  const proc = child;
  let output = '', port;
  proc.stdout.on('data', buffer => {
    output += buffer.toString();
    if (output.length > 8192) output = output.slice(-8192);
    for (const line of output.split('\n')) {
      try { const obj = JSON.parse(line); if (Number.isInteger(obj.port) && obj.port > 0 && obj.port < 65536) port = obj.port; } catch {}
    }
  });
  // Do not persist backend exception text or patient/model output in shell logs.
  proc.stderr.on('data', () => {});
  let failed = false;
  proc.on('error', () => { failed = true; });
  proc.on('exit', () => { if (child === proc && !stopping && !quitting) { origin = ''; void showFailure(); } });
  for (let attempt = 0; attempt < 150; attempt++) {
    if (failed || proc.exitCode !== null) throw new Error('Local service failed');
    if (port) {
      origin = `http://127.0.0.1:${port}`;
      try { const r = await localFetch('/desktop/status'); if (r.ok) return await r.json(); } catch {}
    }
    await pause(200);
  }
  throw new Error('Local service timeout');
}
function configureSession(ses) {
  ses.setPermissionRequestHandler((_webContents, _permission, callback) => callback(false));
  ses.setPermissionCheckHandler(() => false);
  ses.webRequest.onBeforeSendHeaders((details, callback) => {
    const headers = { ...details.requestHeaders };
    for (const key of Object.keys(headers)) if (key.toLowerCase() === 'x-ruraldoc-token') delete headers[key];
    if (sameOrigin(details.url, origin)) headers['x-ruraldoc-token'] = token;
    callback({ requestHeaders: headers });
  });
  ses.on('will-download', (event, item) => {
    const url = item.getURL();
    if (!sameOrigin(url, origin) && !(url.startsWith('blob:') && sameOrigin(url.slice(5), origin))) event.preventDefault();
    else item.setSaveDialogOptions({ title: '导出病历（请妥善保管文件）' });
  });
}
function createWindow() {
  const ses = session.fromPartition('persist:ruraldoc-' + profile);
  configureSession(ses);
  const w = new BrowserWindow({ width: 1440, height: 960, minWidth: 1050, minHeight: 720, show: false,
    title: 'RuralDoc 基层接诊', backgroundColor: '#f6f8f7', icon: path.join(__dirname, 'assets/icon.ico'),
    webPreferences: { preload: path.join(__dirname, 'preload.cjs'), session: ses, contextIsolation: true, sandbox: true, nodeIntegration: false, spellcheck: false, devTools: !app.isPackaged } });
  w.removeMenu();
  w.once('ready-to-show', () => w.show());
  w.webContents.setWindowOpenHandler(({ url }) => { if (externalUrl(url)) void shell.openExternal(url); return { action: 'deny' }; });
  w.webContents.on('will-navigate', (event, url) => {
    if (!sameOrigin(url, origin)) { event.preventDefault(); if (externalUrl(url)) void shell.openExternal(url); }
  });
  w.webContents.on('will-attach-webview', event => event.preventDefault());
  w.webContents.on('render-process-gone', () => { void showFailure(); });
  w.on('close', event => {
    if (quitting || changing) return;
    event.preventDefault();
    const choice = dialog.showMessageBoxSync(w, { type: 'question', buttons: ['继续使用', '退出'], defaultId: 0, cancelId: 0,
      title: '退出 RuralDoc', message: '已保存的病历会保留。确认已保存当前编辑内容后退出。' });
    if (choice === 1) app.quit();
  });
  return w;
}
function trusted(event, allowLoading = false) {
  return event.sender === win?.webContents && event.senderFrame === win.webContents.mainFrame &&
    (sameOrigin(event.senderFrame.url, origin) || (allowLoading && event.senderFrame.url.split('?')[0] === loadingUrl));
}
function handle(name, fn, allowLoading = false) {
  ipcMain.handle('desktop:' + name, async (event, ...args) => {
    if (!trusted(event, allowLoading)) throw new Error('Untrusted frame');
    try { return await fn(...args); } catch { return { error: '操作未完成，请检查文件权限、可用空间或重试。' }; }
  });
}
async function loadApplication() {
  await win.loadURL(loadingUrl);
  try { const s = await startService(); await win.loadURL(origin + (s.acknowledged ? '/workbench' : '/desktop')); }
  catch { await stopService(); await showFailure(); }
  // Fast navigation can replace the loading document before ready-to-show fires.
  if (win && !win.isDestroyed()) { win.show(); win.focus(); }
}
handle('info', () => ({ version: app.getVersion(), profile, dataDir, packaged: app.isPackaged, layout: prefs.layout }));
handle('layout', async values => {
  if (changing || !values || typeof values !== 'object') return;
  const widths = {};
  for (const phase of ['interview','plan','tasks']) {
    const width = values.widths?.[phase];
    if (Number.isFinite(width)) widths[phase] = Math.min(55, Math.max(24, width));
  }
  const palette = ['dawn','lake','pine'].includes(values.palette) ? values.palette : 'dawn';
  prefs.layout = { widths, palette, collapsed: !!values.collapsed, large: !!values.large, compact: !!values.compact };
  await savePrefs();
});
handle('retry', async () => { await stopService(); await loadApplication(); return { ok: true }; }, true);
handle('profile', async next => {
  if (!profileName(next)) return { error: '请选择有效的数据空间。' };
  if (next === profile) return { ok: true };
  if (next === 'clinic') {
    const current = await (await localFetch('/desktop/status')).json();
    if (!current.acknowledged) return { error: '请先确认试用范围。' };
  }
  const response = await dialog.showMessageBox(win, { type: 'question', buttons: ['取消', '切换'], defaultId: 0, cancelId: 0,
    message: `切换到${next === 'clinic' ? '诊所' : '练习'}空间？`, detail: '两套病历相互独立。请先保存当前编辑内容，运行中的任务将中断。' });
  if (response.response !== 1) return { cancelled: true };
  changing = true;
  try {
    await stopService(); profile = next; prefs.profile = next; await savePrefs();
    const old = win; win = createWindow(); old.destroy(); await loadApplication();
  } finally { changing = false; }
  return { ok: true };
});
handle('backup', async () => {
  const selected = await dialog.showSaveDialog(win, { title: '导出病历备份（文件含诊疗记录，请妥善保管）', defaultPath: `RuralDoc-${profile}-${new Date().toISOString().slice(0,10)}.zip`, filters: [{ name: 'RuralDoc 备份', extensions: ['zip'] }] });
  if (selected.canceled) return { cancelled: true };
  const response = await localFetch('/desktop/backup');
  if (!response.ok) throw new Error('Backup failed');
  const bytes = Buffer.from(await response.arrayBuffer());
  await fs.writeFile(selected.filePath + '.partial', bytes);
  await fs.rename(selected.filePath + '.partial', selected.filePath);
  return { message: '备份已导出。备份不含模型密钥，请妥善保管病历文件。' };
});
handle('restore', async () => {
  const selected = await dialog.showOpenDialog(win, { title: '选择当前数据空间的 RuralDoc 备份', properties: ['openFile'], filters: [{ name: 'RuralDoc 备份', extensions: ['zip'] }] });
  if (selected.canceled) return { cancelled: true };
  const confirmed = await dialog.showMessageBox(win, { type: 'warning', buttons: ['取消', '备份当前记录并恢复'], defaultId: 0, cancelId: 0,
    message: '恢复将替换当前空间的病历。', detail: '系统会先验证文件，再保存恢复前的安全备份。另一空间和模型密钥不受影响。请先保存当前编辑内容。' });
  if (confirmed.response !== 1) return { cancelled: true };
  await stopService();
  const spec = serviceSpec(['--restore', selected.filePaths[0]]);
  const result = await new Promise(resolve => {
    const p = spawn(spec.executable, spec.args, { env: spec.env, windowsHide: true });
    let out = ''; const timer = setTimeout(() => { p.kill(); resolve({ error: '恢复超时，请重试。' }); }, 60000);
    p.stdout.on('data', b => { if (out.length < 8192) out += b.toString(); }); p.stderr.on('data', () => {});
    p.on('error', () => { clearTimeout(timer); resolve({ error: '无法启动恢复程序。' }); });
    p.on('exit', () => { clearTimeout(timer); try { resolve(JSON.parse(out)); } catch { resolve({ error: '恢复未完成，原记录已保留。' }); } });
  });
  await loadApplication();
  await dialog.showMessageBox(win, { type: result.error ? 'error' : 'info', message: result.error || '备份恢复完成', detail: result.safety_backup ? '恢复前记录已另存到本机 backups 文件夹。' : '' });
  return result;
});
handle('guide', async () => { const error = await shell.openPath(path.join(app.isPackaged ? path.join(process.resourcesPath, 'guide') : path.join(__dirname, '../docs/windows'), '使用指南.html')); return error ? { error } : { ok: true }; });
handle('data-folder', async () => { await shell.openPath(dataDir); return { ok: true }; });
handle('updates', async () => { await shell.openExternal('https://github.com/SDLTF/RuralDoc/releases'); return { message: '已打开版本页面。私有仓库需要获授权的 GitHub 账号；请向提供方获取升级安装包。' }; });

if (!app.requestSingleInstanceLock()) app.quit();
else {
  app.on('second-instance', () => { if (win) { if (win.isMinimized()) win.restore(); win.show(); win.focus(); } });
  app.on('before-quit', event => { if (!quitting) { event.preventDefault(); quitting = true; void stopService().finally(() => app.quit()); } });
  app.on('window-all-closed', () => { if (!changing) app.quit(); });
  app.whenReady().then(async () => {
    await fs.mkdir(dataDir, { recursive: true });
    try { prefs = JSON.parse(await fs.readFile(prefsPath, 'utf8')); } catch {}
    profile = profileName(prefs.profile) ? prefs.profile : 'practice';
    Menu.setApplicationMenu(null); win = createWindow(); await loadApplication();
  }).catch(() => { dialog.showErrorBox('RuralDoc 启动失败', '无法创建本机数据目录。请检查磁盘空间和账户权限。'); app.quit(); });
}

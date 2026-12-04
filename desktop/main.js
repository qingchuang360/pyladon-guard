'use strict';
/**
 * Pyladon 桌面客户端主进程。
 *
 * 关键变化：界面不再从 http://127.0.0.1:9939 加载，而是 file:// 直读本地页面，
 * 数据走 IPC → stdio JSON-RPC 到 Python。整个应用不监听任何端口。
 */
const { app, BrowserWindow, Tray, Menu, Notification, ipcMain, nativeImage } =
  require('electron');
const { spawn } = require('child_process');
const readline = require('readline');
const path = require('path');
const fs = require('fs');

// 品牌图标：窗口、任务栏、托盘共用同一份资源
const ICON_PATH = path.join(__dirname, 'assets', 'icon.png');
const ICON_FALLBACK = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAIAAACQkWg2AAAAFklEQVR42mOwin9AEmIY1TCqYfhqAADG0HkQc19p6QAAAABJRU5ErkJggg==';

function appIcon() {
  try {
    const img = nativeImage.createFromPath(ICON_PATH);
    return img.isEmpty() ? nativeImage.createFromDataURL(ICON_FALLBACK) : img;
  } catch (e) {
    return nativeImage.createFromDataURL(ICON_FALLBACK);
  }
}

let win = null;
let tray = null;
let sidecar = null;
let quitting = false;
const SMOKE = process.env.PYLADON_SMOKE === '1';

/* ── stdio RPC ───────────────────────────────────────── */
let seq = 0;
const pending = new Map();

function callRpc(route, opts) {
  return new Promise((resolve, reject) => {
    if (!sidecar || !sidecar.stdin.writable) {
      reject(new Error('后端未就绪'));
      return;
    }
    const id = ++seq;
    const timer = setTimeout(() => {
      pending.delete(id);
      reject(new Error('请求超时'));
    }, 15000);

    pending.set(id, { resolve, reject, timer });
    sidecar.stdin.write(JSON.stringify({
      id,
      route,
      method: (opts && opts.method) || 'GET',
      params: (opts && opts.params) || {},
      body: (opts && opts.body) || null,
    }) + '\n');
  });
}

function onRpcLine(line) {
  let msg;
  try { msg = JSON.parse(line); } catch (e) { return; }

  if (msg.event) {
    if (win && !win.isDestroyed()) {
      win.webContents.send('pyladon:event', msg.event, msg.data);
    }
    return;
  }
  const p = pending.get(msg.id);
  if (!p) return;
  clearTimeout(p.timer);
  pending.delete(msg.id);
  if (msg.ok) p.resolve(msg.data);
  else p.reject(new Error(msg.error || '后端返回错误'));
}

/* ── 后端进程 ─────────────────────────────────────────── */
function pythonCmd() {
  const bundled = path.join(process.resourcesPath || '', 'sidecar',
                            'pyladon-guard.exe');
  if (fs.existsSync(bundled)) return { exe: bundled, args: ['--rpc'] };
  const exe = process.platform === 'win32' ? 'python' : 'python3';
  return { exe, args: ['-m', 'pyladon_guard', '--rpc'] };
}

function startSidecar() {
  const { exe, args } = pythonCmd();
  sidecar = spawn(exe, args, {
    cwd: path.join(__dirname, '..'),
    env: { ...process.env, PYTHONUNBUFFERED: '1', PYLADON_NO_BROWSER: '1',
            PYTHONUTF8: '1', PYTHONIOENCODING: 'utf-8' },   // 中文经 stdio 传输必须 UTF-8
    windowsHide: true,
  });

  readline.createInterface({ input: sidecar.stdout })
    .on('line', onRpcLine);

  sidecar.stderr.on('data', (d) => console.error('[sidecar]', String(d).trim()));

  sidecar.on('exit', (code) => {
    sidecar = null;
    for (const [, p] of pending) {
      clearTimeout(p.timer);
      p.reject(new Error('后端已退出'));
    }
    pending.clear();
    if (!quitting) {
      notify('监测已停止', `本地服务退出（code ${code}），点击托盘重新启动`);
      setTrayState('off');
    }
  });
}

/* ── 窗口 ─────────────────────────────────────────────── */
function createWindow() {
  if (win && !win.isDestroyed()) { showWindow(); return; }
  win = new BrowserWindow({
    width: 1280, height: 880, minWidth: 1040, minHeight: 700,
    title: 'Pyladon Guard',
    icon: appIcon(),
    backgroundColor: '#f5f5f5',
    frame: false,
    show: false,
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });

  // 关键：本地文件，不经过任何 HTTP
  win.loadFile(path.join(__dirname, '..', 'webui', 'index.html'));
  win.once('ready-to-show', () => win.show());
  win.on('close', (e) => {
    if (!quitting) { e.preventDefault(); win.hide(); }
  });

  ipcMain.removeHandler('pyladon:window');
  ipcMain.handle('pyladon:window', (_e, action) => {
    if (!win) return;
    if (action === 'minimize') win.minimize();
    else if (action === 'maximize') {
      if (win.isMaximized()) win.unmaximize(); else win.maximize();
    } else if (action === 'close') win.close();
  });

  setTrayState('on');
  if (SMOKE) runSmoke();
}

function showWindow() {
  if (!win || win.isDestroyed()) { createWindow(); return; }
  if (win.isMinimized()) win.restore();
  win.show();
  win.focus();
}

/* ── 冒烟 ─────────────────────────────────────────────── */
function runSmoke() {
  win.webContents.once('did-finish-load', () => {
    setTimeout(async () => {
      let dom = 0, backend = false;
      try {
        dom = await win.webContents.executeJavaScript(
          'document.querySelectorAll(".screen.on, .stat, .card").length');
        backend = await callRpc('status').then(() => true).catch(() => false);
      } catch (e) { /* ignore */ }
      console.log('SMOKE_OK ' + JSON.stringify({
        title: win.getTitle(), domNodes: dom, backend, sidecar: !!sidecar,
      }));
      quitting = true;
      if (sidecar) { try { sidecar.kill(); } catch (e) {} }
      app.quit();
    }, 2500);
  });
}

/* ── 托盘 ─────────────────────────────────────────────── */
function setTrayState(state) {
  if (!tray) return;
  tray.setToolTip(state === 'on'
    ? 'Pyladon Guard · 监测中'
    : 'Pyladon Guard · 已停止');
  tray.setContextMenu(Menu.buildFromTemplate([
    { label: state === 'on' ? '监测中' : '已停止', enabled: false },
    { type: 'separator' },
    { label: '打开面板', click: showWindow },
    { label: '开机启动', type: 'checkbox',
      checked: app.getLoginItemSettings().openAtLogin,
      click: (i) => app.setLoginItemSettings({ openAtLogin: i.checked }) },
    { type: 'separator' },
    { label: '退出', click: () => { quitting = true; app.quit(); } },
  ]));
}

function createTray() {
  tray = new Tray(appIcon().resize({ width: 16, height: 16 }));
  tray.on('click', showWindow);
  setTrayState('off');
}

function notify(title, body) {
  if (!Notification.isSupported()) return;
  new Notification({ title, body }).show();
}

/* ── 生命周期 ─────────────────────────────────────────── */
if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on('second-instance', showWindow);
}

app.whenReady().then(() => {
  ipcMain.handle('pyladon:invoke', (_e, route, opts) => callRpc(route, opts));

  createTray();
  startSidecar();
  createWindow();
});

app.on('window-all-closed', () => { /* 常驻 */ });
app.on('activate', showWindow);
app.on('before-quit', () => {
  quitting = true;
  if (sidecar) { try { sidecar.kill(); } catch (e) {} }
});

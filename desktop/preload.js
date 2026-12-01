'use strict';
/**
 * 渲染进程唯一的数据入口。
 * 没有 fetch、没有端口、没有令牌——只有 invoke。
 */
const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('pyladon', {
  /** route: status / settings / logs / behavior / processes / selfcheck / selfcheck/run / release */
  invoke: (route, opts) => ipcRenderer.invoke('pyladon:invoke', route, opts || {}),

  /** 窗口控制：minimize / maximize / close */
  window: (action) => ipcRenderer.invoke('pyladon:window', action),

  /** 后端主动推送（tick / ready） */
  onEvent: (fn) => {
    ipcRenderer.on('pyladon:event', (_e, name, data) => fn(name, data));
  },

  platform: process.platform,
});

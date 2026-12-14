const { contextBridge, ipcRenderer } = require('electron');
contextBridge.exposeInMainWorld('ruraldocDesktop', Object.freeze({
  info: () => ipcRenderer.invoke('desktop:info'),
  saveLayout: values => ipcRenderer.invoke('desktop:layout', values),
  switchProfile: profile => ipcRenderer.invoke('desktop:profile', profile),
  backup: () => ipcRenderer.invoke('desktop:backup'),
  restore: () => ipcRenderer.invoke('desktop:restore'),
  guide: () => ipcRenderer.invoke('desktop:guide'),
  dataFolder: () => ipcRenderer.invoke('desktop:data-folder'),
  updates: () => ipcRenderer.invoke('desktop:updates'),
  retry: () => ipcRenderer.invoke('desktop:retry')
}));

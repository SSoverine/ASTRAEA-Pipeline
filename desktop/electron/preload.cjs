const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("observatory", {
  apiBaseUrl: "http://127.0.0.1:8765",
  openExternal: (url) => ipcRenderer.invoke("open-external", url),
});

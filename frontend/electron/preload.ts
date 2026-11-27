import { contextBridge, ipcRenderer } from "electron";

export interface DesktopAppInfo {
  appName: string;
  appVersion: string;
  platform: string;
  electronVersion: string;
  chromeVersion: string;
  nodeVersion: string;
  backendUrl: string;
}

contextBridge.exposeInMainWorld("desktopApi", {
  getAppInfo: (): Promise<DesktopAppInfo> => ipcRenderer.invoke("app:get-info"),
  selectDirectory: (): Promise<string | null> =>
    ipcRenderer.invoke("dialog:select-directory"),
  openExternal: (url: string): Promise<boolean> =>
    ipcRenderer.invoke("shell:open-external", url),
});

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

export interface InAppBrowserOptions {
  title?: string;
  width?: number;
  height?: number;
}

contextBridge.exposeInMainWorld("desktopApi", {
  getAppInfo: (): Promise<DesktopAppInfo> => ipcRenderer.invoke("app:get-info"),
  selectDirectory: (): Promise<string | null> =>
    ipcRenderer.invoke("dialog:select-directory"),
  selectVideoFiles: (): Promise<string[]> =>
    ipcRenderer.invoke("dialog:select-video-files"),
  openInAppBrowser: (url: string, options?: InAppBrowserOptions): Promise<boolean> =>
    ipcRenderer.invoke("browser:open-in-app", url, options),
  openExternal: (url: string): Promise<boolean> =>
    ipcRenderer.invoke("browser:open-in-app", url),
  revealInExplorer: (localPath: string): Promise<boolean> =>
    ipcRenderer.invoke("fs:reveal-in-explorer", localPath),
});

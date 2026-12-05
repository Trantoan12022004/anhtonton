import { contextBridge, ipcRenderer } from "electron";
import type { UpdaterStatus } from "./updater";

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
  openLocalFolder: (localPath: string): Promise<boolean> =>
    ipcRenderer.invoke("fs:open-local-folder", localPath),

  // Auto-updater IPC
  getUpdateStatus: (): Promise<UpdaterStatus> => ipcRenderer.invoke("updater:get-status"),
  checkForUpdates: (): Promise<UpdaterStatus> => ipcRenderer.invoke("updater:check"),
  downloadUpdate: (autoInstallAfterDownload = true): Promise<boolean> =>
    ipcRenderer.invoke("updater:download", autoInstallAfterDownload),
  quitAndInstallUpdate: (): Promise<boolean> =>
    ipcRenderer.invoke("updater:quit-and-install"),
  onUpdateStatusChange: (cb: (status: UpdaterStatus) => void): (() => void) => {
    const listener = (_event: Electron.IpcRendererEvent, status: UpdaterStatus) => cb(status);
    ipcRenderer.on("updater:status-changed", listener);
    return () => {
      ipcRenderer.removeListener("updater:status-changed", listener);
    };
  },
});

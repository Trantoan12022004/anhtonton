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

export interface SelectDialogOptions {
  title?: string;
  defaultPath?: string;
}

contextBridge.exposeInMainWorld("desktopApi", {
  getAppInfo: (): Promise<DesktopAppInfo> => ipcRenderer.invoke("app:get-info"),
  selectDirectory: (options?: SelectDialogOptions): Promise<string | null> =>
    ipcRenderer.invoke("dialog:select-directory", options),
  selectVideoFiles: (options?: SelectDialogOptions): Promise<string[]> =>
    ipcRenderer.invoke("dialog:select-video-files", options),
  openInAppBrowser: (url: string, options?: InAppBrowserOptions): Promise<boolean> =>
    ipcRenderer.invoke("browser:open-in-app", url, options),
  openExternal: (url: string): Promise<boolean> =>
    ipcRenderer.invoke("browser:open-in-app", url),
  revealInExplorer: (localPath: string): Promise<boolean> =>
    ipcRenderer.invoke("fs:reveal-in-explorer", localPath),
  openLocalFolder: (localPath: string): Promise<boolean> =>
    ipcRenderer.invoke("fs:open-local-folder", localPath),
  getFacebookSessionStatus: (): Promise<{ logged_in: boolean; cookie_count: number }> =>
    ipcRenderer.invoke("fb:get-session-status"),
  getTtdSessionStatus: (): Promise<{ logged_in: boolean; cookie_count: number }> =>
    ipcRenderer.invoke("ttd:get-session-status"),
  extractFacebookCommentLink: (
    url: string,
    timeoutMs?: number,
  ): Promise<{
    ok: boolean;
    story_url: string | null;
    comment_excerpt: string | null;
    logged_in: boolean;
    comments_scanned: number;
    error?: string;
  }> => ipcRenderer.invoke("fb:extract-comment-link", url, timeoutMs),
  getElectronBridgeInfo: (): Promise<{ url: string; token: string } | null> =>
    ipcRenderer.invoke("bridge:get-info"),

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

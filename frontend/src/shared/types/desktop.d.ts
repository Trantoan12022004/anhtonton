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

export type UpdaterPhase =
  | "idle"
  | "checking"
  | "available"
  | "not-available"
  | "downloading"
  | "downloaded"
  | "error"
  | "dev-disabled";

export interface UpdaterStatus {
  phase: UpdaterPhase;
  currentVersion: string;
  availableVersion: string | null;
  releaseNotes: string | null;
  releaseDate: string | null;
  percent: number;
  transferredBytes: number;
  totalBytes: number;
  bytesPerSecond: number;
  error: string | null;
  autoInstallAfterDownload: boolean;
  deferredBecauseBusy?: boolean;
  statusNotice?: string | null;
}

export interface DesktopApi {
  getAppInfo: () => Promise<DesktopAppInfo>;
  selectDirectory: () => Promise<string | null>;
  selectVideoFiles: () => Promise<string[]>;
  openInAppBrowser: (url: string, options?: InAppBrowserOptions) => Promise<boolean>;
  openExternal: (url: string) => Promise<boolean>;
  revealInExplorer: (localPath: string) => Promise<boolean>;
  openLocalFolder: (localPath: string) => Promise<boolean>;
  getUpdateStatus: () => Promise<UpdaterStatus>;
  checkForUpdates: () => Promise<UpdaterStatus>;
  downloadUpdate: (autoInstallAfterDownload?: boolean) => Promise<boolean>;
  quitAndInstallUpdate: () => Promise<boolean>;
  onUpdateStatusChange: (cb: (status: UpdaterStatus) => void) => () => void;
}

declare global {
  interface Window {
    desktopApi?: DesktopApi;
  }
}

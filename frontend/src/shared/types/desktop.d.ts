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

export interface FbSessionStatus {
  logged_in: boolean;
  cookie_count: number;
}

export interface FbCommentExtractResult {
  ok: boolean;
  story_url: string | null;
  comment_excerpt: string | null;
  logged_in: boolean;
  comments_scanned: number;
  error?: string;
}

export interface ElectronBridgeInfo {
  url: string;
  token: string;
}

export interface DesktopApi {
  getAppInfo: () => Promise<DesktopAppInfo>;
  selectDirectory: (options?: SelectDialogOptions) => Promise<string | null>;
  selectVideoFiles: (options?: SelectDialogOptions) => Promise<string[]>;
  openInAppBrowser: (url: string, options?: InAppBrowserOptions) => Promise<boolean>;
  openExternal: (url: string) => Promise<boolean>;
  revealInExplorer: (localPath: string) => Promise<boolean>;
  openLocalFolder: (localPath: string) => Promise<boolean>;
  getFacebookSessionStatus?: () => Promise<FbSessionStatus>;
  getTtdSessionStatus?: () => Promise<FbSessionStatus>;
  extractFacebookCommentLink?: (
    url: string,
    timeoutMs?: number,
  ) => Promise<FbCommentExtractResult>;
  getElectronBridgeInfo?: () => Promise<ElectronBridgeInfo | null>;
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

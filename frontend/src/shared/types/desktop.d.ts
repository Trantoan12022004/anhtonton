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

export interface DesktopApi {
  getAppInfo: () => Promise<DesktopAppInfo>;
  selectDirectory: () => Promise<string | null>;
  selectVideoFiles: () => Promise<string[]>;
  openInAppBrowser: (url: string, options?: InAppBrowserOptions) => Promise<boolean>;
  openExternal: (url: string) => Promise<boolean>;
  revealInExplorer: (localPath: string) => Promise<boolean>;
}

declare global {
  interface Window {
    desktopApi?: DesktopApi;
  }
}

export interface DesktopAppInfo {
  appName: string;
  appVersion: string;
  platform: string;
  electronVersion: string;
  chromeVersion: string;
  nodeVersion: string;
  backendUrl: string;
}

export interface DesktopApi {
  getAppInfo: () => Promise<DesktopAppInfo>;
  selectDirectory: () => Promise<string | null>;
  openExternal: (url: string) => Promise<boolean>;
}

declare global {
  interface Window {
    desktopApi?: DesktopApi;
  }
}

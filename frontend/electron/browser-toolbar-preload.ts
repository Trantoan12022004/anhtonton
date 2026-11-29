import { contextBridge, ipcRenderer } from "electron";

export interface InAppToolbarState {
  url: string;
  canGoBack: boolean;
  canGoForward: boolean;
  isLoading: boolean;
}

contextBridge.exposeInMainWorld("inAppToolbarApi", {
  getInitialState: (): Promise<InAppToolbarState | null> =>
    ipcRenderer.invoke("inapp-toolbar:get-state"),
  goBack: (): Promise<void> => ipcRenderer.invoke("inapp-toolbar:back"),
  goForward: (): Promise<void> => ipcRenderer.invoke("inapp-toolbar:forward"),
  reload: (): Promise<void> => ipcRenderer.invoke("inapp-toolbar:reload"),
  navigate: (url: string): Promise<boolean> => ipcRenderer.invoke("inapp-toolbar:navigate", url),
  copyUrl: (): Promise<string | null> => ipcRenderer.invoke("inapp-toolbar:copy-url"),
  onStateChange: (callback: (state: InAppToolbarState) => void) => {
    const listener = (_event: Electron.IpcRendererEvent, state: InAppToolbarState) => {
      callback(state);
    };
    ipcRenderer.on("inapp-toolbar:state", listener);
    return () => {
      ipcRenderer.removeListener("inapp-toolbar:state", listener);
    };
  },
});

import path from "node:path";
import { app, BrowserWindow, dialog, ipcMain, shell } from "electron";

const BACKEND_URL = process.env.BACKEND_URL || "http://127.0.0.1:8765";
const DEV_SERVER_URL = process.env.VITE_DEV_SERVER_URL || "http://127.0.0.1:5173";

interface InAppBrowserOptions {
  title?: string;
  width?: number;
  height?: number;
}

let mainWindow: BrowserWindow | null = null;

function parseSafeHttpUrl(rawUrl: string): string | null {
  if (typeof rawUrl !== "string") return null;
  try {
    const parsed = new URL(rawUrl);
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
      return null;
    }
    return parsed.toString();
  } catch {
    return null;
  }
}

function openInAppBrowserWindow(rawUrl: string, options?: InAppBrowserOptions): boolean {
  const safeUrl = parseSafeHttpUrl(rawUrl);
  if (!safeUrl) return false;

  const popup = new BrowserWindow({
    width: options?.width ?? 1040,
    height: options?.height ?? 720,
    minWidth: 640,
    minHeight: 480,
    title: options?.title ?? "Anhtonton Browser",
    backgroundColor: "#09090b",
    autoHideMenuBar: true,
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      partition: "persist:in-app-browser",
    },
  });

  popup.webContents.setWindowOpenHandler(({ url }) => {
    const targetUrl = parseSafeHttpUrl(url);
    if (targetUrl) {
      void popup.loadURL(targetUrl);
    }
    return { action: "deny" };
  });

  void popup.loadURL(safeUrl);
  return true;
}

function createMainWindow(): void {
  mainWindow = new BrowserWindow({
    width: 1280,
    height: 820,
    minWidth: 1024,
    minHeight: 680,
    backgroundColor: "#09090b",
    title: "Anhtonton Studio",
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });

  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    openInAppBrowserWindow(url);
    return { action: "deny" };
  });

  if (!app.isPackaged) {
    void mainWindow.loadURL(DEV_SERVER_URL);
  } else {
    void mainWindow.loadFile(path.join(__dirname, "..", "dist", "index.html"));
  }

  mainWindow.on("closed", () => {
    mainWindow = null;
  });
}

function registerIpcHandlers(): void {
  ipcMain.handle("app:get-info", () => ({
    appName: "Anhtonton Studio",
    appVersion: app.getVersion(),
    platform: process.platform,
    electronVersion: process.versions.electron,
    chromeVersion: process.versions.chrome,
    nodeVersion: process.versions.node,
    backendUrl: BACKEND_URL,
  }));

  ipcMain.handle("dialog:select-directory", async () => {
    if (!mainWindow) return null;
    const result = await dialog.showOpenDialog(mainWindow, {
      properties: ["openDirectory", "createDirectory"],
      title: "Chọn thư mục lưu trữ cục bộ",
    });
    if (result.canceled || result.filePaths.length === 0) {
      return null;
    }
    return result.filePaths[0];
  });

  ipcMain.handle("dialog:select-video-files", async () => {
    if (!mainWindow) return [];
    const result = await dialog.showOpenDialog(mainWindow, {
      properties: ["openFile", "multiSelections"],
      title: "Chọn 1 hoặc nhiều file video",
      filters: [
        { name: "Video Files", extensions: ["mp4", "mov", "mkv", "webm", "avi", "m4v"] },
        { name: "All Files", extensions: ["*"] },
      ],
    });
    if (result.canceled || result.filePaths.length === 0) {
      return [];
    }
    return result.filePaths;
  });

  ipcMain.handle(
    "browser:open-in-app",
    (_event, rawUrl: string, options?: InAppBrowserOptions) =>
      openInAppBrowserWindow(rawUrl, options),
  );

  // Kept for backward compatibility; always opens inside the in-app Chromium popup.
  ipcMain.handle("shell:open-external", (_event, rawUrl: string) =>
    openInAppBrowserWindow(rawUrl),
  );

  // Local file explorer reveal only (never for web URLs).
  ipcMain.handle("fs:reveal-in-explorer", async (_event, localPath: string) => {
    if (typeof localPath !== "string" || !localPath.trim()) return false;
    const normalized = path.resolve(localPath.trim());
    shell.showItemInFolder(normalized);
    return true;
  });
}

app.whenReady().then(() => {
  registerIpcHandlers();
  createMainWindow();

  app.on("activate", () => {
    if (BrowserWindow.getAllWindows().length === 0) {
      createMainWindow();
    }
  });
});

app.on("window-all-closed", () => {
  if (process.platform !== "darwin") {
    app.quit();
  }
});

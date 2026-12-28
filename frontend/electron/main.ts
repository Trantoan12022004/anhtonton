import { execFileSync, spawn, type ChildProcess } from "node:child_process";
import fs from "node:fs";
import http from "node:http";
import net from "node:net";
import path from "node:path";
import { app, BrowserWindow, clipboard, dialog, ipcMain, shell, WebContentsView } from "electron";
import {
  extractFacebookCommentLinkQueued,
  getElectronBridgeInfo,
  getFacebookSessionStatus,
  startElectronBridgeServer,
  stopElectronBridgeServer,
} from "./fb-bridge";
import { getTtdSessionStatus } from "./ttd-bridge";
import {
  hasDownloadedUpdate,
  initAutoUpdater,
  installDownloadedUpdateOnQuit,
  scheduleStartupUpdateCheck,
  stopAutoUpdaterTimers,
} from "./updater";

const DEFAULT_BACKEND_URL = process.env.BACKEND_URL || "http://127.0.0.1:8766";
const DEV_SERVER_URL = process.env.VITE_DEV_SERVER_URL || "http://127.0.0.1:5174";
const IN_APP_TOOLBAR_HEIGHT = 46;

let activeBackendUrl = DEFAULT_BACKEND_URL;
let backendProcess: ChildProcess | null = null;
let splashWindow: BrowserWindow | null = null;
let isShuttingDown = false;

interface InAppBrowserOptions {
  title?: string;
  width?: number;
  height?: number;
}

interface InAppBrowserEntry {
  popup: BrowserWindow;
  contentView: WebContentsView;
  currentUrl: string;
}

let mainWindow: BrowserWindow | null = null;
const inAppBrowserEntries = new Map<number, InAppBrowserEntry>();

function parseSafeHttpUrl(rawUrl: string, allowImplicitHttps = false): string | null {
  if (typeof rawUrl !== "string") return null;
  const trimmed = rawUrl.trim();
  if (!trimmed) return null;
  const hasScheme = /^[a-zA-Z][a-zA-Z0-9+.-]*:/.test(trimmed);
  const candidate = !hasScheme && allowImplicitHttps ? `https://${trimmed}` : trimmed;
  try {
    const parsed = new URL(candidate);
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
      return null;
    }
    return parsed.toString();
  } catch {
    return null;
  }
}

function buildToolbarHtml(initialUrl: string): string {
  const escapedUrl = initialUrl
    .replace(/&/g, "&amp;")
    .replace(/"/g, "&quot;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");

  return `<!DOCTYPE html>
<html lang="vi">
<head>
<meta charset="UTF-8" />
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  html, body {
    width: 100%;
    height: ${IN_APP_TOOLBAR_HEIGHT}px;
    overflow: hidden;
    background: #18181b;
    color: #f4f4f5;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    user-select: none;
  }
  .bar {
    display: flex;
    align-items: center;
    gap: 6px;
    height: ${IN_APP_TOOLBAR_HEIGHT}px;
    padding: 0 10px;
    border-bottom: 1px solid #27272a;
  }
  .nav-btn {
    width: 30px;
    height: 30px;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    border: 1px solid #27272a;
    border-radius: 7px;
    background: #09090b;
    color: #e4e4e7;
    font-size: 14px;
    cursor: pointer;
    flex-shrink: 0;
    transition: background 0.12s, color 0.12s;
  }
  .nav-btn:hover:not(:disabled) { background: #27272a; color: #ffffff; }
  .nav-btn:disabled { opacity: 0.35; cursor: default; }
  .url-form {
    flex: 1;
    display: flex;
    min-width: 0;
  }
  .url-input {
    width: 100%;
    height: 30px;
    border-radius: 8px;
    border: 1px solid #3f3f46;
    background: #09090b;
    color: #e4e4e7;
    font-family: Consolas, "Cascadia Code", monospace;
    font-size: 12px;
    padding: 0 10px;
    outline: none;
  }
  .url-input:focus { border-color: #6366f1; color: #ffffff; }
  .copy-btn {
    height: 30px;
    padding: 0 12px;
    display: inline-flex;
    align-items: center;
    gap: 6px;
    border: 1px solid rgba(99, 102, 241, 0.45);
    border-radius: 8px;
    background: #4f46e5;
    color: #ffffff;
    font-size: 12px;
    font-weight: 600;
    cursor: pointer;
    flex-shrink: 0;
    transition: background 0.15s, border-color 0.15s;
  }
  .copy-btn:hover { background: #6366f1; }
  .copy-btn.copied {
    background: #059669;
    border-color: rgba(16, 185, 129, 0.6);
  }
</style>
</head>
<body>
  <div class="bar">
    <button id="btn-back" class="nav-btn" type="button" title="Quay lại" disabled>&#8592;</button>
    <button id="btn-fwd" class="nav-btn" type="button" title="Tiến tới" disabled>&#8594;</button>
    <button id="btn-reload" class="nav-btn" type="button" title="Tải lại">&#8635;</button>
    <form id="url-form" class="url-form">
      <input id="url-input" class="url-input" type="text" value="${escapedUrl}" spellcheck="false" />
    </form>
    <button id="btn-copy" class="copy-btn" type="button" title="Sao chép đường dẫn hiện tại">
      <span id="copy-label">Sao chép link</span>
    </button>
  </div>
  <script>
    const api = window.inAppToolbarApi;
    const btnBack = document.getElementById("btn-back");
    const btnFwd = document.getElementById("btn-fwd");
    const btnReload = document.getElementById("btn-reload");
    const urlForm = document.getElementById("url-form");
    const urlInput = document.getElementById("url-input");
    const btnCopy = document.getElementById("btn-copy");
    const copyLabel = document.getElementById("copy-label");
    let copyTimer = null;

    function applyState(st) {
      if (!st) return;
      if (document.activeElement !== urlInput && st.url) {
        urlInput.value = st.url;
      }
      btnBack.disabled = !st.canGoBack;
      btnFwd.disabled = !st.canGoForward;
      btnReload.textContent = st.isLoading ? "✕" : "↻";
    }

    btnBack.addEventListener("click", () => api && api.goBack());
    btnFwd.addEventListener("click", () => api && api.goForward());
    btnReload.addEventListener("click", () => api && api.reload());
    urlInput.addEventListener("focus", () => urlInput.select());
    urlForm.addEventListener("submit", (e) => {
      e.preventDefault();
      if (api && urlInput.value.trim()) {
        api.navigate(urlInput.value.trim());
        urlInput.blur();
      }
    });
    btnCopy.addEventListener("click", async () => {
      if (!api) return;
      const copied = await api.copyUrl();
      if (copied) {
        btnCopy.classList.add("copied");
        copyLabel.textContent = "✓ Đã sao chép";
        if (copyTimer) clearTimeout(copyTimer);
        copyTimer = setTimeout(() => {
          btnCopy.classList.remove("copied");
          copyLabel.textContent = "Sao chép link";
        }, 1800);
      }
    });

    if (api) {
      api.onStateChange(applyState);
      api.getInitialState().then(applyState);
    }
  </script>
</body>
</html>`;
}

function getToolbarState(entry: InAppBrowserEntry) {
  const wc = entry.contentView.webContents;
  const liveUrl = wc.getURL() || entry.currentUrl;
  return {
    url: liveUrl,
    canGoBack: wc.navigationHistory.canGoBack(),
    canGoForward: wc.navigationHistory.canGoForward(),
    isLoading: wc.isLoading(),
  };
}

function openInAppBrowserWindow(rawUrl: string, options?: InAppBrowserOptions): boolean {
  const safeUrl = parseSafeHttpUrl(rawUrl);
  if (!safeUrl) return false;

  const width = options?.width ?? 1080;
  const height = options?.height ?? 760;
  const baseTitle = options?.title ?? "Anhtonton Browser";

  const popup = new BrowserWindow({
    width,
    height,
    minWidth: 640,
    minHeight: 480,
    title: baseTitle,
    backgroundColor: "#09090b",
    autoHideMenuBar: true,
    webPreferences: {
      preload: path.join(__dirname, "browser-toolbar-preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });

  const contentView = new WebContentsView({
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      partition: "persist:in-app-browser",
    },
  });

  popup.contentView.addChildView(contentView);

  const entry: InAppBrowserEntry = {
    popup,
    contentView,
    currentUrl: safeUrl,
  };
  const toolbarSenderId = popup.webContents.id;
  inAppBrowserEntries.set(toolbarSenderId, entry);

  const layoutContentView = () => {
    if (popup.isDestroyed()) return;
    const [cw, ch] = popup.getContentSize();
    contentView.setBounds({
      x: 0,
      y: IN_APP_TOOLBAR_HEIGHT,
      width: Math.max(0, cw),
      height: Math.max(0, ch - IN_APP_TOOLBAR_HEIGHT),
    });
  };

  const pushToolbarState = () => {
    if (popup.isDestroyed() || contentView.webContents.isDestroyed()) return;
    const liveUrl = contentView.webContents.getURL();
    if (liveUrl) {
      entry.currentUrl = liveUrl;
    }
    popup.webContents.send("inapp-toolbar:state", getToolbarState(entry));
  };

  layoutContentView();
  popup.on("resize", layoutContentView);
  popup.on("maximize", layoutContentView);
  popup.on("unmaximize", layoutContentView);

  contentView.webContents.setWindowOpenHandler(({ url }) => {
    const targetUrl = parseSafeHttpUrl(url);
    if (targetUrl) {
      void contentView.webContents.loadURL(targetUrl);
    }
    return { action: "deny" };
  });

  contentView.webContents.on("did-navigate", (_event, url) => {
    entry.currentUrl = url;
    pushToolbarState();
  });
  contentView.webContents.on("did-navigate-in-page", (_event, url) => {
    entry.currentUrl = url;
    pushToolbarState();
  });
  contentView.webContents.on("did-redirect-navigation", (_event, url) => {
    entry.currentUrl = url;
    pushToolbarState();
  });
  contentView.webContents.on("did-start-loading", pushToolbarState);
  contentView.webContents.on("did-stop-loading", pushToolbarState);
  contentView.webContents.on("page-title-updated", (_event, title) => {
    if (!popup.isDestroyed() && title) {
      popup.setTitle(`${title} — Anhtonton Browser`);
    }
  });

  popup.on("closed", () => {
    inAppBrowserEntries.delete(toolbarSenderId);
  });

  const toolbarHtml = buildToolbarHtml(safeUrl);
  void popup.loadURL(`data:text/html;charset=utf-8,${encodeURIComponent(toolbarHtml)}`);
  void contentView.webContents.loadURL(safeUrl);
  return true;
}

function createMainWindow(): void {
  mainWindow = new BrowserWindow({
    width: 1280,
    height: 820,
    minWidth: 1024,
    minHeight: 680,
    backgroundColor: "#09090b",
    title: "AutoReel Studio Lite",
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
    appName: "AutoReel Studio Lite",
    appVersion: app.getVersion(),
    platform: process.platform,
    electronVersion: process.versions.electron,
    chromeVersion: process.versions.chrome,
    nodeVersion: process.versions.node,
    backendUrl: activeBackendUrl,
  }));

  ipcMain.handle(
    "dialog:select-directory",
    async (_event, options?: { title?: string; defaultPath?: string }) => {
      if (!mainWindow) return null;
      let safeDefaultPath: string | undefined;
      if (options?.defaultPath && options.defaultPath.trim()) {
        try {
          const candidate = path.resolve(options.defaultPath.trim());
          if (fs.existsSync(candidate) && fs.statSync(candidate).isDirectory()) {
            safeDefaultPath = candidate;
          }
        } catch {
          safeDefaultPath = undefined;
        }
      }
      const result = await dialog.showOpenDialog(mainWindow, {
        properties: ["openDirectory", "createDirectory"],
        title: options?.title?.trim() || "Chọn thư mục lưu trữ cục bộ",
        ...(safeDefaultPath ? { defaultPath: safeDefaultPath } : {}),
      });
      if (result.canceled || result.filePaths.length === 0) {
        return null;
      }
      return result.filePaths[0];
    },
  );

  ipcMain.handle(
    "dialog:select-video-files",
    async (_event, options?: { title?: string; defaultPath?: string }) => {
      if (!mainWindow) return [];
      let safeDefaultPath: string | undefined;
      if (options?.defaultPath && options.defaultPath.trim()) {
        try {
          const candidate = path.resolve(options.defaultPath.trim());
          if (fs.existsSync(candidate) && fs.statSync(candidate).isDirectory()) {
            safeDefaultPath = candidate;
          }
        } catch {
          safeDefaultPath = undefined;
        }
      }
      const result = await dialog.showOpenDialog(mainWindow, {
        properties: ["openFile", "multiSelections"],
        title: options?.title?.trim() || "Chọn 1 hoặc nhiều file video",
        ...(safeDefaultPath ? { defaultPath: safeDefaultPath } : {}),
        filters: [
          { name: "Video Files", extensions: ["mp4", "mov", "mkv", "webm", "avi", "m4v"] },
          { name: "All Files", extensions: ["*"] },
        ],
      });
      if (result.canceled || result.filePaths.length === 0) {
        return [];
      }
      return result.filePaths;
    },
  );

  ipcMain.handle(
    "browser:open-in-app",
    (_event, rawUrl: string, options?: InAppBrowserOptions) =>
      openInAppBrowserWindow(rawUrl, options),
  );

  // Kept for backward compatibility; always opens inside the in-app Chromium popup.
  ipcMain.handle("shell:open-external", (_event, rawUrl: string) =>
    openInAppBrowserWindow(rawUrl),
  );

  // In-app Chromium toolbar IPC handlers
  ipcMain.handle("inapp-toolbar:get-state", (event) => {
    const entry = inAppBrowserEntries.get(event.sender.id);
    if (!entry || entry.contentView.webContents.isDestroyed()) return null;
    return getToolbarState(entry);
  });

  ipcMain.handle("inapp-toolbar:back", (event) => {
    const entry = inAppBrowserEntries.get(event.sender.id);
    if (entry && !entry.contentView.webContents.isDestroyed()) {
      entry.contentView.webContents.navigationHistory.goBack();
    }
  });

  ipcMain.handle("inapp-toolbar:forward", (event) => {
    const entry = inAppBrowserEntries.get(event.sender.id);
    if (entry && !entry.contentView.webContents.isDestroyed()) {
      entry.contentView.webContents.navigationHistory.goForward();
    }
  });

  ipcMain.handle("inapp-toolbar:reload", (event) => {
    const entry = inAppBrowserEntries.get(event.sender.id);
    if (!entry || entry.contentView.webContents.isDestroyed()) return;
    if (entry.contentView.webContents.isLoading()) {
      entry.contentView.webContents.stop();
    } else {
      entry.contentView.webContents.reload();
    }
  });

  ipcMain.handle("inapp-toolbar:navigate", (event, rawUrl: string) => {
    const entry = inAppBrowserEntries.get(event.sender.id);
    if (!entry || entry.contentView.webContents.isDestroyed()) return false;
    const safeUrl = parseSafeHttpUrl(rawUrl, true);
    if (!safeUrl) return false;
    entry.currentUrl = safeUrl;
    void entry.contentView.webContents.loadURL(safeUrl);
    return true;
  });

  ipcMain.handle("inapp-toolbar:copy-url", (event) => {
    const entry = inAppBrowserEntries.get(event.sender.id);
    if (!entry || entry.contentView.webContents.isDestroyed()) return null;
    const urlToCopy = entry.contentView.webContents.getURL() || entry.currentUrl;
    if (!urlToCopy) return null;
    clipboard.writeText(urlToCopy);
    return urlToCopy;
  });

  // Local file explorer reveal only (never for web URLs).
  ipcMain.handle("fs:reveal-in-explorer", async (_event, localPath: string) => {
    if (typeof localPath !== "string" || !localPath.trim()) return false;
    const normalized = path.resolve(localPath.trim());
    shell.showItemInFolder(normalized);
    return true;
  });

  // Open an existing local directory in File Explorer (never for web URLs).
  ipcMain.handle("fs:open-local-folder", async (_event, localPath: string) => {
    if (typeof localPath !== "string" || !localPath.trim()) return false;
    const normalized = path.resolve(localPath.trim());
    if (!fs.existsSync(normalized)) {
      fs.mkdirSync(normalized, { recursive: true });
    }
    const err = await shell.openPath(normalized);
    return !err;
  });

  // Facebook in-app browser session & comment link extraction IPC
  ipcMain.handle("fb:get-session-status", () => getFacebookSessionStatus());
  ipcMain.handle("fb:extract-comment-link", (_event, url: string, timeoutMs?: number) =>
    extractFacebookCommentLinkQueued(url, timeoutMs),
  );
  ipcMain.handle("ttd:get-session-status", () => getTtdSessionStatus());
  ipcMain.handle("bridge:get-info", () => getElectronBridgeInfo());
}

function isPortAvailable(port: number): Promise<boolean> {
  return new Promise((resolve) => {
    const server = net.createServer();
    server.once("error", () => resolve(false));
    server.once("listening", () => {
      server.close(() => resolve(true));
    });
    server.listen(port, "127.0.0.1");
  });
}

async function findFreeBackendPort(preferred = 8766): Promise<number> {
  if (await isPortAvailable(preferred)) {
    return preferred;
  }
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.once("error", reject);
    server.once("listening", () => {
      const addr = server.address();
      const port = typeof addr === "object" && addr ? addr.port : preferred + 1;
      server.close(() => resolve(port));
    });
    server.listen(0, "127.0.0.1");
  });
}

function httpGetOk(urlStr: string, timeoutMs = 1500): Promise<boolean> {
  return new Promise((resolve) => {
    const req = http.get(urlStr, { timeout: timeoutMs }, (res) => {
      res.resume();
      resolve((res.statusCode ?? 0) >= 200 && (res.statusCode ?? 0) < 300);
    });
    req.on("error", () => resolve(false));
    req.on("timeout", () => {
      req.destroy();
      resolve(false);
    });
  });
}

function createSplashWindow(): BrowserWindow {
  const win = new BrowserWindow({
    width: 420,
    height: 220,
    frame: false,
    resizable: false,
    center: true,
    backgroundColor: "#09090b",
    show: true,
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });
  const html = `<!DOCTYPE html><html lang="vi"><head><meta charset="UTF-8"><style>
    body{margin:0;height:100vh;display:flex;flex-direction:column;align-items:center;justify-content:center;
    background:#09090b;color:#f4f4f5;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;
    border:1px solid #27272a;border-radius:12px;box-sizing:border-box;user-select:none;}
    .spin{width:30px;height:30px;border:3px solid #27272a;border-top-color:#6366f1;border-radius:50%;animation:s .8s linear infinite;}
    @keyframes s{to{transform:rotate(360deg)}}
    h1{font-size:16px;margin:14px 0 4px;font-weight:600;}
    p{font-size:12px;color:#a1a1aa;margin:0;}
  </style></head><body><div class="spin"></div><h1>AutoReel Studio Lite</h1><p>Đang khởi động dịch vụ nền &amp; đồng bộ dữ liệu...</p></body></html>`;
  void win.loadURL(`data:text/html;charset=utf-8,${encodeURIComponent(html)}`);
  return win;
}

async function startPackagedBackend(): Promise<boolean> {
  const backendExe = path.join(process.resourcesPath, "backend", "anhtonton-backend.exe");
  if (!fs.existsSync(backendExe)) {
    dialog.showErrorBox(
      "Thiếu thành phần Backend",
      `Không tìm thấy file dịch vụ nền:\n${backendExe}`,
    );
    return false;
  }

  const port = await findFreeBackendPort(8766);
  activeBackendUrl = `http://127.0.0.1:${port}`;

  const userDataDir = app.getPath("userData");
  const dataDir = path.join(userDataDir, "data");
  const mediaDir = path.join(dataDir, "media");
  const toolsDir = path.join(userDataDir, "tools");
  const dbPath = path.join(dataDir, "anhtonton.db");
  fs.mkdirSync(dataDir, { recursive: true });
  fs.mkdirSync(mediaDir, { recursive: true });
  fs.mkdirSync(toolsDir, { recursive: true });

  const bundledFfmpeg = path.join(process.resourcesPath, "bin", "ffmpeg.exe");
  const bundledFfprobe = path.join(process.resourcesPath, "bin", "ffprobe.exe");

  const bridge = getElectronBridgeInfo();
  const env: NodeJS.ProcessEnv = {
    ...process.env,
    APP_ENV: "production",
    API_HOST: "127.0.0.1",
    API_PORT: String(port),
    APP_DATA_DIR: userDataDir,
    DATABASE_URL: `sqlite:///${dbPath.replace(/\\/g, "/")}`,
    MEDIA_DIR: mediaDir,
    TOOLS_DIR: toolsDir,
    FFMPEG_PATH: fs.existsSync(bundledFfmpeg) ? bundledFfmpeg : "ffmpeg",
    FFPROBE_PATH: fs.existsSync(bundledFfprobe) ? bundledFfprobe : "ffprobe",
    LEGACY_LITE_USER_DATA_DIR: path.join(app.getPath("appData"), "anhtonton-frontend"),
    ...(bridge
      ? {
          ELECTRON_BRIDGE_URL: bridge.url,
          ELECTRON_BRIDGE_TOKEN: bridge.token,
        }
      : {}),
  };

  backendProcess = spawn(backendExe, [], {
    cwd: path.dirname(backendExe),
    env,
    windowsHide: true,
    stdio: "ignore",
  });

  let exitedEarly = false;
  backendProcess.once("exit", () => {
    exitedEarly = true;
    backendProcess = null;
  });

  const healthUrl = `${activeBackendUrl}/api/v1/health`;
  const deadline = Date.now() + 40_000;
  while (Date.now() < deadline) {
    if (exitedEarly) break;
    if (await httpGetOk(healthUrl, 1200)) {
      return true;
    }
    await new Promise((r) => setTimeout(r, 350));
  }

  const logPath = path.join(userDataDir, "logs", "backend.log");
  const res = await dialog.showMessageBox({
    type: "error",
    title: "Không khởi động được Backend",
    message: "Dịch vụ nền AutoReel Studio Lite không phản hồi sau 40 giây.",
    detail: `Kiểm tra file log tại:\n${logPath}`,
    buttons: ["Mở file log", "Đóng"],
    defaultId: 0,
  });
  if (res.response === 0 && fs.existsSync(logPath)) {
    shell.showItemInFolder(logPath);
  }
  return false;
}

function killBackendProcessTreeSync(): void {
  const proc = backendProcess;
  backendProcess = null;
  if (!proc || !proc.pid) return;
  try {
    if (process.platform === "win32") {
      execFileSync("taskkill", ["/pid", String(proc.pid), "/T", "/F"], {
        windowsHide: true,
        stdio: "ignore",
        timeout: 4000,
      });
    } else {
      proc.kill("SIGTERM");
    }
  } catch {
    // Process may already have exited
  }
}

async function prepareForCleanShutdown(reason: "exit" | "update"): Promise<void> {
  stopAutoUpdaterTimers();
  stopElectronBridgeServer();
  killBackendProcessTreeSync();
  if (reason === "update") {
    // Brief pause so Windows releases file locks inside resources/backend before NSIS overwrites files
    await new Promise((r) => setTimeout(r, 500));
  }
}

app.setName(app.isPackaged ? "AutoReel Studio Lite" : "AutoReel Studio Lite Dev");

const gotSingleInstanceLock = app.requestSingleInstanceLock();
if (!gotSingleInstanceLock) {
  app.quit();
} else {
  app.on("second-instance", () => {
    if (mainWindow) {
      if (mainWindow.isMinimized()) mainWindow.restore();
      mainWindow.focus();
    }
  });

  app.whenReady().then(async () => {
    try {
      await startElectronBridgeServer();
    } catch {
      // Non-fatal: backend still runs Tier-1 HTML/caption scanning without bridge
    }
    registerIpcHandlers();
    initAutoUpdater({
      backendUrl: DEFAULT_BACKEND_URL,
      getMainWindow: () => mainWindow,
      prepareBeforeUpdateInstall: () => prepareForCleanShutdown("update"),
      markInstallingUpdate: () => {
        isShuttingDown = true;
      },
    });

    if (app.isPackaged) {
      splashWindow = createSplashWindow();
      const ok = await startPackagedBackend();
      if (splashWindow && !splashWindow.isDestroyed()) {
        splashWindow.close();
      }
      splashWindow = null;
      if (!ok) {
        killBackendProcessTreeSync();
        app.quit();
        return;
      }
    }

    createMainWindow();
    scheduleStartupUpdateCheck();

    app.on("activate", () => {
      if (BrowserWindow.getAllWindows().length === 0) {
        createMainWindow();
      }
    });
  });

  app.on("before-quit", (event) => {
    if (isShuttingDown) return;
    isShuttingDown = true;
    event.preventDefault();
    void (async () => {
      if (hasDownloadedUpdate()) {
        const installed = await installDownloadedUpdateOnQuit();
        if (installed) {
          return;
        }
      }
      await prepareForCleanShutdown("exit");
      app.quit();
    })();
  });

  app.on("window-all-closed", () => {
    if (process.platform !== "darwin") {
      app.quit();
    }
  });
}

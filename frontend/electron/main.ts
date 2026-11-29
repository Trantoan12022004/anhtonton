import path from "node:path";
import { app, BrowserWindow, clipboard, dialog, ipcMain, shell, WebContentsView } from "electron";

const BACKEND_URL = process.env.BACKEND_URL || "http://127.0.0.1:8765";
const DEV_SERVER_URL = process.env.VITE_DEV_SERVER_URL || "http://127.0.0.1:5173";
const IN_APP_TOOLBAR_HEIGHT = 46;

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

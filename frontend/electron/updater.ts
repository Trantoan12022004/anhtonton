import { app, type BrowserWindow, ipcMain } from "electron";
import { autoUpdater, type ProgressInfo, type UpdateInfo } from "electron-updater";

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
}

interface UpdaterHooks {
  getMainWindow: () => BrowserWindow | null;
  prepareBeforeUpdateInstall: () => Promise<void>;
  markInstallingUpdate: () => void;
}

let updaterStatus: UpdaterStatus = {
  phase: app.isPackaged ? "idle" : "dev-disabled",
  currentVersion: app.getVersion(),
  availableVersion: null,
  releaseNotes: null,
  releaseDate: null,
  percent: 0,
  transferredBytes: 0,
  totalBytes: 0,
  bytesPerSecond: 0,
  error: null,
  autoInstallAfterDownload: true,
};

let hooksRef: UpdaterHooks | null = null;
let initialized = false;
let isInstalling = false;
let checkIntervalTimer: NodeJS.Timeout | null = null;

function formatReleaseNotes(raw: UpdateInfo["releaseNotes"]): string | null {
  if (!raw) return null;
  if (typeof raw === "string") {
    return raw.replace(/<[^>]+>/g, " ").replace(/\s+\n/g, "\n").trim() || null;
  }
  if (Array.isArray(raw)) {
    const joined = raw
      .map((entry) => {
        const note = typeof entry?.note === "string" ? entry.note.replace(/<[^>]+>/g, " ").trim() : "";
        return note ? `${entry.version ? `v${entry.version}: ` : ""}${note}` : "";
      })
      .filter(Boolean)
      .join("\n");
    return joined || null;
  }
  return null;
}

function broadcastStatus(): void {
  const win = hooksRef?.getMainWindow();
  if (win && !win.isDestroyed()) {
    win.webContents.send("updater:status-changed", updaterStatus);
  }
}

function patchStatus(partial: Partial<UpdaterStatus>): void {
  updaterStatus = { ...updaterStatus, ...partial };
  broadcastStatus();
}

async function runQuitAndInstall(): Promise<boolean> {
  if (!app.isPackaged || updaterStatus.phase !== "downloaded" || isInstalling) {
    return false;
  }
  isInstalling = true;
  try {
    if (hooksRef) {
      hooksRef.markInstallingUpdate();
      await hooksRef.prepareBeforeUpdateInstall();
    }
    // Silent NSIS update (/S) + force auto-relaunch (--force-run) after install completes
    autoUpdater.quitAndInstall(true, true);
    return true;
  } catch (err) {
    isInstalling = false;
    patchStatus({
      phase: "error",
      error: err instanceof Error ? err.message : String(err),
    });
    return false;
  }
}

export async function checkForUpdatesManual(): Promise<UpdaterStatus> {
  if (!app.isPackaged) {
    patchStatus({
      phase: "dev-disabled",
      currentVersion: app.getVersion(),
      error: null,
    });
    return updaterStatus;
  }
  if (updaterStatus.phase === "downloading" || updaterStatus.phase === "downloaded") {
    return updaterStatus;
  }
  try {
    patchStatus({ phase: "checking", error: null });
    await autoUpdater.checkForUpdates();
  } catch (err) {
    patchStatus({
      phase: "error",
      error: err instanceof Error ? err.message : String(err),
    });
  }
  return updaterStatus;
}

export function initAutoUpdater(hooks: UpdaterHooks): void {
  hooksRef = hooks;
  if (initialized) return;
  initialized = true;

  updaterStatus = {
    ...updaterStatus,
    phase: app.isPackaged ? "idle" : "dev-disabled",
    currentVersion: app.getVersion(),
  };

  // Register IPC handlers in both dev and packaged modes
  ipcMain.handle("updater:get-status", () => updaterStatus);

  ipcMain.handle("updater:check", async () => {
    return checkForUpdatesManual();
  });

  ipcMain.handle("updater:download", async (_event, autoInstall = true) => {
    if (!app.isPackaged) return false;
    if (updaterStatus.phase === "downloaded") {
      if (autoInstall) {
        return runQuitAndInstall();
      }
      return true;
    }
    if (updaterStatus.phase !== "available" && updaterStatus.phase !== "error") {
      return false;
    }
    patchStatus({
      phase: "downloading",
      percent: 0,
      transferredBytes: 0,
      totalBytes: 0,
      bytesPerSecond: 0,
      error: null,
      autoInstallAfterDownload: Boolean(autoInstall),
    });
    try {
      await autoUpdater.downloadUpdate();
      return true;
    } catch (err) {
      patchStatus({
        phase: "error",
        error: err instanceof Error ? err.message : String(err),
      });
      return false;
    }
  });

  ipcMain.handle("updater:quit-and-install", async () => {
    return runQuitAndInstall();
  });

  if (!app.isPackaged) {
    return;
  }

  const isDevChannel = /-dev\./i.test(app.getVersion());
  autoUpdater.channel = isDevChannel ? "dev" : "latest";
  autoUpdater.allowPrerelease = isDevChannel;
  autoUpdater.autoDownload = false;
  autoUpdater.autoInstallOnAppQuit = false;
  autoUpdater.allowDowngrade = false;

  autoUpdater.on("checking-for-update", () => {
    patchStatus({ phase: "checking", error: null });
  });

  autoUpdater.on("update-available", (info: UpdateInfo) => {
    patchStatus({
      phase: "available",
      availableVersion: info.version,
      releaseNotes: formatReleaseNotes(info.releaseNotes),
      releaseDate: info.releaseDate ?? null,
      percent: 0,
      error: null,
    });
  });

  autoUpdater.on("update-not-available", () => {
    patchStatus({
      phase: "not-available",
      availableVersion: null,
      releaseNotes: null,
      releaseDate: null,
      percent: 0,
      error: null,
    });
  });

  autoUpdater.on("download-progress", (progress: ProgressInfo) => {
    patchStatus({
      phase: "downloading",
      percent: Math.round((progress.percent || 0) * 10) / 10,
      transferredBytes: progress.transferred || 0,
      totalBytes: progress.total || 0,
      bytesPerSecond: progress.bytesPerSecond || 0,
      error: null,
    });
  });

  autoUpdater.on("update-downloaded", (info: UpdateInfo) => {
    patchStatus({
      phase: "downloaded",
      availableVersion: info.version,
      releaseNotes: formatReleaseNotes(info.releaseNotes) ?? updaterStatus.releaseNotes,
      releaseDate: info.releaseDate ?? updaterStatus.releaseDate,
      percent: 100,
      error: null,
    });

    if (updaterStatus.autoInstallAfterDownload) {
      setTimeout(() => {
        void runQuitAndInstall();
      }, 900);
    }
  });

  autoUpdater.on("error", (err: Error) => {
    patchStatus({
      phase: "error",
      error: err?.message || "Lỗi kiểm tra hoặc tải bản cập nhật.",
    });
  });

  // Initial silent check 6s after startup, then every 4 hours
  setTimeout(() => {
    void checkForUpdatesManual();
  }, 6000);

  checkIntervalTimer = setInterval(() => {
    void checkForUpdatesManual();
  }, 4 * 60 * 60 * 1000);
}

export function stopAutoUpdaterTimers(): void {
  if (checkIntervalTimer) {
    clearInterval(checkIntervalTimer);
    checkIntervalTimer = null;
  }
}

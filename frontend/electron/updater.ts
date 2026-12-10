import http from "node:http";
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
  deferredBecauseBusy?: boolean;
  statusNotice?: string | null;
}

interface UpdaterHooks {
  backendUrl: string;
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
  autoInstallAfterDownload: false,
  deferredBecauseBusy: false,
  statusNotice: null,
};

let hooksRef: UpdaterHooks | null = null;
let initialized = false;
let isInstalling = false;
let startupAutoInstallPending = false;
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

async function checkBackendHasActiveJobs(
  backendUrl: string,
  failSafeWhenUnreachable: boolean,
): Promise<boolean> {
  if (!backendUrl) return failSafeWhenUnreachable;
  return new Promise<boolean>((resolve) => {
    let settled = false;
    const finish = (val: boolean) => {
      if (!settled) {
        settled = true;
        resolve(val);
      }
    };
    try {
      const req = http.get(
        `${backendUrl.replace(/\/+$/, "")}/api/v1/health/active-jobs`,
        { timeout: 2500 },
        (res) => {
          let raw = "";
          res.setEncoding("utf8");
          res.on("data", (chunk) => {
            raw += chunk;
          });
          res.on("end", () => {
            if (res.statusCode && res.statusCode >= 200 && res.statusCode < 300) {
              try {
                const parsed = JSON.parse(raw) as { has_active_jobs?: boolean };
                finish(Boolean(parsed.has_active_jobs));
                return;
              } catch {
                finish(failSafeWhenUnreachable);
                return;
              }
            }
            finish(failSafeWhenUnreachable);
          });
        },
      );
      req.on("timeout", () => {
        req.destroy();
        finish(failSafeWhenUnreachable);
      });
      req.on("error", () => {
        finish(failSafeWhenUnreachable);
      });
    } catch {
      finish(failSafeWhenUnreachable);
    }
  });
}

async function runQuitAndInstall(relaunchAfterInstall = true): Promise<boolean> {
  if (!app.isPackaged || updaterStatus.phase !== "downloaded" || isInstalling) {
    return false;
  }
  isInstalling = true;
  try {
    if (hooksRef) {
      hooksRef.markInstallingUpdate();
      await hooksRef.prepareBeforeUpdateInstall();
    }
    // Silent NSIS update (/S); relaunch only when explicitly requested or on idle startup auto-update
    autoUpdater.quitAndInstall(true, relaunchAfterInstall);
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

export function hasDownloadedUpdate(): boolean {
  return app.isPackaged && updaterStatus.phase === "downloaded" && !isInstalling;
}

export async function installDownloadedUpdateOnQuit(): Promise<boolean> {
  if (!hasDownloadedUpdate()) {
    return false;
  }
  return runQuitAndInstall(false);
}

export async function checkForUpdatesManual(isStartupCheck = false): Promise<UpdaterStatus> {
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
  if (isStartupCheck) {
    startupAutoInstallPending = true;
  }
  try {
    patchStatus({ phase: "checking", error: null, deferredBecauseBusy: false });
    await autoUpdater.checkForUpdates();
  } catch (err) {
    startupAutoInstallPending = false;
    patchStatus({
      phase: "error",
      error: err instanceof Error ? err.message : String(err),
    });
  }
  return updaterStatus;
}

export function scheduleStartupUpdateCheck(): void {
  if (!app.isPackaged) return;
  setTimeout(() => {
    void checkForUpdatesManual(true);
  }, 1500);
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
    startupAutoInstallPending = false;
    return checkForUpdatesManual(false);
  });

  ipcMain.handle("updater:download", async (_event, autoInstall = true) => {
    if (!app.isPackaged) return false;
    startupAutoInstallPending = false;
    if (updaterStatus.phase === "downloaded") {
      if (autoInstall) {
        return runQuitAndInstall(true);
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
      deferredBecauseBusy: false,
      statusNotice: null,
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
    return runQuitAndInstall(true);
  });

  if (!app.isPackaged) {
    return;
  }

  autoUpdater.channel = "lite";
  autoUpdater.allowPrerelease = true;
  autoUpdater.autoDownload = true;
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
      autoInstallAfterDownload: startupAutoInstallPending,
      deferredBecauseBusy: false,
      statusNotice: startupAutoInstallPending
        ? "Phát hiện bản mới — đang tải để tự động cập nhật (nếu chưa có job chạy)..."
        : "Phát hiện bản mới — đang tải ngầm sẵn để cài khi đóng ứng dụng...",
    });
  });

  autoUpdater.on("update-not-available", () => {
    startupAutoInstallPending = false;
    patchStatus({
      phase: "not-available",
      availableVersion: null,
      releaseNotes: null,
      releaseDate: null,
      percent: 0,
      error: null,
      deferredBecauseBusy: false,
      statusNotice: null,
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
    const shouldTryAutoInstall = startupAutoInstallPending || updaterStatus.autoInstallAfterDownload;
    startupAutoInstallPending = false;

    patchStatus({
      phase: "downloaded",
      availableVersion: info.version,
      releaseNotes: formatReleaseNotes(info.releaseNotes) ?? updaterStatus.releaseNotes,
      releaseDate: info.releaseDate ?? updaterStatus.releaseDate,
      percent: 100,
      error: null,
    });

    if (!shouldTryAutoInstall) {
      patchStatus({
        deferredBecauseBusy: false,
        statusNotice:
          "Đã tải sẵn bản cập nhật mới — ứng dụng sẽ tự động cài đặt ngay khi bạn đóng app.",
      });
      return;
    }

    void (async () => {
      const busyNow = await checkBackendHasActiveJobs(
        hooksRef?.backendUrl || "",
        true,
      );
      if (busyNow) {
        patchStatus({
          autoInstallAfterDownload: false,
          deferredBecauseBusy: true,
          statusNotice:
            "Đang có job chạy — tạm hoãn khởi động lại. Bản mới đã sẵn sàng và sẽ tự cài khi bạn đóng ứng dụng.",
        });
        return;
      }

      patchStatus({
        deferredBecauseBusy: false,
        statusNotice: "Không có job đang chạy — đang tự động cài đặt bản cập nhật và mở lại app...",
      });

      setTimeout(() => {
        void (async () => {
          const busyRightBeforeQuit = await checkBackendHasActiveJobs(
            hooksRef?.backendUrl || "",
            true,
          );
          if (busyRightBeforeQuit) {
            patchStatus({
              autoInstallAfterDownload: false,
              deferredBecauseBusy: true,
              statusNotice:
                "Phát hiện job vừa được khởi chạy — tạm hoãn cài đặt. Sẽ tự cài khi bạn đóng app.",
            });
            return;
          }
          await runQuitAndInstall(true);
        })();
      }, 900);
    })();
  });

  autoUpdater.on("error", (err: Error) => {
    startupAutoInstallPending = false;
    patchStatus({
      phase: "error",
      error: err?.message || "Lỗi kiểm tra hoặc tải bản cập nhật.",
    });
  });

  // Background check every 4 hours while app stays open (auto-downloads for install on quit)
  checkIntervalTimer = setInterval(() => {
    void checkForUpdatesManual(false);
  }, 4 * 60 * 60 * 1000);
}

export function stopAutoUpdaterTimers(): void {
  if (checkIntervalTimer) {
    clearInterval(checkIntervalTimer);
    checkIntervalTimer = null;
  }
}

import { useCallback, useEffect, useState } from "react";
import type { UpdaterStatus } from "../../shared/types/desktop";

const FALLBACK_STATUS: UpdaterStatus = {
  phase: "dev-disabled",
  currentVersion: "0.1.0",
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

export function useAppUpdater() {
  const [status, setStatus] = useState<UpdaterStatus>(FALLBACK_STATUS);

  useEffect(() => {
    const api = window.desktopApi;
    if (!api?.getUpdateStatus) return;

    let mounted = true;
    void api.getUpdateStatus().then((initial) => {
      if (mounted && initial) setStatus(initial);
    });

    const unsub = api.onUpdateStatusChange((next) => {
      if (mounted) setStatus(next);
    });

    return () => {
      mounted = false;
      unsub();
    };
  }, []);

  const checkForUpdates = useCallback(async () => {
    const api = window.desktopApi;
    if (!api?.checkForUpdates) return FALLBACK_STATUS;
    const res = await api.checkForUpdates();
    setStatus(res);
    return res;
  }, []);

  const downloadUpdate = useCallback(async (autoInstallAfterDownload = true) => {
    const api = window.desktopApi;
    if (!api?.downloadUpdate) return false;
    return api.downloadUpdate(autoInstallAfterDownload);
  }, []);

  const quitAndInstall = useCallback(async () => {
    const api = window.desktopApi;
    if (!api?.quitAndInstallUpdate) return false;
    return api.quitAndInstallUpdate();
  }, []);

  return {
    status,
    isDesktopAvailable: Boolean(window.desktopApi?.checkForUpdates),
    checkForUpdates,
    downloadUpdate,
    quitAndInstall,
  };
}

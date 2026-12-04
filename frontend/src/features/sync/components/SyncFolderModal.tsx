import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  CheckCircle2,
  Cloud,
  Download,
  FolderOpen,
  FolderSync,
  HardDrive,
  RefreshCw,
  RotateCcw,
  Save,
  Unlink,
  X,
} from "lucide-react";
import {
  detectDriveDirs,
  loadSyncFromDrive,
  restoreSyncBackup,
  saveSyncToDrive,
  updateSyncConfig,
} from "../api";
import type { SyncStatus } from "../types";

interface SyncFolderModalProps {
  status: SyncStatus;
  onClose: () => void;
}

function formatDateTime(iso: string | null): string {
  if (!iso) return "Chưa có";
  try {
    return new Date(iso).toLocaleString("vi-VN", {
      hour12: false,
      day: "2-digit",
      month: "2-digit",
      year: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return iso;
  }
}

export function SyncFolderModal({ status, onClose }: SyncFolderModalProps) {
  const queryClient = useQueryClient();
  const [syncDirInput, setSyncDirInput] = useState(status.sync_dir ?? "");
  const [deviceName, setDeviceName] = useState(status.device_name);
  const [autoSyncEnabled, setAutoSyncEnabled] = useState(status.auto_sync_enabled);
  const [banner, setBanner] = useState<{ tone: "ok" | "error"; text: string } | null>(null);

  useEffect(() => {
    setSyncDirInput(status.sync_dir ?? "");
    setDeviceName(status.device_name);
    setAutoSyncEnabled(status.auto_sync_enabled);
  }, [status.sync_dir, status.device_name, status.auto_sync_enabled]);

  const detectQuery = useQuery({
    queryKey: ["sync-detect-drive"],
    queryFn: detectDriveDirs,
  });

  const refreshAllQueries = () => {
    void queryClient.invalidateQueries();
  };

  const configMutation = useMutation({
    mutationFn: updateSyncConfig,
    onSuccess: (res) => {
      setBanner({ tone: "ok", text: res.message });
      refreshAllQueries();
    },
    onError: (err: Error) => setBanner({ tone: "error", text: err.message }),
  });

  const saveMutation = useMutation({
    mutationFn: saveSyncToDrive,
    onSuccess: (res) => {
      setBanner({ tone: "ok", text: res.message });
      refreshAllQueries();
    },
    onError: (err: Error) => setBanner({ tone: "error", text: err.message }),
  });

  const loadMutation = useMutation({
    mutationFn: loadSyncFromDrive,
    onSuccess: (res) => {
      setBanner({ tone: "ok", text: res.message });
      refreshAllQueries();
    },
    onError: (err: Error) => setBanner({ tone: "error", text: err.message }),
  });

  const restoreMutation = useMutation({
    mutationFn: restoreSyncBackup,
    onSuccess: (res) => {
      setBanner({ tone: "ok", text: res.message });
      refreshAllQueries();
    },
    onError: (err: Error) => setBanner({ tone: "error", text: err.message }),
  });

  const handlePickFolder = async () => {
    if (!window.desktopApi) return;
    const picked = await window.desktopApi.selectDirectory();
    if (picked) {
      setSyncDirInput(picked);
    }
  };

  const handleSaveConfig = (e: React.FormEvent) => {
    e.preventDefault();
    setBanner(null);
    configMutation.mutate({
      sync_dir: syncDirInput.trim() || undefined,
      device_name: deviceName.trim() || undefined,
      auto_sync_enabled: autoSyncEnabled,
      auto_load_if_exists: true,
    });
  };

  const isBusy =
    configMutation.isPending ||
    saveMutation.isPending ||
    loadMutation.isPending ||
    restoreMutation.isPending;

  const candidates = detectQuery.data ?? [];
  const manifest = status.drive_manifest;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-xs">
      <div className="max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-2xl border border-zinc-800 bg-zinc-950 p-6 shadow-2xl">
        {/* Header */}
        <div className="flex items-start justify-between gap-3 border-b border-zinc-800 pb-4">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-emerald-500/15 text-emerald-400">
              <FolderSync className="h-5 w-5" />
            </div>
            <div>
              <h2 className="text-base font-semibold text-white">
                Đồng bộ 2 máy qua Thư mục Google Drive cục bộ
              </h2>
              <p className="mt-0.5 text-xs text-zinc-400">
                Chọn cùng 1 thư mục trong Google Drive ở máy công ty &amp; máy ở nhà — Media/Video lưu thẳng vào Drive, DB tự đồng bộ khi mở &amp; đóng app.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1 text-zinc-400 hover:bg-zinc-800 hover:text-white"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {banner && (
          <div
            className={`mt-4 flex items-center justify-between gap-2 rounded-xl border p-3 text-xs ${
              banner.tone === "ok"
                ? "border-emerald-500/35 bg-emerald-500/10 text-emerald-200"
                : "border-rose-500/35 bg-rose-500/10 text-rose-200"
            }`}
          >
            <span>{banner.text}</span>
            <button
              type="button"
              onClick={() => setBanner(null)}
              className="opacity-70 hover:opacity-100"
            >
              Đóng
            </button>
          </div>
        )}

        {/* Folder Config Form */}
        <form onSubmit={handleSaveConfig} className="mt-4 space-y-4">
          <div className="space-y-3 rounded-xl border border-zinc-800 bg-zinc-900/60 p-4">
            <div className="flex items-center justify-between">
              <span className="text-xs font-semibold uppercase tracking-wider text-zinc-400">
                1. Thư mục đồng bộ trên Google Drive
              </span>
              {status.configured && status.sync_dir && window.desktopApi && (
                <button
                  type="button"
                  onClick={() => void window.desktopApi?.revealInExplorer(status.sync_dir!)}
                  className="inline-flex items-center gap-1 text-[11px] text-sky-400 hover:underline"
                >
                  <FolderOpen className="h-3 w-3" />
                  Mở trong Explorer
                </button>
              )}
            </div>

            {/* Auto-detected Google Drive suggestions */}
            {candidates.length > 0 && (
              <div className="space-y-1.5">
                <div className="text-[11px] text-zinc-400">
                  Phát hiện sẵn ổ Google Drive trên máy này (bấm để chọn nhanh):
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {candidates.map((cand) => (
                    <button
                      key={cand.suggested_sync_dir}
                      type="button"
                      onClick={() => setSyncDirInput(cand.suggested_sync_dir)}
                      className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-[11px] transition ${
                        syncDirInput === cand.suggested_sync_dir
                          ? "border-emerald-500/60 bg-emerald-500/15 text-emerald-200"
                          : "border-zinc-700 bg-zinc-950 text-zinc-300 hover:border-emerald-500/40"
                      }`}
                    >
                      <HardDrive className="h-3.5 w-3.5 text-emerald-400" />
                      <span className="font-mono">{cand.suggested_sync_dir}</span>
                      {cand.already_has_data && (
                        <span className="rounded bg-emerald-500/20 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-300">
                          Đã có dữ liệu
                        </span>
                      )}
                    </button>
                  ))}
                </div>
              </div>
            )}

            <div className="flex gap-2">
              <input
                type="text"
                value={syncDirInput}
                onChange={(e) => setSyncDirInput(e.target.value)}
                placeholder="VD: G:\My Drive\AnhtontonData"
                className="flex-1 rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 font-mono text-xs text-white placeholder:text-zinc-500 focus:border-emerald-500 focus:outline-none"
              />
              {window.desktopApi && (
                <button
                  type="button"
                  onClick={() => void handlePickFolder()}
                  className="inline-flex shrink-0 items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-800 px-3 py-2 text-xs font-medium text-zinc-200 hover:bg-zinc-700"
                >
                  <FolderOpen className="h-4 w-4 text-amber-400" />
                  Chọn thư mục...
                </button>
              )}
            </div>

            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <label className="block text-[11px] font-medium text-zinc-300">
                  Tên máy này (để nhận biết khi đồng bộ)
                </label>
                <input
                  type="text"
                  value={deviceName}
                  onChange={(e) => setDeviceName(e.target.value)}
                  placeholder="VD: Máy Công Ty / Máy Ở Nhà"
                  className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-1.5 text-xs text-white focus:border-emerald-500 focus:outline-none"
                />
              </div>

              <div className="flex items-end">
                <label className="flex w-full cursor-pointer items-center gap-2 rounded-lg border border-zinc-800 bg-zinc-950/70 px-3 py-2 text-xs text-zinc-200">
                  <input
                    type="checkbox"
                    checked={autoSyncEnabled}
                    onChange={(e) => setAutoSyncEnabled(e.target.checked)}
                    className="h-3.5 w-3.5 rounded border-zinc-600 bg-zinc-900 text-emerald-500"
                  />
                  <span>Tự đồng bộ khi mở &amp; đóng app</span>
                </label>
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
              <div className="text-[11px] text-zinc-500">
                Thư mục Media hiện hành:{" "}
                <code className="text-zinc-300">{status.media_dir}</code>
              </div>

              <div className="flex items-center gap-2">
                {status.configured && (
                  <button
                    type="button"
                    disabled={isBusy}
                    onClick={() => {
                      if (
                        window.confirm(
                          "Ngắt kết nối thư mục đồng bộ và quay lại lưu dữ liệu cục bộ trên máy này?",
                        )
                      ) {
                        configMutation.mutate({ clear_sync_dir: true });
                      }
                    }}
                    className="inline-flex items-center gap-1 rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-xs text-zinc-300 hover:bg-zinc-800"
                  >
                    <Unlink className="h-3.5 w-3.5" />
                    Ngắt đồng bộ
                  </button>
                )}
                <button
                  type="submit"
                  disabled={isBusy || !syncDirInput.trim()}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-4 py-1.5 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
                >
                  <CheckCircle2 className="h-3.5 w-3.5" />
                  {configMutation.isPending ? "Đang áp dụng..." : "Áp dụng thư mục đồng bộ"}
                </button>
              </div>
            </div>
          </div>
        </form>

        {/* Sync Status & One-Click Actions */}
        {status.configured && (
          <div className="mt-4 space-y-3 rounded-xl border border-zinc-800 bg-zinc-900/60 p-4 text-xs">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-xs font-semibold uppercase tracking-wider text-zinc-400">
                2. Trạng thái dữ liệu &amp; Thao tác đồng bộ nhanh
              </span>
              <span
                className={`rounded-full px-2.5 py-0.5 text-[11px] font-medium ${
                  status.state === "in_sync"
                    ? "bg-emerald-500/15 text-emerald-300"
                    : status.state === "drive_newer"
                      ? "bg-amber-500/15 text-amber-300"
                      : status.state === "dir_missing"
                        ? "bg-rose-500/15 text-rose-300"
                        : "bg-indigo-500/15 text-indigo-300"
                }`}
              >
                {status.state === "in_sync"
                  ? `Đã khớp (Rev #${status.local_revision})`
                  : status.state === "drive_newer"
                    ? `Drive có bản mới (Rev #${status.drive_revision} > #${status.local_revision})`
                    : status.state === "dir_missing"
                      ? "Không tìm thấy ổ Google Drive"
                      : status.state === "empty_drive"
                        ? "Thư mục Drive mới (chưa có DB)"
                        : `Máy này mới hơn (Rev #${status.local_revision})`}
              </span>
            </div>

            {status.state === "dir_missing" && (
              <div className="flex items-start gap-2 rounded-lg border border-rose-500/40 bg-rose-500/10 p-3 text-rose-200">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
                <span>
                  Không truy cập được thư mục <code>{status.sync_dir}</code>. Hãy chắc chắn Google Drive for Desktop đang chạy trên máy này.
                </span>
              </div>
            )}

            <div className="grid gap-3 sm:grid-cols-2">
              {/* Local Summary */}
              <div className="rounded-lg border border-zinc-800 bg-zinc-950/70 p-3">
                <div className="flex items-center justify-between text-[11px] font-medium text-zinc-300">
                  <span>Trên máy này ({status.device_name})</span>
                  <span className="font-mono text-zinc-400">Rev #{status.local_revision}</span>
                </div>
                <div className="mt-2 flex flex-wrap gap-1.5 text-[10px] text-zinc-400">
                  <span className="rounded bg-zinc-900 px-1.5 py-0.5">{status.local_counts.tokens} Token</span>
                  <span className="rounded bg-zinc-900 px-1.5 py-0.5">{status.local_counts.pages} Page</span>
                  <span className="rounded bg-zinc-900 px-1.5 py-0.5">{status.local_counts.content_items} Content</span>
                  <span className="rounded bg-zinc-900 px-1.5 py-0.5">{status.local_counts.presets} Preset</span>
                  <span className="rounded bg-zinc-900 px-1.5 py-0.5">{status.local_counts.stories} Truyện</span>
                  <span className="rounded bg-zinc-900 px-1.5 py-0.5">{status.local_counts.site_issues} Site lỗi</span>
                </div>
                <div className="mt-2 text-[10px] text-zinc-500">
                  Đồng bộ gần nhất: {formatDateTime(status.last_synced_at)}
                </div>
              </div>

              {/* Drive Summary */}
              <div className="rounded-lg border border-zinc-800 bg-zinc-950/70 p-3">
                <div className="flex items-center justify-between text-[11px] font-medium text-zinc-300">
                  <span className="flex items-center gap-1">
                    <Cloud className="h-3.5 w-3.5 text-sky-400" />
                    Trên thư mục Google Drive
                  </span>
                  <span className="font-mono text-sky-300">
                    {manifest ? `Rev #${manifest.revision}` : "Trống"}
                  </span>
                </div>
                {manifest ? (
                  <>
                    <div className="mt-2 flex flex-wrap gap-1.5 text-[10px] text-zinc-400">
                      <span className="rounded bg-zinc-900 px-1.5 py-0.5">{manifest.counts.tokens} Token</span>
                      <span className="rounded bg-zinc-900 px-1.5 py-0.5">{manifest.counts.pages} Page</span>
                      <span className="rounded bg-zinc-900 px-1.5 py-0.5">{manifest.counts.content_items} Content</span>
                      <span className="rounded bg-zinc-900 px-1.5 py-0.5">{manifest.counts.presets} Preset</span>
                      <span className="rounded bg-zinc-900 px-1.5 py-0.5">{manifest.counts.stories} Truyện</span>
                      <span className="rounded bg-zinc-900 px-1.5 py-0.5">{manifest.counts.site_issues} Site lỗi</span>
                    </div>
                    <div className="mt-2 text-[10px] text-zinc-500">
                      Lưu bởi <strong className="text-zinc-300">{manifest.device_name ?? "?"}</strong> lúc{" "}
                      {formatDateTime(manifest.updated_at)}
                    </div>
                  </>
                ) : (
                  <div className="mt-3 text-[11px] italic text-zinc-500">
                    Chưa có file workspace_db.json — bấm &ldquo;Lưu DB ra thư mục ngay&rdquo; để tạo bản đầu tiên.
                  </div>
                )}
              </div>
            </div>

            {/* Action buttons */}
            <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  disabled={isBusy || !status.sync_dir_exists}
                  onClick={() => saveMutation.mutate()}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-indigo-500 disabled:opacity-50"
                >
                  {saveMutation.isPending ? (
                    <RefreshCw className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Save className="h-3.5 w-3.5" />
                  )}
                  Lưu DB ra thư mục ngay
                </button>

                <button
                  type="button"
                  disabled={isBusy || !status.sync_dir_exists || !manifest}
                  onClick={() => loadMutation.mutate()}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-500/45 bg-emerald-500/15 px-3.5 py-2 text-xs font-semibold text-emerald-200 hover:bg-emerald-500/25 disabled:opacity-50"
                >
                  {loadMutation.isPending ? (
                    <RefreshCw className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Download className="h-3.5 w-3.5" />
                  )}
                  Tải DB từ Drive về máy này
                </button>
              </div>

              {status.has_backup && (
                <button
                  type="button"
                  disabled={isBusy}
                  onClick={() => {
                    if (
                      window.confirm(
                        `Khôi phục cơ sở dữ liệu cục bộ từ bản backup '${status.latest_backup_name}'?`,
                      )
                    ) {
                      restoreMutation.mutate();
                    }
                  }}
                  className="inline-flex items-center gap-1 rounded-lg border border-amber-500/40 bg-amber-500/10 px-2.5 py-1.5 text-[11px] text-amber-200 hover:bg-amber-500/20 disabled:opacity-50"
                >
                  <RotateCcw className="h-3 w-3" />
                  Hoàn tác backup
                </button>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

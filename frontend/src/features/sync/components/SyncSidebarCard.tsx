import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  FolderSync,
  RefreshCw,
  Save,
} from "lucide-react";
import { fetchSyncStatus, loadSyncFromDrive, saveSyncToDrive } from "../api";
import { SyncFolderModal } from "./SyncFolderModal";

export function SyncSidebarCard() {
  const queryClient = useQueryClient();
  const [modalOpen, setModalOpen] = useState(false);

  const statusQuery = useQuery({
    queryKey: ["sync-status"],
    queryFn: fetchSyncStatus,
    refetchInterval: 20000,
    retry: 1,
  });

  const saveMutation = useMutation({
    mutationFn: saveSyncToDrive,
    onSuccess: () => void queryClient.invalidateQueries(),
  });

  const loadMutation = useMutation({
    mutationFn: loadSyncFromDrive,
    onSuccess: () => void queryClient.invalidateQueries(),
  });

  const st = statusQuery.data;
  const folderName = st?.sync_dir
    ? st.sync_dir.split(/[\\/]/).filter(Boolean).pop() || st.sync_dir
    : null;

  return (
    <>
      <div className="rounded-xl border border-zinc-800/90 bg-zinc-900/60 p-3 text-xs">
        <button
          type="button"
          onClick={() => setModalOpen(true)}
          className="flex w-full items-start justify-between gap-2 text-left transition hover:opacity-90"
        >
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-1.5 font-medium text-zinc-200">
              <FolderSync className="h-3.5 w-3.5 shrink-0 text-emerald-400" />
              <span className="truncate">
                {st?.configured ? folderName : "Đồng bộ Google Drive"}
              </span>
            </div>
            <div className="mt-0.5 truncate text-[10px] text-zinc-500">
              {!st
                ? "Đang kiểm tra..."
                : !st.configured
                  ? "Bấm để chọn thư mục Drive"
                  : st.state === "in_sync"
                    ? `Đã khớp · Rev #${st.local_revision}`
                    : st.state === "drive_newer"
                      ? `Drive có bản mới (#${st.drive_revision})`
                      : st.state === "dir_missing"
                        ? "Không thấy ổ Google Drive"
                        : `Rev #${st.local_revision} · ${st.device_name}`}
            </div>
          </div>

          {st?.configured && (
            <span className="mt-0.5 shrink-0">
              {st.state === "in_sync" ? (
                <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" />
              ) : st.state === "drive_newer" ? (
                <span className="block h-2.5 w-2.5 animate-pulse rounded-full bg-amber-400" />
              ) : st.state === "dir_missing" ? (
                <AlertTriangle className="h-3.5 w-3.5 text-rose-400" />
              ) : (
                <span className="block h-2 w-2 rounded-full bg-indigo-400" />
              )}
            </span>
          )}
        </button>

        {st?.configured && st.sync_dir_exists && (
          <div className="mt-2.5 flex items-center gap-1.5 border-t border-zinc-800/80 pt-2">
            <button
              type="button"
              disabled={saveMutation.isPending || loadMutation.isPending}
              onClick={() => saveMutation.mutate()}
              title="Lưu nhanh DB ra thư mục Google Drive"
              className="inline-flex flex-1 items-center justify-center gap-1 rounded-md border border-zinc-700 bg-zinc-950 px-2 py-1 text-[10px] font-medium text-zinc-200 hover:bg-zinc-800 disabled:opacity-50"
            >
              {saveMutation.isPending ? (
                <RefreshCw className="h-2.5 w-2.5 animate-spin" />
              ) : (
                <Save className="h-2.5 w-2.5 text-indigo-400" />
              )}
              Lưu DB
            </button>
            <button
              type="button"
              disabled={saveMutation.isPending || loadMutation.isPending || !st.drive_manifest}
              onClick={() => loadMutation.mutate()}
              title="Tải DB mới nhất từ thư mục Google Drive về máy này"
              className={`inline-flex flex-1 items-center justify-center gap-1 rounded-md border px-2 py-1 text-[10px] font-medium disabled:opacity-50 ${
                st.state === "drive_newer"
                  ? "border-amber-500/50 bg-amber-500/20 text-amber-200 hover:bg-amber-500/30"
                  : "border-zinc-700 bg-zinc-950 text-zinc-200 hover:bg-zinc-800"
              }`}
            >
              {loadMutation.isPending ? (
                <RefreshCw className="h-2.5 w-2.5 animate-spin" />
              ) : (
                <Download className="h-2.5 w-2.5 text-emerald-400" />
              )}
              Tải về
            </button>
          </div>
        )}
      </div>

      {modalOpen && st && <SyncFolderModal status={st} onClose={() => setModalOpen(false)} />}
    </>
  );
}

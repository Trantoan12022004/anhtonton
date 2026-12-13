import { useEffect, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  FolderInput,
  FolderOpen,
  HardDrive,
  Loader2,
  RotateCcw,
  Save,
  X,
} from "lucide-react";
import { formatFileSize } from "../../../shared/components/media";
import { updateStorageLocation } from "../api";
import type { StorageLocationUpdateResponse, StorageUsage } from "../types";

interface StorageLocationModalProps {
  open: boolean;
  storage: StorageUsage | undefined;
  onClose: () => void;
  onUpdated: (res: StorageLocationUpdateResponse) => void;
}

export function StorageLocationModal({
  open,
  storage,
  onClose,
  onUpdated,
}: StorageLocationModalProps) {
  const queryClient = useQueryClient();
  const [targetDir, setTargetDir] = useState("");
  const [moveExisting, setMoveExisting] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);

  useEffect(() => {
    if (open) {
      setTargetDir(storage?.media_dir ?? "");
      setMoveExisting(false);
      setLocalError(null);
    }
  }, [open, storage?.media_dir]);

  const mutation = useMutation({
    mutationFn: updateStorageLocation,
    onSuccess: (res) => {
      queryClient.setQueryData(["system-settings"], res.settings);
      void queryClient.invalidateQueries({ queryKey: ["system-settings"] });
      void queryClient.invalidateQueries({ queryKey: ["content-items"] });
      void queryClient.invalidateQueries({ queryKey: ["content-sources"] });
      void queryClient.invalidateQueries({ queryKey: ["media-settings"] });
      void queryClient.invalidateQueries({ queryKey: ["media-folders"] });
      void queryClient.invalidateQueries({ queryKey: ["story-config"] });
      onUpdated(res);
      onClose();
    },
    onError: (err: Error) => {
      setLocalError(err.message);
    },
  });

  if (!open) return null;

  const handleBrowse = async () => {
    setLocalError(null);
    if (!window.desktopApi?.selectDirectory) {
      setLocalError("Chức năng chọn thư mục trực quan chỉ hoạt động trong ứng dụng Desktop. Bạn có thể dán trực tiếp đường dẫn đầy đủ vào ô bên dưới.");
      return;
    }
    const picked = await window.desktopApi.selectDirectory();
    if (picked) {
      setTargetDir(picked);
    }
  };

  const handleSave = () => {
    const cleaned = targetDir.trim();
    if (!cleaned) {
      setLocalError("Vui lòng chọn hoặc nhập đường dẫn thư mục lưu Content.");
      return;
    }
    setLocalError(null);
    mutation.mutate({
      target_dir: cleaned,
      reset_to_default: false,
      move_existing: moveExisting,
    });
  };

  const handleResetDefault = () => {
    setLocalError(null);
    mutation.mutate({
      target_dir: null,
      reset_to_default: true,
      move_existing: moveExisting,
    });
  };

  const estimatedBytes = storage?.media_size_bytes ?? 0;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm">
      <div className="w-full max-w-xl rounded-2xl border border-zinc-800 bg-zinc-950 p-5 shadow-2xl">
        {/* Header */}
        <div className="flex items-start justify-between gap-3">
          <div>
            <h3 className="flex items-center gap-2 text-base font-semibold text-white">
              <HardDrive className="h-4 w-4 text-emerald-400" />
              Chọn nơi lưu Kho Content &amp; Media
            </h3>
            <p className="mt-1 text-xs text-zinc-400">
              Toàn bộ video render xong, video Reels tải về, truyện và tài sản Studio mới sẽ được lưu vào thư mục này (ví dụ chuyển sang ổ D: để giải phóng ổ C:).
            </p>
          </div>
          <button
            type="button"
            disabled={mutation.isPending}
            onClick={onClose}
            className="rounded-lg p-1.5 text-zinc-400 hover:bg-zinc-800 hover:text-white disabled:opacity-40"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Current folder info */}
        <div className="mt-4 rounded-xl border border-zinc-800 bg-zinc-900/60 p-3.5 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-zinc-400">Thư mục đang dùng hiện tại</span>
            <span
              className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${
                storage?.is_custom_media_dir
                  ? "border border-emerald-500/35 bg-emerald-500/15 text-emerald-300"
                  : "border border-zinc-700 bg-zinc-800 text-zinc-300"
              }`}
            >
              {storage?.is_custom_media_dir ? "Thư mục tùy chỉnh" : "Mặc định"}
            </span>
          </div>
          <div
            className="mt-1.5 break-all font-mono text-[11px] text-zinc-200"
            title={storage?.media_dir ?? ""}
          >
            {storage?.media_dir ?? "..."}
          </div>
          <div className="mt-1.5 flex flex-wrap items-center gap-3 text-[11px] text-zinc-500">
            <span>
              Dữ liệu hiện có: <strong className="text-zinc-300">{formatFileSize(estimatedBytes)}</strong>
            </span>
            <span>
              Ổ đĩa trống: <strong className="text-emerald-300">{storage?.disk_free_gb ?? 0} GB</strong> / {storage?.disk_total_gb ?? 0} GB
            </span>
          </div>
        </div>

        {storage?.custom_media_dir_unavailable && storage.configured_custom_media_dir && (
          <div className="mt-3 flex items-start gap-2 rounded-xl border border-amber-500/35 bg-amber-500/10 p-3 text-xs text-amber-200">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
            <div>
              Thư mục đã cấu hình trước đó (
              <span className="font-mono text-[11px]">{storage.configured_custom_media_dir}</span>) không truy cập được khi mở app (ổ đĩa có thể chưa cắm), nên hệ thống đang tạm dùng thư mục mặc định.
            </div>
          </div>
        )}

        {/* Target picker */}
        <div className="mt-4 space-y-2">
          <label className="block text-xs font-medium text-zinc-200">
            Thư mục lưu mới
          </label>
          <div className="flex gap-2">
            <input
              type="text"
              value={targetDir}
              onChange={(e) => {
                setTargetDir(e.target.value);
                setLocalError(null);
              }}
              disabled={mutation.isPending}
              placeholder="VD: D:\AutoReel-Content"
              className="min-w-0 flex-1 rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-2 font-mono text-xs text-white placeholder:text-zinc-500 focus:border-emerald-500 focus:outline-none disabled:opacity-60"
            />
            <button
              type="button"
              disabled={mutation.isPending}
              onClick={() => void handleBrowse()}
              className="inline-flex shrink-0 items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-2 text-xs font-medium text-zinc-200 hover:bg-zinc-800 disabled:opacity-50"
            >
              <FolderOpen className="h-3.5 w-3.5 text-amber-400" />
              Chọn thư mục...
            </button>
          </div>
          {storage?.default_media_dir && (
            <div className="text-[11px] text-zinc-500">
              Thư mục mặc định của ứng dụng:{" "}
              <span className="font-mono text-zinc-400">{storage.default_media_dir}</span>
            </div>
          )}
        </div>

        {/* Move existing checkbox */}
        <label className="mt-4 flex cursor-pointer items-start gap-2.5 rounded-xl border border-zinc-800 bg-zinc-900/50 p-3.5 text-xs transition hover:border-zinc-700">
          <input
            type="checkbox"
            checked={moveExisting}
            disabled={mutation.isPending}
            onChange={(e) => setMoveExisting(e.target.checked)}
            className="mt-0.5 h-4 w-4 rounded border-zinc-600 bg-zinc-950 text-emerald-500"
          />
          <div className="space-y-1">
            <div className="flex items-center gap-1.5 font-medium text-zinc-100">
              <FolderInput className="h-3.5 w-3.5 text-emerald-400" />
              Di chuyển dữ liệu Content &amp; Media cũ sang thư mục mới
              {estimatedBytes > 0 && (
                <span className="rounded bg-zinc-800 px-1.5 py-0.5 text-[10px] font-normal text-zinc-300">
                  ~{formatFileSize(estimatedBytes)}
                </span>
              )}
            </div>
            <p className="text-[11px] leading-relaxed text-zinc-400">
              {moveExisting ? (
                <>
                  Hệ thống sẽ sao chép an toàn toàn bộ file sang thư mục mới, tự cập nhật lại toàn bộ đường dẫn trong Kho Content &amp; Studio rồi mới xóa bản cũ. Quá trình có thể mất vài chục giây nếu thư mục nặng.
                </>
              ) : (
                <>
                  <strong>Mặc định (nhanh):</strong> Chỉ áp dụng cho Content và video tạo mới từ bây giờ. Toàn bộ Content cũ ở vị trí cũ vẫn xem trước &amp; đăng bài bình thường.
                </>
              )}
            </p>
          </div>
        </label>

        {/* Error */}
        {localError && (
          <div className="mt-3 rounded-xl border border-rose-500/40 bg-rose-500/10 px-3.5 py-2.5 text-xs text-rose-200">
            {localError}
          </div>
        )}

        {/* Footer buttons */}
        <div className="mt-5 flex flex-wrap items-center justify-between gap-2 border-t border-zinc-800 pt-4">
          <div>
            {(storage?.is_custom_media_dir || storage?.configured_custom_media_dir) && (
              <button
                type="button"
                disabled={mutation.isPending}
                onClick={handleResetDefault}
                className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-2 text-xs font-medium text-zinc-300 hover:bg-zinc-800 disabled:opacity-50"
              >
                <RotateCcw className="h-3.5 w-3.5" />
                Khôi phục mặc định
              </button>
            )}
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={mutation.isPending}
              onClick={onClose}
              className="rounded-lg border border-zinc-700 bg-zinc-900 px-3.5 py-2 text-xs font-medium text-zinc-300 hover:bg-zinc-800 disabled:opacity-50"
            >
              Hủy
            </button>
            <button
              type="button"
              disabled={mutation.isPending || !targetDir.trim()}
              onClick={handleSave}
              className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-4 py-2 text-xs font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
            >
              {mutation.isPending ? (
                <>
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  {moveExisting ? "Đang di chuyển dữ liệu..." : "Đang cập nhật..."}
                </>
              ) : (
                <>
                  <Save className="h-3.5 w-3.5" />
                  Lưu thư mục mới
                </>
              )}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

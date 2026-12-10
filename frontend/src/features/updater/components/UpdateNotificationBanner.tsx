import { useEffect, useState } from "react";
import {
  AlertTriangle,
  ArrowDownToLine,
  ChevronDown,
  ChevronUp,
  RefreshCw,
  RotateCw,
  Sparkles,
  X,
} from "lucide-react";
import type { UpdaterStatus } from "../../../shared/types/desktop";

interface UpdateNotificationBannerProps {
  status: UpdaterStatus;
  onDownload: (autoInstall: boolean) => Promise<boolean>;
  onQuitAndInstall: () => Promise<boolean>;
  onRetryCheck: () => Promise<UpdaterStatus>;
}

function formatMB(bytes: number): string {
  if (!bytes || bytes <= 0) return "0 MB";
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function UpdateNotificationBanner({
  status,
  onDownload,
  onQuitAndInstall,
  onRetryCheck,
}: UpdateNotificationBannerProps) {
  const [dismissedVersion, setDismissedVersion] = useState<string | null>(null);
  const [autoInstall, setAutoInstall] = useState(true);
  const [showNotes, setShowNotes] = useState(false);

  // Re-open banner automatically if download finishes or a newer version appears
  useEffect(() => {
    if (status.phase === "downloaded" || status.phase === "downloading") {
      setDismissedVersion(null);
    }
  }, [status.phase]);

  const shouldShow =
    status.phase === "available" ||
    status.phase === "downloading" ||
    status.phase === "downloaded" ||
    (status.phase === "error" && Boolean(status.availableVersion));

  if (!shouldShow) return null;
  if (
    status.phase === "available" &&
    status.availableVersion &&
    dismissedVersion === status.availableVersion
  ) {
    return null;
  }

  return (
    <div className="fixed right-5 top-5 z-50 w-[370px] max-w-[calc(100vw-2.5rem)] rounded-2xl border border-indigo-500/45 bg-zinc-950/95 p-4 text-xs shadow-2xl shadow-black/70 backdrop-blur-md">
      {/* Header */}
      <div className="flex items-start justify-between gap-2">
        <div className="flex items-center gap-2">
          <div
            className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-xl ${
              status.phase === "error"
                ? "bg-rose-500/15 text-rose-400"
                : status.phase === "downloaded"
                  ? "bg-emerald-500/15 text-emerald-400"
                  : "bg-indigo-500/20 text-indigo-300"
            }`}
          >
            {status.phase === "error" ? (
              <AlertTriangle className="h-4 w-4" />
            ) : status.phase === "downloading" ? (
              <RefreshCw className="h-4 w-4 animate-spin" />
            ) : (
              <Sparkles className="h-4 w-4" />
            )}
          </div>
          <div>
            <div className="text-sm font-semibold text-white">
              {status.phase === "downloaded"
                ? `Sẵn sàng cài bản v${status.availableVersion}`
                : status.phase === "downloading"
                  ? `Đang tải bản cập nhật v${status.availableVersion}`
                  : status.phase === "error"
                    ? "Cập nhật gặp lỗi"
                    : `Có bản cập nhật mới v${status.availableVersion}`}
            </div>
            <div className="text-[11px] text-zinc-400">
              Hiện tại: v{status.currentVersion}
              {status.availableVersion ? ` → v${status.availableVersion}` : ""}
            </div>
          </div>
        </div>

        {status.phase !== "downloading" && (
          <button
            type="button"
            onClick={() => setDismissedVersion(status.availableVersion ?? "dismissed")}
            className="rounded-lg p-1 text-zinc-500 hover:bg-zinc-800 hover:text-zinc-200"
            title="Ẩn thông báo"
          >
            <X className="h-4 w-4" />
          </button>
        )}
      </div>

      {/* Release Notes toggle */}
      {status.releaseNotes && (
        <div className="mt-2.5">
          <button
            type="button"
            onClick={() => setShowNotes((v) => !v)}
            className="inline-flex items-center gap-1 text-[11px] text-indigo-300 hover:text-indigo-200"
          >
            {showNotes ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
            {showNotes ? "Ẩn nội dung cập nhật" : "Xem nội dung cập nhật"}
          </button>
          {showNotes && (
            <div className="mt-1.5 max-h-36 overflow-y-auto whitespace-pre-wrap rounded-lg border border-zinc-800 bg-zinc-900/80 p-2.5 text-[11px] leading-relaxed text-zinc-300">
              {status.releaseNotes}
            </div>
          )}
        </div>
      )}

      {/* Phase-specific body */}
      {status.phase === "available" && (
        <div className="mt-3 space-y-2.5">
          <label className="flex cursor-pointer items-center gap-2 text-[11px] text-zinc-300">
            <input
              type="checkbox"
              checked={autoInstall}
              onChange={(e) => setAutoInstall(e.target.checked)}
              className="h-3.5 w-3.5 rounded border-zinc-600 bg-zinc-900 text-indigo-500"
            />
            <span>Tải xong tự tắt app, cập nhật &amp; mở lại bản mới</span>
          </label>

          <div className="flex items-center justify-end gap-2">
            <button
              type="button"
              onClick={() => setDismissedVersion(status.availableVersion ?? "dismissed")}
              className="rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-xs text-zinc-300 hover:bg-zinc-800"
            >
              Để sau
            </button>
            <button
              type="button"
              onClick={() => void onDownload(autoInstall)}
              className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-indigo-500"
            >
              <ArrowDownToLine className="h-3.5 w-3.5" />
              Cập nhật ngay
            </button>
          </div>
        </div>
      )}

      {status.phase === "downloading" && (
        <div className="mt-3 space-y-1.5">
          <div className="h-2 w-full overflow-hidden rounded-full bg-zinc-800">
            <div
              className="h-full rounded-full bg-gradient-to-r from-indigo-500 to-emerald-400 transition-all duration-200"
              style={{ width: `${Math.min(100, Math.max(0, status.percent))}%` }}
            />
          </div>
          <div className="flex items-center justify-between text-[11px] text-zinc-400">
            <span>
              {formatMB(status.transferredBytes)} / {formatMB(status.totalBytes)}
            </span>
            <span>
              {status.percent.toFixed(0)}% · {formatMB(status.bytesPerSecond)}/s
            </span>
          </div>
        </div>
      )}

      {status.phase === "downloaded" && (
        <div className="mt-3 space-y-2.5">
          <p className="text-[11px] text-emerald-200/90">
            {status.statusNotice ||
              (status.autoInstallAfterDownload
                ? "Đã tải xong! Ứng dụng sẽ tự lưu dữ liệu, tắt để cài bản mới và mở lại ngay..."
                : "Đã tải sẵn bản cập nhật mới — ứng dụng sẽ tự cài khi bạn đóng app hoặc bấm nút bên dưới.")}
          </p>
          <div className="flex justify-end">
            <button
              type="button"
              onClick={() => void onQuitAndInstall()}
              className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-emerald-500"
            >
              <RotateCw className="h-3.5 w-3.5" />
              Tắt app &amp; Cập nhật ngay
            </button>
          </div>
        </div>
      )}

      {status.phase === "error" && (
        <div className="mt-3 space-y-2">
          <div className="rounded-lg border border-rose-500/35 bg-rose-500/10 p-2 text-[11px] text-rose-200">
            {status.error}
          </div>
          <div className="flex justify-end">
            <button
              type="button"
              onClick={() => void onRetryCheck()}
              className="inline-flex items-center gap-1 rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-xs text-zinc-200 hover:bg-zinc-800"
            >
              <RefreshCw className="h-3 w-3" />
              Thử kiểm tra lại
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

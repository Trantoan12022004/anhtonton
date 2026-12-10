import { ArrowDownToLine, CheckCircle2, RefreshCw, RotateCw, Sparkles } from "lucide-react";
import type { UpdaterStatus } from "../../../shared/types/desktop";

interface UpdateSidebarFooterProps {
  status: UpdaterStatus;
  onCheck: () => Promise<UpdaterStatus>;
  onDownload: (autoInstall: boolean) => Promise<boolean>;
  onQuitAndInstall: () => Promise<boolean>;
}

export function UpdateSidebarFooter({
  status,
  onCheck,
  onDownload,
  onQuitAndInstall,
}: UpdateSidebarFooterProps) {
  const isAvailable = status.phase === "available";
  const isDownloading = status.phase === "downloading";
  const isDownloaded = status.phase === "downloaded";
  const isChecking = status.phase === "checking";

  return (
    <div className="rounded-lg border border-zinc-800/80 bg-zinc-900/50 px-3 py-2 text-[11px] text-zinc-400">
      <div className="flex items-center justify-between gap-2">
        <span className="font-mono text-zinc-300">v{status.currentVersion}</span>

        {isDownloaded ? (
          <button
            type="button"
            onClick={() => void onQuitAndInstall()}
            title={status.statusNotice || "Bản mới đã sẵn sàng — sẽ tự cài khi đóng app hoặc bấm để cài ngay"}
            className="inline-flex items-center gap-1 rounded bg-emerald-600 px-2 py-0.5 text-[10px] font-semibold text-white hover:bg-emerald-500"
          >
            <RotateCw className="h-2.5 w-2.5" />
            Cài v{status.availableVersion}
          </button>
        ) : isAvailable ? (
          <button
            type="button"
            onClick={() => void onDownload(true)}
            className="inline-flex items-center gap-1 rounded bg-indigo-600 px-2 py-0.5 text-[10px] font-semibold text-white hover:bg-indigo-500"
          >
            <Sparkles className="h-2.5 w-2.5" />
            Lên v{status.availableVersion}
          </button>
        ) : isDownloading ? (
          <span className="inline-flex items-center gap-1 text-[10px] text-indigo-300">
            <ArrowDownToLine className="h-2.5 w-2.5 animate-bounce" />
            {status.percent.toFixed(0)}%
          </span>
        ) : status.phase === "dev-disabled" ? (
          <span className="text-[10px] text-zinc-500">Dev Mode</span>
        ) : (
          <button
            type="button"
            disabled={isChecking}
            onClick={() => void onCheck()}
            className="inline-flex items-center gap-1 text-[10px] text-zinc-400 hover:text-zinc-100 disabled:opacity-50"
            title="Kiểm tra phiên bản mới trên GitHub Releases"
          >
            <RefreshCw className={`h-2.5 w-2.5 ${isChecking ? "animate-spin" : ""}`} />
            {isChecking
              ? "Đang kiểm tra..."
              : status.phase === "not-available"
                ? "Bản mới nhất"
                : "Kiểm tra update"}
          </button>
        )}
      </div>

      {status.phase === "not-available" && (
        <div className="mt-1 flex items-center gap-1 text-[10px] text-emerald-400/90">
          <CheckCircle2 className="h-2.5 w-2.5" />
          Đang dùng phiên bản mới nhất
        </div>
      )}
    </div>
  );
}

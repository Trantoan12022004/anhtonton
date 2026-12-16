import { useState } from "react";
import { RotateCcw, XCircle } from "lucide-react";
import type { PageRefreshJob } from "../types";

interface RefreshJobBannerProps {
  job: PageRefreshJob;
  isCancelling: boolean;
  onCancel: (jobId: number) => void;
  onDismiss: (jobId: number) => void;
}

export function RefreshJobBanner({
  job,
  isCancelling,
  onCancel,
  onDismiss,
}: RefreshJobBannerProps) {
  const [showDetails, setShowDetails] = useState(false);
  const isRunning = job.status === "pending" || job.status === "running";
  const paceLabel = job.pace_preset === "ultra_safe" ? "Siêu an toàn" : "An toàn chuẩn";

  return (
    <div
      className={`rounded-xl border p-3 text-xs ${
        isRunning
          ? "border-amber-500/40 bg-amber-500/10 text-amber-100"
          : job.status === "completed" && job.failed_pages === 0
            ? "border-emerald-500/35 bg-emerald-500/10 text-emerald-200"
            : "border-rose-500/35 bg-rose-500/10 text-rose-200"
      }`}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2 font-medium">
          <RotateCcw className={`h-3.5 w-3.5 ${isRunning ? "animate-spin" : ""}`} />
          {isRunning ? (
            <span>
              Đang làm mới Page ({paceLabel}):{" "}
              <strong>
                {job.processed_pages}/{job.total_pages} Page
              </strong>{" "}
              · Đã xóa{" "}
              <strong>
                {job.deleted_reels}/{job.total_reels} Reels
              </strong>
              {job.current_page_name ? ` · ${job.current_page_name}` : ""}
              {job.current_token_name ? ` (${job.current_token_name})` : ""}
            </span>
          ) : (
            <span>
              Kết quả Làm mới Page ({paceLabel}):{" "}
              <strong>{job.succeeded_pages}</strong> Page OK ·{" "}
              <strong>{job.deleted_reels}</strong> Reels đã xóa
              {job.failed_pages > 0 ? ` · ${job.failed_pages} lỗi` : ""}
              {job.skipped_pages > 0 ? ` · ${job.skipped_pages} bỏ qua` : ""}
            </span>
          )}
        </div>

        <div className="flex items-center gap-2">
          {job.results.length > 0 && (
            <button
              type="button"
              onClick={() => setShowDetails((prev) => !prev)}
              className="rounded-md border border-current/25 bg-black/20 px-2 py-0.5 text-[11px] hover:bg-black/35"
            >
              {showDetails ? "Ẩn chi tiết" : `Chi tiết (${job.results.length})`}
            </button>
          )}
          {isRunning ? (
            <button
              type="button"
              disabled={isCancelling}
              onClick={() => onCancel(job.id)}
              className="inline-flex items-center gap-1 rounded-md border border-rose-500/50 bg-rose-600/80 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-rose-500 disabled:opacity-50"
            >
              <XCircle className="h-3.5 w-3.5" />
              {isCancelling ? "Đang dừng..." : "Dừng khẩn cấp"}
            </button>
          ) : (
            <button
              type="button"
              onClick={() => onDismiss(job.id)}
              className="opacity-75 hover:opacity-100"
            >
              Đóng
            </button>
          )}
        </div>
      </div>

      {isRunning && job.total_pages > 0 && (
        <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-black/40">
          <div
            className="h-full bg-amber-400 transition-all"
            style={{
              width: `${Math.round((job.processed_pages / job.total_pages) * 100)}%`,
            }}
          />
        </div>
      )}

      {!isRunning && job.error_summary && (
        <div className="mt-1 text-[11px] opacity-90">{job.error_summary}</div>
      )}

      {showDetails && job.results.length > 0 && (
        <div className="mt-2 max-h-52 space-y-1.5 overflow-y-auto rounded-lg bg-black/30 p-2 text-[11px]">
          {job.results.map((r, idx) => (
            <div
              key={`${r.page_id}-${idx}`}
              className="flex flex-wrap items-center justify-between gap-2 border-b border-white/5 pb-1.5 last:border-b-0 last:pb-0"
            >
              <span>
                <strong className="text-white">{r.page_name}</strong>
                {r.tokens_used.length > 0 ? (
                  <span className="opacity-75"> ({r.tokens_used.join(", ")})</span>
                ) : null}
              </span>
              <span
                className={
                  r.status === "succeeded"
                    ? "text-emerald-300"
                    : r.status === "skipped"
                      ? "text-amber-300"
                      : "text-rose-300"
                }
              >
                {r.status === "succeeded"
                  ? "OK"
                  : r.status === "partial"
                    ? "1 phần"
                    : r.status === "skipped"
                      ? "Bỏ qua"
                      : "Lỗi"}{" "}
                — {r.message}
              </span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

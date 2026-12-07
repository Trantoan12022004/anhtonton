import { useState } from "react";
import { Building2, ExternalLink, Unlink2, XCircle } from "lucide-react";
import type { PageDetachJob } from "../types";
import { openUrlInApp } from "./StatusBadge";

interface DetachJobBannerProps {
  job: PageDetachJob;
  isCancelling: boolean;
  onCancel: (jobId: number) => void;
  onDismiss: (jobId: number) => void;
}

export function DetachJobBanner({
  job,
  isCancelling,
  onCancel,
  onDismiss,
}: DetachJobBannerProps) {
  const [showDetails, setShowDetails] = useState(false);
  const isRunning = job.status === "pending" || job.status === "running";

  const modeLabel =
    job.mode === "meta_and_local"
      ? job.remove_from_bm
        ? "Meta Token + Gỡ khỏi BM"
        : "Meta BM + App"
      : "Chỉ App";

  return (
    <div
      className={`rounded-xl border p-3 text-xs ${
        isRunning
          ? "border-rose-500/40 bg-rose-500/10 text-rose-100"
          : job.status === "completed" && job.failed_items === 0
            ? "border-emerald-500/35 bg-emerald-500/10 text-emerald-200"
            : "border-amber-500/35 bg-amber-500/10 text-amber-200"
      }`}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2 font-medium">
          <Unlink2 className="h-3.5 w-3.5" />
          {isRunning ? (
            <span>
              Đang gỡ Page ({modeLabel}):{" "}
              <strong>
                {job.processed_items}/{job.total_items}
              </strong>
              {job.current_page_name ? ` · ${job.current_page_name}` : ""}
              {job.current_token_name ? ` (${job.current_token_name})` : ""}
            </span>
          ) : (
            <span>
              Kết quả gỡ Page ({modeLabel}):{" "}
              <strong>{job.succeeded_items}</strong> OK ·{" "}
              <strong>{job.failed_items}</strong> lỗi ·{" "}
              <strong>{job.skipped_items}</strong> bỏ qua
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

      {isRunning && job.total_items > 0 && (
        <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-black/40">
          <div
            className="h-full bg-rose-500 transition-all"
            style={{
              width: `${Math.round((job.processed_items / job.total_items) * 100)}%`,
            }}
          />
        </div>
      )}

      {!isRunning && job.error_summary && (
        <div className="mt-1 text-[11px] opacity-90">{job.error_summary}</div>
      )}

      {showDetails && job.results.length > 0 && (
        <div className="mt-2 max-h-52 space-y-1.5 overflow-y-auto rounded-lg bg-black/30 p-2 text-[11px]">
          {job.results.map((r, idx) => {
            const isBmStep = r.action_type === "bm_remove";
            const bmSettingsUrl =
              isBmStep && r.business_id
                ? `https://business.facebook.com/latest/settings/pages?business_id=${encodeURIComponent(
                    r.business_id,
                  )}&selected_asset_id=${encodeURIComponent(r.fb_page_id)}`
                : null;
            return (
              <div
                key={`${r.action_type}-${r.page_id}-${r.token_id ?? "bm"}-${idx}`}
                className="flex flex-wrap items-center justify-between gap-2 border-b border-white/5 pb-1.5 last:border-b-0 last:pb-0"
              >
                <span className="flex flex-wrap items-center gap-1.5">
                  {isBmStep && (
                    <span className="inline-flex items-center gap-0.5 rounded bg-rose-500/20 px-1.5 py-0.5 text-[10px] font-semibold text-rose-200">
                      <Building2 className="h-2.5 w-2.5" />
                      Gỡ BM
                    </span>
                  )}
                  <strong className="text-white">{r.page_name}</strong> ← {r.token_name}
                  {r.via ? <span className="opacity-70"> ({r.via})</span> : null}
                </span>

                <div className="flex flex-wrap items-center gap-2">
                  <span
                    className={
                      r.status === "succeeded"
                        ? "text-emerald-300"
                        : r.status === "skipped"
                          ? "text-amber-300"
                          : "text-rose-300"
                    }
                  >
                    {r.status === "succeeded" ? "OK" : r.status === "skipped" ? "Bỏ qua" : "Lỗi"} —{" "}
                    {r.message}
                  </span>
                  {bmSettingsUrl && r.status === "failed" && (
                    <button
                      type="button"
                      onClick={() =>
                        void openUrlInApp(bmSettingsUrl, `Business Settings · ${r.page_name}`)
                      }
                      className="inline-flex items-center gap-1 rounded border border-sky-400/40 bg-sky-500/15 px-2 py-0.5 text-[10px] font-medium text-sky-200 hover:bg-sky-500/25"
                    >
                      <ExternalLink className="h-2.5 w-2.5" />
                      Mở Business Settings
                    </button>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

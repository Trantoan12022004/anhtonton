import { useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Loader2,
  SkipForward,
  Trash2,
  X,
  XCircle,
} from "lucide-react";
import type { BulkDeletePostsResponse } from "../types";

export interface DeletePostTarget {
  id: number;
  title: string;
  subtitle?: string;
  fbObjectId?: string | null;
}

interface DeletePostsModalProps {
  open: boolean;
  targets: DeletePostTarget[];
  onClose: () => void;
  onExecute: (removeLocalIfMissing: boolean) => Promise<BulkDeletePostsResponse>;
  onCompleted?: (result: BulkDeletePostsResponse) => void;
}

export function DeletePostsModal({
  open,
  targets,
  onClose,
  onExecute,
  onCompleted,
}: DeletePostsModalProps) {
  const [removeLocalIfMissing, setRemoveLocalIfMissing] = useState(false);
  const [isRunning, setIsRunning] = useState(false);
  const [errorText, setErrorText] = useState<string | null>(null);
  const [result, setResult] = useState<BulkDeletePostsResponse | null>(null);

  useEffect(() => {
    if (open) {
      setRemoveLocalIfMissing(false);
      setIsRunning(false);
      setErrorText(null);
      setResult(null);
    }
  }, [open, targets]);

  if (!open || targets.length === 0) return null;

  const handleConfirm = async () => {
    setIsRunning(true);
    setErrorText(null);
    try {
      const res = await onExecute(removeLocalIfMissing);
      setResult(res);
      onCompleted?.(res);
    } catch (err) {
      setErrorText(err instanceof Error ? err.message : "Lỗi không xác định khi xóa bài viết.");
    } finally {
      setIsRunning(false);
    }
  };

  const previewLimit = 15;
  const shownTargets = targets.slice(0, previewLimit);
  const hiddenCount = Math.max(0, targets.length - shownTargets.length);

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm">
      <div className="w-full max-w-xl rounded-2xl border border-zinc-800 bg-zinc-950 shadow-2xl">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-zinc-800 px-5 py-4">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-rose-500/15 text-rose-400">
              <Trash2 className="h-4 w-4" />
            </div>
            <div>
              <h3 className="text-sm font-semibold text-white">
                {result
                  ? "Kết quả xóa bài viết trên Facebook"
                  : `Xóa ${targets.length} bài viết trên Facebook`}
              </h3>
              <p className="text-[11px] text-zinc-400">
                Gọi Meta Graph API chính thức bằng Page Access Token đang bật
              </p>
            </div>
          </div>
          {!isRunning && (
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg p-1.5 text-zinc-400 hover:bg-zinc-900 hover:text-white"
              title="Đóng"
            >
              <X className="h-4 w-4" />
            </button>
          )}
        </div>

        {/* Body */}
        <div className="space-y-4 px-5 py-4">
          {!result ? (
            <>
              <div className="flex items-start gap-2.5 rounded-xl border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-200">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
                <div className="space-y-1">
                  <div className="font-semibold text-rose-300">
                    Cảnh báo: Thao tác xóa trên Facebook không thể hoàn tác!
                  </div>
                  <p className="text-[11px] text-rose-200/85">
                    {targets.length === 1
                      ? "Bài viết sẽ bị xóa trực tiếp khỏi Fanpage Facebook và dọn khỏi thống kê cục bộ."
                      : `${targets.length} bài viết sẽ được xóa tuần tự (có giãn cách an toàn tránh giới hạn Meta) khỏi Fanpage Facebook và dọn khỏi thống kê cục bộ.`}
                  </p>
                </div>
              </div>

              <div className="max-h-52 space-y-1.5 overflow-y-auto rounded-xl border border-zinc-800 bg-zinc-900/50 p-2.5">
                {shownTargets.map((item) => (
                  <div
                    key={item.id}
                    className="flex items-center justify-between gap-2 rounded-lg bg-zinc-950/70 px-2.5 py-1.5 text-xs"
                  >
                    <div className="min-w-0">
                      <div className="truncate font-medium text-zinc-100">{item.title}</div>
                      {item.subtitle && (
                        <div className="truncate text-[10px] text-zinc-500">{item.subtitle}</div>
                      )}
                    </div>
                    {item.fbObjectId && (
                      <span className="shrink-0 font-mono text-[10px] text-zinc-500">
                        {item.fbObjectId}
                      </span>
                    )}
                  </div>
                ))}
                {hiddenCount > 0 && (
                  <div className="px-2.5 py-1 text-center text-[11px] text-zinc-400">
                    ...và {hiddenCount} bài viết khác
                  </div>
                )}
              </div>

              <label className="flex cursor-pointer items-start gap-2 rounded-xl border border-zinc-800 bg-zinc-900/40 p-3 text-xs text-zinc-300">
                <input
                  type="checkbox"
                  checked={removeLocalIfMissing}
                  onChange={(e) => setRemoveLocalIfMissing(e.target.checked)}
                  disabled={isRunning}
                  className="mt-0.5 h-4 w-4 rounded border-zinc-600 bg-zinc-950 text-rose-500"
                />
                <span>
                  <span className="font-medium text-zinc-200">
                    Dọn khỏi danh sách cục bộ nếu Facebook báo bài không còn tồn tại
                  </span>
                  <span className="mt-0.5 block text-[11px] text-zinc-500">
                    Hữu ích khi bài đã bị xóa thủ công trước đó trực tiếp trên Facebook.
                  </span>
                </span>
              </label>

              {errorText && (
                <div className="flex items-start gap-2 rounded-xl border border-rose-500/40 bg-rose-500/15 px-3 py-2 text-xs text-rose-200">
                  <XCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
                  <span>{errorText}</span>
                </div>
              )}
            </>
          ) : (
            <>
              <div
                className={`rounded-xl border p-3 text-xs ${
                  result.failed_count === 0 && !result.aborted_by_rate_limit
                    ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-200"
                    : "border-amber-500/30 bg-amber-500/10 text-amber-200"
                }`}
              >
                <div className="font-semibold">{result.message}</div>
                <div className="mt-1.5 flex flex-wrap items-center gap-3 text-[11px]">
                  <span className="text-emerald-300">Đã xóa: {result.deleted_count}</span>
                  <span className="text-rose-300">Lỗi: {result.failed_count}</span>
                  <span className="text-zinc-300">Bỏ qua: {result.skipped_count}</span>
                </div>
                {result.aborted_by_rate_limit && (
                  <div className="mt-1.5 text-[11px] text-amber-300">
                    Hệ thống đã tự động dừng sớm (Circuit Breaker) để bảo vệ Token khỏi giới hạn tần suất Meta.
                  </div>
                )}
              </div>

              <div className="max-h-64 space-y-1.5 overflow-y-auto rounded-xl border border-zinc-800 bg-zinc-900/50 p-2.5">
                {result.results.map((r) => (
                  <div
                    key={`${r.target_id}-${r.fb_object_id ?? "none"}`}
                    className="flex items-start gap-2 rounded-lg bg-zinc-950/70 px-2.5 py-2 text-xs"
                  >
                    {r.status === "deleted" ? (
                      <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-400" />
                    ) : r.status === "skipped" ? (
                      <SkipForward className="mt-0.5 h-4 w-4 shrink-0 text-zinc-400" />
                    ) : (
                      <XCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
                    )}
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center justify-between gap-2">
                        <span className="truncate font-medium text-zinc-100">{r.title}</span>
                        <span className="shrink-0 text-[10px] text-zinc-500">{r.page_name}</span>
                      </div>
                      <div
                        className={`mt-0.5 text-[11px] ${
                          r.status === "deleted"
                            ? "text-emerald-300/90"
                            : r.status === "skipped"
                              ? "text-zinc-400"
                              : "text-rose-300"
                        }`}
                      >
                        {r.message}
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            </>
          )}
        </div>

        {/* Footer */}
        <div className="flex items-center justify-end gap-2 border-t border-zinc-800 px-5 py-3.5">
          {!result ? (
            <>
              <button
                type="button"
                onClick={onClose}
                disabled={isRunning}
                className="rounded-lg border border-zinc-700 bg-zinc-900 px-3.5 py-1.5 text-xs font-medium text-zinc-200 hover:bg-zinc-800 disabled:opacity-50"
              >
                Hủy
              </button>
              <button
                type="button"
                onClick={() => void handleConfirm()}
                disabled={isRunning}
                className="inline-flex items-center gap-1.5 rounded-lg bg-rose-600 px-4 py-1.5 text-xs font-semibold text-white hover:bg-rose-500 disabled:opacity-60"
              >
                {isRunning ? (
                  <>
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    Đang xóa ({targets.length})...
                  </>
                ) : (
                  <>
                    <Trash2 className="h-3.5 w-3.5" />
                    Xác nhận xóa {targets.length} bài
                  </>
                )}
              </button>
            </>
          ) : (
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg bg-indigo-600 px-4 py-1.5 text-xs font-semibold text-white hover:bg-indigo-500"
            >
              Đóng
            </button>
          )}
        </div>
      </div>
    </div>
  );
}

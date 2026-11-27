import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  AlertTriangle,
  BarChart3,
  CheckCircle2,
  Lock,
  Send,
  ShieldAlert,
  X,
  XCircle,
} from "lucide-react";
import { fetchTokenPages } from "../api";
import type {
  FbTokenItem,
  PostVerifyMode,
  TokenBatchVerifyPayload,
  TokenBatchVerifyResponse,
  TokenVerifyPayload,
  TokenVerifyResponse,
} from "../types";

export type VerifyTarget =
  | { kind: "single"; token: FbTokenItem; unlockFirst?: boolean }
  | { kind: "batch"; title: string; tokenIds?: number[]; groupId?: number | null };

interface VerifyModalProps {
  target: VerifyTarget;
  isRunning: boolean;
  error: string | null;
  singleResult: TokenVerifyResponse | null;
  batchResult: TokenBatchVerifyResponse | null;
  onClose: () => void;
  onRunSingle: (tokenId: number, payload: TokenVerifyPayload, unlockFirst: boolean) => void;
  onRunBatch: (payload: TokenBatchVerifyPayload) => void;
}

export function VerifyModal({
  target,
  isRunning,
  error,
  singleResult,
  batchResult,
  onClose,
  onRunSingle,
  onRunBatch,
}: VerifyModalProps) {
  const [testPost, setTestPost] = useState(true);
  const [postMode, setPostMode] = useState<PostVerifyMode>("unpublished");
  const [autoDeletePost, setAutoDeletePost] = useState(true);
  const [testInsights, setTestInsights] = useState(true);
  const [autoLockOnError, setAutoLockOnError] = useState(true);
  const [includeLocked, setIncludeLocked] = useState(false);
  const [selectedPageId, setSelectedPageId] = useState<string>("");

  const singleTokenId = target.kind === "single" ? target.token.id : null;
  const pagesQuery = useQuery({
    queryKey: ["fb-token-pages", singleTokenId],
    queryFn: () => fetchTokenPages(singleTokenId!),
    enabled: singleTokenId !== null,
  });

  useEffect(() => {
    if (pagesQuery.data && pagesQuery.data.length > 0 && !selectedPageId) {
      const firstEnabled = pagesQuery.data.find((p) => p.is_enabled) ?? pagesQuery.data[0];
      setSelectedPageId(firstEnabled.fb_page_id);
    }
  }, [pagesQuery.data, selectedPageId]);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!testPost && !testInsights) return;

    if (target.kind === "single") {
      onRunSingle(
        target.token.id,
        {
          fb_page_id: selectedPageId || null,
          test_post: testPost,
          post_mode: postMode,
          auto_delete_post: autoDeletePost,
          test_insights: testInsights,
          auto_lock_on_error: autoLockOnError,
        },
        Boolean(target.unlockFirst),
      );
    } else {
      onRunBatch({
        token_ids: target.tokenIds ?? null,
        group_id: target.groupId ?? null,
        include_locked: includeLocked,
        test_post: testPost,
        post_mode: postMode,
        auto_delete_post: autoDeletePost,
        test_insights: testInsights,
        auto_lock_on_error: autoLockOnError,
      });
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-xs">
      <div className="max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-2xl border border-zinc-800 bg-zinc-900 p-6 shadow-2xl">
        <div className="flex items-center justify-between">
          <div>
            <h2 className="text-lg font-semibold text-white">
              {target.kind === "single"
                ? target.unlockFirst
                  ? `Mở khóa & Kiểm tra lại: ${target.token.name}`
                  : `Kiểm tra năng lực Token: ${target.token.name}`
                : `Kiểm tra hàng loạt: ${target.title}`}
            </h2>
            <p className="mt-0.5 text-xs text-zinc-400">
              Kiểm chứng trực tiếp bằng Meta Graph API (đăng bài thật + đọc dữ liệu thống kê Page).
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1 text-zinc-400 hover:bg-zinc-800 hover:text-white"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="mt-4 space-y-4">
          {target.kind === "single" && (
            <div>
              <label className="block text-xs font-medium text-zinc-300">
                Chọn Fanpage để kiểm tra
              </label>
              <select
                value={selectedPageId}
                onChange={(e) => setSelectedPageId(e.target.value)}
                className="mt-1.5 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-white focus:border-indigo-500 focus:outline-none"
              >
                {(pagesQuery.data ?? []).length === 0 ? (
                  <option value="">Token chưa có Fanpage nào</option>
                ) : (
                  (pagesQuery.data ?? []).map((p) => (
                    <option key={p.fb_page_id} value={p.fb_page_id}>
                      {p.name} ({p.fb_page_id}) {!p.is_enabled ? "[Đang tắt]" : ""}
                    </option>
                  ))
                )}
              </select>
            </div>
          )}

          <div className="space-y-3 rounded-xl border border-zinc-800 bg-zinc-950/70 p-4">
            <label className="flex cursor-pointer items-start gap-3">
              <input
                type="checkbox"
                checked={testPost}
                onChange={(e) => setTestPost(e.target.checked)}
                className="mt-0.5 h-4 w-4 rounded border-zinc-600 bg-zinc-900 text-indigo-600"
              />
              <div className="flex-1">
                <div className="flex items-center gap-1.5 text-sm font-medium text-zinc-100">
                  <Send className="h-4 w-4 text-indigo-400" />
                  Kiểm tra khả năng đăng bài thật (POST /feed)
                </div>
                <p className="mt-0.5 text-xs text-zinc-400">
                  Xác thực Token + Meta App + quyền CREATE_CONTENT thực sự đăng bài được.
                </p>

                {testPost && (
                  <div className="mt-3 space-y-2 rounded-lg border border-zinc-800 bg-zinc-900/70 p-3 text-xs">
                    <div className="flex flex-wrap gap-4">
                      <label className="flex cursor-pointer items-center gap-2 text-zinc-200">
                        <input
                          type="radio"
                          name="postMode"
                          checked={postMode === "unpublished"}
                          onChange={() => setPostMode("unpublished")}
                        />
                        <span>Bài ẩn (published=false · An toàn)</span>
                      </label>
                      <label className="flex cursor-pointer items-center gap-2 text-amber-200">
                        <input
                          type="radio"
                          name="postMode"
                          checked={postMode === "public"}
                          onChange={() => setPostMode("public")}
                        />
                        <span>Đăng công khai thật (published=true)</span>
                      </label>
                    </div>
                    <label className="flex cursor-pointer items-center gap-2 text-zinc-300">
                      <input
                        type="checkbox"
                        checked={autoDeletePost}
                        onChange={(e) => setAutoDeletePost(e.target.checked)}
                      />
                      <span>Tự động xóa bài kiểm tra ngay sau khi Meta xác nhận thành công</span>
                    </label>
                  </div>
                )}
              </div>
            </label>

            <div className="border-t border-zinc-800/80 pt-3">
              <label className="flex cursor-pointer items-start gap-3">
                <input
                  type="checkbox"
                  checked={testInsights}
                  onChange={(e) => setTestInsights(e.target.checked)}
                  className="mt-0.5 h-4 w-4 rounded border-zinc-600 bg-zinc-900 text-indigo-600"
                />
                <div>
                  <div className="flex items-center gap-1.5 text-sm font-medium text-zinc-100">
                    <BarChart3 className="h-4 w-4 text-emerald-400" />
                    Kiểm tra lấy dữ liệu thống kê Page thật (GET /insights)
                  </div>
                  <p className="mt-0.5 text-xs text-zinc-400">
                    Gọi Meta Page Insights để xác nhận quyền đọc số liệu thống kê (read_insights).
                  </p>
                </div>
              </label>
            </div>

            <div className="space-y-2 border-t border-zinc-800/80 pt-3 text-xs">
              <label className="flex cursor-pointer items-center gap-2 text-zinc-300">
                <input
                  type="checkbox"
                  checked={autoLockOnError}
                  onChange={(e) => setAutoLockOnError(e.target.checked)}
                />
                <span>
                  Tự động <strong>khóa Token</strong> &amp; ghi nhận thời gian khóa nếu bài kiểm tra đã chọn bị lỗi
                </span>
              </label>

              {target.kind === "batch" && (
                <label className="flex cursor-pointer items-center gap-2 text-amber-300">
                  <input
                    type="checkbox"
                    checked={includeLocked}
                    onChange={(e) => setIncludeLocked(e.target.checked)}
                  />
                  <span>Mở khóa &amp; kiểm tra lại cả các Token đang bị khóa (mặc định bỏ qua)</span>
                </label>
              )}
            </div>
          </div>

          {error && (
            <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-200">
              {error}
            </div>
          )}

          {singleResult && <SingleVerifyResultBox result={singleResult} />}
          {batchResult && <BatchVerifyResultBox result={batchResult} />}

          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg border border-zinc-700 px-4 py-2 text-sm text-zinc-300 hover:bg-zinc-800"
            >
              Đóng
            </button>
            <button
              type="submit"
              disabled={isRunning || (!testPost && !testInsights)}
              className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
            >
              {isRunning ? "Đang gọi Meta Graph API..." : "Chạy kiểm tra ngay"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

function SingleVerifyResultBox({ result }: { result: TokenVerifyResponse }) {
  return (
    <div className="space-y-2.5 rounded-xl border border-zinc-800 bg-zinc-950 p-4 text-xs">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2 font-medium text-white">
          {result.success ? (
            <CheckCircle2 className="h-4 w-4 text-emerald-400" />
          ) : (
            <XCircle className="h-4 w-4 text-rose-400" />
          )}
          <span>{result.success ? "Kiểm tra thành công" : "Kiểm tra phát hiện lỗi"}</span>
        </div>
        {result.locked_now && (
          <span className="inline-flex items-center gap-1 rounded-full bg-rose-500/15 px-2.5 py-0.5 text-[11px] font-medium text-rose-300">
            <Lock className="h-3 w-3" />
            Đã tự động khóa Token
          </span>
        )}
      </div>

      {result.post_check && (
        <div className="rounded-lg border border-zinc-800/80 bg-zinc-900/70 p-2.5">
          <div className="font-medium text-zinc-200">
            Đăng bài thật:{" "}
            <span
              className={
                result.post_check.status === "passed" ? "text-emerald-400" : "text-rose-400"
              }
            >
              {result.post_check.status === "passed" ? "ĐẠT" : "LỖI"}
            </span>
          </div>
          <p className="mt-1 text-zinc-400">{result.post_check.message}</p>
        </div>
      )}

      {result.insights_check && (
        <div className="rounded-lg border border-zinc-800/80 bg-zinc-900/70 p-2.5">
          <div className="font-medium text-zinc-200">
            Dữ liệu thống kê Page:{" "}
            <span
              className={
                result.insights_check.status === "passed" ? "text-emerald-400" : "text-rose-400"
              }
            >
              {result.insights_check.status === "passed" ? "ĐẠT" : "LỖI"}
            </span>
          </div>
          <p className="mt-1 text-zinc-400">{result.insights_check.message}</p>
        </div>
      )}
    </div>
  );
}

function BatchVerifyResultBox({ result }: { result: TokenBatchVerifyResponse }) {
  return (
    <div className="space-y-3 rounded-xl border border-zinc-800 bg-zinc-950 p-4 text-xs">
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        <div className="rounded-lg bg-zinc-900 p-2.5">
          <div className="text-zinc-400">Đã kiểm tra</div>
          <div className="mt-0.5 text-base font-semibold text-white">
            {result.checked_count}/{result.total_requested}
          </div>
        </div>
        <div className="rounded-lg bg-emerald-500/10 p-2.5">
          <div className="text-emerald-300">Đạt</div>
          <div className="mt-0.5 text-base font-semibold text-emerald-300">
            {result.passed_count}
          </div>
        </div>
        <div className="rounded-lg bg-rose-500/10 p-2.5">
          <div className="text-rose-300">Lỗi / Đã khóa</div>
          <div className="mt-0.5 text-base font-semibold text-rose-300">
            {result.failed_count} ({result.locked_count} khóa)
          </div>
        </div>
        <div className="rounded-lg bg-amber-500/10 p-2.5">
          <div className="text-amber-300">Bỏ qua (đang khóa)</div>
          <div className="mt-0.5 text-base font-semibold text-amber-300">
            {result.skipped_locked_count}
          </div>
        </div>
      </div>

      <div className="max-h-56 space-y-1.5 overflow-y-auto pr-1">
        {result.results.map((item) => (
          <div
            key={item.token_id}
            className="rounded-lg border border-zinc-800/80 bg-zinc-900/70 p-2.5"
          >
            <div className="flex items-center justify-between gap-2">
              <span className="font-medium text-zinc-100">{item.token_name}</span>
              {item.skipped ? (
                <span className="inline-flex items-center gap-1 text-amber-400">
                  <AlertTriangle className="h-3.5 w-3.5" />
                  Bỏ qua (đang khóa)
                </span>
              ) : item.success ? (
                <span className="inline-flex items-center gap-1 text-emerald-400">
                  <CheckCircle2 className="h-3.5 w-3.5" />
                  Đạt
                </span>
              ) : (
                <span className="inline-flex items-center gap-1 text-rose-400">
                  <ShieldAlert className="h-3.5 w-3.5" />
                  {item.locked_now ? "Lỗi · Đã khóa" : "Lỗi"}
                </span>
              )}
            </div>
            {item.post_check && (
              <div className="mt-1 text-[11px] text-zinc-400">
                Đăng bài: {item.post_check.message}
              </div>
            )}
            {item.insights_check && (
              <div className="mt-0.5 text-[11px] text-zinc-400">
                Thống kê: {item.insights_check.message}
              </div>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}

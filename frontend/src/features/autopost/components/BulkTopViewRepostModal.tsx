import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  CalendarClock,
  CheckCircle2,
  Clock,
  Download,
  Eye,
  Link2Off,
  Loader2,
  Lock,
  MessageSquareText,
  Send,
  Sparkles,
  Trophy,
  X,
  Zap,
} from "lucide-react";
import { formatGmt7DateTime, parseGmt7LocalInputToIso } from "../../../shared/utils/datetime";
import { formatCompactNumber } from "../../analytics/components/StatusBadge";
import {
  createBulkTopViewsRepost,
  fetchAutoPostSettings,
  previewBulkTopViewsRepost,
} from "../api";
import type {
  CommentMode,
  RepostSortMode,
  RepostSourceKind,
  TokenDistributionMode,
} from "../types";
import { TokenDistributionModePicker } from "./TokenDistributionModePicker";

const SOURCE_KIND_LABELS: Record<RepostSourceKind, string> = {
  fb_reel: "FB Reel",
  autopost_history: "Auto Post",
  content_warehouse: "Kho Content",
};

export interface BulkTopViewRepostModalProps {
  initialSelectionMode?: RepostSortMode;
  initialPageIds?: number[];
  initialPageGroupId?: number | null;
  onClose: () => void;
  onPublished?: (campaignId: number) => void;
}

export function BulkTopViewRepostModal({
  initialSelectionMode = "top_views",
  initialPageIds = [],
  initialPageGroupId = null,
  onClose,
  onPublished,
}: BulkTopViewRepostModalProps) {
  const queryClient = useQueryClient();

  const settingsQuery = useQuery({
    queryKey: ["autopost-settings"],
    queryFn: fetchAutoPostSettings,
  });

  const [selectionMode, setSelectionMode] = useState<RepostSortMode>(initialSelectionMode);
  const [period, setPeriod] = useState<"all" | "30d" | "7d">("all");
  const [scopeMode, setScopeMode] = useState<"all" | "selected">(
    initialPageIds.length > 0 ? "selected" : "all",
  );
  const [commentEnabled, setCommentEnabled] = useState(true);
  const [commentPrefix, setCommentPrefix] = useState("FULL STORY");
  const [commentMode, setCommentMode] = useState<CommentMode>("after_all");
  const [isAiGenerated, setIsAiGenerated] = useState(true);
  const [stripLinkFromCaption, setStripLinkFromCaption] = useState(false);
  const [tokenDistributionMode, setTokenDistributionMode] =
    useState<TokenDistributionMode>("daily_single_token");
  const [scheduledLocal, setScheduledLocal] = useState("");
  const [feedback, setFeedback] = useState<string | null>(null);

  useEffect(() => {
    const s = settingsQuery.data;
    if (!s) return;
    setCommentEnabled(s.default_comment_enabled);
    setCommentPrefix(s.default_comment_prefix || "FULL STORY");
    setCommentMode(s.default_comment_mode ?? "after_all");
    setIsAiGenerated(s.default_is_ai_generated ?? true);
    setStripLinkFromCaption(s.default_strip_link_from_caption ?? false);
    setTokenDistributionMode(
      s.token_distribution_mode === "daily_single_token" ? "daily_single_token" : "round_robin",
    );
  }, [settingsQuery.data]);

  const effectivePageIds = scopeMode === "selected" ? initialPageIds : [];
  const effectiveGroupId = scopeMode === "all" ? initialPageGroupId : null;

  const previewQuery = useQuery({
    queryKey: [
      "autopost-bulk-top-views-preview",
      selectionMode,
      period,
      scopeMode,
      effectivePageIds,
      effectiveGroupId,
      tokenDistributionMode,
      stripLinkFromCaption,
    ],
    queryFn: () =>
      previewBulkTopViewsRepost({
        selection_mode: selectionMode,
        period,
        token_distribution_mode: tokenDistributionMode,
        page_ids: effectivePageIds,
        page_group_id: effectiveGroupId,
        strip_link_from_caption: stripLinkFromCaption,
      }),
  });

  const launchMutation = useMutation({
    mutationFn: () => {
      const scheduledIso = parseGmt7LocalInputToIso(scheduledLocal);
      return createBulkTopViewsRepost({
        selection_mode: selectionMode,
        period,
        token_distribution_mode: tokenDistributionMode,
        page_ids: effectivePageIds,
        page_group_id: effectiveGroupId,
        comment_enabled: commentEnabled,
        comment_prefix: commentPrefix.trim() || "FULL STORY",
        comment_mode: commentMode,
        is_ai_generated: isAiGenerated,
        strip_link_from_caption: stripLinkFromCaption,
        scheduled_at: scheduledIso,
      });
    },
    onSuccess: (camp) => {
      void queryClient.invalidateQueries({ queryKey: ["autopost-campaigns"] });
      void queryClient.invalidateQueries({ queryKey: ["autopost-targets"] });
      void queryClient.invalidateQueries({ queryKey: ["analytics-pages"] });
      onPublished?.(camp.id);
      onClose();
    },
    onError: (err: Error) => setFeedback(err.message),
  });

  const preview = previewQuery.data;
  const isLatestMode = selectionMode === "latest";

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm">
      <div className="flex max-h-[92vh] w-full max-w-5xl flex-col overflow-hidden rounded-2xl border border-zinc-800 bg-zinc-950 shadow-2xl">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-zinc-800 bg-zinc-900/70 px-5 py-4">
          <div className="flex items-center gap-3">
            <div
              className={`flex h-10 w-10 items-center justify-center rounded-xl ${
                isLatestMode
                  ? "bg-sky-500/15 text-sky-400"
                  : "bg-amber-500/15 text-amber-400"
              }`}
            >
              {isLatestMode ? <Clock className="h-5 w-5" /> : <Trophy className="h-5 w-5" />}
            </div>
            <div>
              <h2 className="text-base font-semibold text-white">
                {isLatestMode
                  ? "Đăng lại bài mới nhất cho toàn bộ Fanpage đang quản lý"
                  : "Đăng lại bài Top View cho toàn bộ Fanpage đang quản lý"}
              </h2>
              <p className="text-xs text-zinc-400">
                {isLatestMode
                  ? "Tự chọn bài đăng mới nhất mỗi Page (kết hợp Lịch sử Auto Post / Kho Content & Reels FB). Chưa có video trên máy sẽ tự tải bằng API Tải Reels."
                  : "Chỉ đăng trên các Page chưa bị khóa: Page có sẵn video sẽ đăng luôn, Page chưa có video sẽ tự tải bằng API Tải Reels."}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-zinc-400 hover:bg-zinc-800 hover:text-white"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Body */}
        <div className="flex-1 space-y-4 overflow-y-auto p-5">
          {feedback && (
            <div className="flex items-start gap-2 rounded-xl border border-rose-500/30 bg-rose-500/10 px-3.5 py-2.5 text-xs text-rose-300">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{feedback}</span>
            </div>
          )}

          {/* Config Grid */}
          <div className="grid gap-3 rounded-xl border border-zinc-800 bg-zinc-900/40 p-4 md:grid-cols-2">
            {/* Selection Mode Switcher */}
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-zinc-800/80 pb-3 md:col-span-2">
              <span className="text-xs font-medium text-zinc-300">Chế độ chọn bài mỗi Page</span>
              <div className="flex rounded-xl border border-zinc-800 bg-zinc-950 p-1 text-xs">
                <button
                  type="button"
                  onClick={() => setSelectionMode("latest")}
                  className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 font-medium transition ${
                    isLatestMode
                      ? "bg-sky-600 text-white shadow-sm"
                      : "text-zinc-400 hover:text-zinc-200"
                  }`}
                >
                  <Clock className="h-3.5 w-3.5" /> Bài mới nhất
                </button>
                <button
                  type="button"
                  onClick={() => setSelectionMode("top_views")}
                  className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 font-medium transition ${
                    !isLatestMode
                      ? "bg-amber-600 text-white shadow-sm"
                      : "text-zinc-400 hover:text-zinc-200"
                  }`}
                >
                  <Trophy className="h-3.5 w-3.5" /> Bài Top View #1
                </button>
              </div>
            </div>

            {/* Explicit 2-option Token Distribution Picker */}
            <div className="md:col-span-2">
              <TokenDistributionModePicker
                compact
                value={tokenDistributionMode}
                onChange={(mode) => setTokenDistributionMode(mode)}
              />
            </div>

            {/* Period */}
            <div className="space-y-1.5">
              <label className="block text-xs font-medium text-zinc-300">
                {isLatestMode
                  ? "Khoảng thời gian xét bài mới nhất"
                  : "Khoảng xét Top View (#1 mỗi Page)"}
              </label>
              <select
                value={period}
                onChange={(e) => setPeriod(e.target.value as "all" | "30d" | "7d")}
                className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-xs text-zinc-100 outline-none focus:border-indigo-500"
              >
                <option value="all">Tất cả thời gian</option>
                <option value="30d">30 ngày gần nhất</option>
                <option value="7d">7 ngày gần nhất</option>
              </select>
            </div>

            {/* Schedule */}
            <div className="space-y-1.5">
              <label className="flex items-center gap-1.5 text-xs font-medium text-zinc-300">
                <CalendarClock className="h-3.5 w-3.5 text-sky-400" />
                Hẹn giờ (trống = Chạy ngay)
              </label>
              <input
                type="datetime-local"
                value={scheduledLocal}
                onChange={(e) => setScheduledLocal(e.target.value)}
                className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-xs text-zinc-100 outline-none focus:border-indigo-500"
              />
            </div>

            {/* Scope + First Comment */}
            <div className="flex flex-wrap items-center justify-between gap-3 md:col-span-2 border-t border-zinc-800/80 pt-3">
              {initialPageIds.length > 0 ? (
                <div className="flex items-center gap-3 text-xs">
                  <span className="text-zinc-400">Phạm vi:</span>
                  <label className="inline-flex cursor-pointer items-center gap-1.5 text-zinc-200">
                    <input
                      type="radio"
                      checked={scopeMode === "all"}
                      onChange={() => setScopeMode("all")}
                      className="accent-indigo-500"
                    />
                    Toàn bộ Page đang quản lý
                  </label>
                  <label className="inline-flex cursor-pointer items-center gap-1.5 text-zinc-200">
                    <input
                      type="radio"
                      checked={scopeMode === "selected"}
                      onChange={() => setScopeMode("selected")}
                      className="accent-indigo-500"
                    />
                    Chỉ {initialPageIds.length} Page đang tick
                  </label>
                </div>
              ) : (
                <span className="text-xs text-zinc-400">
                  Phạm vi:{" "}
                  <strong className="text-zinc-200">
                    {initialPageGroupId ? "Nhóm Page đang lọc" : "Toàn bộ Fanpage đang quản lý"}
                  </strong>
                </span>
              )}

              <div className="flex flex-wrap items-center gap-3 text-xs">
                <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-fuchsia-500/30 bg-fuchsia-500/10 px-2.5 py-1 text-[11px] font-medium text-fuchsia-200">
                  <input
                    type="checkbox"
                    checked={isAiGenerated}
                    onChange={(e) => setIsAiGenerated(e.target.checked)}
                    className="accent-fuchsia-500"
                  />
                  <Sparkles className="h-3 w-3 text-fuchsia-400" />
                  Gắn nhãn AI (AI info)
                </label>
                <label
                  className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-sky-500/30 bg-sky-500/10 px-2.5 py-1 text-[11px] font-medium text-sky-200"
                  title="Lọc bỏ mọi đường dẫn URL khỏi caption khi đăng; vẫn giữ Link Chương 1 để gửi ở Bình luận đầu tiên"
                >
                  <input
                    type="checkbox"
                    checked={stripLinkFromCaption}
                    onChange={(e) => setStripLinkFromCaption(e.target.checked)}
                    className="accent-sky-500"
                  />
                  <Link2Off className="h-3 w-3 text-sky-400" />
                  Không ghép link vào caption
                </label>
                <label className="inline-flex cursor-pointer items-center gap-1.5 text-zinc-200">
                  <input
                    type="checkbox"
                    checked={commentEnabled}
                    onChange={(e) => setCommentEnabled(e.target.checked)}
                    className="accent-emerald-500"
                  />
                  <MessageSquareText className="h-3.5 w-3.5 text-emerald-400" />
                  Comment Link Chương 1
                </label>
                {commentEnabled && (
                  <>
                    <input
                      type="text"
                      value={commentPrefix}
                      onChange={(e) => setCommentPrefix(e.target.value)}
                      placeholder="FULL STORY"
                      className="w-36 rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1 text-xs text-zinc-100 outline-none focus:border-indigo-500"
                    />
                    <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-amber-500/30 bg-amber-500/10 px-2.5 py-1 text-[11px] font-medium text-amber-200">
                      <input
                        type="checkbox"
                        checked={commentMode === "immediate"}
                        onChange={(e) =>
                          setCommentMode(e.target.checked ? "immediate" : "after_all")
                        }
                        className="accent-amber-500"
                      />
                      <Zap className="h-3 w-3 text-amber-400" />
                      Đăng xong cmt luôn
                    </label>
                  </>
                )}
              </div>
            </div>
          </div>

          {/* Preview Summary & Rows */}
          {previewQuery.isLoading ? (
            <div className="flex items-center justify-center rounded-xl border border-zinc-800 bg-zinc-900/40 py-10 text-xs text-zinc-400">
              <Loader2 className="mr-2 h-4 w-4 animate-spin" />{" "}
              {isLatestMode
                ? "Đang quét bài mới nhất & trạng thái khóa từng Page..."
                : "Đang quét Top View & trạng thái khóa từng Page..."}
            </div>
          ) : preview ? (
            <div className="space-y-3">
              <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
                <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 p-3 text-xs">
                  <div className="text-[11px] text-emerald-300/80">Có sẵn video (đăng luôn)</div>
                  <div className="mt-1 text-lg font-bold text-emerald-300">
                    {preview.ready_local_count} Page
                  </div>
                </div>
                <div className="rounded-xl border border-sky-500/30 bg-sky-500/10 p-3 text-xs">
                  <div className="text-[11px] text-sky-300/80">Chưa có video (tự tải Reels)</div>
                  <div className="mt-1 text-lg font-bold text-sky-300">
                    {preview.auto_download_count} Page
                  </div>
                </div>
                <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 p-3 text-xs">
                  <div className="text-[11px] text-amber-300/80">Bỏ qua (đang khóa / thiếu Token)</div>
                  <div className="mt-1 text-lg font-bold text-amber-300">
                    {preview.skipped_locked_count} Page
                  </div>
                </div>
                <div className="rounded-xl border border-zinc-700 bg-zinc-900/60 p-3 text-xs">
                  <div className="text-[11px] text-zinc-400">
                    {isLatestMode ? "Chưa có bài đăng" : "Chưa có bài Reel"}
                  </div>
                  <div className="mt-1 text-lg font-bold text-zinc-200">
                    {preview.skipped_no_reel_count} Page
                  </div>
                </div>
              </div>

              <div className="max-h-72 overflow-y-auto rounded-xl border border-zinc-800 bg-zinc-900/30">
                <table className="w-full text-left text-xs">
                  <thead className="sticky top-0 bg-zinc-900 text-[11px] text-zinc-400">
                    <tr>
                      <th className="px-3 py-2">Fanpage</th>
                      <th className="px-3 py-2">Token đăng</th>
                      <th className="px-3 py-2">
                        {isLatestMode ? "Bài mới nhất" : "Bài Top View #1"}
                      </th>
                      <th className="px-3 py-2 text-right">
                        {isLatestMode ? "Thời gian đăng" : "View"}
                      </th>
                      <th className="px-3 py-2">Xử lý</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-zinc-800/70">
                    {preview.rows.map((row) => (
                      <tr key={row.page_id} className={row.eligible ? "" : "opacity-60"}>
                        <td className="px-3 py-2 font-medium text-zinc-200">
                          <div>{row.page_name}</div>
                          {row.page_group_name && (
                            <div className="text-[10px] text-zinc-500">{row.page_group_name}</div>
                          )}
                        </td>
                        <td className="whitespace-nowrap px-3 py-2">
                          {row.eligible && row.token_name ? (
                            <span className="rounded bg-indigo-500/15 px-2 py-0.5 text-[11px] font-medium text-indigo-300">
                              {row.token_name}
                            </span>
                          ) : (
                            <span className="text-zinc-500">—</span>
                          )}
                        </td>
                        <td className="max-w-xs px-3 py-2 text-zinc-300">
                          <div className="truncate">
                            {row.eligible
                              ? row.caption_preview ||
                                (row.fb_reel_id ? `Reel #${row.fb_reel_id}` : "Bài đã đăng")
                              : row.skip_reason}
                          </div>
                          {row.eligible && isLatestMode && row.source_kind && (
                            <div className="mt-0.5 flex items-center gap-2 text-[10px] text-zinc-500">
                              <span className="rounded bg-zinc-800 px-1.5 py-0.5 text-zinc-300">
                                {SOURCE_KIND_LABELS[row.source_kind]}
                              </span>
                              {row.views > 0 && (
                                <span className="inline-flex items-center gap-0.5 text-sky-400">
                                  <Eye className="h-2.5 w-2.5" />
                                  {formatCompactNumber(row.views)}
                                </span>
                              )}
                            </div>
                          )}
                        </td>
                        <td className="whitespace-nowrap px-3 py-2 text-right font-mono text-zinc-300">
                          {row.eligible ? (
                            isLatestMode ? (
                              <span className="text-[11px] text-zinc-300">
                                {formatGmt7DateTime(row.published_at, false)}
                              </span>
                            ) : (
                              <span className="inline-flex items-center gap-1">
                                <Eye className="h-3 w-3 text-sky-400" />
                                {formatCompactNumber(row.views)}
                              </span>
                            )
                          ) : (
                            "—"
                          )}
                        </td>
                        <td className="px-3 py-2">
                          {!row.eligible ? (
                            <span className="inline-flex items-center gap-1 rounded bg-zinc-800 px-2 py-0.5 text-[10px] text-zinc-400">
                              <Lock className="h-3 w-3" /> Bỏ qua ({row.effective_label})
                            </span>
                          ) : row.has_local_video ? (
                            <span className="inline-flex items-center gap-1 rounded bg-emerald-500/15 px-2 py-0.5 text-[10px] text-emerald-300">
                              <CheckCircle2 className="h-3 w-3" /> Sẵn sàng đăng ngay
                            </span>
                          ) : (
                            <span className="inline-flex items-center gap-1 rounded bg-sky-500/15 px-2 py-0.5 text-[10px] text-sky-300">
                              <Download className="h-3 w-3" /> Tự tải video &amp; đăng
                            </span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          ) : null}
        </div>

        {/* Footer */}
        <div className="flex items-center justify-between gap-3 border-t border-zinc-800 bg-zinc-900/70 px-5 py-3.5">
          <span className="text-xs text-zinc-400">
            Chiến dịch chạy nền tuần tự với giãn cách{" "}
            <strong className="text-zinc-200">
              {settingsQuery.data?.delay_min_seconds ?? 60}–{settingsQuery.data?.delay_max_seconds ?? 120}s/Page
            </strong>{" "}
            &amp; nghỉ{" "}
            <strong className="text-zinc-200">
              {settingsQuery.data?.default_cooldown_hours ?? 5}h
            </strong>
            .
          </span>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg border border-zinc-700 px-4 py-2 text-xs font-medium text-zinc-300 hover:bg-zinc-800"
            >
              Hủy
            </button>
            <button
              type="button"
              disabled={
                !preview ||
                preview.eligible_count === 0 ||
                launchMutation.isPending
              }
              onClick={() => launchMutation.mutate()}
              className={`inline-flex items-center gap-2 rounded-lg px-4 py-2 text-xs font-semibold text-white disabled:cursor-not-allowed disabled:opacity-40 ${
                isLatestMode
                  ? "bg-sky-600 hover:bg-sky-500"
                  : "bg-amber-600 hover:bg-amber-500"
              }`}
            >
              {launchMutation.isPending ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Send className="h-3.5 w-3.5" />
              )}
              {launchMutation.isPending
                ? "Đang khởi tạo chiến dịch..."
                : isLatestMode
                  ? `Đăng lại bài mới nhất (${preview?.eligible_count ?? 0} Page)`
                  : `Đăng lại Top View (${preview?.eligible_count ?? 0} Page)`}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

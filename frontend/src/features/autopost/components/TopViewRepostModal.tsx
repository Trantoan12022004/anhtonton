import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  CalendarClock,
  CheckCircle2,
  Clock,
  Download,
  ExternalLink,
  Eye,
  Film,
  FolderOpen,
  KeyRound,
  Link2Off,
  Loader2,
  MessageSquareText,
  RefreshCw,
  Send,
  ShieldCheck,
  Sparkles,
  Trophy,
  Unlock,
  X,
} from "lucide-react";
import { formatGmt7DateTime, parseGmt7LocalInputToIso } from "../../../shared/utils/datetime";
import { unlockPage, verifyUnlockPage } from "../../analytics/api";
import { formatCompactNumber, openUrlInApp } from "../../analytics/components/StatusBadge";
import {
  createSingleRepost,
  fetchAutoPostSettings,
  fetchAutoPostTargets,
  fetchPageTopViews,
  importTopViewToLocal,
} from "../api";
import type {
  CommentMode,
  PageTopViewItem,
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

function getRepostItemKey(item: PageTopViewItem): string {
  if (item.reel_id !== null) return `reel:${item.reel_id}`;
  if (item.source_item_id !== null) return `ap:${item.source_item_id}`;
  if (item.content_item_id !== null) return `ci:${item.content_item_id}`;
  return `fb:${item.fb_reel_id ?? item.published_at ?? item.caption.slice(0, 24)}`;
}

export interface TopViewRepostModalProps {
  pageId: number;
  pageName: string;
  initialSortMode?: RepostSortMode;
  initialReelId?: number | null;
  initialContentItem?: {
    id: number;
    title: string;
    caption: string;
    first_chapter_url: string;
    video_path: string;
    posted_count: number;
  } | null;
  onClose: () => void;
  onPublished?: (campaignId: number) => void;
}

export function TopViewRepostModal({
  pageId,
  pageName,
  initialSortMode = "top_views",
  initialReelId = null,
  initialContentItem = null,
  onClose,
  onPublished,
}: TopViewRepostModalProps) {
  const queryClient = useQueryClient();
  const isDirectContentMode = Boolean(initialContentItem && !initialReelId);

  const settingsQuery = useQuery({
    queryKey: ["autopost-settings"],
    queryFn: fetchAutoPostSettings,
  });

  const [sortMode, setSortMode] = useState<RepostSortMode>(
    initialReelId ? "top_views" : initialSortMode,
  );
  const [limit, setLimit] = useState<number>(initialReelId ? 50 : 3);
  const [period, setPeriod] = useState<"all" | "30d" | "7d">("all");
  const [selectedItemKey, setSelectedItemKey] = useState<string | null>(
    initialReelId !== null ? `reel:${initialReelId}` : null,
  );
  const [commentEnabled, setCommentEnabled] = useState<boolean>(true);
  const [commentPrefix, setCommentPrefix] = useState<string>("FULL STORY");
  const [commentMode, setCommentMode] = useState<CommentMode>("after_all");
  const [isAiGenerated, setIsAiGenerated] = useState<boolean>(true);
  const [stripLinkFromCaption, setStripLinkFromCaption] = useState<boolean>(false);
  const [tokenDistributionMode, setTokenDistributionMode] =
    useState<TokenDistributionMode>("daily_single_token");
  const [captionOverride, setCaptionOverride] = useState<string>("");
  const [chapterUrlOverride, setChapterUrlOverride] = useState<string>("");
  const [scheduledLocal, setScheduledLocal] = useState<string>("");
  const [feedback, setFeedback] = useState<{ tone: "ok" | "error"; text: string } | null>(null);

  useEffect(() => {
    if (settingsQuery.data) {
      if (!initialReelId) {
        setLimit(settingsQuery.data.default_top_views_limit || 3);
      }
      setCommentEnabled(settingsQuery.data.default_comment_enabled);
      setCommentPrefix(settingsQuery.data.default_comment_prefix || "FULL STORY");
      setCommentMode(settingsQuery.data.default_comment_mode ?? "after_all");
      setIsAiGenerated(settingsQuery.data.default_is_ai_generated ?? true);
      setStripLinkFromCaption(settingsQuery.data.default_strip_link_from_caption ?? false);
      setTokenDistributionMode(
        settingsQuery.data.token_distribution_mode === "daily_single_token"
          ? "daily_single_token"
          : "round_robin",
      );
    }
  }, [settingsQuery.data, initialReelId]);

  const targetsQuery = useQuery({
    queryKey: ["autopost-targets", null, tokenDistributionMode],
    queryFn: () => fetchAutoPostTargets(null, tokenDistributionMode),
  });

  const topViewsQuery = useQuery({
    queryKey: ["autopost-page-top-views", pageId, limit, period, sortMode],
    queryFn: () => fetchPageTopViews(pageId, { limit, period, sort_by: sortMode }),
    enabled: !isDirectContentMode,
  });

  const pageTarget = useMemo(
    () => targetsQuery.data?.pages.find((p) => p.id === pageId) ?? null,
    [targetsQuery.data, pageId],
  );

  const selectedReel: PageTopViewItem | null = useMemo(() => {
    if (isDirectContentMode) return null;
    const items = topViewsQuery.data?.items ?? [];
    if (selectedItemKey !== null) {
      const exact = items.find((i) => getRepostItemKey(i) === selectedItemKey);
      if (exact) return exact;
    }
    return items[0] ?? null;
  }, [isDirectContentMode, topViewsQuery.data, selectedItemKey]);

  const selectedResolvedKey = selectedReel ? getRepostItemKey(selectedReel) : null;

  useEffect(() => {
    if (isDirectContentMode && initialContentItem) {
      setCaptionOverride(initialContentItem.caption || "");
      setChapterUrlOverride(initialContentItem.first_chapter_url || "");
    } else if (selectedReel) {
      setSelectedItemKey(getRepostItemKey(selectedReel));
      setCaptionOverride(selectedReel.caption || selectedReel.description || "");
      setChapterUrlOverride(selectedReel.first_chapter_url || "");
    }
  }, [
    isDirectContentMode,
    initialContentItem,
    selectedResolvedKey,
    selectedReel?.has_local_content,
  ]);

  const invalidateAll = () => {
    void queryClient.invalidateQueries({ queryKey: ["autopost-page-top-views", pageId] });
    void queryClient.invalidateQueries({ queryKey: ["autopost-targets"] });
    void queryClient.invalidateQueries({ queryKey: ["autopost-campaigns"] });
    void queryClient.invalidateQueries({ queryKey: ["analytics-pages"] });
    void queryClient.invalidateQueries({ queryKey: ["analytics-page-detail"] });
    void queryClient.invalidateQueries({ queryKey: ["content-items"] });
  };

  const importMutation = useMutation({
    mutationFn: (args: { reelId: number; manualPath?: string | null }) =>
      importTopViewToLocal(args.reelId, {
        manual_video_path: args.manualPath ?? null,
        caption: captionOverride || null,
        first_chapter_url: chapterUrlOverride || null,
      }),
    onSuccess: (res) => {
      setFeedback({ tone: "ok", text: res.message });
      invalidateAll();
    },
    onError: (err: Error) => {
      setFeedback({ tone: "error", text: err.message });
    },
  });

  const unlockMutation = useMutation({
    mutationFn: () => unlockPage(pageId),
    onSuccess: () => {
      setFeedback({ tone: "ok", text: "Đã mở khóa Page thành công!" });
      invalidateAll();
    },
    onError: (err: Error) => setFeedback({ tone: "error", text: err.message }),
  });

  const verifyUnlockMutation = useMutation({
    mutationFn: () => verifyUnlockPage(pageId),
    onSuccess: (res) => {
      setFeedback({
        tone: res.unlocked ? "ok" : "error",
        text: res.message,
      });
      invalidateAll();
    },
    onError: (err: Error) => setFeedback({ tone: "error", text: err.message }),
  });

  const repostMutation = useMutation({
    mutationFn: () => {
      const scheduledIso = parseGmt7LocalInputToIso(scheduledLocal);
      return createSingleRepost({
        page_id: pageId,
        token_distribution_mode: tokenDistributionMode,
        content_item_id: isDirectContentMode
          ? initialContentItem?.id ?? null
          : selectedReel?.content_item_id ?? null,
        reel_id: isDirectContentMode ? null : selectedReel?.reel_id ?? null,
        source_item_id: isDirectContentMode ? null : selectedReel?.source_item_id ?? null,
        mode_hint: isDirectContentMode
          ? "repost"
          : sortMode === "latest"
            ? "latest_posts"
            : "top_views",
        caption_override: captionOverride,
        first_chapter_url_override: chapterUrlOverride,
        comment_enabled: commentEnabled,
        comment_prefix: commentPrefix.trim() || "FULL STORY",
        comment_mode: commentMode,
        is_ai_generated: isAiGenerated,
        strip_link_from_caption: stripLinkFromCaption,
        scheduled_at: scheduledIso,
      });
    },
    onSuccess: (camp) => {
      invalidateAll();
      onPublished?.(camp.id);
      onClose();
    },
    onError: (err: Error) => {
      setFeedback({ tone: "error", text: err.message });
    },
  });

  const handleAttachManualVideo = async (reelId: number) => {
    if (!window.desktopApi?.selectVideoFiles) {
      setFeedback({
        tone: "error",
        text: "Chỉ hỗ trợ chọn file video trực tiếp trong ứng dụng Electron Desktop.",
      });
      return;
    }
    const picked = await window.desktopApi.selectVideoFiles();
    if (!picked || picked.length === 0) return;
    importMutation.mutate({ reelId, manualPath: picked[0] });
  };

  const commentPreview =
    commentEnabled && chapterUrlOverride.trim()
      ? `${(commentPrefix.trim() || "FULL STORY").replace(/:+$/, "")}: ${chapterUrlOverride.trim()}`
      : null;

  const hasSourceSelected = isDirectContentMode
    ? Boolean(initialContentItem?.id)
    : Boolean(selectedReel);

  const pageBlocked =
    pageTarget &&
    (pageTarget.in_active_campaign ||
      pageTarget.effective_status === "locked_manual" ||
      pageTarget.effective_status === "locked_post_cooldown" ||
      pageTarget.effective_status === "locked_post_error");

  const selectedCannotDownload = Boolean(
    !isDirectContentMode &&
      selectedReel &&
      (!selectedReel.has_local_content || !selectedReel.video_exists) &&
      !selectedReel.can_auto_download,
  );

  const canSubmit =
    hasSourceSelected &&
    !selectedCannotDownload &&
    !pageBlocked &&
    !(pageTarget && pageTarget.ineligible_reason) &&
    !repostMutation.isPending;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm">
      <div className="flex max-h-[92vh] w-full max-w-4xl flex-col overflow-hidden rounded-2xl border border-zinc-800 bg-zinc-950 shadow-2xl">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-zinc-800 bg-zinc-900/70 px-5 py-4">
          <div className="flex items-center gap-3">
            <div
              className={`flex h-10 w-10 items-center justify-center rounded-xl ${
                isDirectContentMode
                  ? "bg-indigo-500/15 text-indigo-400"
                  : sortMode === "latest"
                    ? "bg-sky-500/15 text-sky-400"
                    : "bg-amber-500/15 text-amber-400"
              }`}
            >
              {isDirectContentMode ? (
                <RefreshCw className="h-5 w-5" />
              ) : sortMode === "latest" ? (
                <Clock className="h-5 w-5" />
              ) : (
                <Trophy className="h-5 w-5" />
              )}
            </div>
            <div>
              <h2 className="text-base font-semibold text-white">
                {isDirectContentMode
                  ? `Đăng lại bài viết lên ${pageName}`
                  : sortMode === "latest"
                    ? `Đăng lại bài mới nhất — ${pageName}`
                    : `Đăng lại bài Top View — ${pageName}`}
              </h2>
              <p className="text-xs text-zinc-400">
                Đăng lại trực tiếp dưới dạng Facebook Reels trên chính Fanpage này (Quy tắc 1 Video = 1 Page).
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
        <div className="flex-1 space-y-5 overflow-y-auto p-5">
          {feedback && (
            <div
              className={`flex items-start gap-2 rounded-xl border px-3.5 py-2.5 text-xs ${
                feedback.tone === "ok"
                  ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
                  : "border-rose-500/30 bg-rose-500/10 text-rose-300"
              }`}
            >
              {feedback.tone === "ok" ? (
                <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />
              ) : (
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
              )}
              <span>{feedback.text}</span>
            </div>
          )}

          {/* Page Lock Alert (if any) */}
          {pageBlocked && pageTarget && (
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-500/30 bg-amber-500/10 px-4 py-3 text-xs text-amber-200">
              <div className="flex items-start gap-2">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
                <div>
                  <div className="font-medium text-amber-100">
                    Page đang bị khóa: {pageTarget.effective_label}
                    {pageTarget.remaining_minutes
                      ? ` (còn ~${pageTarget.remaining_minutes} phút)`
                      : ""}
                  </div>
                  {pageTarget.lock_reason && (
                    <div className="mt-0.5 text-amber-300/80">{pageTarget.lock_reason}</div>
                  )}
                </div>
              </div>
              {pageTarget.effective_status === "locked_post_error" ? (
                <button
                  type="button"
                  onClick={() => verifyUnlockMutation.mutate()}
                  disabled={verifyUnlockMutation.isPending}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-amber-500 px-3 py-1.5 font-medium text-zinc-950 hover:bg-amber-400 disabled:opacity-50"
                >
                  {verifyUnlockMutation.isPending ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <ShieldCheck className="h-3.5 w-3.5" />
                  )}
                  Kiểm tra lại &amp; Mở khóa
                </button>
              ) : (
                <button
                  type="button"
                  onClick={() => unlockMutation.mutate()}
                  disabled={unlockMutation.isPending}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-amber-500 px-3 py-1.5 font-medium text-zinc-950 hover:bg-amber-400 disabled:opacity-50"
                >
                  {unlockMutation.isPending ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Unlock className="h-3.5 w-3.5" />
                  )}
                  Mở khóa thủ công
                </button>
              )}
            </div>
          )}

          {/* Top Views / Latest Selector (when not Direct Content Mode) */}
          {!isDirectContentMode && (
            <div className="space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <div className="text-xs font-semibold uppercase tracking-wide text-zinc-400">
                    1. Chọn bài ({topViewsQuery.data?.items.length ?? 0} bài)
                  </div>
                  <div className="flex rounded-lg border border-zinc-800 bg-zinc-900 p-0.5 text-xs">
                    <button
                      type="button"
                      onClick={() => {
                        setSortMode("top_views");
                        setSelectedItemKey(null);
                      }}
                      className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 transition ${
                        sortMode === "top_views"
                          ? "bg-amber-600 font-medium text-white"
                          : "text-zinc-400 hover:text-zinc-200"
                      }`}
                    >
                      <Trophy className="h-3 w-3" /> Top View
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setSortMode("latest");
                        setSelectedItemKey(null);
                      }}
                      className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 transition ${
                        sortMode === "latest"
                          ? "bg-sky-600 font-medium text-white"
                          : "text-zinc-400 hover:text-zinc-200"
                      }`}
                    >
                      <Clock className="h-3 w-3" /> Bài mới nhất
                    </button>
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  <div className="flex rounded-lg border border-zinc-800 bg-zinc-900 p-0.5 text-xs">
                    {[3, 5, 10].map((n) => (
                      <button
                        key={n}
                        type="button"
                        onClick={() => setLimit(n)}
                        className={`rounded-md px-2.5 py-1 transition ${
                          limit === n
                            ? "bg-indigo-600 font-medium text-white"
                            : "text-zinc-400 hover:text-zinc-200"
                        }`}
                      >
                        {sortMode === "latest" ? `${n} bài` : `Top ${n}`}
                      </button>
                    ))}
                  </div>
                  <select
                    value={period}
                    onChange={(e) => setPeriod(e.target.value as "all" | "30d" | "7d")}
                    className="rounded-lg border border-zinc-800 bg-zinc-900 px-2.5 py-1 text-xs text-zinc-200 outline-none focus:border-indigo-500"
                  >
                    <option value="all">Toàn thời gian</option>
                    <option value="30d">30 ngày gần đây</option>
                    <option value="7d">7 ngày gần đây</option>
                  </select>
                </div>
              </div>

              {topViewsQuery.isLoading ? (
                <div className="flex items-center justify-center rounded-xl border border-zinc-800 bg-zinc-900/40 py-10 text-sm text-zinc-400">
                  <Loader2 className="mr-2 h-4 w-4 animate-spin" />{" "}
                  {sortMode === "latest"
                    ? "Đang tải bài mới nhất của Fanpage..."
                    : "Đang tải Top View của Fanpage..."}
                </div>
              ) : (topViewsQuery.data?.items.length ?? 0) === 0 ? (
                <div className="rounded-xl border border-dashed border-zinc-800 bg-zinc-900/30 p-6 text-center text-sm text-zinc-400">
                  {sortMode === "latest" ? (
                    <>
                      Fanpage này chưa có bài đăng nào trong lịch sử Auto Post hoặc Reels đã đồng bộ. Hãy đăng bài mới hoặc đồng bộ ở tab{" "}
                      <strong className="text-zinc-200">Fanpage Analytics</strong> trước.
                    </>
                  ) : (
                    <>
                      Fanpage này chưa có dữ liệu Reels. Hãy đồng bộ ở tab{" "}
                      <strong className="text-zinc-200">Fanpage Analytics</strong> trước.
                    </>
                  )}
                </div>
              ) : (
                <div className="grid gap-3 sm:grid-cols-3">
                  {topViewsQuery.data!.items.map((item, idx) => {
                    const itemKey = getRepostItemKey(item);
                    const isSelected = selectedResolvedKey === itemKey;
                    return (
                      <div
                        key={itemKey}
                        onClick={() => setSelectedItemKey(itemKey)}
                        className={`cursor-pointer rounded-xl border p-3.5 transition ${
                          isSelected
                            ? "border-indigo-500 bg-indigo-500/10 ring-1 ring-indigo-500/40"
                            : "border-zinc-800 bg-zinc-900/50 hover:border-zinc-700"
                        }`}
                      >
                        <div className="flex items-center justify-between gap-2">
                          {sortMode === "latest" ? (
                            <span className="inline-flex items-center gap-1 rounded-md bg-sky-500/15 px-2 py-0.5 text-[11px] font-bold text-sky-300">
                              <Clock className="h-3 w-3" /> {idx === 0 ? "Mới nhất" : `#${idx + 1}`}
                            </span>
                          ) : (
                            <span className="inline-flex items-center gap-1 rounded-md bg-amber-500/15 px-2 py-0.5 text-[11px] font-bold text-amber-300">
                              <Trophy className="h-3 w-3" /> #{idx + 1}
                            </span>
                          )}
                          <div className="flex items-center gap-1.5 text-xs font-semibold text-white">
                            {item.source_kind === "fb_reel" || item.views > 0 ? (
                              <>
                                <Eye className="h-3.5 w-3.5 text-sky-400" />
                                {formatCompactNumber(item.views)}
                                {item.views_delta_24h > 0 && (
                                  <span className="text-[10px] text-emerald-400">
                                    +{formatCompactNumber(item.views_delta_24h)}
                                  </span>
                                )}
                              </>
                            ) : (
                              <span className="rounded bg-zinc-800 px-1.5 py-0.5 text-[10px] font-medium text-zinc-300">
                                {SOURCE_KIND_LABELS[item.source_kind]}
                              </span>
                            )}
                          </div>
                        </div>

                        {sortMode === "latest" && (
                          <div className="mt-1.5 flex items-center justify-between gap-1 text-[10px] text-zinc-400">
                            <span>{formatGmt7DateTime(item.published_at, false)}</span>
                            <span className="rounded bg-zinc-800/80 px-1.5 py-0.5 text-[10px] text-zinc-300">
                              {SOURCE_KIND_LABELS[item.source_kind]}
                            </span>
                          </div>
                        )}

                        <p className="mt-2 line-clamp-3 min-h-[3.25rem] text-xs text-zinc-300">
                          {item.caption || item.description || item.title || "(Không có caption)"}
                        </p>

                        <div className="mt-3 flex flex-wrap items-center justify-between gap-1.5 border-t border-zinc-800/80 pt-2.5 text-[11px]">
                          {item.has_local_content && item.video_exists ? (
                            <span className="inline-flex items-center gap-1 text-emerald-400">
                              <CheckCircle2 className="h-3.5 w-3.5" /> Đã có video trên máy
                            </span>
                          ) : item.can_auto_download ? (
                            <span className="inline-flex items-center gap-1 text-sky-400">
                              <Download className="h-3.5 w-3.5" /> Tự tải khi bấm Đăng lại
                            </span>
                          ) : (
                            <span className="inline-flex items-center gap-1 text-rose-400">
                              <AlertTriangle className="h-3.5 w-3.5" /> Thiếu file &amp; link Reel
                            </span>
                          )}
                          {item.permalink_url && (
                            <button
                              type="button"
                              onClick={(e) => {
                                e.stopPropagation();
                                void openUrlInApp(item.permalink_url!, `Reel #${idx + 1} · ${pageName}`);
                              }}
                              className="inline-flex items-center gap-1 text-sky-400 hover:underline"
                            >
                              Xem <ExternalLink className="h-3 w-3" />
                            </button>
                          )}
                        </div>

                        {(!item.has_local_content || !item.video_exists) &&
                          item.reel_id !== null &&
                          isSelected && (
                            <div className="mt-2.5 flex flex-wrap gap-1.5">
                              <button
                                type="button"
                                onClick={(e) => {
                                  e.stopPropagation();
                                  importMutation.mutate({ reelId: item.reel_id! });
                                }}
                                disabled={importMutation.isPending}
                                className="inline-flex flex-1 items-center justify-center gap-1 rounded-lg bg-indigo-600 px-2.5 py-1.5 text-[11px] font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
                              >
                                {importMutation.isPending ? (
                                  <Loader2 className="h-3 w-3 animate-spin" />
                                ) : (
                                  <Download className="h-3 w-3" />
                                )}
                                Tải video về máy
                              </button>
                              <button
                                type="button"
                                onClick={(e) => {
                                  e.stopPropagation();
                                  void handleAttachManualVideo(item.reel_id!);
                                }}
                                disabled={importMutation.isPending}
                                className="inline-flex items-center gap-1 rounded-lg border border-zinc-700 bg-zinc-800 px-2 py-1.5 text-[11px] text-zinc-200 hover:bg-zinc-700"
                                title="Chọn file MP4 có sẵn trên ổ đĩa"
                              >
                                <FolderOpen className="h-3 w-3" /> File
                              </button>
                            </div>
                          )}
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          )}

          {/* Direct Content summary banner */}
          {isDirectContentMode && initialContentItem && (
            <div className="rounded-xl border border-indigo-500/30 bg-indigo-500/10 p-3.5 text-xs">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2 font-semibold text-white">
                  <Film className="h-4 w-4 text-indigo-400" />
                  {initialContentItem.title}
                </div>
                <span className="rounded-md bg-indigo-500/20 px-2 py-0.5 text-[11px] text-indigo-200">
                  Đã đăng {initialContentItem.posted_count} lần trên Page này
                </span>
              </div>
              <div className="mt-1 truncate text-[11px] text-zinc-400">
                File: {initialContentItem.video_path}
              </div>
            </div>
          )}

          {/* Repost Configuration */}
          <div className="grid gap-4 rounded-xl border border-zinc-800 bg-zinc-900/40 p-4 md:grid-cols-2">
            {/* Explicit 2-option Token Distribution Mode Picker */}
            <div className="md:col-span-2">
              <TokenDistributionModePicker
                compact
                value={tokenDistributionMode}
                onChange={(mode) => setTokenDistributionMode(mode)}
              />
            </div>

            {/* Auto Token Info */}
            <div className="space-y-1.5">
              <label className="inline-flex items-center gap-1.5 text-xs font-medium text-zinc-300">
                <KeyRound className="h-3.5 w-3.5 text-indigo-400" />
                Token dự kiến thực hiện đăng
              </label>
              <div className="rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs">
                {pageTarget?.primary_token_name && !pageTarget.token_locked_for_group && !pageTarget.ineligible_reason ? (
                  <div className="space-y-0.5">
                    <div className="text-emerald-400">
                      Sẽ dùng: <strong>{pageTarget.primary_token_name}</strong>
                    </div>
                    {pageTarget.backup_token_names && pageTarget.backup_token_names.length > 0 ? (
                      <div className="text-[11px] text-sky-400">
                        Dự phòng khi lỗi: {pageTarget.backup_token_names.join(" → ")}
                      </div>
                    ) : (
                      <div className="text-[11px] text-zinc-500">Không có Token dự phòng</div>
                    )}
                  </div>
                ) : (
                  <span className="text-rose-400">
                    {pageTarget?.ineligible_reason || "Chưa có Token hoạt động cho Page này"}
                  </span>
                )}
              </div>
            </div>

            {/* Optional Schedule */}
            <div className="space-y-1.5">
              <label className="flex items-center gap-1.5 text-xs font-medium text-zinc-300">
                <CalendarClock className="h-3.5 w-3.5 text-sky-400" />
                Hẹn giờ đăng (để trống = Đăng ngay)
              </label>
              <input
                type="datetime-local"
                value={scheduledLocal}
                onChange={(e) => setScheduledLocal(e.target.value)}
                className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-xs text-zinc-100 outline-none focus:border-indigo-500"
              />
            </div>

            {/* Caption override */}
            <div className="space-y-1.5 md:col-span-2">
              <label className="text-xs font-medium text-zinc-300">
                {stripLinkFromCaption
                  ? "Caption Reels (đang bật chế độ không ghép link — mọi URL trong caption sẽ tự động được lọc bỏ khi đăng)"
                  : "Caption Reels (đã kèm sẵn Link Chương 1 ở cuối nếu có)"}
              </label>
              <textarea
                rows={3}
                value={captionOverride}
                onChange={(e) => setCaptionOverride(e.target.value)}
                placeholder="Nhập caption đăng Reels..."
                className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-xs text-zinc-100 outline-none focus:border-indigo-500"
              />
            </div>

            {/* First Comment config */}
            <div className="space-y-2 md:col-span-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <label className="inline-flex cursor-pointer items-center gap-2 text-xs font-medium text-zinc-200">
                  <input
                    type="checkbox"
                    checked={commentEnabled}
                    onChange={(e) => setCommentEnabled(e.target.checked)}
                    className="h-4 w-4 rounded border-zinc-700 bg-zinc-900 accent-indigo-500"
                  />
                  <MessageSquareText className="h-3.5 w-3.5 text-emerald-400" />
                  Tự động bình luận đầu tiên kèm Link Chương 1
                </label>
                <div className="flex flex-wrap items-center gap-2">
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
                </div>
              </div>
              {commentEnabled && (
                <div className="grid gap-3 sm:grid-cols-3">
                  <div>
                    <label className="mb-1 block text-[11px] text-zinc-400">
                      Tiền tố (tùy chỉnh)
                    </label>
                    <input
                      type="text"
                      value={commentPrefix}
                      onChange={(e) => setCommentPrefix(e.target.value)}
                      placeholder="FULL STORY"
                      className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-1.5 text-xs text-zinc-100 outline-none focus:border-indigo-500"
                    />
                  </div>
                  <div className="sm:col-span-2">
                    <label className="mb-1 block text-[11px] text-zinc-400">
                      Link Chương 1
                    </label>
                    <input
                      type="text"
                      value={chapterUrlOverride}
                      onChange={(e) => setChapterUrlOverride(e.target.value)}
                      placeholder="https://..."
                      className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-1.5 text-xs text-zinc-100 outline-none focus:border-indigo-500"
                    />
                  </div>
                </div>
              )}
              {commentPreview && (
                <div className="rounded-lg border border-emerald-500/20 bg-emerald-500/5 px-3 py-1.5 text-[11px] text-emerald-300">
                  Xem trước bình luận: <span className="font-mono">{commentPreview}</span>
                </div>
              )}
            </div>
          </div>
        </div>

        {/* Footer */}
        <div className="flex items-center justify-between gap-3 border-t border-zinc-800 bg-zinc-900/70 px-5 py-3.5">
          <span className="text-xs text-zinc-400">
            Sau khi đăng thành công, Page sẽ tự động nghỉ giãn cách{" "}
            <strong className="text-zinc-200">
              {settingsQuery.data?.default_cooldown_hours ?? 5} giờ
            </strong>
            .
          </span>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg border border-zinc-700 px-4 py-2 text-xs font-medium text-zinc-300 hover:bg-zinc-800"
            >
              Đóng
            </button>
            <button
              type="button"
              onClick={() => repostMutation.mutate()}
              disabled={!canSubmit}
              className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-40"
            >
              {repostMutation.isPending ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Send className="h-3.5 w-3.5" />
              )}
              {repostMutation.isPending
                ? "Đang chuẩn bị video & tạo đăng lại..."
                : !isDirectContentMode && selectedReel && (!selectedReel.has_local_content || !selectedReel.video_exists)
                  ? scheduledLocal
                    ? `Tự tải & Hẹn giờ đăng lại lên ${pageName}`
                    : `Tự tải & Đăng lại Reels lên ${pageName}`
                  : scheduledLocal
                    ? `Hẹn giờ đăng lại lên ${pageName}`
                    : `Đăng lại Reels lên ${pageName}`}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

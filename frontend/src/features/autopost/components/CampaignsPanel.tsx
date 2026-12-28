import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  CalendarClock,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clock,
  ExternalLink,
  Hourglass,
  Image as ImageIcon,
  Link2Off,
  Loader2,
  MessageSquareText,
  Pause,
  Play,
  RefreshCw,
  RotateCcw,
  ShieldAlert,
  Sparkles,
  StopCircle,
  Trash2,
  XCircle,
  Zap,
} from "lucide-react";
import { formatGmt7DateTime } from "../../../shared/utils/datetime";
import {
  DeletePostsModal,
  type DeletePostTarget,
} from "../../analytics/components/DeletePostsModal";
import { openUrlInApp } from "../../analytics/components/StatusBadge";
import {
  bulkDeleteAutoPostItems,
  cancelAutoPostCampaign,
  fetchAutoPostCampaigns,
  pauseAutoPostCampaign,
  resumeAutoPostCampaign,
  retryAutoPostItemComment,
  retryFailedCampaignItems,
  startQueuedCampaignNow,
} from "../api";
import type {
  AutoPostCampaign,
  AutoPostItem,
  AutoPostItemStatus,
  CampaignStatus,
} from "../types";

const CAMPAIGN_STATUS_STYLES: Record<CampaignStatus, { label: string; cls: string }> = {
  scheduled: { label: "Đã lên lịch", cls: "bg-sky-500/15 text-sky-300 border-sky-500/30" },
  queued: { label: "Đang chờ lượt", cls: "bg-violet-500/15 text-violet-300 border-violet-500/30" },
  running: { label: "Đang đăng...", cls: "bg-indigo-500/15 text-indigo-300 border-indigo-500/30" },
  paused: { label: "Đang tạm dừng", cls: "bg-amber-500/15 text-amber-300 border-amber-500/30" },
  completed: {
    label: "Hoàn thành",
    cls: "bg-emerald-500/15 text-emerald-300 border-emerald-500/30",
  },
  partial: {
    label: "Hoàn thành một phần",
    cls: "bg-amber-500/15 text-amber-300 border-amber-500/30",
  },
  failed: { label: "Thất bại", cls: "bg-rose-500/15 text-rose-300 border-rose-500/30" },
  cancelled: { label: "Đã hủy", cls: "bg-zinc-700/40 text-zinc-400 border-zinc-700" },
};

const ITEM_STATUS_STYLES: Record<AutoPostItemStatus, { label: string; cls: string }> = {
  pending: { label: "Chờ", cls: "bg-zinc-800 text-zinc-400" },
  uploading: { label: "Đang tải lên...", cls: "bg-indigo-500/20 text-indigo-300" },
  published: { label: "Đã đăng", cls: "bg-emerald-500/15 text-emerald-300" },
  failed: { label: "Lỗi", cls: "bg-rose-500/15 text-rose-300" },
  skipped: { label: "Bỏ qua", cls: "bg-amber-500/15 text-amber-300" },
  deleted: { label: "Đã xóa trên FB", cls: "bg-zinc-700/50 text-zinc-400" },
};

const MODE_LABELS: Record<AutoPostCampaign["mode"], string> = {
  normal: "Đăng mới (1-1)",
  repost: "Đăng lại bài",
  top_views: "Đăng lại Top View",
  latest_posts: "Đăng lại bài mới nhất",
};

function formatCountdown(seconds: number): string {
  const s = Math.max(0, Math.ceil(seconds));
  const hrs = Math.floor(s / 3600);
  const mins = Math.floor((s % 3600) / 60);
  const secs = s % 60;
  if (hrs > 0) {
    return `${String(hrs).padStart(2, "0")}:${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
  }
  return `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
}

function computeSmoothProgress(
  basePct: number | null,
  estTotalSec: number | null,
  estRemSec: number | null,
  elapsedSinceFetchSec: number,
): { pct: number; remSec: number } {
  const rawPct = basePct ?? 5;
  if (rawPct >= 100) return { pct: 100, remSec: 0 };
  const total = Math.max(1, estTotalSec ?? (estRemSec ? estRemSec * 2 : 10));
  const deltaPct = (elapsedSinceFetchSec / total) * 100;
  const pct = Math.min(99, Math.max(1, Math.round(rawPct + deltaPct)));
  const remSec = Math.max(0, (estRemSec ?? total * (1 - rawPct / 100)) - elapsedSinceFetchSec);
  return { pct, remSec };
}

interface CampaignsPanelProps {
  highlightCampaignId?: number | null;
}

export function CampaignsPanel({ highlightCampaignId = null }: CampaignsPanelProps) {
  const queryClient = useQueryClient();
  const [expandedIds, setExpandedIds] = useState<number[]>(
    highlightCampaignId ? [highlightCampaignId] : [],
  );
  const [notice, setNotice] = useState<{ tone: "ok" | "error"; text: string } | null>(null);
  const [nowMs, setNowMs] = useState<number>(() => Date.now());
  const [selectedDeleteIds, setSelectedDeleteIds] = useState<number[]>([]);
  const [deleteTargets, setDeleteTargets] = useState<DeletePostTarget[]>([]);

  const isItemDeletable = (it: AutoPostItem) =>
    it.status === "published" && Boolean(it.fb_reel_id);

  const toggleDeleteItem = (itemId: number) => {
    setSelectedDeleteIds((prev) =>
      prev.includes(itemId) ? prev.filter((x) => x !== itemId) : [...prev, itemId],
    );
  };

  const openDeleteForAutoPostItems = (rows: AutoPostItem[]) => {
    const valid = rows.filter(isItemDeletable);
    if (valid.length === 0) return;
    setDeleteTargets(
      valid.map((it) => ({
        id: it.id,
        title:
          it.content_title ||
          it.caption_used?.slice(0, 80) ||
          it.video_filename ||
          `Bài đăng #${it.id}`,
        subtitle: it.page_name,
        fbObjectId: it.fb_reel_id,
      })),
    );
  };

  const campaignsQuery = useQuery({
    queryKey: ["autopost-campaigns"],
    queryFn: () => fetchAutoPostCampaigns(40),
    refetchInterval: (q) => {
      const list = q.state.data ?? [];
      const hasLive = list.some((c) => c.status === "running" || c.status === "queued");
      if (hasLive) return 1500;
      const hasSched = list.some((c) => c.status === "scheduled" || c.status === "paused");
      return hasSched ? 5000 : 12000;
    },
  });

  const campaigns = campaignsQuery.data ?? [];
  const hasRunningCampaign = campaigns.some((c) => c.status === "running");

  // Smooth 250ms client-side ticker whenever a campaign is running
  useEffect(() => {
    if (!hasRunningCampaign) return;
    const timer = window.setInterval(() => {
      setNowMs(Date.now());
    }, 250);
    return () => window.clearInterval(timer);
  }, [hasRunningCampaign]);

  const invalidate = () => {
    void queryClient.invalidateQueries({ queryKey: ["autopost-campaigns"] });
    void queryClient.invalidateQueries({ queryKey: ["autopost-targets"] });
    void queryClient.invalidateQueries({ queryKey: ["autopost-unassigned-content"] });
    void queryClient.invalidateQueries({ queryKey: ["content-items"] });
  };

  const pauseMutation = useMutation({
    mutationFn: (id: number) => pauseAutoPostCampaign(id),
    onSuccess: () => {
      setNotice({ tone: "ok", text: "Đã tạm dừng chiến dịch. Bấm 'Tiếp tục' bất kỳ lúc nào để chạy nối tiếp." });
      invalidate();
    },
    onError: (err: Error) => setNotice({ tone: "error", text: err.message }),
  });

  const resumeMutation = useMutation({
    mutationFn: (id: number) => resumeAutoPostCampaign(id),
    onSuccess: (camp) => {
      setNotice({
        tone: "ok",
        text:
          camp.status === "queued"
            ? "Đang có chiến dịch khác chạy — chiến dịch này đã được xếp vào hàng chờ để tiếp tục ngay khi xong."
            : "Đã tiếp tục chạy chiến dịch!",
      });
      invalidate();
    },
    onError: (err: Error) => setNotice({ tone: "error", text: err.message }),
  });

  const startNowMutation = useMutation({
    mutationFn: (id: number) => startQueuedCampaignNow(id),
    onSuccess: () => {
      setNotice({ tone: "ok", text: "Đã bắt đầu chạy chiến dịch ngay!" });
      invalidate();
    },
    onError: (err: Error) => setNotice({ tone: "error", text: err.message }),
  });

  const cancelMutation = useMutation({
    mutationFn: (id: number) => cancelAutoPostCampaign(id),
    onSuccess: () => {
      setNotice({ tone: "ok", text: "Đã hủy chiến dịch." });
      invalidate();
    },
    onError: (err: Error) => setNotice({ tone: "error", text: err.message }),
  });

  const retryFailedMutation = useMutation({
    mutationFn: (id: number) => retryFailedCampaignItems(id),
    onSuccess: (camp) => {
      setNotice({
        tone: "ok",
        text:
          camp.status === "queued"
            ? "Đã đưa các bài lỗi vào hàng chờ (đợi chiến dịch đang chạy hoàn thành)."
            : "Đã khởi chạy lại các bài bị lỗi (tự động ưu tiên Token Chính → Dự phòng)!",
      });
      invalidate();
    },
    onError: (err: Error) => setNotice({ tone: "error", text: err.message }),
  });

  const retryCommentMutation = useMutation({
    mutationFn: (itemId: number) => retryAutoPostItemComment(itemId),
    onSuccess: (item) => {
      setNotice({
        tone: item.comment_id ? "ok" : "error",
        text: item.comment_id
          ? "Đã đăng lại bình luận Chương 1 thành công!"
          : `Bình luận vẫn lỗi: ${item.comment_error || "Không rõ"}`,
      });
      invalidate();
    },
    onError: (err: Error) => setNotice({ tone: "error", text: err.message }),
  });

  const toggleExpand = (id: number) => {
    setExpandedIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  };

  const elapsedSinceFetchSec = Math.max(
    0,
    campaignsQuery.dataUpdatedAt > 0 ? (nowMs - campaignsQuery.dataUpdatedAt) / 1000 : 0,
  );

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <p className="text-xs text-zinc-400">
          Chiến dịch chạy tuần tự từng đợt một · Theo dõi tiến độ %, đếm ngược delay và tạm dừng / tiếp tục trực tiếp.
        </p>
        <button
          type="button"
          onClick={() => void campaignsQuery.refetch()}
          className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-1.5 text-xs text-zinc-300 hover:bg-zinc-800"
        >
          <RefreshCw className="h-3.5 w-3.5" /> Làm mới
        </button>
      </div>

      {notice && (
        <div
          className={`flex items-center justify-between gap-2 rounded-xl border px-4 py-2 text-xs ${
            notice.tone === "ok"
              ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
              : "border-rose-500/30 bg-rose-500/10 text-rose-300"
          }`}
        >
          <span className="flex items-center gap-2">
            {notice.tone === "ok" ? (
              <CheckCircle2 className="h-4 w-4" />
            ) : (
              <AlertTriangle className="h-4 w-4" />
            )}
            {notice.text}
          </span>
          <button
            type="button"
            onClick={() => setNotice(null)}
            className="text-current opacity-70 hover:opacity-100"
          >
            Đóng
          </button>
        </div>
      )}

      {campaignsQuery.isLoading ? (
        <div className="flex items-center justify-center py-12 text-xs text-zinc-400">
          <Loader2 className="mr-2 h-4 w-4 animate-spin" /> Đang tải chiến dịch...
        </div>
      ) : campaigns.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-zinc-800 p-10 text-center text-sm text-zinc-400">
          Chưa có chiến dịch Auto Post nào. Hãy bắt đầu ở tab{" "}
          <strong className="text-zinc-200">Đăng mới (1-1)</strong> hoặc{" "}
          <strong className="text-zinc-200">Đăng lại &amp; Top View</strong>.
        </div>
      ) : (
        <div className="space-y-3">
          {campaigns.map((c) => {
            const expanded =
              expandedIds.includes(c.id) ||
              c.id === highlightCampaignId ||
              c.status === "running";
            const st = CAMPAIGN_STATUS_STYLES[c.status];
            const pct =
              c.total_items > 0
                ? Math.round(
                    ((c.succeeded_items + c.failed_items + c.skipped_items) / c.total_items) * 100,
                  )
                : 0;

            const isDelayActivity =
              c.status === "running" &&
              (c.runtime_activity === "delay_avatar" ||
                c.runtime_activity === "delay_post" ||
                c.runtime_activity === "delay_comment" ||
                c.runtime_activity === "delay_hourly_quota");

            const isProgressActivity =
              c.status === "running" &&
              (c.runtime_activity === "setting_avatar" ||
                c.runtime_activity === "publishing" ||
                c.runtime_activity === "commenting" ||
                c.runtime_activity === "downloading");

            const liveDelayRem =
              isDelayActivity && c.delay_remaining_seconds !== null
                ? Math.max(0, c.delay_remaining_seconds - elapsedSinceFetchSec)
                : null;
            const delayTot = Math.max(1, c.delay_total_seconds ?? liveDelayRem ?? 1);
            const delayFillPct =
              liveDelayRem !== null
                ? Math.max(0, Math.min(100, Math.round(((delayTot - liveDelayRem) / delayTot) * 100)))
                : 0;

            const activeItem =
              c.active_item_id !== null ? c.items.find((it) => it.id === c.active_item_id) : null;
            const liveActiveProg = isProgressActivity
              ? computeSmoothProgress(
                  c.active_progress_percent,
                  activeItem?.estimated_total_seconds ?? null,
                  c.active_estimated_remaining_seconds,
                  elapsedSinceFetchSec,
                )
              : null;

            return (
              <div
                key={c.id}
                className={`overflow-hidden rounded-2xl border ${
                  c.status === "running"
                    ? "border-indigo-500/40 bg-zinc-900/70"
                    : c.status === "queued"
                      ? "border-violet-500/30 bg-zinc-900/50"
                      : c.status === "paused"
                        ? "border-amber-500/30 bg-zinc-900/50"
                        : "border-zinc-800 bg-zinc-900/50"
                }`}
              >
                <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3.5">
                  <button
                    type="button"
                    onClick={() => toggleExpand(c.id)}
                    className="flex min-w-0 flex-1 items-center gap-3 text-left"
                  >
                    {expanded ? (
                      <ChevronDown className="h-4 w-4 shrink-0 text-zinc-400" />
                    ) : (
                      <ChevronRight className="h-4 w-4 shrink-0 text-zinc-400" />
                    )}
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="truncate text-sm font-semibold text-white">{c.name}</span>
                        <span className={`rounded-md border px-2 py-0.5 text-[10px] font-medium ${st.cls}`}>
                          {c.status === "running" && (
                            <Loader2 className="mr-1 inline h-2.5 w-2.5 animate-spin" />
                          )}
                          {c.status === "queued" && c.queue_position
                            ? `Hàng chờ #${c.queue_position}`
                            : st.label}
                        </span>
                        <span className="rounded bg-zinc-800 px-1.5 py-0.5 text-[10px] text-zinc-300">
                          {MODE_LABELS[c.mode]}
                        </span>
                        {c.token_distribution_mode === "daily_single_token" ? (
                          <span className="rounded border border-amber-500/30 bg-amber-500/10 px-1.5 py-0.5 text-[10px] font-medium text-amber-300">
                            1 Token/ngày (GMT+7)
                          </span>
                        ) : (
                          <span className="rounded border border-emerald-500/30 bg-emerald-500/10 px-1.5 py-0.5 text-[10px] font-medium text-emerald-300">
                            Chia đều Token
                          </span>
                        )}
                        {c.is_ai_generated && (
                          <span className="inline-flex items-center gap-1 rounded border border-fuchsia-500/30 bg-fuchsia-500/10 px-1.5 py-0.5 text-[10px] font-medium text-fuchsia-300">
                            <Sparkles className="h-2.5 w-2.5" /> AI info
                          </span>
                        )}
                        {c.strip_link_from_caption && (
                          <span className="inline-flex items-center gap-1 rounded border border-sky-500/30 bg-sky-500/10 px-1.5 py-0.5 text-[10px] font-medium text-sky-300">
                            <Link2Off className="h-2.5 w-2.5" /> Không link caption
                          </span>
                        )}
                        {c.comment_enabled && c.comment_mode === "immediate" && (
                          <span className="inline-flex items-center gap-1 rounded border border-amber-500/30 bg-amber-500/10 px-1.5 py-0.5 text-[10px] font-medium text-amber-300">
                            <Zap className="h-2.5 w-2.5" /> Đăng xong cmt luôn
                          </span>
                        )}
                      </div>

                      <div className="mt-1 flex flex-wrap items-center gap-3 text-[11px] text-zinc-400">
                        <span className="text-emerald-400">
                          Thành công: {c.succeeded_items}/{c.total_items}
                        </span>
                        {c.failed_items > 0 && (
                          <span className="text-rose-400">Lỗi: {c.failed_items}</span>
                        )}
                        {c.skipped_items > 0 && (
                          <span className="text-amber-400">Bỏ qua: {c.skipped_items}</span>
                        )}
                        {c.scheduled_at && c.status === "scheduled" && (
                          <span className="inline-flex items-center gap-1 text-sky-400">
                            <CalendarClock className="h-3 w-3" />
                            {formatGmt7DateTime(c.scheduled_at, false)} (GMT+7)
                          </span>
                        )}
                      </div>

                      {/* Overall Campaign Progress bar */}
                      <div className="mt-2 flex items-center gap-2">
                        <div className="h-1.5 w-full max-w-md overflow-hidden rounded-full bg-zinc-800">
                          <div
                            className={`h-full rounded-full transition-all ${
                              c.status === "paused"
                                ? "bg-amber-500"
                                : c.status === "queued"
                                  ? "bg-violet-500"
                                  : "bg-indigo-500"
                            }`}
                            style={{ width: `${pct}%` }}
                          />
                        </div>
                        <span className="text-[10px] font-mono text-zinc-400">{pct}%</span>
                      </div>
                    </div>
                  </button>

                  {/* Action Buttons */}
                  <div className="flex shrink-0 flex-wrap items-center gap-2">
                    {c.status === "queued" && !hasRunningCampaign && (
                      <button
                        type="button"
                        onClick={() => startNowMutation.mutate(c.id)}
                        disabled={startNowMutation.isPending}
                        className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
                      >
                        <Play className="h-3.5 w-3.5" /> Chạy ngay
                      </button>
                    )}

                    {(c.status === "running" || c.status === "queued" || c.status === "scheduled") && (
                      <button
                        type="button"
                        onClick={() => pauseMutation.mutate(c.id)}
                        disabled={pauseMutation.isPending}
                        className="inline-flex items-center gap-1 rounded-lg border border-amber-500/35 bg-amber-500/10 px-3 py-1.5 text-xs font-medium text-amber-300 hover:bg-amber-500/20 disabled:opacity-50"
                      >
                        <Pause className="h-3.5 w-3.5" /> Tạm dừng
                      </button>
                    )}

                    {c.status === "paused" && (
                      <button
                        type="button"
                        onClick={() => resumeMutation.mutate(c.id)}
                        disabled={resumeMutation.isPending}
                        className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
                      >
                        <Play className="h-3.5 w-3.5" /> Tiếp tục
                      </button>
                    )}

                    {(c.status === "running" ||
                      c.status === "queued" ||
                      c.status === "paused" ||
                      c.status === "scheduled") && (
                      <button
                        type="button"
                        onClick={() => cancelMutation.mutate(c.id)}
                        disabled={cancelMutation.isPending}
                        className="inline-flex items-center gap-1 rounded-lg border border-rose-500/30 bg-rose-500/10 px-3 py-1.5 text-xs font-medium text-rose-300 hover:bg-rose-500/20 disabled:opacity-50"
                      >
                        <StopCircle className="h-3.5 w-3.5" /> Hủy
                      </button>
                    )}

                    {(c.failed_items > 0 || c.skipped_items > 0) &&
                      c.status !== "running" &&
                      c.status !== "queued" &&
                      c.status !== "paused" && (
                        <button
                          type="button"
                          onClick={() => retryFailedMutation.mutate(c.id)}
                          disabled={retryFailedMutation.isPending}
                          className="inline-flex items-center gap-1 rounded-lg bg-amber-500/20 px-3 py-1.5 text-xs font-medium text-amber-200 hover:bg-amber-500/30"
                        >
                          <RotateCcw className="h-3.5 w-3.5" /> Thử lại bài lỗi
                        </button>
                      )}
                  </div>
                </div>

                {/* Live Activity / Queue / Pause Banner */}
                {(isDelayActivity || isProgressActivity || c.status === "queued" || c.status === "paused") && (
                  <div
                    className={`border-t px-4 py-2.5 text-xs ${
                      isDelayActivity
                        ? "border-amber-500/20 bg-amber-500/10 text-amber-200"
                        : isProgressActivity
                          ? "border-indigo-500/20 bg-indigo-500/10 text-indigo-200"
                          : c.status === "queued"
                            ? "border-violet-500/20 bg-violet-500/10 text-violet-200"
                            : "border-amber-500/20 bg-amber-950/30 text-amber-200"
                    }`}
                  >
                    {isDelayActivity && liveDelayRem !== null ? (
                      <div className="space-y-1.5">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className="inline-flex items-center gap-1.5 font-medium">
                            <Hourglass className="h-3.5 w-3.5 animate-pulse text-amber-300" />
                            {c.runtime_message || "Đang chờ giãn cách..."}
                          </span>
                          <span className="inline-flex items-center gap-1 rounded-md bg-amber-500/20 px-2 py-0.5 font-mono text-xs font-bold text-amber-200">
                            <Clock className="h-3 w-3" />
                            Còn {formatCountdown(liveDelayRem)}
                          </span>
                        </div>
                        <div className="h-1.5 w-full overflow-hidden rounded-full bg-zinc-900/70">
                          <div
                            className="h-full rounded-full bg-amber-400 transition-all duration-200"
                            style={{ width: `${delayFillPct}%` }}
                          />
                        </div>
                      </div>
                    ) : isProgressActivity && liveActiveProg !== null ? (
                      <div className="space-y-1.5">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className="inline-flex items-center gap-1.5 font-medium">
                            <Loader2 className="h-3.5 w-3.5 animate-spin text-indigo-300" />
                            {c.runtime_message || "Đang xử lý..."}
                            {activeItem?.stage_label && (
                              <span className="text-[11px] font-normal text-indigo-300/85">
                                · {activeItem.stage_label}
                              </span>
                            )}
                          </span>
                          <span className="font-mono text-xs font-bold text-white">
                            {liveActiveProg.pct}%
                            <span className="ml-1.5 font-normal text-indigo-300">
                              (~{Math.max(1, Math.ceil(liveActiveProg.remSec))}s)
                            </span>
                          </span>
                        </div>
                        <div className="h-1.5 w-full overflow-hidden rounded-full bg-zinc-900/70">
                          <div
                            className="h-full rounded-full bg-indigo-400 transition-all duration-200"
                            style={{ width: `${liveActiveProg.pct}%` }}
                          />
                        </div>
                      </div>
                    ) : c.status === "queued" ? (
                      <div className="flex items-center gap-2">
                        <Hourglass className="h-3.5 w-3.5 text-violet-300" />
                        <span>
                          {c.runtime_message ||
                            "Đang trong hàng chờ — tự động bắt đầu khi chiến dịch hiện tại hoàn thành."}
                        </span>
                      </div>
                    ) : (
                      <div className="flex items-center gap-2">
                        <Pause className="h-3.5 w-3.5 text-amber-300" />
                        <span>
                          {c.runtime_message ||
                            "Chiến dịch đang tạm dừng — bấm 'Tiếp tục' để chạy nối tiếp."}
                        </span>
                      </div>
                    )}
                  </div>
                )}

                {expanded && (() => {
                  const deletableItems = c.items.filter(isItemDeletable);
                  const deletableIds = deletableItems.map((it) => it.id);
                  const selectedInCampaign = deletableItems.filter((it) =>
                    selectedDeleteIds.includes(it.id),
                  );
                  const allDeletableSelected =
                    deletableIds.length > 0 && selectedInCampaign.length === deletableIds.length;
                  const toggleSelectAllCampaign = () => {
                    if (allDeletableSelected) {
                      setSelectedDeleteIds((prev) =>
                        prev.filter((id) => !deletableIds.includes(id)),
                      );
                    } else {
                      setSelectedDeleteIds((prev) =>
                        Array.from(new Set([...prev, ...deletableIds])),
                      );
                    }
                  };

                  return (
                  <div className="overflow-x-auto border-t border-zinc-800/80 bg-zinc-950/70">
                    {selectedInCampaign.length > 0 && (
                      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-rose-500/30 bg-rose-500/10 px-4 py-2 text-xs">
                        <span className="font-medium text-rose-200">
                          Đã chọn {selectedInCampaign.length} bài đã đăng trong chiến dịch này
                        </span>
                        <div className="flex items-center gap-2">
                          <button
                            type="button"
                            onClick={() =>
                              setSelectedDeleteIds((prev) =>
                                prev.filter((id) => !deletableIds.includes(id)),
                              )
                            }
                            className="text-[11px] text-zinc-300 underline hover:text-white"
                          >
                            Bỏ chọn
                          </button>
                          <button
                            type="button"
                            onClick={() => openDeleteForAutoPostItems(selectedInCampaign)}
                            className="inline-flex items-center gap-1 rounded-md bg-rose-600 px-3 py-1 text-[11px] font-semibold text-white hover:bg-rose-500"
                          >
                            <Trash2 className="h-3 w-3" />
                            Xóa {selectedInCampaign.length} bài trên Facebook
                          </button>
                        </div>
                      </div>
                    )}
                    <table className="w-full text-left text-xs">
                      <thead className="border-b border-zinc-800/80 text-[11px] text-zinc-500">
                        <tr>
                          <th className="w-10 px-3 py-2">
                            <input
                              type="checkbox"
                              checked={allDeletableSelected}
                              disabled={deletableIds.length === 0}
                              onChange={toggleSelectAllCampaign}
                              title={
                                deletableIds.length > 0
                                  ? "Chọn tất cả bài đã đăng để xóa trên Facebook"
                                  : "Không có bài đã đăng nào có thể xóa"
                              }
                              className="h-4 w-4 rounded border-zinc-600 bg-zinc-950 text-rose-500 disabled:opacity-30"
                            />
                          </th>
                          <th className="px-4 py-2">Fanpage</th>
                          <th className="px-4 py-2">Token</th>
                          <th className="px-4 py-2">Video Content</th>
                          <th className="px-4 py-2">Trạng thái Reels</th>
                          <th className="px-4 py-2">Comment Chương 1</th>
                          <th className="px-4 py-2">Ghi chú / Link</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-zinc-800/60">
                        {c.items.map((it) => {
                          const ist = ITEM_STATUS_STYLES[it.status];
                          const canDelete = isItemDeletable(it);
                          const isDeleteChecked = selectedDeleteIds.includes(it.id);
                          const isItemPubActive =
                            c.status === "running" &&
                            (it.active_phase === "setting_avatar" ||
                              it.active_phase === "publishing" ||
                              it.active_phase === "downloading");
                          const isItemWaitPost =
                            c.status === "running" &&
                            (it.active_phase === "waiting_avatar" ||
                              it.active_phase === "waiting_post" ||
                              it.active_phase === "waiting_quota");
                          const isItemCmtActive =
                            c.status === "running" && it.active_phase === "commenting";
                          const isItemWaitCmt =
                            c.status === "running" && it.active_phase === "waiting_comment";

                          const itemPubProg = isItemPubActive
                            ? computeSmoothProgress(
                                it.progress_percent,
                                it.estimated_total_seconds,
                                it.estimated_remaining_seconds,
                                elapsedSinceFetchSec,
                              )
                            : null;
                          const itemCmtProg = isItemCmtActive
                            ? computeSmoothProgress(
                                it.progress_percent,
                                it.estimated_total_seconds,
                                it.estimated_remaining_seconds,
                                elapsedSinceFetchSec,
                              )
                            : null;
                          const itemDelayRem =
                            (isItemWaitPost || isItemWaitCmt) && it.delay_remaining_seconds !== null
                              ? Math.max(0, it.delay_remaining_seconds - elapsedSinceFetchSec)
                              : null;

                          return (
                            <tr
                              key={it.id}
                              className={
                                isDeleteChecked
                                  ? "bg-rose-500/5 hover:bg-rose-500/10"
                                  : isItemPubActive || isItemCmtActive
                                    ? "bg-indigo-500/10"
                                    : isItemWaitPost || isItemWaitCmt
                                      ? "bg-amber-500/5"
                                      : "hover:bg-zinc-900/40"
                              }
                            >
                              <td className="px-3 py-2.5">
                                <input
                                  type="checkbox"
                                  checked={isDeleteChecked}
                                  disabled={!canDelete}
                                  onChange={() => toggleDeleteItem(it.id)}
                                  aria-label={`Chọn xóa bài trên ${it.page_name}`}
                                  className="h-4 w-4 rounded border-zinc-600 bg-zinc-950 text-rose-500 disabled:opacity-25"
                                />
                              </td>
                              <td className="px-4 py-2.5 font-medium text-zinc-100">
                                {it.page_name}
                              </td>
                              <td className="px-4 py-2.5">
                                <div className="text-zinc-300">{it.token_name || "—"}</div>
                                {it.failover_note && (
                                  <div
                                    className="mt-0.5 inline-flex items-center gap-1 rounded bg-sky-500/15 px-1.5 py-0.5 text-[10px] text-sky-300"
                                    title={it.failover_note}
                                  >
                                    <ShieldAlert className="h-2.5 w-2.5" /> Đã dùng Dự phòng
                                  </div>
                                )}
                              </td>
                              <td className="px-4 py-2.5">
                                <div className="max-w-[200px] truncate text-zinc-200">
                                  {it.content_title ||
                                    it.video_filename ||
                                    (it.reel_id ? `Top Reel #${it.reel_id} (tự tải)` : "—")}
                                </div>
                                {it.is_repost && (
                                  <span className="text-[10px] text-amber-400">Đăng lại</span>
                                )}
                              </td>
                              <td className="min-w-[170px] px-4 py-2.5">
                                {isItemPubActive && itemPubProg ? (
                                  <div className="space-y-1">
                                    <div className="flex items-center justify-between gap-2 text-[11px] font-medium text-indigo-300">
                                      <span className="inline-flex items-center gap-1">
                                        <Loader2 className="h-3 w-3 animate-spin" />
                                        {it.active_phase === "downloading"
                                          ? "Tải video"
                                          : it.active_phase === "setting_avatar"
                                            ? "Đổi Avatar"
                                            : "Đang đăng"}
                                      </span>
                                      <span className="font-mono font-bold text-white">
                                        {itemPubProg.pct}% (~{Math.max(1, Math.ceil(itemPubProg.remSec))}s)
                                      </span>
                                    </div>
                                    <div className="h-1.5 w-full overflow-hidden rounded-full bg-zinc-800">
                                      <div
                                        className="h-full rounded-full bg-indigo-400 transition-all duration-200"
                                        style={{ width: `${itemPubProg.pct}%` }}
                                      />
                                    </div>
                                    {it.stage_label && (
                                      <div className="truncate text-[10px] text-zinc-400">
                                        {it.stage_label}
                                      </div>
                                    )}
                                  </div>
                                ) : isItemWaitPost && itemDelayRem !== null ? (
                                  <div className="space-y-1">
                                    <span className="inline-flex items-center gap-1 rounded bg-amber-500/15 px-2 py-0.5 font-mono text-[11px] font-semibold text-amber-300">
                                      <Clock className="h-3 w-3" />
                                      Chờ {formatCountdown(itemDelayRem)}
                                    </span>
                                    {it.active_phase === "waiting_avatar" && (
                                      <div className="text-[10px] text-amber-300/80">
                                        Nghỉ chờ sau đổi Avatar
                                      </div>
                                    )}
                                    {it.active_phase === "waiting_quota" && (
                                      <div className="text-[10px] text-amber-300/80">
                                        Chờ giới hạn bài/giờ
                                      </div>
                                    )}
                                  </div>
                                ) : (
                                  <>
                                    <span className={`rounded px-2 py-0.5 text-[11px] ${ist.cls}`}>
                                      {ist.label}
                                    </span>
                                    {it.avatar_updated && (
                                      <div className="mt-1 inline-flex items-center gap-1 rounded bg-emerald-500/15 px-1.5 py-0.5 text-[10px] text-emerald-300">
                                        <ImageIcon className="h-2.5 w-2.5" /> Đã đổi Avatar
                                      </div>
                                    )}
                                    {it.avatar_error && (
                                      <div
                                        className="mt-1 flex items-start gap-1 text-[10px] text-amber-300"
                                        title={it.avatar_error}
                                      >
                                        <AlertTriangle className="mt-0.5 h-2.5 w-2.5 shrink-0" />
                                        <span className="line-clamp-2">
                                          Avatar: {it.avatar_error}
                                        </span>
                                      </div>
                                    )}
                                    {it.error_type !== "none" && (
                                      <div className="mt-0.5 text-[10px] text-rose-400">
                                        {it.error_type === "token_error"
                                          ? "Lỗi / Hết Token dự phòng"
                                          : it.error_type === "page_error"
                                            ? "Đã tự khóa Page"
                                            : "Lỗi tạm thời"}
                                      </div>
                                    )}
                                  </>
                                )}
                              </td>
                              <td className="min-w-[155px] px-4 py-2.5">
                                {!it.comment_text ? (
                                  <span className="text-zinc-500">—</span>
                                ) : isItemCmtActive && itemCmtProg ? (
                                  <div className="space-y-1">
                                    <div className="flex items-center justify-between gap-2 text-[11px] font-medium text-emerald-300">
                                      <span className="inline-flex items-center gap-1">
                                        <Loader2 className="h-3 w-3 animate-spin" /> Comment
                                      </span>
                                      <span className="font-mono font-bold text-white">
                                        {itemCmtProg.pct}% (~{Math.max(1, Math.ceil(itemCmtProg.remSec))}s)
                                      </span>
                                    </div>
                                    <div className="h-1.5 w-full overflow-hidden rounded-full bg-zinc-800">
                                      <div
                                        className="h-full rounded-full bg-emerald-400 transition-all duration-200"
                                        style={{ width: `${itemCmtProg.pct}%` }}
                                      />
                                    </div>
                                  </div>
                                ) : isItemWaitCmt && itemDelayRem !== null ? (
                                  <span className="inline-flex items-center gap-1 rounded bg-amber-500/15 px-2 py-0.5 font-mono text-[11px] font-semibold text-amber-300">
                                    <Clock className="h-3 w-3" />
                                    Sau {formatCountdown(itemDelayRem)}
                                  </span>
                                ) : it.comment_id ? (
                                  <span className="inline-flex items-center gap-1 text-emerald-400">
                                    <MessageSquareText className="h-3.5 w-3.5" /> Đã bình luận
                                  </span>
                                ) : it.comment_error ? (
                                  <div className="space-y-1">
                                    <span className="inline-flex items-center gap-1 text-rose-400">
                                      <XCircle className="h-3.5 w-3.5" /> Lỗi comment
                                    </span>
                                    {it.status === "published" && (
                                      <button
                                        type="button"
                                        onClick={() => retryCommentMutation.mutate(it.id)}
                                        disabled={retryCommentMutation.isPending}
                                        className="block rounded bg-zinc-800 px-2 py-0.5 text-[10px] text-zinc-200 hover:bg-zinc-700"
                                      >
                                        Thử comment lại
                                      </button>
                                    )}
                                  </div>
                                ) : (
                                  <span className="text-zinc-500">Chờ...</span>
                                )}
                              </td>
                              <td className="max-w-xs px-4 py-2.5">
                                {it.status === "deleted" ? (
                                  <span className="text-[11px] text-zinc-500">
                                    Đã xóa khỏi Facebook
                                  </span>
                                ) : it.permalink_url ? (
                                  <div className="flex flex-wrap items-center gap-2">
                                    <button
                                      type="button"
                                      onClick={() =>
                                        void openUrlInApp(
                                          it.permalink_url!,
                                          `Reel · ${it.page_name}`,
                                        )
                                      }
                                      className="inline-flex items-center gap-1 text-sky-400 hover:underline"
                                    >
                                      Mở Reels <ExternalLink className="h-3 w-3" />
                                    </button>
                                    {canDelete && (
                                      <button
                                        type="button"
                                        onClick={() => openDeleteForAutoPostItems([it])}
                                        title="Xóa bài viết này trên Facebook"
                                        className="inline-flex items-center gap-1 rounded border border-rose-500/40 bg-rose-500/10 px-1.5 py-0.5 text-[10px] font-medium text-rose-300 hover:bg-rose-500/20"
                                      >
                                        <Trash2 className="h-2.5 w-2.5" /> Xóa
                                      </button>
                                    )}
                                  </div>
                                ) : canDelete ? (
                                  <button
                                    type="button"
                                    onClick={() => openDeleteForAutoPostItems([it])}
                                    title="Xóa bài viết này trên Facebook"
                                    className="inline-flex items-center gap-1 rounded border border-rose-500/40 bg-rose-500/10 px-2 py-0.5 text-[11px] font-medium text-rose-300 hover:bg-rose-500/20"
                                  >
                                    <Trash2 className="h-3 w-3" /> Xóa bài
                                  </button>
                                ) : it.error_message ? (
                                  <span className="text-[11px] text-rose-300">
                                    {it.error_message}
                                  </span>
                                ) : (
                                  <span className="text-zinc-500">—</span>
                                )}
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                  );
                })()}
              </div>
            );
          })}
        </div>
      )}

      <DeletePostsModal
        open={deleteTargets.length > 0}
        targets={deleteTargets}
        onClose={() => setDeleteTargets([])}
        onExecute={(removeLocalIfMissing) =>
          bulkDeleteAutoPostItems(
            deleteTargets.map((t) => t.id),
            removeLocalIfMissing,
          )
        }
        onCompleted={(res) => {
          const deletedIds = new Set(
            res.results.filter((r) => r.status === "deleted").map((r) => r.target_id),
          );
          if (deletedIds.size > 0) {
            setSelectedDeleteIds((prev) => prev.filter((id) => !deletedIds.has(id)));
          }
          setNotice({
            tone: res.failed_count === 0 ? "ok" : "error",
            text: res.message,
          });
          invalidate();
          void queryClient.invalidateQueries({ queryKey: ["analytics-pages"] });
          void queryClient.invalidateQueries({ queryKey: ["analytics-page-detail"] });
          void queryClient.invalidateQueries({ queryKey: ["analytics-top-reels"] });
        }}
      />
    </div>
  );
}

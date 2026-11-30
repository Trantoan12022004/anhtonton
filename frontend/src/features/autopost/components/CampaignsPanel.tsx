import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  CalendarClock,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  ExternalLink,
  Loader2,
  MessageSquareText,
  RefreshCw,
  RotateCcw,
  StopCircle,
  XCircle,
} from "lucide-react";
import { openUrlInApp } from "../../analytics/components/StatusBadge";
import {
  cancelAutoPostCampaign,
  fetchAutoPostCampaigns,
  fetchAutoPostTargets,
  retryAutoPostItemComment,
  retryFailedCampaignItems,
} from "../api";
import type { AutoPostCampaign, AutoPostItemStatus, CampaignStatus } from "../types";

const CAMPAIGN_STATUS_STYLES: Record<CampaignStatus, { label: string; cls: string }> = {
  scheduled: { label: "Đã lên lịch", cls: "bg-sky-500/15 text-sky-300 border-sky-500/30" },
  running: { label: "Đang đăng...", cls: "bg-indigo-500/15 text-indigo-300 border-indigo-500/30" },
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
};

const MODE_LABELS: Record<AutoPostCampaign["mode"], string> = {
  normal: "Đăng mới (1-1)",
  repost: "Đăng lại bài",
  top_views: "Đăng lại Top View",
};

interface CampaignsPanelProps {
  highlightCampaignId?: number | null;
}

export function CampaignsPanel({ highlightCampaignId = null }: CampaignsPanelProps) {
  const queryClient = useQueryClient();
  const [expandedIds, setExpandedIds] = useState<number[]>(
    highlightCampaignId ? [highlightCampaignId] : [],
  );
  const [retryTokenGroupMap, setRetryTokenGroupMap] = useState<Record<number, number | null>>({});
  const [notice, setNotice] = useState<{ tone: "ok" | "error"; text: string } | null>(null);

  const campaignsQuery = useQuery({
    queryKey: ["autopost-campaigns"],
    queryFn: () => fetchAutoPostCampaigns(40),
    refetchInterval: (q) => {
      const list = q.state.data ?? [];
      const hasActive = list.some((c) => c.status === "running" || c.status === "scheduled");
      return hasActive ? 3000 : 12000;
    },
  });

  const targetsQuery = useQuery({
    queryKey: ["autopost-targets", null],
    queryFn: () => fetchAutoPostTargets(null),
  });

  const invalidate = () => {
    void queryClient.invalidateQueries({ queryKey: ["autopost-campaigns"] });
    void queryClient.invalidateQueries({ queryKey: ["autopost-targets"] });
  };

  const cancelMutation = useMutation({
    mutationFn: (id: number) => cancelAutoPostCampaign(id),
    onSuccess: () => {
      setNotice({ tone: "ok", text: "Đã hủy chiến dịch." });
      invalidate();
    },
    onError: (err: Error) => setNotice({ tone: "error", text: err.message }),
  });

  const retryFailedMutation = useMutation({
    mutationFn: (args: { id: number; tokenGroupId?: number | null }) =>
      retryFailedCampaignItems(args.id, args.tokenGroupId),
    onSuccess: () => {
      setNotice({ tone: "ok", text: "Đã khởi chạy lại các bài bị lỗi!" });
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

  const campaigns = campaignsQuery.data ?? [];
  const tokenGroups = targetsQuery.data?.token_groups ?? [];

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <p className="text-xs text-zinc-400">
          Theo dõi trực tiếp tiến độ tải Reels, trạng thái bình luận đầu tiên và xử lý lỗi Token / Page.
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
          className={`flex items-center gap-2 rounded-xl border px-4 py-2 text-xs ${
            notice.tone === "ok"
              ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
              : "border-rose-500/30 bg-rose-500/10 text-rose-300"
          }`}
        >
          {notice.tone === "ok" ? (
            <CheckCircle2 className="h-4 w-4" />
          ) : (
            <AlertTriangle className="h-4 w-4" />
          )}
          {notice.text}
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
            const expanded = expandedIds.includes(c.id) || c.id === highlightCampaignId;
            const st = CAMPAIGN_STATUS_STYLES[c.status];
            const pct =
              c.total_items > 0
                ? Math.round(
                    ((c.succeeded_items + c.failed_items + c.skipped_items) / c.total_items) * 100,
                  )
                : 0;
            const retryTg =
              retryTokenGroupMap[c.id] !== undefined ? retryTokenGroupMap[c.id] : c.token_group_id;

            return (
              <div
                key={c.id}
                className="overflow-hidden rounded-2xl border border-zinc-800 bg-zinc-900/50"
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
                          {st.label}
                        </span>
                        <span className="rounded bg-zinc-800 px-1.5 py-0.5 text-[10px] text-zinc-300">
                          {MODE_LABELS[c.mode]}
                        </span>
                      </div>

                      <div className="mt-1 flex flex-wrap items-center gap-3 text-[11px] text-zinc-400">
                        <span>Nhóm Token: {c.token_group_name || "—"}</span>
                        <span className="text-emerald-400">Thành công: {c.succeeded_items}/{c.total_items}</span>
                        {c.failed_items > 0 && (
                          <span className="text-rose-400">Lỗi: {c.failed_items}</span>
                        )}
                        {c.skipped_items > 0 && (
                          <span className="text-amber-400">Bỏ qua: {c.skipped_items}</span>
                        )}
                        {c.scheduled_at && c.status === "scheduled" && (
                          <span className="inline-flex items-center gap-1 text-sky-400">
                            <CalendarClock className="h-3 w-3" />
                            {new Date(c.scheduled_at).toLocaleString("vi-VN")}
                          </span>
                        )}
                      </div>

                      {/* Progress bar */}
                      <div className="mt-2 h-1.5 w-full max-w-md overflow-hidden rounded-full bg-zinc-800">
                        <div
                          className="h-full rounded-full bg-indigo-500 transition-all"
                          style={{ width: `${pct}%` }}
                        />
                      </div>
                    </div>
                  </button>

                  <div className="flex shrink-0 flex-wrap items-center gap-2">
                    {(c.status === "running" || c.status === "scheduled") && (
                      <button
                        type="button"
                        onClick={() => cancelMutation.mutate(c.id)}
                        disabled={cancelMutation.isPending}
                        className="inline-flex items-center gap-1 rounded-lg border border-rose-500/30 bg-rose-500/10 px-3 py-1.5 text-xs font-medium text-rose-300 hover:bg-rose-500/20"
                      >
                        <StopCircle className="h-3.5 w-3.5" /> Hủy
                      </button>
                    )}

                    {(c.failed_items > 0 || c.skipped_items > 0) && c.status !== "running" && (
                      <div className="flex items-center gap-1.5">
                        <select
                          value={retryTg ?? ""}
                          onChange={(e) =>
                            setRetryTokenGroupMap((prev) => ({
                              ...prev,
                              [c.id]: Number(e.target.value) || null,
                            }))
                          }
                          className="rounded-lg border border-zinc-700 bg-zinc-950 px-2 py-1.5 text-[11px] text-zinc-200"
                          title="Chọn Nhóm Token khi thử lại"
                        >
                          {tokenGroups.map((tg) => (
                            <option key={tg.id} value={tg.id}>
                              {tg.name}
                            </option>
                          ))}
                        </select>
                        <button
                          type="button"
                          onClick={() =>
                            retryFailedMutation.mutate({ id: c.id, tokenGroupId: retryTg })
                          }
                          disabled={retryFailedMutation.isPending}
                          className="inline-flex items-center gap-1 rounded-lg bg-amber-500/20 px-3 py-1.5 text-xs font-medium text-amber-200 hover:bg-amber-500/30"
                        >
                          <RotateCcw className="h-3.5 w-3.5" /> Thử lại bài lỗi
                        </button>
                      </div>
                    )}
                  </div>
                </div>

                {expanded && (
                  <div className="overflow-x-auto border-t border-zinc-800/80 bg-zinc-950/70">
                    <table className="w-full text-left text-xs">
                      <thead className="border-b border-zinc-800/80 text-[11px] text-zinc-500">
                        <tr>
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
                          return (
                            <tr key={it.id} className="hover:bg-zinc-900/40">
                              <td className="px-4 py-2.5 font-medium text-zinc-100">
                                {it.page_name}
                              </td>
                              <td className="px-4 py-2.5 text-zinc-400">{it.token_name || "—"}</td>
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
                              <td className="px-4 py-2.5">
                                <span className={`rounded px-2 py-0.5 text-[11px] ${ist.cls}`}>
                                  {ist.label}
                                </span>
                                {it.error_type !== "none" && (
                                  <div className="mt-0.5 text-[10px] text-rose-400">
                                    {it.error_type === "token_error"
                                      ? "Đã tự khóa Token"
                                      : it.error_type === "page_error"
                                        ? "Đã tự khóa Page"
                                        : "Lỗi tạm thời"}
                                  </div>
                                )}
                              </td>
                              <td className="px-4 py-2.5">
                                {!it.comment_text ? (
                                  <span className="text-zinc-500">—</span>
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
                                {it.permalink_url ? (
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
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

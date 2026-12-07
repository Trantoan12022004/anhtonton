import { useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  ArrowDown,
  ArrowUp,
  CheckCircle2,
  ImageIcon,
  Lock,
  Pencil,
  Search,
  ShieldCheck,
  Unlink2,
  UserPlus,
} from "lucide-react";
import {
  cancelDetachPagesJob,
  fetchLatestDetachJob,
  startDetachPagesJob,
} from "../../analytics/api";
import { DetachJobBanner } from "../../analytics/components/DetachJobBanner";
import { PageDetachModal } from "../../analytics/components/PageDetachModal";
import { fetchPagesOverview, updatePageTokenPriorities } from "../api";
import type { PageMasterItem } from "../types";
import { BulkRenamePagesModal } from "./BulkRenamePagesModal";

type StatusFilter = "all" | "has_backup" | "single_token" | "has_locked";

interface PagesOverviewTabProps {
  onOpenAssignPages?: (fbPageIds: string[]) => void;
  onNavigateToBmAdmin?: () => void;
}

export function PagesOverviewTab({
  onOpenAssignPages,
  onNavigateToBmAdmin,
}: PagesOverviewTabProps = {}) {
  const queryClient = useQueryClient();
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("all");
  const [search, setSearch] = useState("");
  const [notice, setNotice] = useState<string | null>(null);
  const [selectedIds, setSelectedIds] = useState<number[]>([]);
  const [renameTargetPages, setRenameTargetPages] = useState<PageMasterItem[] | null>(null);
  const [detachModalPageIds, setDetachModalPageIds] = useState<number[] | null>(null);
  const [dismissedDetachJobId, setDismissedDetachJobId] = useState<number | null>(null);

  const overviewQuery = useQuery({
    queryKey: ["fb-pages-overview", search],
    queryFn: () =>
      fetchPagesOverview({
        expectedTokens: 1,
        search,
      }),
  });

  const latestDetachJobQuery = useQuery({
    queryKey: ["analytics-latest-detach-job"],
    queryFn: fetchLatestDetachJob,
    refetchInterval: (query) => {
      const job = query.state.data;
      return job && (job.status === "pending" || job.status === "running") ? 2000 : false;
    },
  });

  const prevDetachStatusRef = useRef<string | null>(null);
  useEffect(() => {
    const job = latestDetachJobQuery.data;
    const cur = job?.status ?? null;
    if (
      prevDetachStatusRef.current &&
      (prevDetachStatusRef.current === "running" || prevDetachStatusRef.current === "pending") &&
      (cur === "completed" || cur === "failed" || cur === "cancelled")
    ) {
      setSelectedIds([]);
      void queryClient.invalidateQueries({ queryKey: ["fb-pages-overview"] });
      void queryClient.invalidateQueries({ queryKey: ["fb-tokens"] });
      void queryClient.invalidateQueries({ queryKey: ["fb-tokens-count"] });
      void queryClient.invalidateQueries({ queryKey: ["fb-token-pages"] });
      void queryClient.invalidateQueries({ queryKey: ["fb-bm-connections"] });
      void queryClient.invalidateQueries({ queryKey: ["fb-bm-pages"] });
      void queryClient.invalidateQueries({ queryKey: ["fb-bm-system-users"] });
      void queryClient.invalidateQueries({ queryKey: ["fb-assign-catalog"] });
      void queryClient.invalidateQueries({ queryKey: ["analytics-pages"] });
      void queryClient.invalidateQueries({ queryKey: ["autopost-targets"] });
    }
    prevDetachStatusRef.current = cur;
  }, [latestDetachJobQuery.data?.status, latestDetachJobQuery.data?.id, queryClient]);

  const detachMutation = useMutation({
    mutationFn: startDetachPagesJob,
    onSuccess: (job) => {
      setDetachModalPageIds(null);
      setDismissedDetachJobId(null);
      setNotice(
        job.mode === "meta_and_local"
          ? job.remove_from_bm
            ? `Đã bắt đầu gỡ ${job.total_items} lệnh (Token + Gỡ khỏi BM) theo nhịp chống spam.`
            : `Đã bắt đầu gỡ ${job.total_items} lượt (Page–Token) trên Meta BM.`
          : `Đã bắt đầu gỡ cục bộ ${job.total_items} lượt trên App.`,
      );
      void queryClient.invalidateQueries({ queryKey: ["analytics-latest-detach-job"] });
    },
  });

  const cancelDetachMutation = useMutation({
    mutationFn: cancelDetachPagesJob,
    onSuccess: () => {
      setNotice("Đã gửi lệnh dừng khẩn cấp tiến trình gỡ Page.");
      void queryClient.invalidateQueries({ queryKey: ["analytics-latest-detach-job"] });
    },
  });

  const latestDetachJob = latestDetachJobQuery.data;
  const isDetachRunning = Boolean(
    latestDetachJob && (latestDetachJob.status === "pending" || latestDetachJob.status === "running"),
  );
  const showDetachBanner = Boolean(
    latestDetachJob &&
      (isDetachRunning || latestDetachJob.id !== dismissedDetachJobId) &&
      (isDetachRunning || latestDetachJob.processed_items > 0 || latestDetachJob.error_summary),
  );

  const reorderMutation = useMutation({
    mutationFn: ({ pageId, tokenIds }: { pageId: number; tokenIds: number[] }) =>
      updatePageTokenPriorities(pageId, tokenIds),
    onSuccess: (updated) => {
      setNotice(`Đã cập nhật thứ tự ưu tiên Token cho '${updated.name}'.`);
      void queryClient.invalidateQueries({ queryKey: ["fb-pages-overview"] });
      void queryClient.invalidateQueries({ queryKey: ["fb-token-pages"] });
      void queryClient.invalidateQueries({ queryKey: ["autopost-targets"] });
    },
  });

  const allPages = overviewQuery.data?.pages ?? [];

  const metrics = useMemo(() => {
    const total = allPages.length;
    const readyCount = allPages.filter((p) => p.active_token_count >= 1).length;
    const withBackupCount = allPages.filter((p) => p.active_token_count >= 2).length;
    const lockedOrDeadCount = allPages.filter(
      (p) => p.active_token_count === 0 || p.locked_token_count > 0,
    ).length;
    return { total, readyCount, withBackupCount, lockedOrDeadCount };
  }, [allPages]);

  const filteredPages = useMemo(() => {
    if (statusFilter === "has_backup") {
      return allPages.filter((p) => p.active_token_count >= 2);
    }
    if (statusFilter === "single_token") {
      return allPages.filter((p) => p.active_token_count === 1);
    }
    if (statusFilter === "has_locked") {
      return allPages.filter((p) => p.locked_token_count > 0 || p.active_token_count === 0);
    }
    return allPages;
  }, [allPages, statusFilter]);

  const selectedIdSet = useMemo(() => new Set(selectedIds), [selectedIds]);
  const selectedPages = useMemo(
    () => allPages.filter((p) => selectedIdSet.has(p.id)),
    [allPages, selectedIdSet],
  );
  const allVisibleSelected =
    filteredPages.length > 0 && filteredPages.every((p) => selectedIdSet.has(p.id));

  const toggleSelectPage = (pageId: number) => {
    setSelectedIds((prev) =>
      prev.includes(pageId) ? prev.filter((id) => id !== pageId) : [...prev, pageId],
    );
  };

  const toggleSelectAllVisible = () => {
    if (allVisibleSelected) {
      const visibleSet = new Set(filteredPages.map((p) => p.id));
      setSelectedIds((prev) => prev.filter((id) => !visibleSet.has(id)));
    } else {
      setSelectedIds((prev) => Array.from(new Set([...prev, ...filteredPages.map((p) => p.id)])));
    }
  };

  const moveToken = (page: PageMasterItem, index: number, delta: -1 | 1) => {
    const target = index + delta;
    if (target < 0 || target >= page.assignments.length) return;
    const ids = page.assignments.map((a) => a.token_id);
    const tmp = ids[index];
    ids[index] = ids[target];
    ids[target] = tmp;
    reorderMutation.mutate({ pageId: page.id, tokenIds: ids });
  };

  return (
    <div className="space-y-4">
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <MetricPill label="Tổng Fanpage" value={metrics.total} tone="neutral" />
        <MetricPill label="Sẵn sàng (≥1 Token sống)" value={metrics.readyCount} tone="green" />
        <MetricPill label="Có dự phòng (≥2 Token)" value={metrics.withBackupCount} tone="sky" />
        <MetricPill label="Có Token bị khóa / mất quyền" value={metrics.lockedOrDeadCount} tone="red" />
      </div>

      {notice && (
        <div className="flex items-center justify-between rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-4 py-2 text-xs text-emerald-300">
          <span>{notice}</span>
          <button type="button" onClick={() => setNotice(null)} className="opacity-70 hover:opacity-100">
            Đóng
          </button>
        </div>
      )}

      {showDetachBanner && latestDetachJob && (
        <DetachJobBanner
          job={latestDetachJob}
          isCancelling={cancelDetachMutation.isPending}
          onCancel={(jobId) => cancelDetachMutation.mutate(jobId)}
          onDismiss={(jobId) => setDismissedDetachJobId(jobId)}
        />
      )}

      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-zinc-800 bg-zinc-900/60 p-3">
        <div className="flex flex-wrap items-center gap-2">
          <div className="relative">
            <Search className="pointer-events-none absolute left-2.5 top-2 h-4 w-4 text-zinc-500" />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Tìm tên Page hoặc Page ID..."
              className="w-60 rounded-lg border border-zinc-700 bg-zinc-950 py-1.5 pl-8 pr-3 text-xs text-white placeholder-zinc-500 focus:border-indigo-500 focus:outline-none"
            />
          </div>

          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value as StatusFilter)}
            className="rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-xs text-zinc-200 focus:border-indigo-500 focus:outline-none"
          >
            <option value="all">Tất cả Fanpage</option>
            <option value="has_backup">Có Token dự phòng (≥2)</option>
            <option value="single_token">Chỉ có 1 Token chính</option>
            <option value="has_locked">Có Token bị khóa / mất quyền</option>
          </select>
        </div>

        <p className="text-[11px] text-zinc-400">
          Khi đăng bài, hệ thống ưu tiên <strong className="text-emerald-300">#1 Chính</strong>; nếu lỗi/khóa sẽ tự chuyển sang <strong className="text-sky-300">#2, #3 Dự phòng</strong>.
        </p>
      </div>

      {selectedPages.length > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-indigo-500/35 bg-indigo-500/10 px-4 py-2.5 text-xs">
          <span className="font-medium text-indigo-200">
            Đã chọn <strong className="text-white">{selectedPages.length}</strong> Fanpage
          </span>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => setRenameTargetPages(selectedPages)}
              className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-500"
            >
              <Pencil className="h-3.5 w-3.5" />
              Đổi tên Page ({selectedPages.length})
            </button>
            {onOpenAssignPages && (
              <button
                type="button"
                onClick={() => onOpenAssignPages(selectedPages.map((p) => p.fb_page_id))}
                className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-500"
              >
                <UserPlus className="h-3.5 w-3.5" />
                Thêm vào Token ({selectedPages.length})
              </button>
            )}
            <button
              type="button"
              onClick={() => {
                detachMutation.reset();
                setDetachModalPageIds(selectedPages.map((p) => p.id));
              }}
              className="inline-flex items-center gap-1.5 rounded-lg border border-rose-500/45 bg-rose-500/15 px-3 py-1.5 text-xs font-semibold text-rose-200 hover:bg-rose-500/25"
            >
              <Unlink2 className="h-3.5 w-3.5" />
              Gỡ khỏi Token / BM ({selectedPages.length})
            </button>
            <button
              type="button"
              onClick={() => setSelectedIds([])}
              className="rounded-lg border border-zinc-700 bg-zinc-900 px-2.5 py-1.5 text-xs text-zinc-300 hover:bg-zinc-800"
            >
              Bỏ chọn
            </button>
          </div>
        </div>
      )}

      <div className="overflow-hidden rounded-xl border border-zinc-800 bg-zinc-900/50">
        {overviewQuery.isLoading ? (
          <div className="p-6 text-sm text-zinc-400">Đang tổng hợp danh sách Fanpage...</div>
        ) : filteredPages.length === 0 ? (
          <div className="p-8 text-center text-sm text-zinc-400">
            Chưa có Fanpage nào khớp bộ lọc. Hãy thêm System User Token ở tab &ldquo;System User Token&rdquo;.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-zinc-800 bg-zinc-950/60 text-zinc-400">
                  <th className="w-10 px-3 py-3 text-center">
                    <input
                      type="checkbox"
                      checked={allVisibleSelected}
                      onChange={toggleSelectAllVisible}
                      title="Chọn tất cả Fanpage đang hiển thị"
                      className="h-4 w-4 rounded border-zinc-600 bg-zinc-900 accent-indigo-500"
                    />
                  </th>
                  <th className="px-4 py-3 font-medium">Fanpage</th>
                  <th className="px-4 py-3 font-medium">Followers</th>
                  <th className="px-4 py-3 font-medium">Trạng thái Token</th>
                  <th className="px-4 py-3 font-medium">
                    Thứ tự ưu tiên Token (#1 Chính → #2, #3 Dự phòng)
                  </th>
                  <th className="px-3 py-3 text-right font-medium">Thao tác</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-zinc-800/70">
                {filteredPages.map((page) => {
                  const hasActive = page.active_token_count >= 1;
                  const hasBackup = page.active_token_count >= 2;
                  const isSelected = selectedIdSet.has(page.id);
                  return (
                    <tr
                      key={page.id}
                      className={isSelected ? "bg-indigo-500/10 hover:bg-indigo-500/15" : "hover:bg-zinc-900/80"}
                    >
                      <td className="px-3 py-3 text-center">
                        <input
                          type="checkbox"
                          checked={isSelected}
                          onChange={() => toggleSelectPage(page.id)}
                          className="h-4 w-4 rounded border-zinc-600 bg-zinc-900 accent-indigo-500"
                        />
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex items-center gap-2.5">
                          {page.avatar_url ? (
                            <img
                              src={page.avatar_url}
                              alt=""
                              className="h-8 w-8 rounded-full object-cover"
                            />
                          ) : (
                            <div className="flex h-8 w-8 items-center justify-center rounded-full bg-zinc-800 text-[11px] font-semibold text-zinc-300">
                              {page.name.slice(0, 2).toUpperCase()}
                            </div>
                          )}
                          <div>
                            <div className="flex flex-wrap items-center gap-1.5">
                              <span className="font-medium text-zinc-100">{page.name}</span>
                              {page.avatar_auto_set_at && (
                                <span
                                  title={`Đã tự đặt Avatar từ frame preview lúc ${new Date(page.avatar_auto_set_at).toLocaleString("vi-VN")}`}
                                  className="inline-flex items-center gap-0.5 rounded bg-emerald-500/15 px-1.5 py-0.5 text-[10px] font-medium text-emerald-300"
                                >
                                  <ImageIcon className="h-2.5 w-2.5" />
                                  Auto Avatar
                                </span>
                              )}
                            </div>
                            <div className="font-mono text-[11px] text-zinc-500">
                              {page.fb_page_id}
                              {page.category ? ` · ${page.category}` : ""}
                            </div>
                          </div>
                        </div>
                      </td>

                      <td className="px-4 py-3 text-zinc-300">
                        {page.followers_count.toLocaleString("vi-VN")}
                      </td>

                      <td className="px-4 py-3">
                        {!hasActive ? (
                          <span className="inline-flex items-center gap-1 rounded-full bg-rose-500/15 px-2.5 py-0.5 text-[11px] font-semibold text-rose-300">
                            <AlertTriangle className="h-3 w-3" />
                            Không có Token sống
                          </span>
                        ) : hasBackup ? (
                          <span className="inline-flex items-center gap-1 rounded-full bg-sky-500/15 px-2.5 py-0.5 text-[11px] font-semibold text-sky-300">
                            <ShieldCheck className="h-3 w-3" />
                            1 Chính + {page.active_token_count - 1} Dự phòng
                          </span>
                        ) : (
                          <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/15 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-300">
                            <CheckCircle2 className="h-3 w-3" />
                            1 Token chính
                          </span>
                        )}
                      </td>

                      <td className="px-4 py-3">
                        <div className="flex flex-wrap items-center gap-1.5">
                          {page.assignments.map((a, idx) => (
                            <div
                              key={a.token_id}
                              className={`inline-flex items-center gap-1.5 rounded-lg border px-2 py-1 text-[11px] ${
                                a.is_locked
                                  ? "border-rose-500/40 bg-rose-500/10 text-rose-300"
                                  : !a.is_enabled
                                    ? "border-zinc-700 bg-zinc-900 text-zinc-500 line-through"
                                    : idx === 0
                                      ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-200"
                                      : "border-zinc-700 bg-zinc-950 text-zinc-200"
                              }`}
                            >
                              <span
                                className={`rounded px-1 py-0.5 text-[10px] font-semibold ${
                                  idx === 0
                                    ? "bg-emerald-500/20 text-emerald-300"
                                    : "bg-zinc-800 text-zinc-400"
                                }`}
                              >
                                {idx === 0 ? "#1 Chính" : `#${idx + 1} Dự phòng`}
                              </span>
                              <span className="font-medium">{a.token_name}</span>
                              {a.is_locked && <Lock className="h-3 w-3 text-rose-400" />}
                              {page.assignments.length > 1 && (
                                <span className="ml-0.5 inline-flex items-center gap-0.5 border-l border-zinc-700/70 pl-1">
                                  <button
                                    type="button"
                                    disabled={idx === 0 || reorderMutation.isPending}
                                    onClick={() => moveToken(page, idx, -1)}
                                    title="Tăng ưu tiên (đẩy lên làm Chính)"
                                    className="rounded p-0.5 text-zinc-400 hover:bg-zinc-800 hover:text-white disabled:opacity-25"
                                  >
                                    <ArrowUp className="h-3 w-3" />
                                  </button>
                                  <button
                                    type="button"
                                    disabled={
                                      idx === page.assignments.length - 1 ||
                                      reorderMutation.isPending
                                    }
                                    onClick={() => moveToken(page, idx, 1)}
                                    title="Giảm ưu tiên (xuống dự phòng)"
                                    className="rounded p-0.5 text-zinc-400 hover:bg-zinc-800 hover:text-white disabled:opacity-25"
                                  >
                                    <ArrowDown className="h-3 w-3" />
                                  </button>
                                </span>
                              )}
                            </div>
                          ))}
                        </div>
                      </td>

                      <td className="px-3 py-3 text-right">
                        <div className="inline-flex items-center gap-1.5">
                          <button
                            type="button"
                            onClick={() => setRenameTargetPages([page])}
                            title="Đổi tên Fanpage này"
                            className="inline-flex items-center gap-1 rounded-lg border border-zinc-700 bg-zinc-900 px-2 py-1 text-[11px] text-zinc-200 hover:border-indigo-500/50 hover:bg-indigo-500/15 hover:text-indigo-200"
                          >
                            <Pencil className="h-3 w-3" />
                            Đổi tên
                          </button>
                          {onOpenAssignPages && (
                            <button
                              type="button"
                              onClick={() => onOpenAssignPages([page.fb_page_id])}
                              title="Thêm Fanpage này vào Token khác"
                              className="inline-flex items-center gap-1 rounded-lg border border-emerald-500/35 bg-emerald-500/10 px-2 py-1 text-[11px] text-emerald-200 hover:bg-emerald-500/20"
                            >
                              <UserPlus className="h-3 w-3" />
                            </button>
                          )}
                          <button
                            type="button"
                            onClick={() => {
                              detachMutation.reset();
                              setDetachModalPageIds([page.id]);
                            }}
                            title="Gỡ Fanpage này khỏi Token / BM"
                            className="inline-flex items-center gap-1 rounded-lg border border-rose-500/35 bg-rose-500/10 px-2 py-1 text-[11px] text-rose-200 hover:bg-rose-500/20"
                          >
                            <Unlink2 className="h-3 w-3" />
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {renameTargetPages && (
        <BulkRenamePagesModal
          pages={renameTargetPages}
          onClose={() => setRenameTargetPages(null)}
          onCompleted={() => {
            setSelectedIds([]);
          }}
        />
      )}

      {detachModalPageIds && (
        <PageDetachModal
          pageIds={detachModalPageIds}
          isSubmitting={detachMutation.isPending}
          error={detachMutation.error ? (detachMutation.error as Error).message : null}
          onClose={() => setDetachModalPageIds(null)}
          onNavigateToTokens={onNavigateToBmAdmin}
          onConfirm={(payload) => detachMutation.mutate(payload)}
        />
      )}
    </div>
  );
}

function MetricPill({
  label,
  value,
  tone,
}: {
  label: string;
  value: number;
  tone: "neutral" | "green" | "sky" | "red";
}) {
  const valueClass =
    tone === "green"
      ? "text-emerald-300"
      : tone === "sky"
        ? "text-sky-300"
        : tone === "red"
          ? "text-rose-300"
          : "text-white";

  return (
    <div className="rounded-xl border border-zinc-800 bg-zinc-900/60 p-3.5">
      <div className="text-[11px] font-medium text-zinc-400">{label}</div>
      <div className={`mt-1 text-2xl font-semibold ${valueClass}`}>{value}</div>
    </div>
  );
}

import { useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  BarChart3,
  Clock,
  Copy,
  ExternalLink,
  FileText,
  Flame,
  FolderPlus,
  KeyRound,
  Lock,
  Pencil,
  RefreshCw,
  RotateCcw,
  Search,
  Settings2,
  ShieldCheck,
  Trash2,
  Trophy,
  Unlink2,
  Unlock,
  XCircle,
  Zap,
} from "lucide-react";
import {
  assignPagesGroup,
  bulkLockPages,
  bulkUnlockPages,
  cancelAnalyticsSyncJob,
  cancelDetachPagesJob,
  cancelRefreshPagesJob,
  createPageGroup,
  deletePageGroup,
  fetchAnalyticsPages,
  fetchAnalyticsSettings,
  fetchLatestDetachJob,
  fetchLatestRefreshJob,
  fetchLatestSyncJob,
  fetchPageGroups,
  lockPageManual,
  startDetachPagesJob,
  startRefreshPagesJob,
  triggerAnalyticsSync,
  unlockPage,
  updateAnalyticsSettings,
  updatePageGroup,
  verifyUnlockPage,
} from "./api";
import { AutoSyncSettingsModal } from "./components/AutoSyncSettingsModal";
import { DetachJobBanner } from "./components/DetachJobBanner";
import { ExportPageNamesModal } from "./components/ExportPageNamesModal";
import {
  CopyPageNameButton,
  ManualPostButton,
  copyTextToClipboard,
} from "./components/ManualPostButton";
import { PageDetachModal } from "./components/PageDetachModal";
import { PageDetailView } from "./components/PageDetailView";
import { PageGroupModal } from "./components/PageGroupModal";
import { PageLockModal } from "./components/PageLockModal";
import { PageRefreshModal } from "./components/PageRefreshModal";
import { RefreshJobBanner } from "./components/RefreshJobBanner";
import { PageStatusBadge, formatCompactNumber, openUrlInApp } from "./components/StatusBadge";
import { TopReelsView } from "./components/TopReelsView";
import type { PageGroup } from "./types";

interface FanpageAnalyticsModuleProps {
  onNavigateToTokens: () => void;
  onOpenTopViewRepost?: (
    pageId: number,
    pageName: string,
    sortMode?: "top_views" | "latest",
  ) => void;
  onRepostReel?: (pageId: number, pageName: string, reelId: number) => void;
  onOpenBulkTopViewRepost?: (opts?: {
    selectionMode?: "top_views" | "latest";
    pageIds?: number[];
    pageGroupId?: number | null;
  }) => void;
}

type SubTab = "pages" | "top_reels";
type GroupSidebarFilter =
  | { kind: "all" }
  | { kind: "ungrouped" }
  | { kind: "group"; groupId: number };

type PageSortKey =
  | "views_desc"
  | "views_asc"
  | "delta_24h_desc"
  | "followers_desc"
  | "reels_desc"
  | "name_asc";

type PerformancePresetFilter =
  | "all"
  | "zero_view_has_reels"
  | "low_2_reels_zero"
  | "low_2_reels_50"
  | "no_reels"
  | "custom";

export function FanpageAnalyticsModule({
  onNavigateToTokens,
  onOpenTopViewRepost,
  onRepostReel,
  onOpenBulkTopViewRepost,
}: FanpageAnalyticsModuleProps) {
  const queryClient = useQueryClient();
  const [subTab, setSubTab] = useState<SubTab>("pages");
  const [selectedPageId, setSelectedPageId] = useState<number | null>(null);
  const [groupFilter, setGroupFilter] = useState<GroupSidebarFilter>({ kind: "all" });
  const [statusFilter, setStatusFilter] = useState<string>("all");
  const [tokenFilter, setTokenFilter] = useState<string>("all");
  const [minViewsFilter, setMinViewsFilter] = useState<number>(0);
  const [perfFilter, setPerfFilter] = useState<PerformancePresetFilter>("all");
  const [customMaxReels, setCustomMaxReels] = useState<string>("2");
  const [customMaxViews, setCustomMaxViews] = useState<string>("0");
  const [pageSortBy, setPageSortBy] = useState<PageSortKey>("views_desc");
  const [search, setSearch] = useState("");
  const [checkedPageIds, setCheckedPageIds] = useState<number[]>([]);
  const [bulkGroupTarget, setBulkGroupTarget] = useState<string>("");
  const [exportModalOpen, setExportModalOpen] = useState(false);
  const [banner, setBanner] = useState<{ tone: "ok" | "warn" | "error"; text: string } | null>(
    null,
  );

  // Modals
  const [groupModalOpen, setGroupModalOpen] = useState(false);
  const [editingGroup, setEditingGroup] = useState<PageGroup | null>(null);
  const [settingsModalOpen, setSettingsModalOpen] = useState(false);
  const [lockModalTarget, setLockModalTarget] = useState<
    | { kind: "single"; pageId: number; pageName: string }
    | { kind: "bulk"; pageIds: number[] }
    | null
  >(null);
  const [detachModalPageIds, setDetachModalPageIds] = useState<number[] | null>(null);
  const [dismissedDetachJobId, setDismissedDetachJobId] = useState<number | null>(null);
  const [refreshModalPageIds, setRefreshModalPageIds] = useState<number[] | null>(null);
  const [dismissedRefreshJobId, setDismissedRefreshJobId] = useState<number | null>(null);

  const pageGroupsQuery = useQuery({
    queryKey: ["analytics-page-groups"],
    queryFn: fetchPageGroups,
  });

  const settingsQuery = useQuery({
    queryKey: ["analytics-settings"],
    queryFn: fetchAnalyticsSettings,
  });

  const latestJobQuery = useQuery({
    queryKey: ["analytics-latest-job"],
    queryFn: fetchLatestSyncJob,
    refetchInterval: (query) => {
      const job = query.state.data;
      return job && (job.status === "pending" || job.status === "running") ? 1500 : 15000;
    },
  });

  const latestDetachJobQuery = useQuery({
    queryKey: ["analytics-latest-detach-job"],
    queryFn: fetchLatestDetachJob,
    refetchInterval: (query) => {
      const job = query.state.data;
      return job && (job.status === "pending" || job.status === "running") ? 1500 : 15000;
    },
  });

  const latestRefreshJobQuery = useQuery({
    queryKey: ["analytics-latest-refresh-job"],
    queryFn: fetchLatestRefreshJob,
    refetchInterval: (query) => {
      const job = query.state.data;
      return job && (job.status === "pending" || job.status === "running") ? 1500 : 15000;
    },
  });

  const pagesQuery = useQuery({
    queryKey: ["analytics-pages", groupFilter, statusFilter, search],
    queryFn: () =>
      fetchAnalyticsPages({
        pageGroupId: groupFilter.kind === "group" ? groupFilter.groupId : null,
        ungroupedOnly: groupFilter.kind === "ungrouped",
        statusFilter,
        search,
      }),
  });

  const invalidateAnalytics = () => {
    void queryClient.invalidateQueries({ queryKey: ["analytics-pages"] });
    void queryClient.invalidateQueries({ queryKey: ["analytics-page-groups"] });
    void queryClient.invalidateQueries({ queryKey: ["analytics-page-detail"] });
    void queryClient.invalidateQueries({ queryKey: ["analytics-page-growth"] });
    void queryClient.invalidateQueries({ queryKey: ["analytics-top-reels"] });
    void queryClient.invalidateQueries({ queryKey: ["analytics-latest-job"] });
    void queryClient.invalidateQueries({ queryKey: ["analytics-latest-detach-job"] });
    void queryClient.invalidateQueries({ queryKey: ["analytics-latest-refresh-job"] });
    void queryClient.invalidateQueries({ queryKey: ["analytics-settings"] });
    void queryClient.invalidateQueries({ queryKey: ["fb-tokens"] });
    void queryClient.invalidateQueries({ queryKey: ["fb-pages-overview"] });
    void queryClient.invalidateQueries({ queryKey: ["fb-bm-connections"] });
  };

  // Refresh data automatically when a background sync job finishes
  const prevJobStatusRef = useRef<string | null>(null);
  useEffect(() => {
    const cur = latestJobQuery.data?.status ?? null;
    if (
      prevJobStatusRef.current &&
      (prevJobStatusRef.current === "running" || prevJobStatusRef.current === "pending") &&
      (cur === "completed" || cur === "failed")
    ) {
      invalidateAnalytics();
    }
    prevJobStatusRef.current = cur;
  }, [latestJobQuery.data?.status]);

  // Refresh data automatically when a background detach job finishes
  const prevDetachStatusRef = useRef<string | null>(null);
  useEffect(() => {
    const job = latestDetachJobQuery.data;
    const cur = job?.status ?? null;
    if (
      prevDetachStatusRef.current &&
      (prevDetachStatusRef.current === "running" || prevDetachStatusRef.current === "pending") &&
      (cur === "completed" || cur === "failed" || cur === "cancelled")
    ) {
      setCheckedPageIds([]);
      if (
        selectedPageId !== null &&
        job?.results.some((r) => r.page_id === selectedPageId && r.page_purged)
      ) {
        setSelectedPageId(null);
      }
      invalidateAnalytics();
      void queryClient.invalidateQueries({ queryKey: ["fb-bm-connections"] });
      void queryClient.invalidateQueries({ queryKey: ["fb-bm-pages"] });
      void queryClient.invalidateQueries({ queryKey: ["fb-bm-system-users"] });
      void queryClient.invalidateQueries({ queryKey: ["fb-assign-catalog"] });
    }
    prevDetachStatusRef.current = cur;
  }, [latestDetachJobQuery.data?.status, latestDetachJobQuery.data?.id]);

  const detachMutation = useMutation({
    mutationFn: startDetachPagesJob,
    onSuccess: (job) => {
      setDetachModalPageIds(null);
      setDismissedDetachJobId(null);
      setBanner({
        tone: "ok",
        text:
          job.mode === "meta_and_local"
            ? job.remove_from_bm
              ? `Đã bắt đầu gỡ ${job.total_items} lệnh (Token + Gỡ khỏi BM) theo nhịp chống spam.`
              : `Đã bắt đầu gỡ ${job.total_items} lượt (Page–Token) trên Meta BM theo nhịp chống spam.`
            : `Đã bắt đầu gỡ cục bộ ${job.total_items} lượt (Page–Token) trên App.`,
      });
      void queryClient.invalidateQueries({ queryKey: ["analytics-latest-detach-job"] });
    },
    onError: (err: Error) => setBanner({ tone: "error", text: err.message }),
  });

  const cancelDetachMutation = useMutation({
    mutationFn: cancelDetachPagesJob,
    onSuccess: () => {
      setBanner({ tone: "warn", text: "Đã gửi lệnh dừng khẩn cấp tiến trình gỡ Page khỏi Token." });
      void queryClient.invalidateQueries({ queryKey: ["analytics-latest-detach-job"] });
    },
    onError: (err: Error) => setBanner({ tone: "error", text: err.message }),
  });

  // Refresh data automatically when a background Page Refresh job finishes
  const prevRefreshStatusRef = useRef<string | null>(null);
  useEffect(() => {
    const job = latestRefreshJobQuery.data;
    const cur = job?.status ?? null;
    if (
      prevRefreshStatusRef.current &&
      (prevRefreshStatusRef.current === "running" || prevRefreshStatusRef.current === "pending") &&
      (cur === "completed" || cur === "partial" || cur === "failed" || cur === "cancelled")
    ) {
      setCheckedPageIds([]);
      invalidateAnalytics();
      void queryClient.invalidateQueries({ queryKey: ["autopost-targets"] });
      void queryClient.invalidateQueries({ queryKey: ["content-items"] });
    }
    prevRefreshStatusRef.current = cur;
  }, [latestRefreshJobQuery.data?.status, latestRefreshJobQuery.data?.id]);

  const refreshPagesMutation = useMutation({
    mutationFn: startRefreshPagesJob,
    onSuccess: (job) => {
      setRefreshModalPageIds(null);
      setDismissedRefreshJobId(null);
      setBanner({
        tone: "ok",
        text: `Đã bắt đầu làm mới ${job.total_pages} Fanpage (${job.total_reels} Reels) chạy ngầm theo nhịp chống spam.`,
      });
      void queryClient.invalidateQueries({ queryKey: ["analytics-latest-refresh-job"] });
    },
    onError: (err: Error) => setBanner({ tone: "error", text: err.message }),
  });

  const cancelRefreshMutation = useMutation({
    mutationFn: cancelRefreshPagesJob,
    onSuccess: () => {
      setBanner({ tone: "warn", text: "Đã gửi lệnh dừng khẩn cấp tiến trình Làm mới Page." });
      void queryClient.invalidateQueries({ queryKey: ["analytics-latest-refresh-job"] });
    },
    onError: (err: Error) => setBanner({ tone: "error", text: err.message }),
  });

  const groupMutation = useMutation({
    mutationFn: (payload: { name: string; description?: string | null; color?: string }) =>
      editingGroup ? updatePageGroup(editingGroup.id, payload) : createPageGroup(payload),
    onSuccess: () => {
      setGroupModalOpen(false);
      setEditingGroup(null);
      invalidateAnalytics();
    },
  });

  const deleteGroupMutation = useMutation({
    mutationFn: deletePageGroup,
    onSuccess: () => {
      if (groupFilter.kind === "group") setGroupFilter({ kind: "all" });
      invalidateAnalytics();
    },
  });

  const settingsMutation = useMutation({
    mutationFn: updateAnalyticsSettings,
    onSuccess: () => {
      setSettingsModalOpen(false);
      setBanner({ tone: "ok", text: "Đã lưu cấu hình tự động cập nhật số liệu." });
      invalidateAnalytics();
    },
  });

  const syncMutation = useMutation({
    mutationFn: triggerAnalyticsSync,
    onSuccess: (job) => {
      const modeText = job.sync_mode === "full" ? "Quét đầy đủ" : "Quét nhanh";
      setBanner({
        tone: "ok",
        text: `Đã bắt đầu ${modeText} (${job.scope_label} · ${job.total_pages} Page).`,
      });
      void queryClient.invalidateQueries({ queryKey: ["analytics-latest-job"] });
    },
    onError: (err: Error) => setBanner({ tone: "error", text: err.message }),
  });

  const cancelSyncMutation = useMutation({
    mutationFn: cancelAnalyticsSyncJob,
    onSuccess: () => {
      setBanner({ tone: "warn", text: "Đã dừng tiến trình đồng bộ." });
      invalidateAnalytics();
    },
    onError: (err: Error) => setBanner({ tone: "error", text: err.message }),
  });

  const lockMutation = useMutation({
    mutationFn: async ({
      durationHours,
      reason,
    }: {
      durationHours: number | null;
      reason: string | null;
    }) => {
      if (!lockModalTarget) return;
      if (lockModalTarget.kind === "single") {
        await lockPageManual(lockModalTarget.pageId, durationHours, reason);
        return `Đã khóa thủ công Page '${lockModalTarget.pageName}'.`;
      }
      const res = await bulkLockPages(lockModalTarget.pageIds, durationHours, reason);
      return res.message;
    },
    onSuccess: (msg) => {
      setLockModalTarget(null);
      if (msg) setBanner({ tone: "warn", text: msg });
      invalidateAnalytics();
    },
  });

  const unlockOneMutation = useMutation({
    mutationFn: unlockPage,
    onSuccess: (p) => {
      setBanner({ tone: "ok", text: `Đã mở khóa Page '${p.name}'.` });
      invalidateAnalytics();
    },
    onError: (err: Error) => setBanner({ tone: "error", text: err.message }),
  });

  const verifyUnlockMutation = useMutation({
    mutationFn: verifyUnlockPage,
    onSuccess: (res) => {
      setBanner({ tone: res.unlocked ? "ok" : "error", text: res.message });
      invalidateAnalytics();
    },
    onError: (err: Error) => setBanner({ tone: "error", text: err.message }),
  });

  const bulkUnlockMutation = useMutation({
    mutationFn: bulkUnlockPages,
    onSuccess: (res) => {
      setBanner({
        tone: res.skipped_count > 0 ? "warn" : "ok",
        text: res.message,
      });
      invalidateAnalytics();
    },
  });

  const bulkAssignGroupMutation = useMutation({
    mutationFn: ({ pageIds, pageGroupId }: { pageIds: number[]; pageGroupId: number | null }) =>
      assignPagesGroup(pageIds, pageGroupId),
    onSuccess: (res) => {
      setBanner({ tone: "ok", text: res.message });
      invalidateAnalytics();
    },
  });

  const pageGroups = pageGroupsQuery.data ?? [];
  const listData = pagesQuery.data;
  const rawPages = listData?.pages ?? [];

  const tokenFilterOptions = useMemo(() => {
    const map = new Map<
      number,
      { id: number; name: string; groupName: string | null; isLocked: boolean; count: number }
    >();
    for (const p of rawPages) {
      for (const tok of p.linked_tokens ?? []) {
        const cur = map.get(tok.token_id);
        if (cur) {
          cur.count += 1;
        } else {
          map.set(tok.token_id, {
            id: tok.token_id,
            name: tok.token_name,
            groupName: tok.group_name,
            isLocked: tok.is_locked,
            count: 1,
          });
        }
      }
    }
    return Array.from(map.values()).sort((a, b) => a.name.localeCompare(b.name, "vi"));
  }, [rawPages]);

  const pages = useMemo(() => {
    const parsedMaxReels = Math.max(0, Number(customMaxReels) || 0);
    const parsedMaxViews = Math.max(0, Number(customMaxViews) || 0);
    let list = rawPages.filter((p) => {
      if (tokenFilter === "no_token") {
        if ((p.linked_tokens?.length ?? 0) > 0) return false;
      } else if (tokenFilter !== "all") {
        const tid = Number(tokenFilter);
        if (!(p.linked_tokens ?? []).some((t) => t.token_id === tid)) return false;
      }
      if (minViewsFilter > 0 && p.total_reel_views < minViewsFilter) return false;
      if (perfFilter === "zero_view_has_reels") {
        if (p.reels_count < 1 || p.total_reel_views > 0) return false;
      } else if (perfFilter === "low_2_reels_zero") {
        if (p.reels_count < 1 || p.reels_count > 2 || p.total_reel_views > 0) return false;
      } else if (perfFilter === "low_2_reels_50") {
        if (p.reels_count < 1 || p.reels_count > 2 || p.total_reel_views > 50) return false;
      } else if (perfFilter === "no_reels") {
        if (p.reels_count !== 0) return false;
      } else if (perfFilter === "custom") {
        if (p.reels_count < 1 || p.reels_count > parsedMaxReels || p.total_reel_views > parsedMaxViews) {
          return false;
        }
      }
      return true;
    });
    list = [...list].sort((a, b) => {
      switch (pageSortBy) {
        case "views_desc":
          return b.total_reel_views - a.total_reel_views || a.name.localeCompare(b.name, "vi");
        case "views_asc":
          return a.total_reel_views - b.total_reel_views || a.name.localeCompare(b.name, "vi");
        case "delta_24h_desc":
          return b.views_delta_24h - a.views_delta_24h || b.total_reel_views - a.total_reel_views;
        case "followers_desc":
          return b.followers_count - a.followers_count || b.total_reel_views - a.total_reel_views;
        case "reels_desc":
          return b.reels_count - a.reels_count || b.total_reel_views - a.total_reel_views;
        case "name_asc":
        default:
          return a.name.localeCompare(b.name, "vi");
      }
    });
    return list;
  }, [rawPages, tokenFilter, minViewsFilter, perfFilter, customMaxReels, customMaxViews, pageSortBy]);

  const selectedPagesForExport = useMemo(() => {
    const checkedSet = new Set(checkedPageIds);
    const inOrder = pages.filter((p) => checkedSet.has(p.id));
    const included = new Set(inOrder.map((p) => p.id));
    const rest = rawPages.filter((p) => checkedSet.has(p.id) && !included.has(p.id));
    return [...inOrder, ...rest];
  }, [pages, rawPages, checkedPageIds]);
  const latestJob = latestJobQuery.data;
  const isJobRunning = Boolean(
    latestJob && (latestJob.status === "pending" || latestJob.status === "running"),
  );
  const latestDetachJob = latestDetachJobQuery.data;
  const isDetachRunning = Boolean(
    latestDetachJob && (latestDetachJob.status === "pending" || latestDetachJob.status === "running"),
  );
  const showDetachBanner = Boolean(
    latestDetachJob &&
      (isDetachRunning || latestDetachJob.id !== dismissedDetachJobId) &&
      (isDetachRunning || latestDetachJob.processed_items > 0 || latestDetachJob.error_summary),
  );
  const latestRefreshJob = latestRefreshJobQuery.data;
  const isRefreshRunning = Boolean(
    latestRefreshJob &&
      (latestRefreshJob.status === "pending" || latestRefreshJob.status === "running"),
  );
  const showRefreshBanner = Boolean(
    latestRefreshJob &&
      (isRefreshRunning || latestRefreshJob.id !== dismissedRefreshJobId) &&
      (isRefreshRunning || latestRefreshJob.processed_pages > 0 || latestRefreshJob.error_summary),
  );

  const visibleIds = useMemo(() => pages.map((p) => p.id), [pages]);
  const allVisibleChecked =
    visibleIds.length > 0 && visibleIds.every((id) => checkedPageIds.includes(id));

  const toggleCheckAll = () => {
    if (allVisibleChecked) {
      setCheckedPageIds((prev) => prev.filter((id) => !visibleIds.includes(id)));
    } else {
      setCheckedPageIds((prev) => Array.from(new Set([...prev, ...visibleIds])));
    }
  };

  const toggleCheckOne = (id: number) => {
    setCheckedPageIds((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id],
    );
  };

  // Detail sub-view
  if (selectedPageId !== null) {
    return (
      <>
        <PageDetailView
          pageId={selectedPageId}
          onBack={() => setSelectedPageId(null)}
          onNavigateToTokens={onNavigateToTokens}
          onSyncPage={(pid) => syncMutation.mutate({ pageIds: [pid] })}
          onOpenLock={(pid, name) =>
            setLockModalTarget({ kind: "single", pageId: pid, pageName: name })
          }
          onUnlockPage={(pid) => unlockOneMutation.mutate(pid)}
          onVerifyUnlockPage={(pid) => verifyUnlockMutation.mutate(pid)}
          onOpenDetach={(pid) => {
            detachMutation.reset();
            setDetachModalPageIds([pid]);
          }}
          onOpenTopViewRepost={onOpenTopViewRepost}
          onRepostReel={onRepostReel}
          isSyncing={isJobRunning || syncMutation.isPending}
          isVerifyingUnlock={verifyUnlockMutation.isPending}
        />

        {detachModalPageIds && (
          <PageDetachModal
            pageIds={detachModalPageIds}
            isSubmitting={detachMutation.isPending}
            error={detachMutation.error?.message ?? null}
            onClose={() => setDetachModalPageIds(null)}
            onNavigateToTokens={onNavigateToTokens}
            onConfirm={(payload) => detachMutation.mutate(payload)}
          />
        )}

        {lockModalTarget && (
          <PageLockModal
            title={
              lockModalTarget.kind === "single"
                ? `Khóa Page: ${lockModalTarget.pageName}`
                : `Khóa hàng loạt ${lockModalTarget.pageIds.length} Page`
            }
            isSubmitting={lockMutation.isPending}
            error={lockMutation.error?.message ?? null}
            onClose={() => setLockModalTarget(null)}
            onSubmit={(durationHours, reason) =>
              lockMutation.mutate({ durationHours, reason })
            }
          />
        )}
      </>
    );
  }

  return (
    <div className="space-y-5">
      {/* Header + Auto-Sync Controls */}
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-white">
            Thống kê số liệu Fanpage
          </h1>
          <p className="mt-1 text-sm text-zinc-400">
            Theo dõi hiệu suất Page, Reels, biểu đồ tăng trưởng View, trạng thái khóa theo ca &amp; bài viết nổi bật.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => {
              settingsMutation.reset();
              setSettingsModalOpen(true);
            }}
            className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-2 text-xs font-medium text-zinc-200 hover:bg-zinc-800"
          >
            <Settings2 className="h-4 w-4 text-indigo-400" />
            {settingsQuery.data?.auto_sync_enabled
              ? `Auto-Sync: ${settingsQuery.data.sync_interval_minutes}p`
              : "Auto-Sync: Tắt"}
          </button>

          <button
            type="button"
            onClick={() => {
              setEditingGroup(null);
              groupMutation.reset();
              setGroupModalOpen(true);
            }}
            className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-2 text-xs font-medium text-zinc-200 hover:bg-zinc-800"
          >
            <FolderPlus className="h-4 w-4" />
            Tạo nhóm Page
          </button>

          {onOpenBulkTopViewRepost && (
            <>
              <button
                type="button"
                onClick={() =>
                  onOpenBulkTopViewRepost({
                    selectionMode: "latest",
                    pageIds: checkedPageIds.length > 0 ? checkedPageIds : undefined,
                    pageGroupId: groupFilter.kind === "group" ? groupFilter.groupId : null,
                  })
                }
                className="inline-flex items-center gap-1.5 rounded-lg bg-sky-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-sky-500"
              >
                <Clock className="h-4 w-4" />
                Đăng lại bài mới nhất
              </button>
              <button
                type="button"
                onClick={() =>
                  onOpenBulkTopViewRepost({
                    selectionMode: "top_views",
                    pageIds: checkedPageIds.length > 0 ? checkedPageIds : undefined,
                    pageGroupId: groupFilter.kind === "group" ? groupFilter.groupId : null,
                  })
                }
                className="inline-flex items-center gap-1.5 rounded-lg bg-amber-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-amber-500"
              >
                <Trophy className="h-4 w-4" />
                Đăng lại Top View toàn bộ Page
              </button>
            </>
          )}

          <button
            type="button"
            disabled={isJobRunning || syncMutation.isPending}
            onClick={() => syncMutation.mutate({ syncMode: "fast" })}
            title="Quét nhanh: 1 API/Page + song song nhiều Token (Views, Followers, Likes, Comments, Shares)"
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
          >
            <Zap
              className={`h-4 w-4 ${isJobRunning || syncMutation.isPending ? "animate-pulse" : ""}`}
            />
            {isJobRunning ? "Đang đồng bộ..." : "Quét nhanh tất cả"}
          </button>

          <button
            type="button"
            disabled={isJobRunning || syncMutation.isPending}
            onClick={() => syncMutation.mutate({ syncMode: "full" })}
            title="Quét đầy đủ: lấy thêm Watch Time, Replays, Thumbnail và lưu snapshot biểu đồ 24h"
            className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-500/40 bg-indigo-500/10 px-3 py-2 text-xs font-medium text-indigo-200 hover:bg-indigo-500/20 disabled:opacity-50"
          >
            <RefreshCw
              className={`h-3.5 w-3.5 ${isJobRunning || syncMutation.isPending ? "animate-spin" : ""}`}
            />
            Quét đầy đủ
          </button>
        </div>
      </div>

      {/* Live Sync Job Progress Bar */}
      {latestJob && (isJobRunning || latestJob.error_summary) && (
        <div
          className={`rounded-xl border p-3 text-xs ${
            isJobRunning
              ? "border-indigo-500/35 bg-indigo-500/10 text-indigo-200"
              : "border-amber-500/30 bg-amber-500/10 text-amber-200"
          }`}
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 font-medium">
              <Clock className="h-3.5 w-3.5" />
              {isJobRunning ? (
                <span>
                  Đang {latestJob.sync_mode === "full" ? "quét đầy đủ" : "quét nhanh"} (
                  {latestJob.scope_label}):{" "}
                  <strong>
                    {latestJob.processed_pages}/{latestJob.total_pages}
                  </strong>{" "}
                  Page
                  {latestJob.current_page_name ? ` · ${latestJob.current_page_name}` : ""}
                </span>
              ) : (
                <span>
                  Lần {latestJob.sync_mode === "full" ? "quét đầy đủ" : "quét nhanh"} gần nhất (
                  {latestJob.scope_label}): {latestJob.succeeded_pages} OK ·{" "}
                  {latestJob.failed_pages} lỗi · {latestJob.skipped_pages} bỏ qua (khóa)
                </span>
              )}
            </div>
            <div className="flex items-center gap-2.5">
              {settingsQuery.data?.next_auto_sync_at && (
                <span className="text-[11px] opacity-80">
                  Lần auto kế tiếp:{" "}
                  {new Date(settingsQuery.data.next_auto_sync_at).toLocaleTimeString("vi-VN")}
                </span>
              )}
              {isJobRunning && (
                <button
                  type="button"
                  disabled={cancelSyncMutation.isPending}
                  onClick={() => cancelSyncMutation.mutate(latestJob.id)}
                  className="inline-flex items-center gap-1 rounded-md border border-rose-500/40 bg-rose-500/15 px-2 py-1 text-[11px] font-medium text-rose-200 hover:bg-rose-500/25 disabled:opacity-50"
                >
                  <XCircle className="h-3.5 w-3.5" />
                  {cancelSyncMutation.isPending ? "Đang dừng..." : "Hủy đồng bộ"}
                </button>
              )}
            </div>
          </div>
          {isJobRunning && latestJob.total_pages > 0 && (
            <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-black/40">
              <div
                className="h-full bg-indigo-500 transition-all"
                style={{
                  width: `${Math.round((latestJob.processed_pages / latestJob.total_pages) * 100)}%`,
                }}
              />
            </div>
          )}
          {!isJobRunning && latestJob.error_summary && (
            <div className="mt-1 text-[11px] opacity-90">{latestJob.error_summary}</div>
          )}
        </div>
      )}

      {/* Live Detach Job Progress Bar */}
      {showDetachBanner && latestDetachJob && (
        <DetachJobBanner
          job={latestDetachJob}
          isCancelling={cancelDetachMutation.isPending}
          onCancel={(jobId) => cancelDetachMutation.mutate(jobId)}
          onDismiss={(jobId) => setDismissedDetachJobId(jobId)}
        />
      )}

      {/* Live Page Refresh Job Progress Bar */}
      {showRefreshBanner && latestRefreshJob && (
        <RefreshJobBanner
          job={latestRefreshJob}
          isCancelling={cancelRefreshMutation.isPending}
          onCancel={(jobId) => cancelRefreshMutation.mutate(jobId)}
          onDismiss={(jobId) => setDismissedRefreshJobId(jobId)}
        />
      )}

      {/* Sub-Tabs */}
      <div className="flex items-center gap-2 border-b border-zinc-800">
        <button
          type="button"
          onClick={() => setSubTab("pages")}
          className={`inline-flex items-center gap-2 border-b-2 px-4 py-2.5 text-sm font-medium transition ${
            subTab === "pages"
              ? "border-indigo-500 text-indigo-300"
              : "border-transparent text-zinc-400 hover:text-zinc-200"
          }`}
        >
          <BarChart3 className="h-4 w-4" />
          Danh sách Fanpage ({listData?.total_pages ?? 0})
        </button>
        <button
          type="button"
          onClick={() => setSubTab("top_reels")}
          className={`inline-flex items-center gap-2 border-b-2 px-4 py-2.5 text-sm font-medium transition ${
            subTab === "top_reels"
              ? "border-indigo-500 text-indigo-300"
              : "border-transparent text-zinc-400 hover:text-zinc-200"
          }`}
        >
          <Trophy className="h-4 w-4" />
          Bài viết nổi bật
          {(listData?.total_viral_reels ?? 0) > 0 && (
            <span className="inline-flex items-center gap-0.5 rounded-full bg-orange-500/20 px-2 py-0.5 text-[10px] font-semibold text-orange-300">
              <Flame className="h-2.5 w-2.5" />
              {listData?.total_viral_reels}
            </span>
          )}
        </button>
      </div>

      {banner && (
        <div
          className={`flex items-center justify-between gap-3 rounded-xl border p-3 text-xs ${
            banner.tone === "ok"
              ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-200"
              : banner.tone === "warn"
                ? "border-amber-500/30 bg-amber-500/10 text-amber-200"
                : "border-rose-500/30 bg-rose-500/10 text-rose-200"
          }`}
        >
          <span>{banner.text}</span>
          <button
            type="button"
            onClick={() => setBanner(null)}
            className="opacity-70 hover:opacity-100"
          >
            Đóng
          </button>
        </div>
      )}

      {subTab === "top_reels" ? (
        <TopReelsView
          pageGroups={pageGroups}
          onSelectPage={(pid) => setSelectedPageId(pid)}
        />
      ) : (
        <div className="space-y-4">
          {/* Summary KPI Strip */}
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
            <SummaryBox
              label="Sẵn sàng tất cả ca"
              value={listData?.ready_count ?? 0}
              tone="green"
            />
            <SummaryBox
              label="Cảnh báo 1 phần Token"
              value={listData?.partial_token_lock_count ?? 0}
              tone="amber"
            />
            <SummaryBox
              label="Khóa hoàn toàn do Token"
              value={listData?.locked_by_token_count ?? 0}
              tone="red"
            />
            <SummaryBox
              label="Khóa tay / Nghỉ sau đăng"
              value={(listData?.locked_manual_count ?? 0) + (listData?.locked_cooldown_count ?? 0)}
              tone="orange"
            />
            <SummaryBox
              label="Tổng View Reels"
              value={formatCompactNumber(listData?.total_reel_views ?? 0)}
              tone="neutral"
            />
          </div>

          <div className="grid gap-5 lg:grid-cols-[250px_1fr]">
            {/* Left Sidebar: Page Groups */}
            <div className="rounded-xl border border-zinc-800 bg-zinc-900/50 p-3">
              <div className="mb-2 flex items-center justify-between px-1">
                <span className="text-[11px] font-semibold uppercase tracking-wider text-zinc-500">
                  Nhóm Page ({pageGroups.length})
                </span>
                <button
                  type="button"
                  onClick={() => {
                    setEditingGroup(null);
                    groupMutation.reset();
                    setGroupModalOpen(true);
                  }}
                  className="text-xs text-indigo-400 hover:text-indigo-300"
                >
                  + Thêm
                </button>
              </div>

              <div className="space-y-1">
                <button
                  type="button"
                  onClick={() => setGroupFilter({ kind: "all" })}
                  className={`flex w-full items-center justify-between rounded-lg px-2.5 py-2 text-xs font-medium transition ${
                    groupFilter.kind === "all"
                      ? "bg-indigo-600/20 text-indigo-200"
                      : "text-zinc-300 hover:bg-zinc-800/70"
                  }`}
                >
                  <span>Tất cả Fanpage</span>
                  <span className="rounded-full bg-zinc-800 px-2 py-0.5 text-[11px] text-zinc-400">
                    {listData?.total_pages ?? 0}
                  </span>
                </button>

                <button
                  type="button"
                  onClick={() => setGroupFilter({ kind: "ungrouped" })}
                  className={`flex w-full items-center justify-between rounded-lg px-2.5 py-2 text-xs font-medium transition ${
                    groupFilter.kind === "ungrouped"
                      ? "bg-indigo-600/20 text-indigo-200"
                      : "text-zinc-300 hover:bg-zinc-800/70"
                  }`}
                >
                  <span>Chưa phân nhóm</span>
                </button>

                {pageGroups.length > 0 && <div className="my-2 border-t border-zinc-800" />}

                {pageGroups.map((g) => {
                  const active = groupFilter.kind === "group" && groupFilter.groupId === g.id;
                  return (
                    <div
                      key={g.id}
                      className={`group flex items-center justify-between rounded-lg px-2.5 py-2 text-xs transition ${
                        active
                          ? "bg-indigo-600/20 text-indigo-200"
                          : "text-zinc-300 hover:bg-zinc-800/70"
                      }`}
                    >
                      <button
                        type="button"
                        onClick={() => setGroupFilter({ kind: "group", groupId: g.id })}
                        className="flex min-w-0 flex-1 items-center gap-2 text-left"
                      >
                        <span
                          className="h-2.5 w-2.5 shrink-0 rounded-full"
                          style={{ backgroundColor: g.color }}
                        />
                        <div className="min-w-0 flex-1">
                          <div className="truncate font-medium">{g.name}</div>
                          <div className="text-[10px] text-zinc-500">
                            {g.page_count} page · {formatCompactNumber(g.total_reel_views)} view
                          </div>
                        </div>
                      </button>

                      <div className="flex items-center gap-0.5 opacity-0 transition group-hover:opacity-100">
                        <button
                          type="button"
                          onClick={() => syncMutation.mutate({ pageGroupId: g.id })}
                          title="Làm mới nhóm Page này"
                          className="rounded p-1 text-zinc-400 hover:bg-zinc-700 hover:text-white"
                        >
                          <RefreshCw className="h-3 w-3" />
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            setEditingGroup(g);
                            groupMutation.reset();
                            setGroupModalOpen(true);
                          }}
                          title="Sửa nhóm"
                          className="rounded p-1 text-zinc-400 hover:bg-zinc-700 hover:text-white"
                        >
                          <Pencil className="h-3 w-3" />
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            if (window.confirm(`Xóa Nhóm Page '${g.name}'?`)) {
                              deleteGroupMutation.mutate(g.id);
                            }
                          }}
                          title="Xóa nhóm"
                          className="rounded p-1 text-zinc-400 hover:bg-rose-500/20 hover:text-rose-300"
                        >
                          <Trash2 className="h-3 w-3" />
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>

            {/* Right Main Table */}
            <div className="space-y-3">
              {/* Filter & Search Toolbar */}
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-zinc-800 bg-zinc-900/50 p-3">
                <div className="flex flex-wrap items-center gap-2">
                  <div className="relative">
                    <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-zinc-500" />
                    <input
                      type="text"
                      value={search}
                      onChange={(e) => setSearch(e.target.value)}
                      placeholder="Tìm tên Page, Page ID..."
                      className="w-52 rounded-lg border border-zinc-700 bg-zinc-950 py-1.5 pl-8 pr-3 text-xs text-white placeholder-zinc-500 focus:border-indigo-500 focus:outline-none"
                    />
                  </div>

                  <select
                    value={statusFilter}
                    onChange={(e) => setStatusFilter(e.target.value)}
                    className="rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-xs text-zinc-200 focus:border-indigo-500 focus:outline-none"
                  >
                    <option value="all">Tất cả trạng thái</option>
                    <option value="ready">Sẵn sàng</option>
                    <option value="partial_token_lock">Cảnh báo 1 phần Token</option>
                    <option value="locked_by_token">Khóa do Token</option>
                    <option value="locked_manual">Khóa thủ công</option>
                    <option value="locked_post_cooldown">Nghỉ sau đăng bài</option>
                    <option value="all_locked">Tất cả đang khóa / cảnh báo</option>
                  </select>

                  <select
                    value={tokenFilter}
                    onChange={(e) => setTokenFilter(e.target.value)}
                    className="max-w-[210px] rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-xs text-zinc-200 focus:border-indigo-500 focus:outline-none"
                    title="Lọc Fanpage theo Token đang quản lý"
                  >
                    <option value="all">Tất cả Token</option>
                    <option value="no_token">Chưa gắn Token</option>
                    {tokenFilterOptions.map((tok) => (
                      <option key={tok.id} value={String(tok.id)}>
                        {tok.isLocked ? "[Khóa] " : ""}
                        {tok.name} ({tok.count})
                      </option>
                    ))}
                  </select>

                  <select
                    value={perfFilter}
                    onChange={(e) => setPerfFilter(e.target.value as PerformancePresetFilter)}
                    className={`rounded-lg border px-2.5 py-1.5 text-xs focus:border-indigo-500 focus:outline-none ${
                      perfFilter !== "all"
                        ? "border-amber-500/60 bg-amber-500/15 text-amber-200"
                        : "border-zinc-700 bg-zinc-950 text-zinc-200"
                    }`}
                    title="Lọc nhanh Page 0 view / ít view để làm mới hàng loạt"
                  >
                    <option value="all">Lọc Page cần làm mới: Tất cả</option>
                    <option value="low_2_reels_zero">≤ 2 bài &amp; 0 view (Làm mới nhanh)</option>
                    <option value="zero_view_has_reels">Có bài (≥1) nhưng 0 view</option>
                    <option value="low_2_reels_50">≤ 2 bài &amp; ≤ 50 view</option>
                    <option value="no_reels">Page trống (0 bài Reels)</option>
                    <option value="custom">Tùy chỉnh (Số bài ≤ X &amp; View ≤ Y)</option>
                  </select>

                  {perfFilter === "custom" && (
                    <div className="flex items-center gap-1.5 rounded-lg border border-amber-500/40 bg-amber-950/20 px-2 py-1 text-[11px] text-amber-200">
                      <span>Bài ≤</span>
                      <input
                        type="number"
                        min={1}
                        max={100}
                        value={customMaxReels}
                        onChange={(e) => setCustomMaxReels(e.target.value)}
                        className="w-12 rounded border border-zinc-700 bg-zinc-950 px-1.5 py-0.5 text-xs text-white focus:border-amber-400 focus:outline-none"
                      />
                      <span>View ≤</span>
                      <input
                        type="number"
                        min={0}
                        max={1000000}
                        value={customMaxViews}
                        onChange={(e) => setCustomMaxViews(e.target.value)}
                        className="w-16 rounded border border-zinc-700 bg-zinc-950 px-1.5 py-0.5 text-xs text-white focus:border-amber-400 focus:outline-none"
                      />
                    </div>
                  )}

                  <select
                    value={String(minViewsFilter)}
                    onChange={(e) => setMinViewsFilter(Number(e.target.value) || 0)}
                    className="rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-xs text-zinc-200 focus:border-indigo-500 focus:outline-none"
                    title="Lọc Fanpage theo ngưỡng Tổng View tối thiểu"
                  >
                    <option value="0">Tất cả View</option>
                    <option value="1000">≥ 1K view</option>
                    <option value="10000">≥ 10K view</option>
                    <option value="50000">≥ 50K view</option>
                    <option value="100000">≥ 100K view</option>
                    <option value="500000">≥ 500K view</option>
                  </select>

                  <select
                    value={pageSortBy}
                    onChange={(e) => setPageSortBy(e.target.value as PageSortKey)}
                    className="rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-xs text-zinc-200 focus:border-indigo-500 focus:outline-none"
                    title="Sắp xếp danh sách Fanpage"
                  >
                    <option value="views_desc">View cao → thấp</option>
                    <option value="views_asc">View thấp → cao</option>
                    <option value="delta_24h_desc">Tăng trưởng 24h cao → thấp</option>
                    <option value="followers_desc">Followers cao → thấp</option>
                    <option value="reels_desc">Số Reels nhiều → ít</option>
                    <option value="name_asc">Tên Page A → Z</option>
                  </select>
                </div>

                <div className="text-[11px] text-zinc-500">
                  Hiển thị <strong className="text-zinc-300">{pages.length}</strong> Fanpage · Bấm tên Page xem Reels &amp; biểu đồ
                </div>
              </div>

              {/* Bulk Actions Bar */}
              {checkedPageIds.length > 0 && (
                <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-indigo-500/40 bg-indigo-500/10 p-3 text-xs">
                  <span className="font-medium text-indigo-200">
                    Đang chọn {checkedPageIds.length} Fanpage
                  </span>

                  <div className="flex flex-wrap items-center gap-2">
                    <div className="flex items-center gap-1">
                      <select
                        value={bulkGroupTarget}
                        onChange={(e) => setBulkGroupTarget(e.target.value)}
                        className="rounded-lg border border-zinc-700 bg-zinc-950 px-2 py-1 text-xs text-zinc-200"
                      >
                        <option value="">Chưa phân nhóm</option>
                        {pageGroups.map((g) => (
                          <option key={g.id} value={g.id}>
                            {g.name}
                          </option>
                        ))}
                      </select>
                      <button
                        type="button"
                        onClick={() =>
                          bulkAssignGroupMutation.mutate({
                            pageIds: checkedPageIds,
                            pageGroupId: bulkGroupTarget ? Number(bulkGroupTarget) : null,
                          })
                        }
                        className="rounded-lg bg-zinc-800 px-2.5 py-1 font-medium text-zinc-100 hover:bg-zinc-700"
                      >
                        Gán nhóm
                      </button>
                    </div>

                    <button
                      type="button"
                      onClick={() => {
                        lockMutation.reset();
                        setLockModalTarget({ kind: "bulk", pageIds: checkedPageIds });
                      }}
                      className="inline-flex items-center gap-1 rounded-lg bg-orange-600/90 px-2.5 py-1 font-medium text-white hover:bg-orange-500"
                    >
                      <Lock className="h-3 w-3" />
                      Khóa hàng loạt
                    </button>

                    <button
                      type="button"
                      onClick={() => bulkUnlockMutation.mutate(checkedPageIds)}
                      className="inline-flex items-center gap-1 rounded-lg bg-emerald-600/90 px-2.5 py-1 font-medium text-white hover:bg-emerald-500"
                    >
                      <Unlock className="h-3 w-3" />
                      Mở khóa
                    </button>

                    <button
                      type="button"
                      onClick={() => syncMutation.mutate({ pageIds: checkedPageIds, syncMode: "fast" })}
                      disabled={isJobRunning}
                      className="inline-flex items-center gap-1 rounded-lg bg-indigo-600 px-2.5 py-1 font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
                      title="Quét nhanh thông số quan trọng cho các Page đang chọn"
                    >
                      <Zap className="h-3 w-3" />
                      Quét nhanh đã chọn
                    </button>

                    <button
                      type="button"
                      onClick={() => syncMutation.mutate({ pageIds: checkedPageIds, syncMode: "full" })}
                      disabled={isJobRunning}
                      className="inline-flex items-center gap-1 rounded-lg border border-indigo-500/40 bg-indigo-500/15 px-2.5 py-1 font-medium text-indigo-200 hover:bg-indigo-500/25 disabled:opacity-50"
                      title="Quét đầy đủ kèm snapshot biểu đồ 24h & Watch Time"
                    >
                      <RefreshCw className="h-3 w-3" />
                      Quét đầy đủ
                    </button>

                    <button
                      type="button"
                      disabled={isRefreshRunning}
                      onClick={() => {
                        refreshPagesMutation.reset();
                        setRefreshModalPageIds(checkedPageIds);
                      }}
                      className="inline-flex items-center gap-1 rounded-lg border border-amber-500/50 bg-amber-600/90 px-2.5 py-1 font-medium text-white hover:bg-amber-500 disabled:opacity-50"
                      title="Xóa toàn bộ Reels trên Facebook của các Page đã chọn theo nhịp an toàn để đăng lại từ đầu"
                    >
                      <RotateCcw className="h-3 w-3" />
                      Làm mới Page (Xóa Reels) ({checkedPageIds.length})
                    </button>

                    <button
                      type="button"
                      onClick={() => {
                        const names = selectedPagesForExport.map((p) => p.name).join("\n");
                        void copyTextToClipboard(names).then((ok) => {
                          setBanner(
                            ok
                              ? {
                                  tone: "ok",
                                  text: `Đã copy danh sách tên ${selectedPagesForExport.length} Fanpage vào clipboard.`,
                                }
                              : { tone: "error", text: "Không thể copy vào clipboard." },
                          );
                        });
                      }}
                      className="inline-flex items-center gap-1 rounded-lg border border-zinc-700 bg-zinc-900 px-2.5 py-1 font-medium text-zinc-100 hover:bg-zinc-800"
                      title="Copy nhanh danh sách tên các Fanpage đã chọn (mỗi dòng 1 tên)"
                    >
                      <Copy className="h-3 w-3" />
                      Copy tên ({selectedPagesForExport.length})
                    </button>

                    <button
                      type="button"
                      onClick={() => setExportModalOpen(true)}
                      className="inline-flex items-center gap-1 rounded-lg border border-sky-500/40 bg-sky-500/15 px-2.5 py-1 font-medium text-sky-200 hover:bg-sky-500/25"
                      title="Xem trước, đổi định dạng hoặc tải file .txt danh sách Fanpage đã chọn"
                    >
                      <FileText className="h-3 w-3" />
                      Xuất list ({selectedPagesForExport.length})
                    </button>

                    <button
                      type="button"
                      disabled={isDetachRunning}
                      onClick={() => {
                        detachMutation.reset();
                        setDetachModalPageIds(checkedPageIds);
                      }}
                      className="inline-flex items-center gap-1 rounded-lg border border-rose-500/50 bg-rose-600/90 px-2.5 py-1 font-medium text-white hover:bg-rose-500 disabled:opacity-50"
                    >
                      <Unlink2 className="h-3 w-3" />
                      Gỡ khỏi Token ({checkedPageIds.length})
                    </button>
                  </div>
                </div>
              )}

              {/* Pages Table */}
              <div className="overflow-hidden rounded-xl border border-zinc-800 bg-zinc-900/50">
                {pagesQuery.isLoading ? (
                  <div className="p-8 text-center text-xs text-zinc-400">
                    Đang tải danh sách Fanpage...
                  </div>
                ) : pages.length === 0 ? (
                  <div className="p-10 text-center text-xs text-zinc-400">
                    Chưa có Fanpage nào. Hãy thêm System User Token ở tab <strong>Token</strong> trước.
                  </div>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead>
                        <tr className="border-b border-zinc-800 bg-zinc-950/60 text-zinc-400">
                          <th className="px-3 py-3">
                            <input
                              type="checkbox"
                              checked={allVisibleChecked}
                              onChange={toggleCheckAll}
                              className="h-4 w-4 rounded border-zinc-600 bg-zinc-950 text-indigo-600"
                            />
                          </th>
                          <th className="px-3 py-3 font-medium">Fanpage</th>
                          <th className="px-3 py-3 font-medium">Followers</th>
                          <th className="px-3 py-3 font-medium">Reels / Tổng View</th>
                          <th className="px-3 py-3 font-medium">Trạng thái &amp; Ghi chú</th>
                          <th className="px-3 py-3 text-right font-medium">Thao tác</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-zinc-800/60">
                        {pages.map((p) => {
                          const eff = p.effective_status;
                          return (
                            <tr key={p.id} className="hover:bg-zinc-900/80">
                              <td className="px-3 py-3">
                                <input
                                  type="checkbox"
                                  checked={checkedPageIds.includes(p.id)}
                                  onChange={() => toggleCheckOne(p.id)}
                                  className="h-4 w-4 rounded border-zinc-600 bg-zinc-950 text-indigo-600"
                                />
                              </td>

                              <td className="px-3 py-3">
                                <div className="flex items-center gap-2">
                                  <button
                                    type="button"
                                    onClick={() => setSelectedPageId(p.id)}
                                    className="flex min-w-0 items-center gap-2.5 text-left group"
                                  >
                                    {p.avatar_url ? (
                                      <img
                                        src={p.avatar_url}
                                        alt=""
                                        className="h-9 w-9 shrink-0 rounded-lg object-cover"
                                      />
                                    ) : (
                                      <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-zinc-800 text-[11px] font-semibold text-zinc-300">
                                        {p.name.slice(0, 2).toUpperCase()}
                                      </div>
                                    )}
                                    <div className="min-w-0">
                                      <div className="flex flex-wrap items-center gap-1.5 font-medium text-zinc-100 group-hover:text-indigo-300">
                                        <span>{p.name}</span>
                                        {p.page_group_name && (
                                          <span
                                            className="rounded-full px-2 py-0.5 text-[10px] text-white"
                                            style={{
                                              backgroundColor: `${p.page_group_color ?? "#10b981"}33`,
                                            }}
                                          >
                                            {p.page_group_name}
                                          </span>
                                        )}
                                        {p.viral_reels_count > 0 && (
                                          <span className="inline-flex items-center gap-0.5 rounded-full bg-orange-500/20 px-1.5 py-0.5 text-[10px] font-semibold text-orange-300">
                                            <Flame className="h-2.5 w-2.5" /> {p.viral_reels_count}
                                          </span>
                                        )}
                                      </div>
                                      <div className="font-mono text-[10px] text-zinc-500">
                                        {p.fb_page_id}
                                        {p.linked_tokens && p.linked_tokens.length > 0 && (
                                          <span
                                            className="ml-1 font-sans text-zinc-400"
                                            title={p.linked_tokens
                                              .map((t) => `${t.token_name}${t.remote_unassign_via ? ` (${t.remote_unassign_via})` : ""}`)
                                              .join(", ")}
                                          >
                                            · {p.linked_tokens.length} Token
                                          </span>
                                        )}
                                        {p.last_synced_at
                                          ? ` · Sync: ${new Date(p.last_synced_at).toLocaleTimeString("vi-VN")}`
                                          : " · Chưa sync Reels"}
                                      </div>
                                    </div>
                                  </button>
                                  <CopyPageNameButton pageName={p.name} />
                                </div>
                              </td>

                              <td className="px-3 py-3 text-zinc-200">
                                <div className="font-medium">
                                  {p.followers_count.toLocaleString("vi-VN")}
                                </div>
                                <div className="text-[10px] text-zinc-500">
                                  {p.fan_count.toLocaleString("vi-VN")} fans
                                </div>
                              </td>

                              <td className="px-3 py-3">
                                <div className="font-semibold text-white">
                                  {formatCompactNumber(p.total_reel_views)} view
                                </div>
                                <div className="text-[10px] text-zinc-400">
                                  {p.reels_count} Reels
                                  {p.views_delta_24h > 0 && (
                                    <span className="ml-1 text-emerald-400">
                                      +{formatCompactNumber(p.views_delta_24h)} (24h)
                                    </span>
                                  )}
                                </div>
                              </td>

                              <td className="max-w-xs px-3 py-3">
                                <PageStatusBadge status={eff} />
                                {eff.lock_reason && (
                                  <div
                                    className="mt-1 line-clamp-2 text-[10px] text-zinc-400"
                                    title={eff.lock_reason}
                                  >
                                    {eff.lock_reason}
                                  </div>
                                )}
                                {p.last_error && (
                                  <div
                                    className="mt-0.5 line-clamp-1 text-[10px] text-rose-400"
                                    title={p.last_error}
                                  >
                                    Lỗi sync: {p.last_error}
                                  </div>
                                )}
                              </td>

                              <td className="px-3 py-3 text-right">
                                <div className="inline-flex items-center gap-1">
                                  <ManualPostButton fbPageId={p.fb_page_id} pageName={p.name} />

                                  <button
                                    type="button"
                                    onClick={() =>
                                      openUrlInApp(p.page_url, `Fanpage — ${p.name}`)
                                    }
                                    title="Mở Page bằng cửa sổ Chromium trong app"
                                    className="rounded-lg border border-zinc-800 p-1.5 text-zinc-400 hover:bg-zinc-800 hover:text-white"
                                  >
                                    <ExternalLink className="h-3.5 w-3.5" />
                                  </button>

                                  <button
                                    type="button"
                                    onClick={() => syncMutation.mutate({ pageIds: [p.id] })}
                                    disabled={isJobRunning}
                                    title="Làm mới số liệu Page này"
                                    className="rounded-lg border border-zinc-800 p-1.5 text-zinc-400 hover:bg-zinc-800 hover:text-white disabled:opacity-40"
                                  >
                                    <RefreshCw className="h-3.5 w-3.5" />
                                  </button>

                                  {onOpenTopViewRepost && (
                                    <>
                                      <button
                                        type="button"
                                        onClick={() => onOpenTopViewRepost(p.id, p.name, "latest")}
                                        title="Đăng lại bài mới nhất của Page này"
                                        className="rounded-lg border border-sky-500/40 bg-sky-500/10 p-1.5 text-sky-300 hover:bg-sky-500/20"
                                      >
                                        <Clock className="h-3.5 w-3.5" />
                                      </button>
                                      <button
                                        type="button"
                                        onClick={() =>
                                          onOpenTopViewRepost(p.id, p.name, "top_views")
                                        }
                                        title="Đăng lại bài Top View của Page này"
                                        className="rounded-lg border border-amber-500/40 bg-amber-500/10 p-1.5 text-amber-300 hover:bg-amber-500/20"
                                      >
                                        <Trophy className="h-3.5 w-3.5" />
                                      </button>
                                    </>
                                  )}

                                  {eff.status === "locked_post_error" && (
                                    <button
                                      type="button"
                                      disabled={verifyUnlockMutation.isPending}
                                      onClick={() => verifyUnlockMutation.mutate(p.id)}
                                      title="Kiểm tra lại quyền đăng bài & mở khóa Page"
                                      className="rounded-lg border border-rose-500/50 bg-rose-500/15 p-1.5 text-rose-300 hover:bg-rose-500/25 disabled:opacity-40"
                                    >
                                      <ShieldCheck className="h-3.5 w-3.5" />
                                    </button>
                                  )}

                                  {eff.can_manual_unlock ? (
                                    <button
                                      type="button"
                                      onClick={() => unlockOneMutation.mutate(p.id)}
                                      title="Mở khóa thủ công"
                                      className="rounded-lg border border-emerald-500/40 bg-emerald-500/10 p-1.5 text-emerald-300 hover:bg-emerald-500/20"
                                    >
                                      <Unlock className="h-3.5 w-3.5" />
                                    </button>
                                  ) : eff.status === "locked_by_token" ? (
                                    <button
                                      type="button"
                                      onClick={onNavigateToTokens}
                                      title="Mở bên tab Token để gỡ khóa"
                                      className="rounded-lg border border-rose-500/40 bg-rose-500/10 p-1.5 text-rose-300 hover:bg-rose-500/20"
                                    >
                                      <KeyRound className="h-3.5 w-3.5" />
                                    </button>
                                  ) : (
                                    <button
                                      type="button"
                                      onClick={() => {
                                        lockMutation.reset();
                                        setLockModalTarget({
                                          kind: "single",
                                          pageId: p.id,
                                          pageName: p.name,
                                        });
                                      }}
                                      title="Khóa thủ công Page theo giờ"
                                      className="rounded-lg border border-zinc-800 p-1.5 text-zinc-400 hover:border-orange-500/40 hover:bg-orange-500/10 hover:text-orange-300"
                                    >
                                      <Lock className="h-3.5 w-3.5" />
                                    </button>
                                  )}

                                  <button
                                    type="button"
                                    disabled={isDetachRunning}
                                    onClick={() => {
                                      detachMutation.reset();
                                      setDetachModalPageIds([p.id]);
                                    }}
                                    title="Gỡ Page này khỏi Token (chống spam)"
                                    className="rounded-lg border border-zinc-800 p-1.5 text-zinc-400 hover:border-rose-500/40 hover:bg-rose-500/15 hover:text-rose-300 disabled:opacity-40"
                                  >
                                    <Unlink2 className="h-3.5 w-3.5" />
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
            </div>
          </div>
        </div>
      )}

      {/* Modals */}
      {groupModalOpen && (
        <PageGroupModal
          initial={editingGroup}
          isSubmitting={groupMutation.isPending}
          error={groupMutation.error?.message ?? null}
          onClose={() => {
            setGroupModalOpen(false);
            setEditingGroup(null);
          }}
          onSubmit={(payload) => groupMutation.mutate(payload)}
        />
      )}

      {settingsModalOpen && settingsQuery.data && (
        <AutoSyncSettingsModal
          settings={settingsQuery.data}
          isSubmitting={settingsMutation.isPending}
          error={settingsMutation.error?.message ?? null}
          onClose={() => setSettingsModalOpen(false)}
          onSubmit={(payload) => settingsMutation.mutate(payload)}
        />
      )}

      {lockModalTarget && (
        <PageLockModal
          title={
            lockModalTarget.kind === "single"
              ? `Khóa Page: ${lockModalTarget.pageName}`
              : `Khóa hàng loạt ${lockModalTarget.pageIds.length} Page`
          }
          isSubmitting={lockMutation.isPending}
          error={lockMutation.error?.message ?? null}
          onClose={() => setLockModalTarget(null)}
          onSubmit={(durationHours, reason) => lockMutation.mutate({ durationHours, reason })}
        />
      )}

      {detachModalPageIds && (
        <PageDetachModal
          pageIds={detachModalPageIds}
          isSubmitting={detachMutation.isPending}
          error={detachMutation.error?.message ?? null}
          onClose={() => setDetachModalPageIds(null)}
          onNavigateToTokens={onNavigateToTokens}
          onConfirm={(payload) => detachMutation.mutate(payload)}
        />
      )}

      {refreshModalPageIds && (
        <PageRefreshModal
          pageIds={refreshModalPageIds}
          isSubmitting={refreshPagesMutation.isPending}
          error={refreshPagesMutation.error?.message ?? null}
          onClose={() => setRefreshModalPageIds(null)}
          onSubmit={(payload) => refreshPagesMutation.mutate(payload)}
        />
      )}

      <ExportPageNamesModal
        open={exportModalOpen}
        pages={selectedPagesForExport}
        onClose={() => setExportModalOpen(false)}
      />
    </div>
  );
}

function SummaryBox({
  label,
  value,
  tone,
}: {
  label: string;
  value: number | string;
  tone: "neutral" | "green" | "amber" | "orange" | "red";
}) {
  const cls =
    tone === "green"
      ? "text-emerald-300"
      : tone === "amber"
        ? "text-amber-300"
        : tone === "orange"
          ? "text-orange-300"
          : tone === "red"
            ? "text-rose-300"
            : "text-white";
  return (
    <div className="rounded-xl border border-zinc-800 bg-zinc-900/60 p-3.5">
      <div className="text-[11px] font-medium text-zinc-400">{label}</div>
      <div className={`mt-1 text-2xl font-semibold ${cls}`}>{value}</div>
    </div>
  );
}

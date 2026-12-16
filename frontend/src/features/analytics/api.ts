import { apiDelete, apiGet, apiPatch, apiPost } from "../../shared/api/client";
import type {
  AnalyticsPageSummary,
  AnalyticsPagesListResponse,
  AnalyticsSettings,
  AnalyticsSettingsUpdate,
  BulkActionResponse,
  BulkDeletePostsResponse,
  GrowthMode,
  GrowthRange,
  PageDetachExecutePayload,
  PageDetachJob,
  PageDetachPreviewResponse,
  PageDetailResponse,
  PageGroup,
  PageGroupPayload,
  PageGrowthResponse,
  PageRefreshExecutePayload,
  PageRefreshJob,
  PageRefreshPreviewResponse,
  PageVerifyUnlockResponse,
  SyncJob,
  SyncModeType,
  TopReelItem,
} from "./types";

export function fetchPageGroups(): Promise<PageGroup[]> {
  return apiGet<PageGroup[]>("/analytics/page-groups");
}

export function createPageGroup(payload: PageGroupPayload): Promise<PageGroup> {
  return apiPost<PageGroup>("/analytics/page-groups", payload);
}

export function updatePageGroup(
  groupId: number,
  payload: Partial<PageGroupPayload>,
): Promise<PageGroup> {
  return apiPatch<PageGroup>(`/analytics/page-groups/${groupId}`, payload);
}

export function deletePageGroup(groupId: number): Promise<void> {
  return apiDelete(`/analytics/page-groups/${groupId}`);
}

export function assignPagesGroup(
  pageIds: number[],
  pageGroupId: number | null,
): Promise<BulkActionResponse> {
  return apiPost<BulkActionResponse>("/analytics/pages/assign-group", {
    page_ids: pageIds,
    page_group_id: pageGroupId,
  });
}

export function fetchAnalyticsPages(params?: {
  pageGroupId?: number | null;
  ungroupedOnly?: boolean;
  statusFilter?: string | null;
  search?: string;
}): Promise<AnalyticsPagesListResponse> {
  const q = new URLSearchParams();
  if (params?.ungroupedOnly) {
    q.set("ungrouped_only", "true");
  } else if (params?.pageGroupId !== undefined && params?.pageGroupId !== null) {
    q.set("page_group_id", String(params.pageGroupId));
  }
  if (params?.statusFilter && params.statusFilter !== "all") {
    q.set("status_filter", params.statusFilter);
  }
  if (params?.search?.trim()) {
    q.set("search", params.search.trim());
  }
  const qs = q.toString();
  return apiGet<AnalyticsPagesListResponse>(`/analytics/pages${qs ? `?${qs}` : ""}`);
}

export function fetchPageDetail(pageId: number): Promise<PageDetailResponse> {
  return apiGet<PageDetailResponse>(`/analytics/pages/${pageId}`);
}

export function fetchPageGrowth(params: {
  pageId: number;
  reelIds?: number[];
  mode: GrowthMode;
  range: GrowthRange;
}): Promise<PageGrowthResponse> {
  const q = new URLSearchParams();
  q.set("mode", params.mode);
  q.set("range", params.range);
  if (params.reelIds && params.reelIds.length > 0) {
    q.set("reel_ids", params.reelIds.join(","));
  }
  return apiGet<PageGrowthResponse>(`/analytics/pages/${params.pageId}/growth?${q.toString()}`);
}

export function lockPageManual(
  pageId: number,
  durationHours: number | null,
  reason: string | null,
): Promise<AnalyticsPageSummary> {
  return apiPost<AnalyticsPageSummary>(`/analytics/pages/${pageId}/lock`, {
    duration_hours: durationHours,
    reason,
  });
}

export function unlockPage(pageId: number): Promise<AnalyticsPageSummary> {
  return apiPost<AnalyticsPageSummary>(`/analytics/pages/${pageId}/unlock`);
}

export function verifyUnlockPage(pageId: number): Promise<PageVerifyUnlockResponse> {
  return apiPost<PageVerifyUnlockResponse>(`/analytics/pages/${pageId}/verify-unlock`);
}

export function bulkLockPages(
  pageIds: number[],
  durationHours: number | null,
  reason: string | null,
): Promise<BulkActionResponse> {
  return apiPost<BulkActionResponse>("/analytics/pages/bulk-lock", {
    page_ids: pageIds,
    duration_hours: durationHours,
    reason,
  });
}

export function bulkUnlockPages(pageIds: number[]): Promise<BulkActionResponse> {
  return apiPost<BulkActionResponse>("/analytics/pages/bulk-unlock", {
    page_ids: pageIds,
  });
}

export function fetchTopReels(params: {
  pageGroupId?: number | null;
  period: "24h" | "7d" | "30d" | "all";
  sortBy: "views" | "delta_24h" | "engagement" | "watch_time";
  viralOnly: boolean;
  limit?: number;
}): Promise<TopReelItem[]> {
  const q = new URLSearchParams();
  if (params.pageGroupId !== undefined && params.pageGroupId !== null) {
    q.set("page_group_id", String(params.pageGroupId));
  }
  q.set("period", params.period);
  q.set("sort_by", params.sortBy);
  if (params.viralOnly) q.set("viral_only", "true");
  if (params.limit) q.set("limit", String(params.limit));
  return apiGet<TopReelItem[]>(`/analytics/top-reels?${q.toString()}`);
}

export function fetchAnalyticsSettings(): Promise<AnalyticsSettings> {
  return apiGet<AnalyticsSettings>("/analytics/settings");
}

export function updateAnalyticsSettings(
  payload: AnalyticsSettingsUpdate,
): Promise<AnalyticsSettings> {
  return apiPatch<AnalyticsSettings>("/analytics/settings", payload);
}

export function triggerAnalyticsSync(payload?: {
  pageIds?: number[] | null;
  pageGroupId?: number | null;
  syncMode?: SyncModeType | null;
}): Promise<SyncJob> {
  return apiPost<SyncJob>("/analytics/sync", {
    page_ids: payload?.pageIds ?? null,
    page_group_id: payload?.pageGroupId ?? null,
    sync_mode: payload?.syncMode ?? null,
  });
}

export function fetchLatestSyncJob(): Promise<SyncJob | null> {
  return apiGet<SyncJob | null>("/analytics/sync/jobs/latest");
}

export function cancelAnalyticsSyncJob(jobId: number): Promise<SyncJob> {
  return apiPost<SyncJob>(`/analytics/sync/jobs/${jobId}/cancel`);
}

export function previewDetachPages(pageIds: number[]): Promise<PageDetachPreviewResponse> {
  return apiPost<PageDetachPreviewResponse>("/analytics/pages/detach/preview", {
    page_ids: pageIds,
  });
}

export function startDetachPagesJob(payload: PageDetachExecutePayload): Promise<PageDetachJob> {
  return apiPost<PageDetachJob>("/analytics/pages/detach", payload);
}

export function fetchLatestDetachJob(): Promise<PageDetachJob | null> {
  return apiGet<PageDetachJob | null>("/analytics/pages/detach/jobs/latest");
}

export function cancelDetachPagesJob(jobId: number): Promise<PageDetachJob> {
  return apiPost<PageDetachJob>(`/analytics/pages/detach/jobs/${jobId}/cancel`);
}

export function bulkDeleteAnalyticsReels(
  reelIds: number[],
  removeLocalIfMissingOnFb = false,
): Promise<BulkDeletePostsResponse> {
  return apiPost<BulkDeletePostsResponse>("/analytics/reels/bulk-delete", {
    reel_ids: reelIds,
    remove_local_if_missing_on_fb: removeLocalIfMissingOnFb,
  });
}

export function previewRefreshPages(pageIds: number[]): Promise<PageRefreshPreviewResponse> {
  return apiPost<PageRefreshPreviewResponse>("/analytics/pages/refresh/preview", {
    page_ids: pageIds,
  });
}

export function startRefreshPagesJob(payload: PageRefreshExecutePayload): Promise<PageRefreshJob> {
  return apiPost<PageRefreshJob>("/analytics/pages/refresh", payload);
}

export function fetchLatestRefreshJob(): Promise<PageRefreshJob | null> {
  return apiGet<PageRefreshJob | null>("/analytics/pages/refresh/jobs/latest");
}

export function cancelRefreshPagesJob(jobId: number): Promise<PageRefreshJob> {
  return apiPost<PageRefreshJob>(`/analytics/pages/refresh/jobs/${jobId}/cancel`);
}

import { apiDelete, apiGet, apiPatch, apiPost, apiPut } from "../../shared/api/client";
import type {
  AssignableCatalogResponse,
  BmAppItem,
  BmAutoProvisionTokenPayload,
  BmAutoProvisionTokenResponse,
  BmConnection,
  BmPageItem,
  BmSyncResponse,
  BmSystemUser,
  FbTokenItem,
  GroupSyncResponse,
  PageAssignDistributionMode,
  PageAssignExecutePayload,
  PageAssignJob,
  PageAssignPreviewResponse,
  PageMasterItem,
  PagesOverviewResponse,
  TokenBatchVerifyPayload,
  TokenBatchVerifyResponse,
  TokenCreatePayload,
  TokenDailyUsageResetResponse,
  TokenErrorLogListResponse,
  TokenGroup,
  TokenGroupCreatePayload,
  TokenGroupUpdatePayload,
  TokenPageLink,
  TokenPromotePrimaryResponse,
  TokenSyncResponse,
  TokenUnlockPayload,
  TokenUnlockResponse,
  TokenUpdatePayload,
  TokenVerifyPayload,
  TokenVerifyResponse,
} from "./types";

export function fetchGroups(): Promise<TokenGroup[]> {
  return apiGet<TokenGroup[]>("/facebook/groups");
}

export function createGroup(payload: TokenGroupCreatePayload): Promise<TokenGroup> {
  return apiPost<TokenGroup>("/facebook/groups", payload);
}

export function updateGroup(
  groupId: number,
  payload: TokenGroupUpdatePayload,
): Promise<TokenGroup> {
  return apiPatch<TokenGroup>(`/facebook/groups/${groupId}`, payload);
}

export function deleteGroup(groupId: number): Promise<void> {
  return apiDelete(`/facebook/groups/${groupId}`);
}

export function syncGroupTokens(groupId: number): Promise<GroupSyncResponse> {
  return apiPost<GroupSyncResponse>(`/facebook/groups/${groupId}/sync`);
}

export function fetchTokens(params?: {
  groupId?: number | null;
  ungroupedOnly?: boolean;
  lockedFilter?: "active" | "locked" | null;
  search?: string;
}): Promise<FbTokenItem[]> {
  const query = new URLSearchParams();
  if (params?.ungroupedOnly) {
    query.set("ungrouped_only", "true");
  } else if (params?.groupId !== undefined && params.groupId !== null) {
    query.set("group_id", String(params.groupId));
  }
  if (params?.lockedFilter) {
    query.set("locked_filter", params.lockedFilter);
  }
  if (params?.search?.trim()) {
    query.set("search", params.search.trim());
  }
  const qs = query.toString();
  return apiGet<FbTokenItem[]>(`/facebook/tokens${qs ? `?${qs}` : ""}`);
}

export function createToken(payload: TokenCreatePayload): Promise<TokenSyncResponse> {
  return apiPost<TokenSyncResponse>("/facebook/tokens", payload);
}

export function updateToken(
  tokenId: number,
  payload: TokenUpdatePayload,
): Promise<FbTokenItem> {
  return apiPatch<FbTokenItem>(`/facebook/tokens/${tokenId}`, payload);
}

export function deleteToken(tokenId: number): Promise<void> {
  return apiDelete(`/facebook/tokens/${tokenId}`);
}

export function syncToken(tokenId: number): Promise<TokenSyncResponse> {
  return apiPost<TokenSyncResponse>(`/facebook/tokens/${tokenId}/sync`);
}

export function verifyToken(
  tokenId: number,
  payload: TokenVerifyPayload,
): Promise<TokenVerifyResponse> {
  return apiPost<TokenVerifyResponse>(`/facebook/tokens/${tokenId}/verify`, payload);
}

export function verifyTokensBatch(
  payload: TokenBatchVerifyPayload,
): Promise<TokenBatchVerifyResponse> {
  return apiPost<TokenBatchVerifyResponse>("/facebook/tokens/verify-batch", payload);
}

export function lockToken(tokenId: number, reason?: string): Promise<FbTokenItem> {
  return apiPost<FbTokenItem>(`/facebook/tokens/${tokenId}/lock`, { reason });
}

export function unlockToken(
  tokenId: number,
  payload: TokenUnlockPayload,
): Promise<TokenUnlockResponse> {
  return apiPost<TokenUnlockResponse>(`/facebook/tokens/${tokenId}/unlock`, payload);
}

export function promoteTokenAsPrimary(tokenId: number): Promise<TokenPromotePrimaryResponse> {
  return apiPost<TokenPromotePrimaryResponse>(`/facebook/tokens/${tokenId}/set-primary`);
}

export function resetTokenDailyUsage(
  tokenId?: number | null,
): Promise<TokenDailyUsageResetResponse> {
  if (tokenId !== undefined && tokenId !== null) {
    return apiPost<TokenDailyUsageResetResponse>(`/facebook/tokens/${tokenId}/reset-daily-usage`);
  }
  return apiPost<TokenDailyUsageResetResponse>("/facebook/tokens/reset-daily-usage");
}

export function updatePageTokenPriorities(
  pageId: number,
  tokenIdsInOrder: number[],
): Promise<PageMasterItem> {
  return apiPut<PageMasterItem>(`/facebook/pages/${pageId}/token-priorities`, {
    token_ids_in_order: tokenIdsInOrder,
  });
}

export function fetchTokenPages(tokenId: number): Promise<TokenPageLink[]> {
  return apiGet<TokenPageLink[]>(`/facebook/tokens/${tokenId}/pages`);
}

export function toggleTokenPage(
  tokenId: number,
  pageId: number,
  isEnabled: boolean,
): Promise<TokenPageLink> {
  return apiPatch<TokenPageLink>(`/facebook/tokens/${tokenId}/pages/${pageId}`, {
    is_enabled: isEnabled,
  });
}

export function fetchPagesOverview(params: {
  expectedTokens: number;
  groupId?: number | null;
  coverage?: "all" | "complete" | "missing" | "excess_or_duplicate" | "has_locked";
  search?: string;
}): Promise<PagesOverviewResponse> {
  const query = new URLSearchParams();
  query.set("expected_tokens", String(params.expectedTokens));
  if (params.groupId !== undefined && params.groupId !== null) {
    query.set("group_id", String(params.groupId));
  }
  if (params.coverage && params.coverage !== "all") {
    query.set("coverage", params.coverage);
  }
  if (params.search?.trim()) {
    query.set("search", params.search.trim());
  }
  return apiGet<PagesOverviewResponse>(`/facebook/pages?${query.toString()}`);
}

// --- Business Manager Read-Only Directory & Local Exclusion ---

export function fetchBmConnections(): Promise<BmConnection[]> {
  return apiGet<BmConnection[]>("/facebook/bm/connections");
}

export function createBmConnection(payload: {
  name?: string | null;
  access_token: string;
  business_id?: string | null;
  exchange_long_lived?: boolean;
  fb_app_id?: string | null;
  app_secret?: string | null;
}): Promise<BmSyncResponse> {
  return apiPost<BmSyncResponse>("/facebook/bm/connections", payload);
}

export function updateBmConnection(
  bmId: number,
  payload: {
    name?: string | null;
    access_token?: string | null;
    exchange_long_lived?: boolean;
    fb_app_id?: string | null;
    app_secret?: string | null;
  },
): Promise<BmConnection> {
  return apiPatch<BmConnection>(`/facebook/bm/connections/${bmId}`, payload);
}

export function deleteBmConnection(bmId: number): Promise<void> {
  return apiDelete(`/facebook/bm/connections/${bmId}`);
}

export function syncBmConnection(bmId: number): Promise<BmSyncResponse> {
  return apiPost<BmSyncResponse>(`/facebook/bm/connections/${bmId}/sync`);
}

export function fetchBmSystemUsers(bmId: number): Promise<BmSystemUser[]> {
  return apiGet<BmSystemUser[]>(`/facebook/bm/connections/${bmId}/system-users`);
}

export function fetchBmPages(
  bmId: number,
  params?: {
    assignmentFilter?: "unassigned" | "assigned" | "excluded" | "active_all" | "all";
    search?: string;
    sortBy?: "followers_desc" | "followers_asc" | "name_asc";
  },
): Promise<BmPageItem[]> {
  const qs = new URLSearchParams();
  if (params?.assignmentFilter) qs.set("assignment_filter", params.assignmentFilter);
  if (params?.search?.trim()) qs.set("search", params.search.trim());
  if (params?.sortBy) qs.set("sort_by", params.sortBy);
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return apiGet<BmPageItem[]>(`/facebook/bm/connections/${bmId}/pages${suffix}`);
}

export function setBmPageExcluded(
  bmId: number,
  fbPageId: string,
  payload: { exclude: boolean; reason?: string | null },
): Promise<BmPageItem> {
  return apiPost<BmPageItem>(`/facebook/bm/connections/${bmId}/pages/${fbPageId}/exclude`, payload);
}

export function bulkSetBmPagesExcluded(
  bmId: number,
  payload: { fb_page_ids: string[]; exclude: boolean; reason?: string | null },
): Promise<{ updated_count: number }> {
  return apiPost<{ updated_count: number }>(
    `/facebook/bm/connections/${bmId}/pages/bulk-exclude`,
    payload,
  );
}

export function fetchBmApps(bmId: number): Promise<BmAppItem[]> {
  return apiGet<BmAppItem[]>(`/facebook/bm/connections/${bmId}/apps`);
}

export function saveBmAppSecret(
  bmId: number,
  fbAppId: string,
  payload: { app_secret: string; app_name?: string | null },
): Promise<BmAppItem> {
  return apiPut<BmAppItem>(
    `/facebook/bm/connections/${bmId}/apps/${encodeURIComponent(fbAppId)}/secret`,
    payload,
  );
}

export function autoProvisionBmToken(
  bmId: number,
  payload: BmAutoProvisionTokenPayload,
): Promise<BmAutoProvisionTokenResponse> {
  return apiPost<BmAutoProvisionTokenResponse>(
    `/facebook/bm/connections/${bmId}/auto-provision-token`,
    payload,
  );
}

// --- Safe Bulk Page Assign to Token ---

export function fetchAssignableCatalog(params?: {
  bmId?: number;
  search?: string;
}): Promise<AssignableCatalogResponse> {
  const qs = new URLSearchParams();
  if (params?.bmId !== undefined) qs.set("bm_id", String(params.bmId));
  if (params?.search?.trim()) qs.set("search", params.search.trim());
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return apiGet<AssignableCatalogResponse>(`/facebook/pages/assign/catalog${suffix}`);
}

export function previewAssignPages(payload: {
  fb_page_ids: string[];
  token_ids: number[];
  distribution_mode?: PageAssignDistributionMode;
  max_pages_per_token?: number;
}): Promise<PageAssignPreviewResponse> {
  return apiPost<PageAssignPreviewResponse>("/facebook/pages/assign/preview", payload);
}

export function startAssignPagesJob(payload: PageAssignExecutePayload): Promise<PageAssignJob> {
  return apiPost<PageAssignJob>("/facebook/pages/assign", payload);
}

export function fetchLatestAssignJob(): Promise<PageAssignJob | null> {
  return apiGet<PageAssignJob | null>("/facebook/pages/assign/jobs/latest");
}

export function fetchTokenErrorLogs(params?: {
  eventType?: string | null;
  tokenId?: number | null;
  search?: string;
  limit?: number;
}): Promise<TokenErrorLogListResponse> {
  const qs = new URLSearchParams();
  if (params?.eventType && params.eventType !== "all") qs.set("event_type", params.eventType);
  if (params?.tokenId !== undefined && params?.tokenId !== null) {
    qs.set("token_id", String(params.tokenId));
  }
  if (params?.search?.trim()) qs.set("search", params.search.trim());
  if (params?.limit) qs.set("limit", String(params.limit));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return apiGet<TokenErrorLogListResponse>(`/facebook/error-logs${suffix}`);
}

export function clearTokenErrorLogs(eventType?: string | null): Promise<void> {
  const qs = eventType && eventType !== "all" ? `?event_type=${encodeURIComponent(eventType)}` : "";
  return apiDelete(`/facebook/error-logs${qs}`);
}

export function cancelAssignPagesJob(jobId: number): Promise<PageAssignJob> {
  return apiPost<PageAssignJob>(`/facebook/pages/assign/jobs/${jobId}/cancel`);
}

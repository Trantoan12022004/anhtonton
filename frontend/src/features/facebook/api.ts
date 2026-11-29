import { apiDelete, apiGet, apiPatch, apiPost } from "../../shared/api/client";
import type {
  BmAppItem,
  BmConnection,
  BmGenTokenResponse,
  BmPageItem,
  BmPagesBatchResult,
  BmSyncResponse,
  BmSystemUser,
  FbTokenItem,
  GroupSyncResponse,
  PagesOverviewResponse,
  TokenBatchVerifyPayload,
  TokenBatchVerifyResponse,
  TokenCreatePayload,
  TokenGroup,
  TokenGroupCreatePayload,
  TokenGroupUpdatePayload,
  TokenPageLink,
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

// --- Business Manager Admin Center (Independent Tab) ---

export function fetchBmConnections(): Promise<BmConnection[]> {
  return apiGet<BmConnection[]>("/facebook/bm/connections");
}

export function createBmConnection(payload: {
  name?: string | null;
  access_token: string;
  business_id?: string | null;
}): Promise<BmSyncResponse> {
  return apiPost<BmSyncResponse>("/facebook/bm/connections", payload);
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

export function createBmSystemUser(
  bmId: number,
  payload: { name: string; role: "EMPLOYEE" | "ADMIN" },
): Promise<BmSystemUser> {
  return apiPost<BmSystemUser>(`/facebook/bm/connections/${bmId}/system-users`, payload);
}

export function generateBmSystemUserToken(
  bmId: number,
  fbSystemUserId: string,
  payload: {
    fb_app_id: string;
    scopes: string[];
    app_secret_override?: string | null;
    expiring_token?: boolean;
  },
): Promise<BmGenTokenResponse> {
  return apiPost<BmGenTokenResponse>(
    `/facebook/bm/connections/${bmId}/system-users/${fbSystemUserId}/generate-token`,
    payload,
  );
}

export function fetchBmApps(bmId: number): Promise<BmAppItem[]> {
  return apiGet<BmAppItem[]>(`/facebook/bm/connections/${bmId}/apps`);
}

export function addManualBmApp(bmId: number, fbAppId: string): Promise<BmAppItem> {
  return apiPost<BmAppItem>(`/facebook/bm/connections/${bmId}/apps`, { fb_app_id: fbAppId });
}

export function saveBmAppSecret(
  bmId: number,
  fbAppId: string,
  payload: { app_secret: string; verify_with_meta: boolean },
): Promise<BmAppItem> {
  return apiPost<BmAppItem>(`/facebook/bm/connections/${bmId}/apps/${fbAppId}/secret`, payload);
}

export function assignUserToBmApp(
  bmId: number,
  fbAppId: string,
  payload: { fb_system_user_id: string; tasks?: string[] },
): Promise<BmAppItem> {
  return apiPost<BmAppItem>(`/facebook/bm/connections/${bmId}/apps/${fbAppId}/assign-user`, payload);
}

export function removeUserFromBmApp(
  bmId: number,
  fbAppId: string,
  fbSystemUserId: string,
): Promise<BmAppItem> {
  return apiPost<BmAppItem>(`/facebook/bm/connections/${bmId}/apps/${fbAppId}/remove-user`, {
    fb_system_user_id: fbSystemUserId,
  });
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

export function bulkAssignBmPages(
  bmId: number,
  payload: {
    fb_system_user_id: string;
    fb_page_ids: string[];
    tasks?: string[];
    delay_seconds?: number;
  },
): Promise<BmPagesBatchResult> {
  return apiPost<BmPagesBatchResult>(
    `/facebook/bm/connections/${bmId}/pages/bulk-assign`,
    payload,
  );
}

export function bulkRemoveBmPages(
  bmId: number,
  payload: {
    fb_system_user_id: string;
    fb_page_ids: string[];
    delay_seconds?: number;
  },
): Promise<BmPagesBatchResult> {
  return apiPost<BmPagesBatchResult>(
    `/facebook/bm/connections/${bmId}/pages/bulk-remove`,
    payload,
  );
}

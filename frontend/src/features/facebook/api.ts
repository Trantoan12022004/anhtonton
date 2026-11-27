import { apiDelete, apiGet, apiPatch, apiPost } from "../../shared/api/client";
import type {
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

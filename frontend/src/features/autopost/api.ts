import { apiGet, apiPost, apiPut } from "../../shared/api/client";
import type { BulkDeletePostsResponse } from "../analytics/types";
import type {
  AutoPostCampaign,
  AutoPostCampaignCreatePayload,
  AutoPostItem,
  AutoPostPreviewPayload,
  AutoPostPreviewResponse,
  AutoPostProxyTestResponse,
  AutoPostSettings,
  AutoPostSettingsUpdatePayload,
  AutoPostSingleRepostPayload,
  AutoPostTargetsResponse,
  BulkTopViewPreviewResponse,
  BulkTopViewRepostPayload,
  ImportTopViewLocalPayload,
  ImportTopViewLocalResponse,
  PageTopViewsResponse,
  RepostSortMode,
  TokenDistributionMode,
} from "./types";

export function fetchAutoPostSettings(): Promise<AutoPostSettings> {
  return apiGet<AutoPostSettings>("/autopost/settings");
}

export function updateAutoPostSettings(
  payload: AutoPostSettingsUpdatePayload,
): Promise<AutoPostSettings> {
  return apiPut<AutoPostSettings>("/autopost/settings", payload);
}

export function testAutoPostProxy(
  proxyRaw?: string | null,
): Promise<AutoPostProxyTestResponse> {
  return apiPost<AutoPostProxyTestResponse>("/autopost/proxy/test", {
    proxy_raw: proxyRaw?.trim() || null,
  });
}

export function fetchAutoPostTargets(
  tokenGroupId?: number | null,
  tokenDistributionMode?: TokenDistributionMode | null,
): Promise<AutoPostTargetsResponse> {
  const params = new URLSearchParams();
  if (tokenGroupId) params.set("token_group_id", String(tokenGroupId));
  if (tokenDistributionMode) params.set("token_distribution_mode", tokenDistributionMode);
  const qs = params.toString() ? `?${params.toString()}` : "";
  return apiGet<AutoPostTargetsResponse>(`/autopost/targets${qs}`);
}

export function fetchPageTopViews(
  pageId: number,
  params?: { limit?: number; period?: "7d" | "30d" | "all"; sort_by?: RepostSortMode },
): Promise<PageTopViewsResponse> {
  const qs = new URLSearchParams();
  if (params?.limit) qs.set("limit", String(params.limit));
  if (params?.period) qs.set("period", params.period);
  if (params?.sort_by) qs.set("sort_by", params.sort_by);
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return apiGet<PageTopViewsResponse>(`/autopost/pages/${pageId}/top-views${suffix}`);
}

export function fetchPagePostedHistory(
  pageId: number,
  limit = 50,
): Promise<AutoPostItem[]> {
  return apiGet<AutoPostItem[]>(`/autopost/pages/${pageId}/history?limit=${limit}`);
}

export function importTopViewToLocal(
  reelId: number,
  payload: ImportTopViewLocalPayload = {},
): Promise<ImportTopViewLocalResponse> {
  return apiPost<ImportTopViewLocalResponse>(`/autopost/top-views/${reelId}/import-local`, payload);
}

export function previewAutoPostCampaign(
  payload: AutoPostPreviewPayload,
): Promise<AutoPostPreviewResponse> {
  return apiPost<AutoPostPreviewResponse>("/autopost/campaigns/preview", payload);
}

export function createAutoPostCampaign(
  payload: AutoPostCampaignCreatePayload,
): Promise<AutoPostCampaign> {
  return apiPost<AutoPostCampaign>("/autopost/campaigns", payload);
}

export function createSingleRepost(
  payload: AutoPostSingleRepostPayload,
): Promise<AutoPostCampaign> {
  return apiPost<AutoPostCampaign>("/autopost/repost/single", payload);
}

export function previewBulkTopViewsRepost(
  payload: BulkTopViewRepostPayload,
): Promise<BulkTopViewPreviewResponse> {
  return apiPost<BulkTopViewPreviewResponse>("/autopost/repost/bulk-top-views/preview", payload);
}

export function createBulkTopViewsRepost(
  payload: BulkTopViewRepostPayload,
): Promise<AutoPostCampaign> {
  return apiPost<AutoPostCampaign>("/autopost/repost/bulk-top-views", payload);
}

export function fetchAutoPostCampaigns(limit = 30): Promise<AutoPostCampaign[]> {
  return apiGet<AutoPostCampaign[]>(`/autopost/campaigns?limit=${limit}`);
}

export function fetchAutoPostCampaignDetail(campaignId: number): Promise<AutoPostCampaign> {
  return apiGet<AutoPostCampaign>(`/autopost/campaigns/${campaignId}`);
}

export function pauseAutoPostCampaign(campaignId: number): Promise<AutoPostCampaign> {
  return apiPost<AutoPostCampaign>(`/autopost/campaigns/${campaignId}/pause`);
}

export function resumeAutoPostCampaign(campaignId: number): Promise<AutoPostCampaign> {
  return apiPost<AutoPostCampaign>(`/autopost/campaigns/${campaignId}/resume`);
}

export function startQueuedCampaignNow(campaignId: number): Promise<AutoPostCampaign> {
  return apiPost<AutoPostCampaign>(`/autopost/campaigns/${campaignId}/start-now`);
}

export function cancelAutoPostCampaign(campaignId: number): Promise<AutoPostCampaign> {
  return apiPost<AutoPostCampaign>(`/autopost/campaigns/${campaignId}/cancel`);
}

export function retryFailedCampaignItems(
  campaignId: number,
  tokenGroupId?: number | null,
): Promise<AutoPostCampaign> {
  const qs = tokenGroupId ? `?token_group_id=${tokenGroupId}` : "";
  return apiPost<AutoPostCampaign>(`/autopost/campaigns/${campaignId}/retry-failed${qs}`);
}

export function retryAutoPostItemComment(itemId: number): Promise<AutoPostItem> {
  return apiPost<AutoPostItem>(`/autopost/items/${itemId}/retry-comment`);
}

export function bulkDeleteAutoPostItems(
  itemIds: number[],
  removeLocalIfMissingOnFb = false,
): Promise<BulkDeletePostsResponse> {
  return apiPost<BulkDeletePostsResponse>("/autopost/items/bulk-delete", {
    item_ids: itemIds,
    remove_local_if_missing_on_fb: removeLocalIfMissingOnFb,
  });
}

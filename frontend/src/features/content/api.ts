import { apiGet, apiPatch, apiPost, getBackendBaseUrl } from "../../shared/api/client";
import type {
  ContentBulkActionResponse,
  ContentCreatePayload,
  ContentFilterParams,
  ContentItem,
  ContentListResponse,
  ContentStatus,
  ContentUpdatePayload,
} from "./types";

export function fetchContentItems(
  params: ContentFilterParams = {},
): Promise<ContentListResponse> {
  const qs = new URLSearchParams();
  if (params.status && params.status !== "all") qs.set("status", params.status);
  if (params.origin_mode && params.origin_mode !== "all") {
    qs.set("origin_mode", params.origin_mode);
  }
  if (params.preset_name && params.preset_name !== "all") {
    qs.set("preset_name", params.preset_name);
  }
  if (params.batch_id && params.batch_id !== "all") {
    qs.set("batch_id", params.batch_id);
  }
  if (params.search && params.search.trim()) {
    qs.set("search", params.search.trim());
  }
  if (params.limit !== undefined) qs.set("limit", String(params.limit));
  if (params.offset !== undefined) qs.set("offset", String(params.offset));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return apiGet<ContentListResponse>(`/content${suffix}`);
}

export function createContentItem(payload: ContentCreatePayload): Promise<ContentItem> {
  return apiPost<ContentItem>("/content", payload);
}

export function updateContentItem(
  itemId: number,
  payload: ContentUpdatePayload,
): Promise<ContentItem> {
  return apiPatch<ContentItem>(`/content/${itemId}`, payload);
}

export async function deleteContentItem(
  itemId: number,
  deleteVideoFile = false,
): Promise<ContentBulkActionResponse> {
  const baseUrl = await getBackendBaseUrl();
  const qs = deleteVideoFile ? "?delete_video_file=true" : "";
  const resp = await fetch(`${baseUrl}/api/v1/content/${itemId}${qs}`, {
    method: "DELETE",
    headers: { Accept: "application/json" },
  });
  if (!resp.ok) {
    const raw = await resp.text().catch(() => "");
    throw new Error(raw || `Lỗi xóa Content (${resp.status})`);
  }
  return (await resp.json()) as ContentBulkActionResponse;
}

export function bulkUpdateContentStatus(
  ids: number[],
  status: ContentStatus,
): Promise<ContentBulkActionResponse> {
  return apiPost<ContentBulkActionResponse>("/content/bulk-status", { ids, status });
}

export function bulkDeleteContentItems(
  ids: number[],
  deleteVideoFiles = false,
): Promise<ContentBulkActionResponse> {
  return apiPost<ContentBulkActionResponse>("/content/bulk-delete", {
    ids,
    delete_video_files: deleteVideoFiles,
  });
}

export async function openUrlInAppBrowser(url: string, title = "Xem liên kết"): Promise<void> {
  const trimmed = url.trim();
  if (!trimmed) return;
  if (window.desktopApi) {
    await window.desktopApi.openInAppBrowser(trimmed, {
      title,
      width: 1180,
      height: 820,
    });
  } else {
    window.open(trimmed, "_blank", "noopener,noreferrer");
  }
}

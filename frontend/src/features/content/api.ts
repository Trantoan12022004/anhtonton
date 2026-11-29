import { apiGet, apiPatch, apiPost, getBackendBaseUrl } from "../../shared/api/client";
import type {
  ContentBulkActionResponse,
  ContentCreatePayload,
  ContentFilterParams,
  ContentItem,
  ContentListResponse,
  ContentSource,
  ContentSourceAttachResponse,
  ContentSourceCreatePayload,
  ContentSourceListResponse,
  ContentSourceStatus,
  ContentSourceUpdatePayload,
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
  if (params.source_id !== undefined) qs.set("source_id", String(params.source_id));
  if (params.owner_page_id !== undefined) qs.set("owner_page_id", String(params.owner_page_id));
  if (params.unassigned_only) qs.set("unassigned_only", "true");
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

// --- Content Sources ---

export function fetchContentSources(params?: {
  status?: ContentSourceStatus | "all";
  search?: string;
}): Promise<ContentSourceListResponse> {
  const qs = new URLSearchParams();
  if (params?.status && params.status !== "all") qs.set("status", params.status);
  if (params?.search?.trim()) qs.set("search", params.search.trim());
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return apiGet<ContentSourceListResponse>(`/content/sources${suffix}`);
}

export function createContentSource(payload: ContentSourceCreatePayload): Promise<ContentSource> {
  return apiPost<ContentSource>("/content/sources", payload);
}

export function updateContentSource(
  sourceId: number,
  payload: ContentSourceUpdatePayload,
): Promise<ContentSource> {
  return apiPatch<ContentSource>(`/content/sources/${sourceId}`, payload);
}

export function attachVideosToSource(
  sourceId: number,
  videoPaths: string[],
  presetName?: string | null,
): Promise<ContentSourceAttachResponse> {
  return apiPost<ContentSourceAttachResponse>(`/content/sources/${sourceId}/attach-videos`, {
    video_paths: videoPaths,
    preset_name: presetName ?? null,
  });
}

export async function deleteContentSource(
  sourceId: number,
  opts?: { deleteChildren?: boolean; deleteSampleFile?: boolean },
): Promise<ContentBulkActionResponse> {
  const baseUrl = await getBackendBaseUrl();
  const qs = new URLSearchParams();
  if (opts?.deleteChildren) qs.set("delete_children", "true");
  if (opts?.deleteSampleFile) qs.set("delete_sample_file", "true");
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  const resp = await fetch(`${baseUrl}/api/v1/content/sources/${sourceId}${suffix}`, {
    method: "DELETE",
    headers: { Accept: "application/json" },
  });
  if (!resp.ok) {
    const raw = await resp.text().catch(() => "");
    throw new Error(raw || `Lỗi xóa Gói Nguồn (${resp.status})`);
  }
  return (await resp.json()) as ContentBulkActionResponse;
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

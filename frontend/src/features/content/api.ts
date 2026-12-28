import { apiGet, apiPatch, apiPost, getBackendBaseUrl } from "../../shared/api/client";
import type {
  ContentBulkActionResponse,
  ContentBundleExportPayload,
  ContentBundleExportResponse,
  ContentCreatePayload,
  ContentDeleteOptions,
  ContentExportPayload,
  ContentFilterParams,
  ContentItem,
  ContentListResponse,
  ContentProject,
  ContentProjectCreatePayload,
  ContentProjectUpdatePayload,
  ContentSortBy,
  ContentSource,
  ContentSourceAttachResponse,
  ContentSourceCreatePayload,
  ContentSourceListResponse,
  ContentSourceStatus,
  ContentSourceUpdatePayload,
  ContentStatus,
  ContentUpdatePayload,
  UnifiedContentFilterParams,
  UnifiedContentListResponse,
} from "./types";

// --- Content Projects ---

export function fetchContentProjects(): Promise<ContentProject[]> {
  return apiGet<ContentProject[]>("/content/projects");
}

export function createContentProject(
  payload: ContentProjectCreatePayload,
): Promise<ContentProject> {
  return apiPost<ContentProject>("/content/projects", payload);
}

export function updateContentProject(
  projectId: number,
  payload: ContentProjectUpdatePayload,
): Promise<ContentProject> {
  return apiPatch<ContentProject>(`/content/projects/${projectId}`, payload);
}

export async function deleteContentProject(
  projectId: number,
  opts?: { deleteContents?: boolean; deleteVideoFiles?: boolean },
): Promise<ContentBulkActionResponse> {
  const baseUrl = await getBackendBaseUrl();
  const qs = new URLSearchParams();
  if (opts?.deleteContents) qs.set("delete_contents", "true");
  if (opts?.deleteVideoFiles) qs.set("delete_video_files", "true");
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  const resp = await fetch(`${baseUrl}/api/v1/content/projects/${projectId}${suffix}`, {
    method: "DELETE",
    headers: { Accept: "application/json" },
  });
  if (!resp.ok) {
    const raw = await resp.text().catch(() => "");
    throw new Error(raw || `Lỗi xóa Dự án (${resp.status})`);
  }
  return (await resp.json()) as ContentBulkActionResponse;
}

// --- Unified Paginated Content Feed ---

export function fetchUnifiedContent(
  params: UnifiedContentFilterParams = {},
): Promise<UnifiedContentListResponse> {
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
  if (params.project_id && params.project_id !== "all") {
    qs.set("project_id", params.project_id);
  }
  if (params.sort_by) qs.set("sort_by", params.sort_by);
  if (params.search && params.search.trim()) {
    qs.set("search", params.search.trim());
  }
  if (params.page !== undefined) qs.set("page", String(params.page));
  if (params.page_size !== undefined) qs.set("page_size", String(params.page_size));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return apiGet<UnifiedContentListResponse>(`/content/unified${suffix}`);
}

export function moveContentOrder(payload: {
  kind: "item" | "source";
  id: number;
  direction: "up" | "down" | "top" | "bottom";
  project_id?: string | null;
}): Promise<ContentBulkActionResponse> {
  return apiPost<ContentBulkActionResponse>("/content/move-order", payload);
}

// --- Content Items ---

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
  if (params.project_id && params.project_id !== "all") {
    qs.set("project_id", params.project_id);
  }
  if (params.sort_by) qs.set("sort_by", params.sort_by);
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
  options: boolean | ContentDeleteOptions = false,
): Promise<ContentBulkActionResponse> {
  const baseUrl = await getBackendBaseUrl();
  const opts: ContentDeleteOptions =
    typeof options === "boolean" ? { deleteVideoFile: options } : options;
  const qs = new URLSearchParams();
  if (opts.deleteVideoFile) qs.set("delete_video_file", "true");
  if (opts.deleteOriginalFile) qs.set("delete_original_file", "true");
  if (opts.cleanupEmptySource) qs.set("cleanup_empty_source", "true");
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  const resp = await fetch(`${baseUrl}/api/v1/content/${itemId}${suffix}`, {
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
  opts?: { deleteOriginalFiles?: boolean; cleanupEmptySources?: boolean },
): Promise<ContentBulkActionResponse> {
  return apiPost<ContentBulkActionResponse>("/content/bulk-delete", {
    ids,
    delete_video_files: deleteVideoFiles,
    delete_original_files: opts?.deleteOriginalFiles ?? false,
    cleanup_empty_sources: opts?.cleanupEmptySources ?? false,
  });
}

export function bulkDeleteContentMixed(payload: {
  item_ids: number[];
  source_ids: number[];
  delete_video_files: boolean;
  delete_original_files?: boolean;
  cleanup_empty_sources?: boolean;
}): Promise<ContentBulkActionResponse> {
  return apiPost<ContentBulkActionResponse>("/content/bulk-delete-mixed", payload);
}

export function bulkAssignContentProject(payload: {
  item_ids: number[];
  source_ids: number[];
  project_id: number | null;
}): Promise<ContentBulkActionResponse> {
  return apiPost<ContentBulkActionResponse>("/content/bulk-assign-project", payload);
}

export function reorderContentEntries(
  entries: Array<{ kind: "item" | "source"; id: number }>,
): Promise<ContentBulkActionResponse> {
  return apiPost<ContentBulkActionResponse>("/content/reorder", { entries });
}

// --- Excel & Folder Bundle Export ---

export async function downloadContentExcel(payload: ContentExportPayload): Promise<void> {
  const baseUrl = await getBackendBaseUrl();
  const resp = await fetch(`${baseUrl}/api/v1/content/export-excel`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!resp.ok) {
    const raw = await resp.text().catch(() => "");
    throw new Error(raw || `Lỗi xuất Excel (${resp.status})`);
  }
  const blob = await resp.blob();
  const cd = resp.headers.get("Content-Disposition") || "";
  const match = cd.match(/filename="([^"]+)"/i);
  const filename = match?.[1] || payload.filename || "content_export.xlsx";
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

export function exportContentBundle(
  payload: ContentBundleExportPayload,
): Promise<ContentBundleExportResponse> {
  return apiPost<ContentBundleExportResponse>("/content/export-bundle", payload);
}

// --- Content Sources ---

export function fetchContentSources(params?: {
  status?: ContentSourceStatus | "all";
  project_id?: string;
  sort_by?: ContentSortBy;
  search?: string;
}): Promise<ContentSourceListResponse> {
  const qs = new URLSearchParams();
  if (params?.status && params.status !== "all") qs.set("status", params.status);
  if (params?.project_id && params.project_id !== "all") {
    qs.set("project_id", params.project_id);
  }
  if (params?.sort_by) qs.set("sort_by", params.sort_by);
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
  opts?: {
    deleteChildren?: boolean;
    deleteSampleFile?: boolean;
    deleteChildrenFiles?: boolean;
  },
): Promise<ContentBulkActionResponse> {
  const baseUrl = await getBackendBaseUrl();
  const qs = new URLSearchParams();
  if (opts?.deleteChildren) qs.set("delete_children", "true");
  if (opts?.deleteSampleFile) qs.set("delete_sample_file", "true");
  if (opts?.deleteChildrenFiles) qs.set("delete_children_files", "true");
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

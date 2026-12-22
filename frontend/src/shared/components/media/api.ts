import { apiDelete, apiGet, apiPatch, apiPost } from "../../api/client";
import type {
  DownloadCreatePayload,
  DownloadJob,
  MediaFolder,
  MediaSettings,
  MediaSettingsUpdate,
  VideoDeleteResponse,
  VideoFileItem,
  VideoListResponse,
} from "./types";

export function fetchMediaSettings(): Promise<MediaSettings> {
  return apiGet<MediaSettings>("/media/settings");
}

export function updateMediaSettings(payload: MediaSettingsUpdate): Promise<MediaSettings> {
  return apiPatch<MediaSettings>("/media/settings", payload);
}

export function fetchMediaFolders(): Promise<MediaFolder[]> {
  return apiGet<MediaFolder[]>("/media/folders");
}

export function createMediaFolder(
  name: string,
  dirPath: string,
  options?: { reuseExisting?: boolean },
): Promise<MediaFolder> {
  return apiPost<MediaFolder>("/media/folders", {
    name,
    dir_path: dirPath,
    reuse_existing: Boolean(options?.reuseExisting),
  });
}

export function deleteMediaFolder(folderId: number): Promise<void> {
  return apiDelete(`/media/folders/${folderId}`);
}

export function fetchVideos(params: {
  folderId?: number | null;
  folderSlug?: string | null;
  dirPath?: string | null;
  search?: string;
  sortBy?: "newest" | "name" | "size" | "duration";
  includeSubfolders?: boolean;
}): Promise<VideoListResponse> {
  const q = new URLSearchParams();
  if (params.folderId !== undefined && params.folderId !== null) {
    q.set("folder_id", String(params.folderId));
  } else if (params.folderSlug) {
    q.set("folder_slug", params.folderSlug);
  } else if (params.dirPath) {
    q.set("dir_path", params.dirPath);
  }
  if (params.search?.trim()) q.set("search", params.search.trim());
  if (params.sortBy) q.set("sort_by", params.sortBy);
  if (params.includeSubfolders) q.set("include_subfolders", "true");
  const qs = q.toString();
  return apiGet<VideoListResponse>(`/media/videos${qs ? `?${qs}` : ""}`);
}

export function renameVideo(path: string, newName: string): Promise<VideoFileItem> {
  return apiPatch<VideoFileItem>("/media/videos/rename", { path, new_name: newName });
}

export function deleteVideos(paths: string[]): Promise<VideoDeleteResponse> {
  return apiPost<VideoDeleteResponse>("/media/videos/delete", { paths });
}

export function startVideoDownload(payload: DownloadCreatePayload): Promise<DownloadJob> {
  return apiPost<DownloadJob>("/media/downloads", payload);
}

export function fetchDownloadJobs(limit = 20): Promise<DownloadJob[]> {
  return apiGet<DownloadJob[]>(`/media/downloads?limit=${limit}`);
}

export function fetchDownloadJob(jobId: number): Promise<DownloadJob> {
  return apiGet<DownloadJob>(`/media/downloads/${jobId}`);
}

export function formatFileSize(bytes: number): string {
  if (bytes >= 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  if (bytes >= 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${bytes} B`;
}

export function formatDuration(seconds: number | null): string {
  if (seconds === null || Number.isNaN(seconds)) return "--:--";
  const total = Math.max(0, Math.round(seconds));
  const m = Math.floor(total / 60);
  const s = total % 60;
  return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}

import type { VideoFileItem } from "../../shared/components/media";

export type ContentOriginMode = "option1_batch" | "option2_auto" | "type2_caption_only" | "manual";
export type ContentStatus = "ready" | "queued" | "used" | "archived";
export type ContentSourceStatus = "waiting_video" | "ready" | "used" | "archived";
export type ContentProjectStatus = "active" | "archived";
export type ContentSortBy = "order_asc" | "newest" | "oldest" | "title_asc" | "title_desc";

export interface ContentProject {
  id: number;
  name: string;
  description: string | null;
  color: string;
  status: ContentProjectStatus;
  item_count: number;
  waiting_source_count: number;
  total_count: number;
  created_at: string;
  updated_at: string;
}

export interface ContentProjectCreatePayload {
  name: string;
  description?: string | null;
  color?: string;
}

export interface ContentProjectUpdatePayload {
  name?: string;
  description?: string | null;
  color?: string;
  status?: ContentProjectStatus;
}

export interface ContentBundleExportResponse {
  target_dir: string;
  excel_path: string;
  total_rows: number;
  exported_videos_count: number;
  skipped_no_video_count: number;
  missing_files: string[];
  message: string;
}

export interface ContentExportPayload {
  item_ids?: number[] | null;
  source_ids?: number[] | null;
  status?: string | null;
  origin_mode?: string | null;
  preset_name?: string | null;
  batch_id?: string | null;
  project_id?: string | null;
  search?: string | null;
  sort_by?: ContentSortBy;
  include_waiting_sources?: boolean;
  filename?: string | null;
}

export interface ContentBundleExportPayload extends ContentExportPayload {
  target_dir: string;
  prefix_sequence?: boolean;
  excel_filename?: string | null;
}

export interface ContentItem {
  id: number;
  project_id?: number | null;
  project_name?: string | null;
  project_color?: string | null;
  sort_order?: number;
  source_id: number | null;
  owner_page_id: number | null;
  owner_page_name: string | null;
  title: string;
  video_path: string;
  original_video_path: string | null;
  caption: string;
  first_chapter_url: string;
  source_reels_url: string | null;
  source_story_url: string | null;
  total_chapters: number | null;
  cover_image_url: string | null;
  preset_id: number | null;
  preset_name: string | null;
  batch_id: string | null;
  origin_mode: ContentOriginMode;
  status: ContentStatus;
  active_campaign_id?: number | null;
  active_campaign_name?: string | null;
  posted_count: number;
  last_posted_at: string | null;
  created_at: string;
  updated_at: string;

  video_exists: boolean;
  video_filename: string;
  video_stem: string;
  video_extension: string;
  video_size_bytes: number;
  video_duration_seconds: number | null;
  video_width: number | null;
  video_height: number | null;
  video_aspect_ratio: string | null;
  video_fps: number | null;
  video_codec: string | null;
  video_modified_at: string | null;
  thumbnail_url: string | null;
  stream_url: string | null;

  original_video_exists: boolean;
  original_video_filename: string;
  original_video_size_bytes: number;
  original_video_duration_seconds: number | null;
  original_video_width: number | null;
  original_video_height: number | null;
  original_thumbnail_url: string | null;
  original_stream_url: string | null;
}

export type UnifiedContentStatusFilter = ContentStatus | "waiting_video" | "all";

export type UnifiedContentEntry =
  | {
      kind: "item";
      key: string;
      createdAt: string;
      sortOrder: number;
      title: string;
      item: ContentItem;
    }
  | {
      kind: "waiting_source";
      key: string;
      createdAt: string;
      sortOrder: number;
      title: string;
      source: ContentSource;
    };

export interface ContentListSummary {
  total: number;
  ready_count: number;
  queued_count?: number;
  used_count: number;
  archived_count: number;
  option1_count: number;
  option2_count: number;
  type2_count: number;
  manual_count: number;
  waiting_sources_count: number;
}

export interface ContentListResponse {
  summary: ContentListSummary;
  presets: string[];
  batches: string[];
  total_filtered: number;
  limit: number;
  offset: number;
  has_more: boolean;
  items: ContentItem[];
}

export interface UnifiedContentSummary {
  total: number;
  ready_count: number;
  queued_count: number;
  waiting_count: number;
  used_count: number;
  archived_count: number;
  option1_count: number;
  option2_count: number;
  type2_count: number;
  manual_count: number;
}

export interface UnifiedContentEntryOut {
  kind: "item" | "waiting_source";
  key: string;
  sort_order: number;
  created_at: string;
  item: ContentItem | null;
  source: ContentSource | null;
}

export interface UnifiedContentListResponse {
  summary: UnifiedContentSummary;
  presets: string[];
  batches: string[];
  total_filtered: number;
  page: number;
  page_size: number;
  total_pages: number;
  has_more: boolean;
  entries: UnifiedContentEntryOut[];
}

export interface UnifiedContentFilterParams {
  status?: UnifiedContentStatusFilter | string;
  origin_mode?: ContentOriginMode | "all";
  preset_name?: string;
  batch_id?: string;
  project_id?: string;
  sort_by?: ContentSortBy;
  search?: string;
  page?: number;
  page_size?: number;
}

export interface ContentDeleteOptions {
  deleteVideoFile?: boolean;
  deleteOriginalFile?: boolean;
  cleanupEmptySource?: boolean;
}

export interface ContentFilterParams {
  status?: ContentStatus | "all" | string;
  origin_mode?: ContentOriginMode | "all";
  preset_name?: string;
  batch_id?: string;
  source_id?: number;
  owner_page_id?: number;
  project_id?: string;
  sort_by?: ContentSortBy;
  unassigned_only?: boolean;
  search?: string;
  limit?: number;
  offset?: number;
}

export interface ContentCreatePayload {
  project_id?: number | null;
  sort_order?: number | null;
  source_id?: number | null;
  owner_page_id?: number | null;
  title?: string;
  video_path: string;
  original_video_path?: string | null;
  caption?: string;
  first_chapter_url?: string;
  source_reels_url?: string | null;
  source_story_url?: string | null;
  total_chapters?: number | null;
  cover_image_url?: string | null;
  preset_id?: number | null;
  preset_name?: string | null;
  batch_id?: string | null;
  origin_mode?: ContentOriginMode;
  status?: ContentStatus;
}

export interface ContentUpdatePayload {
  project_id?: number | null;
  clear_project?: boolean;
  sort_order?: number | null;
  title?: string;
  video_path?: string;
  original_video_path?: string | null;
  caption?: string;
  first_chapter_url?: string;
  source_reels_url?: string | null;
  source_story_url?: string | null;
  total_chapters?: number | null;
  cover_image_url?: string | null;
  preset_name?: string | null;
  status?: ContentStatus;
}

export interface ContentBulkActionResponse {
  affected_count: number;
  deleted_files_count: number;
  deleted_sources_count?: number;
  deleted_thumbs_count?: number;
  skipped_locked_count?: number;
  failed_files: string[];
}

// --- Content Sources ---

export interface ContentSource {
  id: number;
  project_id?: number | null;
  project_name?: string | null;
  project_color?: string | null;
  sort_order?: number;
  title: string;
  caption: string;
  first_chapter_url: string;
  source_reels_url: string | null;
  source_story_url: string | null;
  total_chapters: number | null;
  cover_image_url: string | null;
  sample_video_path: string | null;
  origin_mode: ContentOriginMode;
  status: ContentSourceStatus;
  created_at: string;
  updated_at: string;

  sample_video_exists: boolean;
  sample_video_filename: string;
  sample_video_size_bytes: number;
  sample_video_duration_seconds: number | null;
  sample_video_width: number | null;
  sample_video_height: number | null;
  sample_thumbnail_url: string | null;
  sample_stream_url: string | null;

  video_count: number;
  ready_video_count: number;
  used_video_count: number;
  items: ContentItem[];
}

export interface ContentSourceListSummary {
  total: number;
  waiting_video_count: number;
  ready_count: number;
  used_count: number;
  archived_count: number;
}

export interface ContentSourceListResponse {
  summary: ContentSourceListSummary;
  total_filtered?: number;
  limit?: number;
  offset?: number;
  has_more?: boolean;
  sources: ContentSource[];
}

export interface ContentSourceCreatePayload {
  project_id?: number | null;
  sort_order?: number | null;
  title?: string;
  caption?: string;
  first_chapter_url?: string;
  source_reels_url?: string | null;
  source_story_url?: string | null;
  total_chapters?: number | null;
  cover_image_url?: string | null;
  sample_video_path?: string | null;
  origin_mode?: ContentOriginMode;
  status?: ContentSourceStatus;
}

export interface ContentSourceUpdatePayload {
  project_id?: number | null;
  clear_project?: boolean;
  sort_order?: number | null;
  title?: string;
  caption?: string;
  first_chapter_url?: string;
  source_reels_url?: string | null;
  source_story_url?: string | null;
  total_chapters?: number | null;
  cover_image_url?: string | null;
  sample_video_path?: string | null;
  status?: ContentSourceStatus;
  sync_children_caption?: boolean;
}

export interface ContentSourceAttachResponse {
  source: ContentSource;
  created_items: ContentItem[];
  message: string;
}

export function contentItemToVideoFile(item: ContentItem): VideoFileItem | null {
  if (!item.video_exists || !item.stream_url || !item.thumbnail_url) {
    return null;
  }
  return {
    name: item.title || item.video_filename,
    stem: item.video_stem || item.title,
    extension: item.video_extension || "mp4",
    path: item.video_path,
    size_bytes: item.video_size_bytes,
    duration_seconds: item.video_duration_seconds,
    width: item.video_width,
    height: item.video_height,
    aspect_ratio: item.video_aspect_ratio,
    fps: item.video_fps,
    codec: item.video_codec,
    modified_at: item.video_modified_at || item.updated_at,
    thumbnail_url: item.thumbnail_url,
    stream_url: item.stream_url,
  };
}

export function contentSourceSampleToVideoFile(source: ContentSource): VideoFileItem | null {
  if (!source.sample_video_exists || !source.sample_stream_url || !source.sample_thumbnail_url) {
    return null;
  }
  return {
    name: `[Video mẫu] ${source.title || source.sample_video_filename}`,
    stem: source.title || source.sample_video_filename,
    extension: "mp4",
    path: source.sample_video_path || "",
    size_bytes: source.sample_video_size_bytes,
    duration_seconds: source.sample_video_duration_seconds,
    width: source.sample_video_width,
    height: source.sample_video_height,
    aspect_ratio:
      source.sample_video_width && source.sample_video_height
        ? `${source.sample_video_width}x${source.sample_video_height}`
        : null,
    fps: null,
    codec: null,
    modified_at: source.updated_at,
    thumbnail_url: source.sample_thumbnail_url,
    stream_url: source.sample_stream_url,
  };
}

export function contentItemOriginalToVideoFile(item: ContentItem): VideoFileItem | null {
  if (!item.original_video_exists || !item.original_stream_url || !item.original_thumbnail_url) {
    return null;
  }
  return {
    name: `[Video gốc] ${item.original_video_filename || item.title}`,
    stem: item.original_video_filename || item.title,
    extension: "mp4",
    path: item.original_video_path || "",
    size_bytes: item.original_video_size_bytes,
    duration_seconds: item.original_video_duration_seconds,
    width: item.original_video_width,
    height: item.original_video_height,
    aspect_ratio:
      item.original_video_width && item.original_video_height
        ? `${item.original_video_width}x${item.original_video_height}`
        : null,
    fps: null,
    codec: null,
    modified_at: item.updated_at,
    thumbnail_url: item.original_thumbnail_url,
    stream_url: item.original_stream_url,
  };
}

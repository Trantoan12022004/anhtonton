import type { VideoFileItem } from "../../shared/components/media";

export type ContentOriginMode = "option1_batch" | "option2_auto" | "type2_caption_only" | "manual";
export type ContentStatus = "ready" | "used" | "archived";
export type ContentSourceStatus = "waiting_video" | "ready" | "used" | "archived";

export interface ContentItem {
  id: number;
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
      item: ContentItem;
    }
  | {
      kind: "waiting_source";
      key: string;
      createdAt: string;
      source: ContentSource;
    };

export interface ContentListSummary {
  total: number;
  ready_count: number;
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
  items: ContentItem[];
}

export interface ContentFilterParams {
  status?: ContentStatus | "all";
  origin_mode?: ContentOriginMode | "all";
  preset_name?: string;
  batch_id?: string;
  source_id?: number;
  owner_page_id?: number;
  unassigned_only?: boolean;
  search?: string;
  limit?: number;
  offset?: number;
}

export interface ContentCreatePayload {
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
  failed_files: string[];
}

// --- Content Sources ---

export interface ContentSource {
  id: number;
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
  sources: ContentSource[];
}

export interface ContentSourceCreatePayload {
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

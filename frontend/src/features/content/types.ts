import type { VideoFileItem } from "../../shared/components/media";

export type ContentOriginMode = "option1_batch" | "option2_auto" | "manual";
export type ContentStatus = "ready" | "used" | "archived";

export interface ContentItem {
  id: number;
  title: string;
  video_path: string;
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
}

export interface ContentListSummary {
  total: number;
  ready_count: number;
  used_count: number;
  archived_count: number;
  option1_count: number;
  option2_count: number;
  manual_count: number;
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
  search?: string;
  limit?: number;
  offset?: number;
}

export interface ContentCreatePayload {
  title?: string;
  video_path: string;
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

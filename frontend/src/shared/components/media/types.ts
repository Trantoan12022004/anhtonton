export type NamingMode = "continue" | "batch_folder" | "overwrite";

export interface MediaSettings {
  reels_download_dir: string;
  default_naming_mode: NamingMode;
  max_concurrent_downloads: number;
  updated_at: string;
}

export interface MediaSettingsUpdate {
  reels_download_dir?: string;
  default_naming_mode?: NamingMode;
  max_concurrent_downloads?: number;
}

export interface MediaFolder {
  id: number;
  slug: string | null;
  name: string;
  dir_path: string;
  exists: boolean;
  is_system: boolean;
  video_count: number;
  total_size_bytes: number;
  created_at: string;
  updated_at: string;
}

export interface VideoFileItem {
  name: string;
  stem: string;
  extension: string;
  path: string;
  size_bytes: number;
  duration_seconds: number | null;
  width: number | null;
  height: number | null;
  aspect_ratio: string | null;
  fps: number | null;
  codec: string | null;
  modified_at: string;
  thumbnail_url: string;
  stream_url: string;
}

export interface VideoListResponse {
  folder_id: number | null;
  folder_name: string;
  dir_path: string;
  total_count: number;
  total_size_bytes: number;
  videos: VideoFileItem[];
}

export interface VideoDeleteResponse {
  deleted_count: number;
  failed_paths: string[];
  message: string;
}

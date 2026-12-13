export interface DatabaseStatus {
  connected: boolean;
  engine: string;
  journal_mode: string | null;
  error: string | null;
}

export interface FfmpegStatus {
  available: boolean;
  binary: string;
  version: string | null;
  error: string | null;
}

export interface ModuleSummary {
  id: string;
  name: string;
  status: "active" | "planned" | string;
  description: string;
}

export interface HealthResponse {
  status: string;
  app_name: string;
  app_version: string;
  environment: string;
  python_version: string;
  os: string;
  media_dir: string;
  max_concurrent_video_jobs: number;
  database: DatabaseStatus;
  ffmpeg: FfmpegStatus;
  modules: ModuleSummary[];
}

export interface HardwareProfile {
  cpu_cores: number;
  ram_total_gb: number;
  gpu_name: string | null;
  gpu_vram_gb: number | null;
  nvenc_available: boolean;
  recommended_concurrent_jobs: number;
  max_allowed_concurrent_jobs: number;
  recommendation_reason: string;
}

export interface StorageUsage {
  media_dir: string;
  default_media_dir: string;
  is_custom_media_dir: boolean;
  configured_custom_media_dir: string | null;
  custom_media_dir_unavailable: boolean;
  logs_dir: string;
  disk_total_gb: number;
  disk_free_gb: number;
  disk_used_percent: number;
  media_size_bytes: number;
  cache_size_bytes: number;
}

export interface SystemSettings {
  app_name: string;
  app_version: string;
  engine_ready: boolean;
  max_concurrent_video_jobs: number;
  use_nvenc: boolean;
  whisper_model_default: "base.en" | "small.en" | string;
  hardware: HardwareProfile;
  storage: StorageUsage;
}

export interface SystemSettingsUpdatePayload {
  max_concurrent_video_jobs?: number;
  use_nvenc?: boolean;
  whisper_model_default?: "base.en" | "small.en";
}

export interface ClearCacheResponse {
  freed_bytes: number;
  removed_files: number;
  message: string;
}

export interface StorageLocationUpdatePayload {
  target_dir?: string | null;
  reset_to_default?: boolean;
  move_existing?: boolean;
}

export interface StorageLocationUpdateResponse {
  previous_media_dir: string;
  media_dir: string;
  is_custom: boolean;
  moved_files: number;
  moved_bytes: number;
  skipped_locked_files: number;
  updated_db_records: number;
  message: string;
  settings: SystemSettings;
}

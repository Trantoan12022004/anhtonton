export interface StudioSettings {
  capcut_cache_dir: string;
  capcut_cache_exists: boolean;
  realesrgan_bin_path: string | null;
  realesrgan_available: boolean;
  whisper_available: boolean;
  rembg_available: boolean;
  nvenc_available: boolean;
  whisper_model_default: string;
  use_nvenc: boolean;
  max_concurrent_video_jobs: number;
  updated_at: string;
}

export interface ColorFilterItem {
  id: number;
  name: string;
  slug: string;
  source_type: "capcut_cache" | "custom" | "builtin" | string;
  capcut_effect_id: string | null;
  category: string | null;
  is_vip_tag: boolean;
  lut_cube_path: string;
  lut_size: number;
  cover_url: string | null;
  created_at: string;
  updated_at: string;
}

export interface CapcutScanResult {
  capcut_cache_dir: string;
  scanned_effect_dirs: number;
  matched_capcut_filters: number;
  imported_new: number;
  updated_existing: number;
  skipped_non_lut: number;
  message: string;
  filters: ColorFilterItem[];
}

export interface IconAssetItem {
  id: number;
  name: string;
  file_path: string;
  width: number;
  height: number;
  has_removed_bg: boolean;
  image_url: string;
  created_at: string;
}

export interface OutroAssetItem {
  id: number;
  name: string;
  file_path: string;
  duration_seconds: number | null;
  width: number | null;
  height: number | null;
  size_bytes: number;
  thumbnail_url: string;
  stream_url: string;
  created_at: string;
}

export interface SubtitleConfig {
  pos_y_percent: number;
  font_size: number;
  font_name: string;
  text_color: string;
  highlight_color: string;
  outline_color: string;
  outline_width: number;
  bg_color: string;
  bg_opacity: number;
  highlight_active_word: boolean;
  max_words_per_line: number;
}

export type ImageFitMode = "contain" | "cover" | "stretch";
export type OverlayImageSource = "icon" | "video_frame" | "story_cover";

export interface CanvasOverlayItem {
  id: string;
  kind: "text" | "icon";
  x_percent: number;
  y_percent: number;
  opacity: number;
  z_index: number;
  text?: string | null;
  font_size: number;
  font_name: string;
  bold: boolean;
  italic?: boolean;
  uppercase?: boolean;
  shadow_enabled?: boolean;
  line_height?: number;
  text_color: string;
  bg_color?: string | null;
  bg_opacity: number;
  border_radius: number;
  padding_x: number;
  padding_y: number;
  stroke_color?: string | null;
  stroke_width: number;
  max_width_percent: number;
  fixed_width?: boolean;
  icon_id?: number | null;
  image_source?: OverlayImageSource;
  frame_time_percent?: number;
  fit_mode?: ImageFitMode;
  crop_x_percent?: number;
  crop_y_percent?: number;
  width_percent: number;
  height_percent?: number | null;
  start_seconds?: number | null;
  end_seconds?: number | null;
}

export type EnhanceMode = "none" | "hd_fast" | "ai_realesrgan";
export type BackgroundMode = "blur" | "black";
export type WhisperModel = "base.en" | "small.en";
export type TargetFps = "auto" | "24" | "30" | "60";
export type OutputResolution = "source" | "1080x1920" | "720x1280";
export type MotionZoomMode = "none" | "zoom_in" | "zoom_out";

export interface VideoEditExportConfig {
  target_fps: TargetFps;
  output_resolution: OutputResolution;
  quality_cq_crf: number;
  strip_metadata: boolean;
  horizontal_flip: boolean;
  brightness: number;
  contrast: number;
  saturation: number;
  vignette_strength: number;
  motion_zoom_mode: MotionZoomMode;
  motion_zoom_percent: number;
  trim_start_seconds: number;
  trim_end_seconds: number;
  fade_in_seconds: number;
  fade_out_seconds: number;
  audio_volume_percent: number;
  audio_normalize_loudness: boolean;
  audio_voice_clarity: boolean;
}

export interface StudioPresetItem {
  id: number;
  name: string;
  description: string | null;
  filter_id: number | null;
  filter_name: string | null;
  filter_intensity: number;
  outro_id: number | null;
  outro_name: string | null;
  zoom_percent: number;
  offset_x_percent: number;
  offset_y_percent: number;
  background_mode: BackgroundMode;
  speed: number;
  enhance_mode: EnhanceMode;
  enhance_strength: number;
  subtitle_enabled: boolean;
  subtitle_model: WhisperModel;
  subtitle_config: SubtitleConfig;
  overlays: CanvasOverlayItem[];
  export_config?: VideoEditExportConfig;
  preview_video_path: string | null;
  preview_thumbnail_url: string | null;
  preview_stream_url: string | null;
  preview_duration_seconds: number | null;
  preview_size_bytes: number;
  created_at: string;
  updated_at: string;
}

export interface StudioPresetPayload {
  name: string;
  description?: string | null;
  filter_id?: number | null;
  clear_filter?: boolean;
  filter_intensity: number;
  outro_id?: number | null;
  clear_outro?: boolean;
  zoom_percent: number;
  offset_x_percent: number;
  offset_y_percent: number;
  background_mode: BackgroundMode;
  speed: number;
  enhance_mode: EnhanceMode;
  enhance_strength: number;
  subtitle_enabled: boolean;
  subtitle_model: WhisperModel;
  subtitle_config: SubtitleConfig;
  overlays: CanvasOverlayItem[];
  export_config: VideoEditExportConfig;
}

export interface PresetTestRenderResult {
  preset_id: number;
  preset_name: string;
  output_path: string;
  filename: string;
  duration_seconds: number | null;
  width: number | null;
  height: number | null;
  size_bytes: number;
  thumbnail_url: string;
  stream_url: string;
  subtitle_segments_count: number;
  encoder_used: string;
  message: string;
}

export interface RealesrganInstallResult {
  installed: boolean;
  bin_path: string | null;
  message: string;
}

export interface TestRenderJobStatus {
  job_id: string;
  preset_id: number;
  status: "running" | "done" | "failed";
  progress_percent: number;
  progress_message: string;
  error_message: string | null;
  result: PresetTestRenderResult | null;
}

export interface BatchRenderItem {
  id: number;
  job_id: number;
  source_video_path: string;
  source_video_name: string;
  preset_id: number | null;
  preset_name: string;
  status: "pending" | "running" | "completed" | "failed" | "cancelled";
  progress_percent: number;
  progress_message: string;
  output_video_path: string | null;
  output_filename: string | null;
  content_item_id: number | null;
  encoder_used: string | null;
  error_message: string | null;
  duration_seconds: number | null;
  width: number | null;
  height: number | null;
  size_bytes: number;
  thumbnail_url: string | null;
  stream_url: string | null;
  created_at: string;
  updated_at: string;
}

export interface BatchRenderJob {
  id: number;
  batch_slug: string;
  status: "queued" | "running" | "completed" | "partial" | "failed" | "cancelled";
  total_items: number;
  completed_items: number;
  failed_items: number;
  overall_progress_percent: number;
  output_dir: string;
  max_concurrency: number;
  project_id?: number | null;
  started_at: string | null;
  finished_at: string | null;
  created_at: string;
  updated_at: string;
  items: BatchRenderItem[];
}

export type AutoItemStatus =
  | "pending"
  | "paused"
  | "downloading"
  | "download_failed"
  | "waiting_story_url"
  | "scraping_story"
  | "waiting_chapter_url"
  | "rendering"
  | "ripping_prompt"
  | "waiting_ai_prompt"
  | "generating_ai_video"
  | "completed"
  | "failed"
  | "cancelled";

export type DopieMuse2Resolution =
  | "720p"
  | "1080p"
  | "1080p-upscale"
  | "2k"
  | "2k-upscale"
  | "2k-sv58-upscale"
  | "4k"
  | "4k-upscale"
  | "4k-sv58-upscale"
  | string;

export type DopieAspectRatio = "9:16" | "16:9" | "1:1" | "3:4" | "4:3" | "21:9";

export interface DopieMuse2Config {
  model: string;
  server_id: string;
  resolution: DopieMuse2Resolution;
  aspect_ratio: DopieAspectRatio;
  duration: number;
  videos_per_prompt: number;
  ripper_mode: "1_part";
  show_ripper_window: boolean;
}

export interface AiVideoSettings {
  has_dopie_api_key: boolean;
  dopie_api_key_masked: string | null;
  dopie_base_url: string;
  dopie_default_model: string;
  dopie_default_server_id: string;
  dopie_default_resolution: DopieMuse2Resolution;
  dopie_default_aspect_ratio: DopieAspectRatio;
  dopie_default_duration: number;
  dopie_default_videos_per_prompt: number;
  ttd_ripper_url: string;
}

export interface AiVideoSettingsUpdate {
  dopie_api_key?: string | null;
  clear_dopie_api_key?: boolean;
  dopie_base_url?: string | null;
  dopie_default_model?: string | null;
  dopie_default_server_id?: string | null;
  dopie_default_resolution?: DopieMuse2Resolution | null;
  dopie_default_aspect_ratio?: DopieAspectRatio | null;
  dopie_default_duration?: number | null;
  dopie_default_videos_per_prompt?: number | null;
  ttd_ripper_url?: string | null;
}

export interface DopieServerStatusItem {
  model_id: string;
  server_id: string;
  server_name: string;
  display_name: string;
  status: string;
  enabled: boolean;
  maintenance: boolean;
  min_price: number | null;
  default_price: number | null;
  price_10s: number | null;
  max_price: number | null;
  currency: string;
  supports_duration: boolean;
  duration_is_continuous: boolean;
  duration_min: number | null;
  duration_max: number | null;
  duration_options: number[];
  duration_summary: string;
  supported_resolutions: string[];
  supported_aspect_ratios: string[];
  max_prompt_length: number;
  is_recommended: boolean;
  queue_processing: number;
  queue_waiting: number;
  eta_seconds: number | null;
}

export interface DopieStatus {
  configured: boolean;
  connected: boolean;
  balance: number | null;
  currency: string;
  discount_percent: number;
  concurrency: number;
  recommended_model_id: string | null;
  recommended_server_id: string | null;
  healthy_servers_count: number;
  total_servers_count: number;
  servers: DopieServerStatusItem[];
  message: string;
}

export interface DopieEstimate {
  model: string;
  server_id: string | null;
  server_name: string | null;
  cost_per_video: number;
  original_cost_per_video: number;
  discount_percent: number;
  currency: string;
  total_videos: number;
  total_estimated_cost: number;
  balance: number | null;
  sufficient_balance: boolean | null;
  message: string;
}

export interface TtdSessionStatus {
  bridge_connected: boolean;
  logged_in: boolean;
  cookie_count: number;
  ripper_url: string;
  message: string;
}

export interface AutoAiGenerationVariant {
  variant_index: number;
  idempotency_key: string;
  generation_id: string | null;
  generation_code: string | null;
  server_id: string | null;
  status:
    | "pending"
    | "queued"
    | "processing"
    | "downloading"
    | "completed"
    | "failed"
    | "cancelled";
  progress: number;
  cost: number | null;
  currency: string;
  refunded: boolean;
  remote_video_url: string | null;
  output_video_path: string | null;
  output_filename: string | null;
  content_item_id: number | null;
  thumbnail_url: string | null;
  stream_url: string | null;
  error_message: string | null;
}

export type AutoJobStatus =
  | "queued"
  | "running"
  | "pausing"
  | "paused"
  | "waiting_input"
  | "completed"
  | "partial"
  | "failed"
  | "cancelled";

export interface AutoRenderedOutput {
  preset_id: number | null;
  preset_name: string;
  status: "completed" | "failed";
  output_video_path: string | null;
  output_filename: string | null;
  content_item_id: number | null;
  encoder_used: string | null;
  error_message: string | null;
  thumbnail_url: string | null;
  stream_url: string | null;
}

export interface AutoPipelineItem {
  id: number;
  job_id: number;
  index_number: number;
  reels_url: string;
  status: AutoItemStatus;
  checkpoint_stage?: string;
  content_source_id?: number | null;
  progress_percent: number;
  progress_message: string;
  error_message: string | null;

  downloaded_video_path: string | null;
  downloaded_filename: string | null;
  downloaded_thumbnail_url: string | null;
  downloaded_stream_url: string | null;
  reels_title: string | null;
  reels_caption: string | null;

  extracted_story_url: string | null;
  story_url: string | null;

  scraped_story_id: number | null;
  story_title: string | null;
  first_chapter_url: string | null;
  total_chapters: number | null;
  cover_image_url: string | null;

  final_caption: string | null;
  rendered_outputs: AutoRenderedOutput[];
  ai_prompt?: string | null;
  ai_prompt_source?: string | null;
  ai_generations?: AutoAiGenerationVariant[];
  created_at: string;
  updated_at: string;
}

export interface AutoPipelineJob {
  id: number;
  batch_slug: string;
  status: AutoJobStatus;
  preset_ids: number[];
  preset_names: string[];
  pause_before_scrape: boolean;
  append_link_to_caption?: boolean;
  translate_to_en?: boolean | null;
  max_chapters?: number | null;
  project_id?: number | null;
  project_name?: string | null;
  ai_video_enabled?: boolean;
  ai_pause_before_generate?: boolean;
  ai_video_config?: DopieMuse2Config | null;
  total_items: number;
  completed_items: number;
  waiting_items: number;
  paused_items?: number;
  failed_items: number;
  cancelled_items?: number;
  max_concurrency: number;
  overall_progress_percent: number;
  output_dir: string;
  excel_export_path?: string | null;
  paused_at?: string | null;
  started_at: string | null;
  finished_at: string | null;
  created_at: string;
  updated_at: string;
  items: AutoPipelineItem[];
}

export interface ActiveStudioJob {
  active: boolean;
  job_type: "auto" | "batch" | null;
  job_id: number | null;
  batch_slug: string | null;
  status: string | null;
  label: string | null;
  active_auto_jobs_count?: number;
  max_concurrent_auto_jobs?: number;
  can_start_new_auto_job?: boolean;
}

export interface CommentScanResult {
  found: boolean;
  story_url: string | null;
  source: string | null;
  comment_excerpt: string | null;
  fb_logged_in: boolean | null;
  message: string;
  item: AutoPipelineItem;
}

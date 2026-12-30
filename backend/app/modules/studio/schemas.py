from datetime import datetime
from typing import Literal
from pydantic import BaseModel, Field


FilterSourceLiteral = Literal["capcut_cache", "custom", "builtin"]
BackgroundModeLiteral = Literal["blur", "black"]
EnhanceModeLiteral = Literal["none", "hd_fast", "ai_realesrgan"]
WhisperModelLiteral = Literal["base.en", "small.en"]


class StudioSettingsOut(BaseModel):
    capcut_cache_dir: str
    capcut_cache_exists: bool
    realesrgan_bin_path: str | None = None
    realesrgan_available: bool = False
    whisper_available: bool = False
    rembg_available: bool = False
    nvenc_available: bool = False
    whisper_model_default: str = "small.en"
    use_nvenc: bool = True
    max_concurrent_video_jobs: int = 2
    updated_at: datetime


class StudioSettingsUpdate(BaseModel):
    capcut_cache_dir: str | None = None
    realesrgan_bin_path: str | None = None
    whisper_model_default: WhisperModelLiteral | None = None
    use_nvenc: bool | None = None
    max_concurrent_video_jobs: int | None = Field(default=None, ge=1, le=8)


class ColorFilterOut(BaseModel):
    id: int
    name: str
    slug: str
    source_type: str
    capcut_effect_id: str | None = None
    category: str | None = None
    is_vip_tag: bool = False
    lut_cube_path: str
    lut_size: int
    cover_url: str | None = None
    created_at: datetime
    updated_at: datetime


class CapcutScanResultOut(BaseModel):
    capcut_cache_dir: str
    scanned_effect_dirs: int
    matched_capcut_filters: int
    imported_new: int
    updated_existing: int
    skipped_non_lut: int
    message: str
    filters: list[ColorFilterOut] = Field(default_factory=list)


class FilterPreviewRequest(BaseModel):
    video_path: str | None = None
    intensity: float = Field(default=100.0, ge=0.0, le=100.0)


# --- Icon Library ---


class IconAssetOut(BaseModel):
    id: int
    name: str
    file_path: str
    width: int
    height: int
    has_removed_bg: bool
    image_url: str
    created_at: datetime


class OutroAssetOut(BaseModel):
    id: int
    name: str
    file_path: str
    duration_seconds: float | None = None
    width: int | None = None
    height: int | None = None
    size_bytes: int = 0
    thumbnail_url: str
    stream_url: str
    created_at: datetime


class OutroFromPathRequest(BaseModel):
    name: str = Field(default="", max_length=120)
    file_path: str = Field(..., min_length=1)


# --- Subtitle & Canvas Overlays ---


class SubtitleConfigSchema(BaseModel):
    pos_y_percent: float = Field(default=76.0, ge=5.0, le=95.0)
    font_size: int = Field(default=54, ge=18, le=140)
    font_name: str = Field(default="Arial", max_length=80)
    text_color: str = Field(default="#FFFFFF", max_length=16)
    highlight_color: str = Field(default="#FACC15", max_length=16)
    outline_color: str = Field(default="#000000", max_length=16)
    outline_width: int = Field(default=3, ge=0, le=10)
    bg_color: str = Field(default="#000000", max_length=16)
    bg_opacity: float = Field(default=0.45, ge=0.0, le=1.0)
    highlight_active_word: bool = True
    max_words_per_line: int = Field(default=4, ge=2, le=10)


class CanvasOverlayItem(BaseModel):
    id: str = Field(..., min_length=1, max_length=64)
    kind: Literal["text", "icon"]
    x_percent: float = Field(default=50.0, ge=0.0, le=100.0)
    y_percent: float = Field(default=20.0, ge=0.0, le=100.0)
    opacity: float = Field(default=1.0, ge=0.05, le=1.0)
    z_index: int = Field(default=1)

    # Text overlay properties
    text: str | None = None
    font_size: int = Field(default=48, ge=14, le=180)
    font_name: str = Field(default="Arial", max_length=80)
    bold: bool = True
    italic: bool = False
    uppercase: bool = False
    shadow_enabled: bool = False
    line_height: float = Field(default=1.18, ge=0.85, le=2.0)
    text_color: str = Field(default="#FFFFFF", max_length=16)
    bg_color: str | None = Field(default="#000000", max_length=16)
    bg_opacity: float = Field(default=0.65, ge=0.0, le=1.0)
    border_radius: int = Field(default=14, ge=0, le=60)
    padding_x: int = Field(default=24, ge=0, le=80)
    padding_y: int = Field(default=12, ge=0, le=60)
    stroke_color: str | None = Field(default="#000000", max_length=16)
    stroke_width: int = Field(default=2, ge=0, le=28)
    max_width_percent: float = Field(default=86.0, ge=15.0, le=100.0)
    fixed_width: bool = False

    # Image / Banner / Icon overlay properties
    icon_id: int | None = None
    image_source: Literal["icon", "video_frame", "story_cover"] = "icon"
    frame_time_percent: float = Field(default=5.0, ge=0.0, le=100.0)
    fit_mode: Literal["contain", "cover", "stretch"] = "contain"
    crop_x_percent: float = Field(default=50.0, ge=0.0, le=100.0)
    crop_y_percent: float = Field(default=50.0, ge=0.0, le=100.0)
    width_percent: float = Field(default=22.0, ge=4.0, le=100.0)
    height_percent: float | None = Field(default=None, ge=4.0, le=100.0)
    # Optional display time window (None = full video duration)
    start_seconds: float | None = Field(default=None, ge=0.0, le=3600.0)
    end_seconds: float | None = Field(default=None, ge=0.0, le=3600.0)


TargetFpsLiteral = Literal["auto", "24", "30", "60"]
OutputResolutionLiteral = Literal["source", "1080x1920", "720x1280"]
MotionZoomModeLiteral = Literal["none", "zoom_in", "zoom_out"]


class VideoEditExportConfigSchema(BaseModel):
    # Output / Delivery standardization
    target_fps: TargetFpsLiteral = "auto"
    output_resolution: OutputResolutionLiteral = "source"
    quality_cq_crf: int = Field(default=20, ge=14, le=32)
    strip_metadata: bool = True

    # Visual / Color / Motion editing
    horizontal_flip: bool = False
    brightness: float = Field(default=0.0, ge=-0.25, le=0.25)
    contrast: float = Field(default=1.0, ge=0.7, le=1.4)
    saturation: float = Field(default=1.0, ge=0.5, le=1.6)
    vignette_strength: float = Field(default=0.0, ge=0.0, le=100.0)
    motion_zoom_mode: MotionZoomModeLiteral = "none"
    motion_zoom_percent: float = Field(default=5.0, ge=1.0, le=15.0)
    trim_start_seconds: float = Field(default=0.0, ge=0.0, le=60.0)
    trim_end_seconds: float = Field(default=0.0, ge=0.0, le=60.0)
    fade_in_seconds: float = Field(default=0.0, ge=0.0, le=3.0)
    fade_out_seconds: float = Field(default=0.0, ge=0.0, le=3.0)

    # Audio post-production
    audio_volume_percent: int = Field(default=100, ge=0, le=200)
    audio_normalize_loudness: bool = False
    audio_voice_clarity: bool = False


# --- Studio Presets ---


class StudioPresetCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=160)
    description: str | None = None
    filter_id: int | None = None
    filter_intensity: float = Field(default=100.0, ge=0.0, le=100.0)
    outro_id: int | None = None
    zoom_percent: float = Field(default=100.0, ge=30.0, le=300.0)
    offset_x_percent: float = Field(default=0.0, ge=-100.0, le=100.0)
    offset_y_percent: float = Field(default=0.0, ge=-100.0, le=100.0)
    background_mode: BackgroundModeLiteral = "blur"
    speed: float = Field(default=1.0, ge=0.5, le=2.0)
    enhance_mode: EnhanceModeLiteral = "none"
    enhance_strength: float = Field(default=55.0, ge=0.0, le=100.0)
    subtitle_enabled: bool = False
    subtitle_model: WhisperModelLiteral = "small.en"
    subtitle_config: SubtitleConfigSchema = Field(default_factory=SubtitleConfigSchema)
    overlays: list[CanvasOverlayItem] = Field(default_factory=list)
    export_config: VideoEditExportConfigSchema = Field(default_factory=VideoEditExportConfigSchema)


class StudioPresetUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    description: str | None = None
    filter_id: int | None = None
    clear_filter: bool = False
    filter_intensity: float | None = Field(default=None, ge=0.0, le=100.0)
    outro_id: int | None = None
    clear_outro: bool = False
    zoom_percent: float | None = Field(default=None, ge=30.0, le=300.0)
    offset_x_percent: float | None = Field(default=None, ge=-100.0, le=100.0)
    offset_y_percent: float | None = Field(default=None, ge=-100.0, le=100.0)
    background_mode: BackgroundModeLiteral | None = None
    speed: float | None = Field(default=None, ge=0.5, le=2.0)
    enhance_mode: EnhanceModeLiteral | None = None
    enhance_strength: float | None = Field(default=None, ge=0.0, le=100.0)
    subtitle_enabled: bool | None = None
    subtitle_model: WhisperModelLiteral | None = None
    subtitle_config: SubtitleConfigSchema | None = None
    overlays: list[CanvasOverlayItem] | None = None
    export_config: VideoEditExportConfigSchema | None = None


class StudioPresetOut(BaseModel):
    id: int
    name: str
    description: str | None = None
    filter_id: int | None = None
    filter_name: str | None = None
    filter_intensity: float
    outro_id: int | None = None
    outro_name: str | None = None
    zoom_percent: float
    offset_x_percent: float = 0.0
    offset_y_percent: float
    background_mode: str
    speed: float
    enhance_mode: str
    enhance_strength: float
    subtitle_enabled: bool
    subtitle_model: str
    subtitle_config: SubtitleConfigSchema
    overlays: list[CanvasOverlayItem] = Field(default_factory=list)
    export_config: VideoEditExportConfigSchema = Field(default_factory=VideoEditExportConfigSchema)
    preview_video_path: str | None = None
    preview_thumbnail_url: str | None = None
    preview_stream_url: str | None = None
    preview_duration_seconds: float | None = None
    preview_size_bytes: int = 0
    created_at: datetime
    updated_at: datetime


class PresetTestRenderRequest(BaseModel):
    video_path: str = Field(..., min_length=1)
    max_duration_seconds: float | None = Field(default=None, ge=1.0, le=600.0)


class PresetTestRenderOut(BaseModel):
    preset_id: int
    preset_name: str
    output_path: str
    filename: str
    duration_seconds: float | None = None
    width: int | None = None
    height: int | None = None
    size_bytes: int = 0
    thumbnail_url: str
    stream_url: str
    subtitle_segments_count: int = 0
    encoder_used: str = "libx264"
    message: str


class RealesrganInstallOut(BaseModel):
    installed: bool
    bin_path: str | None = None
    message: str


class TestRenderJobOut(BaseModel):
    job_id: str
    preset_id: int
    status: Literal["running", "done", "failed"]
    progress_percent: float = 0.0
    progress_message: str = ""
    error_message: str | None = None
    result: PresetTestRenderOut | None = None


# --- Option 1: Batch Preset Production Jobs ---


class BatchRenderCreateRequest(BaseModel):
    video_paths: list[str] = Field(..., min_length=1)
    preset_ids: list[int] = Field(..., min_length=1)
    max_concurrency: int | None = Field(default=None, ge=1, le=8)
    project_id: int | None = None


class BatchRenderItemOut(BaseModel):
    id: int
    job_id: int
    source_video_path: str
    source_video_name: str
    preset_id: int | None = None
    preset_name: str
    status: Literal["pending", "running", "completed", "failed", "cancelled"]
    progress_percent: float = 0.0
    progress_message: str = ""
    output_video_path: str | None = None
    output_filename: str | None = None
    content_item_id: int | None = None
    encoder_used: str | None = None
    error_message: str | None = None
    duration_seconds: float | None = None
    width: int | None = None
    height: int | None = None
    size_bytes: int = 0
    thumbnail_url: str | None = None
    stream_url: str | None = None
    created_at: datetime
    updated_at: datetime


class BatchRenderJobOut(BaseModel):
    id: int
    batch_slug: str
    status: Literal["queued", "running", "completed", "partial", "failed", "cancelled"]
    total_items: int
    completed_items: int
    failed_items: int
    overall_progress_percent: float = 0.0
    output_dir: str
    max_concurrency: int
    project_id: int | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    items: list[BatchRenderItemOut] = Field(default_factory=list)


# --- Option 2: Full Automation Pipeline (Reels -> Story -> Presets -> Content) ---


AutoItemStatusLiteral = Literal[
    "pending",
    "paused",
    "downloading",
    "download_failed",
    "waiting_story_url",
    "scraping_story",
    "waiting_chapter_url",
    "ripping_prompt",
    "waiting_ai_prompt",
    "generating_ai_video",
    "rendering",
    "completed",
    "failed",
    "cancelled",
]

DopieMuse2ResolutionLiteral = Literal[
    "720p",
    "1080p-upscale",
    "2k-upscale",
    "2k-sv58-upscale",
    "4k-upscale",
    "4k-sv58-upscale",
]

DopieAspectRatioLiteral = Literal["9:16", "16:9", "1:1", "3:4", "4:3", "21:9"]


class DopieMuse2Config(BaseModel):
    model: str = Field(default="auto", min_length=1, max_length=64)
    server_id: str = Field(default="auto", min_length=1, max_length=64)
    resolution: str = Field(default="720p", min_length=1, max_length=32)
    aspect_ratio: DopieAspectRatioLiteral = "9:16"
    duration: int = Field(default=10, ge=1, le=60)
    videos_per_prompt: int = Field(default=1, ge=1, le=10)
    ripper_mode: Literal["1_part"] = "1_part"
    show_ripper_window: bool = False


class AiVideoSettingsUpdate(BaseModel):
    dopie_api_key: str | None = None
    clear_dopie_api_key: bool = False
    dopie_base_url: str | None = Field(default=None, max_length=255)
    dopie_default_model: str | None = Field(default=None, max_length=64)
    dopie_default_server_id: str | None = Field(default=None, max_length=64)
    dopie_default_resolution: str | None = Field(default=None, max_length=32)
    dopie_default_aspect_ratio: DopieAspectRatioLiteral | None = None
    dopie_default_duration: int | None = Field(default=None, ge=1, le=60)
    dopie_default_videos_per_prompt: int | None = Field(default=None, ge=1, le=10)
    ttd_ripper_url: str | None = Field(default=None, max_length=255)


class AiVideoSettingsOut(BaseModel):
    has_dopie_api_key: bool = False
    dopie_api_key_masked: str | None = None
    dopie_base_url: str = "https://dopie.ai.vn/api"
    dopie_default_model: str = "auto"
    dopie_default_server_id: str = "auto"
    dopie_default_resolution: str = "720p"
    dopie_default_aspect_ratio: DopieAspectRatioLiteral = "9:16"
    dopie_default_duration: int = 10
    dopie_default_videos_per_prompt: int = 1
    ttd_ripper_url: str = "https://ttdtools.site/ripper"


class DopieServerStatusItemOut(BaseModel):
    model_id: str = "muse-2"
    server_id: str
    server_name: str = ""
    display_name: str = ""
    status: str = "unknown"
    enabled: bool = True
    maintenance: bool = False
    min_price: float | None = None
    default_price: float | None = None
    price_10s: float | None = None
    max_price: float | None = None
    currency: str = "VND"
    supports_duration: bool = True
    duration_is_continuous: bool = True
    duration_min: int | None = None
    duration_max: int | None = None
    duration_options: list[int] = Field(default_factory=list)
    duration_summary: str = "4–60s"
    supported_resolutions: list[str] = Field(default_factory=list)
    supported_aspect_ratios: list[str] = Field(default_factory=list)
    max_prompt_length: int = 10000
    is_recommended: bool = False
    queue_processing: int = 0
    queue_waiting: int = 0
    eta_seconds: int | None = None


class DopieStatusOut(BaseModel):
    configured: bool = False
    connected: bool = False
    balance: float | None = None
    currency: str = "VND"
    discount_percent: float = 0.0
    concurrency: int = 15
    recommended_model_id: str | None = None
    recommended_server_id: str | None = None
    healthy_servers_count: int = 0
    total_servers_count: int = 0
    servers: list[DopieServerStatusItemOut] = Field(default_factory=list)
    message: str = ""


class DopieEstimateRequest(BaseModel):
    config: DopieMuse2Config = Field(default_factory=DopieMuse2Config)
    reels_count: int = Field(default=1, ge=1, le=500)
    sample_prompt: str = Field(
        default="Cinematic vertical 9:16 dramatic storytelling video with realistic lighting and smooth camera movement.",
        min_length=1,
        max_length=10000,
    )


class DopieEstimateOut(BaseModel):
    model: str = "muse-2"
    server_id: str | None = None
    server_name: str | None = None
    cost_per_video: float = 0.0
    original_cost_per_video: float = 0.0
    discount_percent: float = 0.0
    currency: str = "VND"
    total_videos: int = 1
    total_estimated_cost: float = 0.0
    balance: float | None = None
    sufficient_balance: bool | None = None
    message: str = ""


class TtdSessionStatusOut(BaseModel):
    bridge_connected: bool = False
    logged_in: bool = False
    cookie_count: int = 0
    ripper_url: str = "https://ttdtools.site/ripper"
    message: str = ""


class AutoAiGenerationVariantOut(BaseModel):
    variant_index: int
    idempotency_key: str = ""
    generation_id: str | None = None
    generation_code: str | None = None
    server_id: str | None = None
    status: Literal[
        "pending",
        "queued",
        "processing",
        "downloading",
        "completed",
        "failed",
        "cancelled",
    ] = "pending"
    progress: float = 0.0
    cost: float | None = None
    currency: str = "VND"
    refunded: bool = False
    remote_video_url: str | None = None
    output_video_path: str | None = None
    output_filename: str | None = None
    content_item_id: int | None = None
    thumbnail_url: str | None = None
    stream_url: str | None = None
    error_message: str | None = None

AutoJobStatusLiteral = Literal[
    "queued",
    "running",
    "pausing",
    "paused",
    "waiting_input",
    "completed",
    "partial",
    "failed",
    "cancelled",
]


AutoPipelineModeLiteral = Literal["render_with_presets", "caption_only_wait_video"]


class AutoPipelineCreateRequest(BaseModel):
    reels_urls: list[str] = Field(..., min_length=1)
    preset_ids: list[int] = Field(default_factory=list)
    pipeline_mode: AutoPipelineModeLiteral = "render_with_presets"
    pause_before_scrape: bool = False
    append_link_to_caption: bool = Field(
        default=True,
        description="Bật/tắt ghép Link Chương 1 vào cuối Caption (false = giữ caption sạch không có link; vẫn lưu Link Chương 1 riêng để bình luận).",
    )
    translate_to_en: bool | None = Field(
        default=None,
        description="Bật/tắt tự dịch truyện sang tiếng Anh (false = giữ ngôn ngữ gốc, null = theo cấu hình Cào truyện).",
    )
    max_chapters: int | None = Field(
        default=None,
        ge=1,
        le=250,
        description="Giới hạn tối đa số chương cào (null = theo cấu hình mặc định).",
    )
    max_concurrency: int | None = Field(
        default=None,
        ge=1,
        le=8,
        description="Số luồng song song (1..8, null = theo Cài đặt).",
    )
    project_id: int | None = None
    ai_video_enabled: bool = False
    ai_pause_before_generate: bool = False
    ai_video_config: DopieMuse2Config | None = None


class AutoPipelineJobResumeRequest(BaseModel):
    max_concurrency: int | None = Field(default=None, ge=1, le=8)
    max_chapters: int | None = Field(default=None, ge=1, le=250)
    retry_failed: bool = False


class AutoPipelineBundleExportRequest(BaseModel):
    target_dir: str = Field(..., min_length=1)
    prefix_sequence: bool = True
    excel_filename: str | None = None


class AutoPipelineResumeRequest(BaseModel):
    story_url: str | None = None
    first_chapter_url: str | None = None
    total_chapters: int | None = Field(default=None, ge=0)
    story_title: str | None = None
    skip_scrape: bool = False
    translate_to_en: bool | None = None
    ai_prompt: str | None = None
    retry_rip_prompt: bool = False
    retry_failed_variants_only: bool = True


class AutoRenderedOutputOut(BaseModel):
    preset_id: int | None = None
    preset_name: str
    status: Literal["completed", "failed"] = "completed"
    output_video_path: str | None = None
    output_filename: str | None = None
    content_item_id: int | None = None
    encoder_used: str | None = None
    error_message: str | None = None
    thumbnail_url: str | None = None
    stream_url: str | None = None


class AutoPipelineItemOut(BaseModel):
    id: int
    job_id: int
    index_number: int
    reels_url: str
    status: AutoItemStatusLiteral
    checkpoint_stage: str = "download"
    content_source_id: int | None = None
    progress_percent: float = 0.0
    progress_message: str = ""
    error_message: str | None = None

    downloaded_video_path: str | None = None
    downloaded_filename: str | None = None
    downloaded_thumbnail_url: str | None = None
    downloaded_stream_url: str | None = None
    reels_title: str | None = None
    reels_caption: str | None = None

    extracted_story_url: str | None = None
    story_url: str | None = None

    scraped_story_id: int | None = None
    story_title: str | None = None
    first_chapter_url: str | None = None
    total_chapters: int | None = None
    cover_image_url: str | None = None

    final_caption: str | None = None
    rendered_outputs: list[AutoRenderedOutputOut] = Field(default_factory=list)
    ai_prompt: str | None = None
    ai_prompt_source: str | None = None
    ai_generations: list[AutoAiGenerationVariantOut] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class AutoPipelineJobOut(BaseModel):
    id: int
    batch_slug: str
    status: AutoJobStatusLiteral
    preset_ids: list[int] = Field(default_factory=list)
    preset_names: list[str] = Field(default_factory=list)
    pause_before_scrape: bool = False
    append_link_to_caption: bool = True
    translate_to_en: bool | None = None
    max_chapters: int | None = None
    project_id: int | None = None
    project_name: str | None = None
    ai_video_enabled: bool = False
    ai_pause_before_generate: bool = False
    ai_video_config: DopieMuse2Config | None = None
    total_items: int
    completed_items: int
    waiting_items: int
    paused_items: int = 0
    failed_items: int
    cancelled_items: int = 0
    max_concurrency: int = 2
    overall_progress_percent: float = 0.0
    output_dir: str
    excel_export_path: str | None = None
    paused_at: datetime | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    items: list[AutoPipelineItemOut] = Field(default_factory=list)


class ActiveStudioJobOut(BaseModel):
    active: bool = False
    job_type: Literal["auto", "batch"] | None = None
    job_id: int | None = None
    batch_slug: str | None = None
    status: str | None = None
    label: str | None = None
    active_auto_jobs_count: int = 0
    max_concurrent_auto_jobs: int = 1
    can_start_new_auto_job: bool = True


class CommentScanOut(BaseModel):
    found: bool = False
    story_url: str | None = None
    source: str | None = None
    comment_excerpt: str | None = None
    fb_logged_in: bool | None = None
    message: str = ""
    item: AutoPipelineItemOut


class ElectronBridgeRegisterRequest(BaseModel):
    url: str = Field(..., min_length=1)
    token: str = Field(..., min_length=1)

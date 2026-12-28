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
    "rendering",
    "completed",
    "failed",
    "cancelled",
]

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

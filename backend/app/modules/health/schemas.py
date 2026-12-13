from typing import Literal
from pydantic import BaseModel, Field


class DatabaseStatus(BaseModel):
    connected: bool
    engine: str
    journal_mode: str | None = None
    error: str | None = None


class FfmpegStatus(BaseModel):
    available: bool
    binary: str
    version: str | None = None
    error: str | None = None


class ModuleSummary(BaseModel):
    id: str
    name: str
    status: str
    description: str


class HealthResponse(BaseModel):
    status: str
    app_name: str
    app_version: str
    environment: str
    python_version: str
    os: str
    media_dir: str
    max_concurrent_video_jobs: int
    database: DatabaseStatus
    ffmpeg: FfmpegStatus
    modules: list[ModuleSummary]


class HardwareProfileOut(BaseModel):
    cpu_cores: int
    ram_total_gb: float
    gpu_name: str | None = None
    gpu_vram_gb: float | None = None
    nvenc_available: bool = False
    recommended_concurrent_jobs: int
    max_allowed_concurrent_jobs: int
    recommendation_reason: str


class StorageUsageOut(BaseModel):
    media_dir: str
    default_media_dir: str
    is_custom_media_dir: bool = False
    configured_custom_media_dir: str | None = None
    custom_media_dir_unavailable: bool = False
    logs_dir: str
    disk_total_gb: float
    disk_free_gb: float
    disk_used_percent: float
    media_size_bytes: int
    cache_size_bytes: int


class SystemSettingsOut(BaseModel):
    app_name: str
    app_version: str
    engine_ready: bool
    max_concurrent_video_jobs: int
    use_nvenc: bool
    whisper_model_default: str
    hardware: HardwareProfileOut
    storage: StorageUsageOut


class SystemSettingsUpdate(BaseModel):
    max_concurrent_video_jobs: int | None = Field(default=None, ge=1, le=8)
    use_nvenc: bool | None = None
    whisper_model_default: Literal["base.en", "small.en"] | None = None


class ClearCacheResponse(BaseModel):
    freed_bytes: int
    removed_files: int
    message: str


class ActiveJobsResponse(BaseModel):
    has_active_jobs: bool
    total_active_jobs: int
    auto_pipeline_active: int
    batch_render_active: int
    story_scrape_active: int


class StorageLocationUpdateRequest(BaseModel):
    target_dir: str | None = None
    reset_to_default: bool = False
    move_existing: bool = False


class StorageLocationUpdateResponse(BaseModel):
    previous_media_dir: str
    media_dir: str
    is_custom: bool
    moved_files: int = 0
    moved_bytes: int = 0
    skipped_locked_files: int = 0
    updated_db_records: int = 0
    message: str
    settings: SystemSettingsOut

from datetime import datetime
from typing import Literal
from pydantic import BaseModel, Field


NamingModeLiteral = Literal["continue", "batch_folder", "overwrite"]


class MediaSettingsOut(BaseModel):
    reels_download_dir: str
    default_naming_mode: NamingModeLiteral
    max_concurrent_downloads: int
    updated_at: datetime


class MediaSettingsUpdate(BaseModel):
    reels_download_dir: str | None = Field(default=None, min_length=1)
    default_naming_mode: NamingModeLiteral | None = None
    max_concurrent_downloads: int | None = Field(default=None, ge=1, le=8)


class MediaFolderCreate(BaseModel):
    name: str = Field(default="", max_length=120)
    dir_path: str = Field(..., min_length=1)
    reuse_existing: bool = False


class MediaFolderOut(BaseModel):
    id: int
    slug: str | None = None
    name: str
    dir_path: str
    exists: bool
    is_system: bool
    video_count: int = 0
    total_size_bytes: int = 0
    created_at: datetime
    updated_at: datetime


class VideoFileOut(BaseModel):
    name: str
    stem: str
    extension: str
    path: str
    size_bytes: int
    duration_seconds: float | None = None
    width: int | None = None
    height: int | None = None
    aspect_ratio: str | None = None
    fps: float | None = None
    codec: str | None = None
    modified_at: datetime
    thumbnail_url: str
    stream_url: str


class VideoListResponse(BaseModel):
    folder_id: int | None = None
    folder_name: str
    dir_path: str
    total_count: int
    total_size_bytes: int
    videos: list[VideoFileOut] = Field(default_factory=list)


class VideoRenameRequest(BaseModel):
    path: str = Field(..., min_length=1)
    new_name: str = Field(..., min_length=1, max_length=200)


class VideoDeleteRequest(BaseModel):
    paths: list[str] = Field(..., min_length=1)


class VideoDeleteResponse(BaseModel):
    deleted_count: int
    failed_paths: list[str] = Field(default_factory=list)
    message: str


# --- Shared Video Download API ---


class DownloadCreateRequest(BaseModel):
    urls: list[str] = Field(..., min_length=1)
    output_dir: str | None = None
    naming_mode: NamingModeLiteral | None = None
    start_index: int | None = Field(default=None, ge=1)


class DownloadItemOut(BaseModel):
    id: int
    job_id: int
    index_number: int
    source_url: str
    status: str
    progress_percent: float = 0.0
    downloaded_bytes: int = 0
    total_bytes: int = 0
    saved_filename: str | None = None
    saved_path: str | None = None
    title: str | None = None
    caption: str | None = None
    error_message: str | None = None
    duration_seconds: float | None = None
    width: int | None = None
    height: int | None = None
    size_bytes: int = 0
    thumbnail_url: str | None = None
    stream_url: str | None = None
    created_at: datetime
    updated_at: datetime


class DownloadJobOut(BaseModel):
    id: int
    status: str
    output_dir: str
    naming_mode: NamingModeLiteral
    total_items: int
    completed_items: int
    failed_items: int
    started_at: datetime | None = None
    finished_at: datetime | None = None
    created_at: datetime
    items: list[DownloadItemOut] = Field(default_factory=list)

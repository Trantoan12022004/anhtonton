from datetime import datetime
from typing import Literal
from pydantic import BaseModel, Field

ContentOriginMode = Literal["option1_batch", "option2_auto", "manual"]
ContentStatus = Literal["ready", "used", "archived"]


class ContentItemCreate(BaseModel):
    title: str = Field(default="", max_length=255)
    video_path: str = Field(..., min_length=1)
    caption: str = Field(default="")
    first_chapter_url: str = Field(default="")
    source_reels_url: str | None = None
    source_story_url: str | None = None
    total_chapters: int | None = Field(default=None, ge=0)
    cover_image_url: str | None = None
    preset_id: int | None = None
    preset_name: str | None = Field(default=None, max_length=200)
    batch_id: str | None = Field(default=None, max_length=64)
    origin_mode: ContentOriginMode = "manual"
    status: ContentStatus = "ready"


class ContentItemUpdate(BaseModel):
    title: str | None = Field(default=None, max_length=255)
    video_path: str | None = Field(default=None, min_length=1)
    caption: str | None = None
    first_chapter_url: str | None = None
    source_reels_url: str | None = None
    source_story_url: str | None = None
    total_chapters: int | None = Field(default=None, ge=0)
    cover_image_url: str | None = None
    preset_name: str | None = Field(default=None, max_length=200)
    status: ContentStatus | None = None


class ContentBulkStatusRequest(BaseModel):
    ids: list[int] = Field(..., min_length=1)
    status: ContentStatus


class ContentBulkDeleteRequest(BaseModel):
    ids: list[int] = Field(..., min_length=1)
    delete_video_files: bool = False


class ContentItemOut(BaseModel):
    id: int
    title: str
    video_path: str
    caption: str
    first_chapter_url: str
    source_reels_url: str | None = None
    source_story_url: str | None = None
    total_chapters: int | None = None
    cover_image_url: str | None = None
    preset_id: int | None = None
    preset_name: str | None = None
    batch_id: str | None = None
    origin_mode: ContentOriginMode
    status: ContentStatus
    created_at: datetime
    updated_at: datetime

    # Video metadata for VideoThumbnailCard / VideoPreviewModal
    video_exists: bool
    video_filename: str
    video_stem: str
    video_extension: str
    video_size_bytes: int = 0
    video_duration_seconds: float | None = None
    video_width: int | None = None
    video_height: int | None = None
    video_aspect_ratio: str | None = None
    video_fps: float | None = None
    video_codec: str | None = None
    video_modified_at: datetime | None = None
    thumbnail_url: str | None = None
    stream_url: str | None = None


class ContentListSummary(BaseModel):
    total: int
    ready_count: int
    used_count: int
    archived_count: int
    option1_count: int
    option2_count: int
    manual_count: int


class ContentListResponse(BaseModel):
    summary: ContentListSummary
    presets: list[str]
    batches: list[str]
    items: list[ContentItemOut]


class ContentBulkActionResponse(BaseModel):
    affected_count: int
    deleted_files_count: int = 0
    failed_files: list[str] = Field(default_factory=list)

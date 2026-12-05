from datetime import datetime
from typing import Literal
from pydantic import BaseModel, Field

ContentOriginMode = Literal["option1_batch", "option2_auto", "type2_caption_only", "manual"]
ContentStatus = Literal["ready", "used", "archived"]
ContentSourceStatus = Literal["waiting_video", "ready", "used", "archived"]


class ContentItemCreate(BaseModel):
    source_id: int | None = None
    owner_page_id: int | None = None
    title: str = Field(default="", max_length=255)
    video_path: str = Field(..., min_length=1)
    original_video_path: str | None = None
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
    original_video_path: str | None = None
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
    source_id: int | None = None
    owner_page_id: int | None = None
    owner_page_name: str | None = None
    title: str
    video_path: str
    original_video_path: str | None = None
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
    posted_count: int = 0
    last_posted_at: datetime | None = None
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

    # Original (source/sample) video metadata for "Xem video gốc"
    original_video_exists: bool = False
    original_video_filename: str = ""
    original_video_size_bytes: int = 0
    original_video_duration_seconds: float | None = None
    original_video_width: int | None = None
    original_video_height: int | None = None
    original_thumbnail_url: str | None = None
    original_stream_url: str | None = None


class ContentListSummary(BaseModel):
    total: int
    ready_count: int
    used_count: int
    archived_count: int
    option1_count: int
    option2_count: int
    type2_count: int = 0
    manual_count: int
    waiting_sources_count: int = 0


class ContentListResponse(BaseModel):
    summary: ContentListSummary
    presets: list[str]
    batches: list[str]
    items: list[ContentItemOut]


class ContentBulkActionResponse(BaseModel):
    affected_count: int
    deleted_files_count: int = 0
    failed_files: list[str] = Field(default_factory=list)


# --- Content Sources (Parent Story / Caption + Sample Reference Video + 0..N Attached Videos) ---


class ContentSourceCreate(BaseModel):
    title: str = Field(default="", max_length=255)
    caption: str = Field(default="")
    first_chapter_url: str = Field(default="")
    source_reels_url: str | None = None
    source_story_url: str | None = None
    total_chapters: int | None = Field(default=None, ge=0)
    cover_image_url: str | None = None
    sample_video_path: str | None = None
    origin_mode: ContentOriginMode = "type2_caption_only"
    status: ContentSourceStatus = "waiting_video"


class ContentSourceUpdate(BaseModel):
    title: str | None = Field(default=None, max_length=255)
    caption: str | None = None
    first_chapter_url: str | None = None
    source_reels_url: str | None = None
    source_story_url: str | None = None
    total_chapters: int | None = Field(default=None, ge=0)
    cover_image_url: str | None = None
    sample_video_path: str | None = None
    status: ContentSourceStatus | None = None
    sync_children_caption: bool = True


class ContentSourceAttachVideosRequest(BaseModel):
    video_paths: list[str] = Field(..., min_length=1)
    preset_name: str | None = Field(default=None, max_length=200)


class ContentSourceOut(BaseModel):
    id: int
    title: str
    caption: str
    first_chapter_url: str
    source_reels_url: str | None = None
    source_story_url: str | None = None
    total_chapters: int | None = None
    cover_image_url: str | None = None
    sample_video_path: str | None = None
    origin_mode: ContentOriginMode
    status: ContentSourceStatus
    created_at: datetime
    updated_at: datetime

    # Reference sample video metadata
    sample_video_exists: bool = False
    sample_video_filename: str = ""
    sample_video_size_bytes: int = 0
    sample_video_duration_seconds: float | None = None
    sample_video_width: int | None = None
    sample_video_height: int | None = None
    sample_thumbnail_url: str | None = None
    sample_stream_url: str | None = None

    # Child video counts & preview items
    video_count: int = 0
    ready_video_count: int = 0
    used_video_count: int = 0
    items: list[ContentItemOut] = Field(default_factory=list)


class ContentSourceListSummary(BaseModel):
    total: int
    waiting_video_count: int
    ready_count: int
    used_count: int
    archived_count: int


class ContentSourceListResponse(BaseModel):
    summary: ContentSourceListSummary
    sources: list[ContentSourceOut] = Field(default_factory=list)


class ContentSourceAttachResponse(BaseModel):
    source: ContentSourceOut
    created_items: list[ContentItemOut] = Field(default_factory=list)
    message: str

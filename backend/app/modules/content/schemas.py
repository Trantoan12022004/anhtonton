from datetime import datetime
from typing import Literal
from pydantic import BaseModel, Field

ContentOriginMode = Literal["option1_batch", "option2_auto", "type2_caption_only", "manual"]
ContentStatus = Literal["ready", "queued", "used", "archived"]
ContentSourceStatus = Literal["waiting_video", "ready", "used", "archived"]
ContentProjectStatus = Literal["active", "archived"]
ContentSortBy = Literal["order_asc", "newest", "oldest", "title_asc", "title_desc"]


# --- Content Projects ---


class ContentProjectCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=160)
    description: str | None = None
    color: str = Field(default="#6366F1", max_length=24)


class ContentProjectUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    description: str | None = None
    color: str | None = Field(default=None, max_length=24)
    status: ContentProjectStatus | None = None


class ContentProjectOut(BaseModel):
    id: int
    name: str
    description: str | None = None
    color: str
    status: ContentProjectStatus
    item_count: int = 0
    waiting_source_count: int = 0
    total_count: int = 0
    created_at: datetime
    updated_at: datetime


class ContentItemCreate(BaseModel):
    project_id: int | None = None
    sort_order: int | None = None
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
    project_id: int | None = None
    clear_project: bool = False
    sort_order: int | None = None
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
    delete_original_files: bool = False
    cleanup_empty_sources: bool = False


class ContentBulkDeleteMixedRequest(BaseModel):
    item_ids: list[int] = Field(default_factory=list)
    source_ids: list[int] = Field(default_factory=list)
    delete_video_files: bool = False
    delete_original_files: bool = False
    cleanup_empty_sources: bool = False


class ContentBulkAssignProjectRequest(BaseModel):
    item_ids: list[int] = Field(default_factory=list)
    source_ids: list[int] = Field(default_factory=list)
    project_id: int | None = None


class ContentReorderEntry(BaseModel):
    kind: Literal["item", "source"]
    id: int


class ContentReorderRequest(BaseModel):
    entries: list[ContentReorderEntry] = Field(..., min_length=1)


class ContentMoveOrderRequest(BaseModel):
    kind: Literal["item", "source"]
    id: int
    direction: Literal["up", "down", "top", "bottom"]
    project_id: str | None = None


class ContentExportRequest(BaseModel):
    item_ids: list[int] | None = None
    source_ids: list[int] | None = None
    status: str | None = None
    origin_mode: str | None = None
    preset_name: str | None = None
    batch_id: str | None = None
    project_id: str | None = None
    search: str | None = None
    sort_by: ContentSortBy = "order_asc"
    include_waiting_sources: bool = True
    filename: str | None = None


class ContentBundleExportRequest(ContentExportRequest):
    target_dir: str = Field(..., min_length=1)
    prefix_sequence: bool = True
    excel_filename: str | None = None


class ContentBundleExportResponse(BaseModel):
    target_dir: str
    excel_path: str
    total_rows: int
    exported_videos_count: int
    skipped_no_video_count: int = 0
    missing_files: list[str] = Field(default_factory=list)
    message: str


class ContentItemOut(BaseModel):
    id: int
    project_id: int | None = None
    project_name: str | None = None
    project_color: str | None = None
    sort_order: int = 0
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
    active_campaign_id: int | None = None
    active_campaign_name: str | None = None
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
    queued_count: int = 0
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
    total_filtered: int = 0
    limit: int = 200
    offset: int = 0
    has_more: bool = False
    items: list[ContentItemOut]


class ContentBulkActionResponse(BaseModel):
    affected_count: int
    deleted_files_count: int = 0
    deleted_sources_count: int = 0
    deleted_thumbs_count: int = 0
    skipped_locked_count: int = 0
    failed_files: list[str] = Field(default_factory=list)


# --- Content Sources (Parent Story / Caption + Sample Reference Video + 0..N Attached Videos) ---


class ContentSourceCreate(BaseModel):
    project_id: int | None = None
    sort_order: int | None = None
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
    project_id: int | None = None
    clear_project: bool = False
    sort_order: int | None = None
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
    project_id: int | None = None
    project_name: str | None = None
    project_color: str | None = None
    sort_order: int = 0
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
    total_filtered: int = 0
    limit: int = 200
    offset: int = 0
    has_more: bool = False
    sources: list[ContentSourceOut] = Field(default_factory=list)


class UnifiedContentSummary(BaseModel):
    total: int
    ready_count: int
    queued_count: int = 0
    waiting_count: int = 0
    used_count: int
    archived_count: int
    option1_count: int
    option2_count: int
    type2_count: int = 0
    manual_count: int = 0


class UnifiedContentEntryOut(BaseModel):
    kind: Literal["item", "waiting_source"]
    key: str
    sort_order: int = 0
    created_at: datetime
    item: ContentItemOut | None = None
    source: ContentSourceOut | None = None


class UnifiedContentListResponse(BaseModel):
    summary: UnifiedContentSummary
    presets: list[str] = Field(default_factory=list)
    batches: list[str] = Field(default_factory=list)
    total_filtered: int = 0
    page: int = 1
    page_size: int = 48
    total_pages: int = 1
    has_more: bool = False
    entries: list[UnifiedContentEntryOut] = Field(default_factory=list)


class ContentSourceAttachResponse(BaseModel):
    source: ContentSourceOut
    created_items: list[ContentItemOut] = Field(default_factory=list)
    message: str

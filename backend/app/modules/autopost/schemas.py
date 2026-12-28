from datetime import datetime
from typing import Literal
from pydantic import BaseModel, Field

AutoPostMode = Literal["normal", "repost", "top_views", "latest_posts"]
RepostSortMode = Literal["top_views", "latest"]
RepostSourceKind = Literal["fb_reel", "autopost_history", "content_warehouse"]
CommentMode = Literal["after_all", "immediate"]
TokenDistributionMode = Literal["round_robin", "priority_failover", "daily_single_token"]
ContentPickStrategy = Literal["order_asc", "newest", "oldest", "random"]
CampaignStatus = Literal[
    "scheduled", "queued", "running", "paused", "completed", "partial", "failed", "cancelled"
]
AutoPostItemStatus = Literal["pending", "uploading", "published", "failed", "skipped", "deleted"]
AutoPostErrorType = Literal["none", "token_error", "page_error", "transient"]
AvatarCropMode = Literal["square_center", "original_frame"]
RuntimeActivityType = Literal[
    "idle",
    "queued",
    "paused",
    "downloading",
    "setting_avatar",
    "delay_avatar",
    "publishing",
    "commenting",
    "delay_post",
    "delay_comment",
    "delay_hourly_quota",
]
ItemActivePhase = Literal[
    "idle",
    "downloading",
    "setting_avatar",
    "waiting_avatar",
    "publishing",
    "commenting",
    "waiting_post",
    "waiting_comment",
    "waiting_quota",
]


class AutoPostSettingsOut(BaseModel):
    default_cooldown_hours: float = 5.0
    default_top_views_limit: int = 3
    default_comment_enabled: bool = True
    default_comment_prefix: str = "FULL STORY"
    default_comment_mode: CommentMode = "after_all"
    default_is_ai_generated: bool = True
    default_strip_link_from_caption: bool = False
    delay_min_seconds: int = 60
    delay_max_seconds: int = 120
    comment_delay_min_seconds: int = 30
    comment_delay_max_seconds: int = 60
    max_posts_per_token_per_hour: int = 8
    token_distribution_mode: TokenDistributionMode = "round_robin"
    error_368_token_lock_threshold: int = 2
    auto_delete_suspended_pages: bool = True
    auto_set_avatar_on_first_post: bool = True
    avatar_crop_mode: AvatarCropMode = "square_center"
    avatar_delay_min_seconds: int = 30
    avatar_delay_max_seconds: int = 60
    proxy_enabled: bool = False
    proxy_configured: bool = False
    proxy_host: str | None = None
    proxy_port: int | None = None
    proxy_username: str | None = None
    proxy_masked: str | None = None
    updated_at: datetime


class AutoPostSettingsUpdate(BaseModel):
    default_cooldown_hours: float | None = Field(default=None, ge=0.0, le=168.0)
    default_top_views_limit: int | None = Field(default=None, ge=1, le=50)
    default_comment_enabled: bool | None = None
    default_comment_prefix: str | None = Field(default=None, min_length=1, max_length=120)
    default_comment_mode: CommentMode | None = None
    default_is_ai_generated: bool | None = None
    default_strip_link_from_caption: bool | None = None
    delay_min_seconds: int | None = Field(default=None, ge=0, le=3600)
    delay_max_seconds: int | None = Field(default=None, ge=0, le=3600)
    comment_delay_min_seconds: int | None = Field(default=None, ge=0, le=1800)
    comment_delay_max_seconds: int | None = Field(default=None, ge=0, le=1800)
    max_posts_per_token_per_hour: int | None = Field(default=None, ge=0, le=60)
    token_distribution_mode: TokenDistributionMode | None = None
    error_368_token_lock_threshold: int | None = Field(default=None, ge=1, le=5)
    auto_delete_suspended_pages: bool | None = None
    auto_set_avatar_on_first_post: bool | None = None
    avatar_crop_mode: AvatarCropMode | None = None
    avatar_delay_min_seconds: int | None = Field(default=None, ge=0, le=1800)
    avatar_delay_max_seconds: int | None = Field(default=None, ge=0, le=1800)
    proxy_enabled: bool | None = None
    proxy_raw: str | None = Field(default=None, max_length=512)
    clear_proxy: bool | None = None


class AutoPostProxyTestRequest(BaseModel):
    proxy_raw: str | None = Field(default=None, max_length=512)


class AutoPostProxyTestResponse(BaseModel):
    ok: bool
    outbound_ip: str | None = None
    latency_ms: int | None = None
    meta_reachable: bool = False
    meta_latency_ms: int | None = None
    proxy_masked: str | None = None
    message: str


# --- Targets (Token Groups, Page Groups, Eligible Pages) ---


class AutoPostTokenGroupOut(BaseModel):
    id: int
    name: str
    color: str
    token_count: int
    active_token_count: int
    locked_token_count: int
    unique_page_count: int


class AutoPostTokenOptionOut(BaseModel):
    id: int
    name: str
    group_id: int | None = None
    group_name: str | None = None
    is_locked: bool = False
    page_count: int = 0
    used_today: bool = False
    last_auto_post_date: str | None = None
    last_auto_post_campaign_id: int | None = None
    days_rested: int | None = None


class AutoPostPageGroupOut(BaseModel):
    id: int
    name: str
    color: str
    page_count: int


class AutoPostTargetPageOut(BaseModel):
    id: int
    fb_page_id: str
    name: str
    avatar_url: str | None = None
    page_group_id: int | None = None
    page_group_name: str | None = None
    page_group_color: str | None = None
    effective_status: str
    effective_label: str
    can_manual_unlock: bool = False
    remaining_minutes: int | None = None
    lock_reason: str | None = None
    token_id_for_group: int | None = None
    token_name_for_group: str | None = None
    token_locked_for_group: bool = False
    primary_token_id: int | None = None
    primary_token_name: str | None = None
    backup_token_names: list[str] = Field(default_factory=list)
    linked_token_ids: list[int] = Field(default_factory=list)
    active_token_count: int = 0
    total_token_count: int = 0
    eligible_for_post: bool = False
    ineligible_reason: str | None = None
    in_active_campaign: bool = False
    active_campaign_id: int | None = None
    active_campaign_name: str | None = None
    active_campaign_status: str | None = None
    reels_count: int = 0
    total_reel_views: int = 0
    views_delta_24h: int = 0
    viral_reels_count: int = 0
    followers_count: int = 0
    owned_content_count: int = 0


class AutoPostTargetsResponse(BaseModel):
    token_groups: list[AutoPostTokenGroupOut] = Field(default_factory=list)
    tokens: list[AutoPostTokenOptionOut] = Field(default_factory=list)
    page_groups: list[AutoPostPageGroupOut] = Field(default_factory=list)
    selected_token_group_id: int | None = None
    pages: list[AutoPostTargetPageOut] = Field(default_factory=list)


# --- Per-Page Top Views (for the Page's "Đăng lại Top View" Popup) ---


class PageTopViewItemOut(BaseModel):
    reel_id: int | None = None
    fb_reel_id: str | None = None
    page_id: int
    page_name: str
    source_kind: RepostSourceKind = "fb_reel"
    source_item_id: int | None = None
    title: str | None = None
    description: str | None = None
    permalink_url: str | None = None
    thumbnail_url: str | None = None
    views: int = 0
    views_delta_24h: int = 0
    likes: int = 0
    comments: int = 0
    shares: int = 0
    published_at: datetime | None = None
    is_viral: bool = False

    # Linked local ContentItem belonging to this Page
    has_local_content: bool = False
    content_item_id: int | None = None
    video_path: str | None = None
    video_exists: bool = False
    can_auto_download: bool = False
    caption: str = ""
    first_chapter_url: str = ""
    posted_count: int = 0
    last_posted_at: datetime | None = None


class PageTopViewsResponse(BaseModel):
    page_id: int
    page_name: str
    fb_page_id: str
    effective_status: str
    effective_label: str
    remaining_minutes: int | None = None
    limit: int
    period: str
    sort_by: RepostSortMode = "top_views"
    items: list[PageTopViewItemOut] = Field(default_factory=list)


class ImportTopViewLocalRequest(BaseModel):
    manual_video_path: str | None = None
    caption: str | None = None
    first_chapter_url: str | None = None


class ImportTopViewLocalResponse(BaseModel):
    reel_id: int
    content_item_id: int
    video_path: str
    caption: str
    first_chapter_url: str
    message: str


# --- Campaign Preview, Create, Single Repost, and Status ---


class AutoPostPairInput(BaseModel):
    page_id: int
    content_item_id: int
    caption_override: str | None = None
    first_chapter_url_override: str | None = None


class AutoPostPreviewRequest(BaseModel):
    token_group_id: int | None = None
    preferred_token_id: int | None = None
    token_distribution_mode: TokenDistributionMode | None = None
    page_ids: list[int] = Field(default_factory=list)
    page_group_ids: list[int] = Field(default_factory=list)
    content_item_ids: list[int] = Field(default_factory=list)
    content_project_id: str | None = None
    content_origin_mode: str | None = None
    content_preset_name: str | None = None
    content_batch_id: str | None = None
    content_search: str | None = None
    content_pick_strategy: ContentPickStrategy = "order_asc"
    explicit_pairs: list[AutoPostPairInput] = Field(default_factory=list)
    comment_enabled: bool = True
    comment_prefix: str = Field(default="FULL STORY", max_length=120)
    strip_link_from_caption: bool | None = None


class AutoPostPreviewRowOut(BaseModel):
    page_id: int
    page_name: str
    page_group_name: str | None = None
    token_id: int | None = None
    token_name: str | None = None
    backup_token_names: list[str] = Field(default_factory=list)
    content_item_id: int | None = None
    content_title: str | None = None
    source_id: int | None = None
    video_filename: str | None = None
    caption_preview: str = ""
    comment_preview: str | None = None
    ready: bool = True
    warning: str | None = None


class AutoPostPreviewResponse(BaseModel):
    token_group_id: int | None = None
    token_group_name: str | None = None
    token_distribution_mode: TokenDistributionMode = "round_robin"
    ready_count: int
    blocked_count: int
    unmatched_pages_count: int
    rows: list[AutoPostPreviewRowOut] = Field(default_factory=list)


class AutoPostCampaignCreateRequest(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    token_group_id: int | None = None
    preferred_token_id: int | None = None
    token_distribution_mode: TokenDistributionMode | None = None
    pairs: list[AutoPostPairInput] = Field(..., min_length=1)
    cooldown_hours: float | None = Field(default=None, ge=0.0, le=168.0)
    comment_enabled: bool = True
    comment_prefix: str = Field(default="FULL STORY", max_length=120)
    comment_mode: CommentMode | None = None
    is_ai_generated: bool | None = None
    strip_link_from_caption: bool | None = None
    delay_min_seconds: int | None = Field(default=None, ge=0, le=3600)
    delay_max_seconds: int | None = Field(default=None, ge=0, le=3600)
    scheduled_at: datetime | None = None


class AutoPostSingleRepostRequest(BaseModel):
    page_id: int
    token_group_id: int | None = None
    token_distribution_mode: TokenDistributionMode | None = None
    content_item_id: int | None = None
    reel_id: int | None = None
    source_item_id: int | None = None
    mode_hint: Literal["repost", "top_views", "latest_posts"] | None = None
    caption_override: str | None = None
    first_chapter_url_override: str | None = None
    comment_enabled: bool = True
    comment_prefix: str = Field(default="FULL STORY", max_length=120)
    comment_mode: CommentMode | None = None
    is_ai_generated: bool | None = None
    strip_link_from_caption: bool | None = None
    cooldown_hours: float | None = Field(default=None, ge=0.0, le=168.0)
    scheduled_at: datetime | None = None


class BulkTopViewRepostRequest(BaseModel):
    token_group_id: int | None = None
    token_distribution_mode: TokenDistributionMode | None = None
    selection_mode: RepostSortMode = "top_views"
    period: Literal["7d", "30d", "all"] = "all"
    page_ids: list[int] = Field(default_factory=list)
    page_group_id: int | None = None
    comment_enabled: bool = True
    comment_prefix: str = Field(default="FULL STORY", max_length=120)
    comment_mode: CommentMode | None = None
    is_ai_generated: bool | None = None
    strip_link_from_caption: bool | None = None
    cooldown_hours: float | None = Field(default=None, ge=0.0, le=168.0)
    delay_min_seconds: int | None = Field(default=None, ge=0, le=3600)
    delay_max_seconds: int | None = Field(default=None, ge=0, le=3600)
    scheduled_at: datetime | None = None


class BulkTopViewPreviewRowOut(BaseModel):
    page_id: int
    page_name: str
    page_group_name: str | None = None
    token_id: int | None = None
    token_name: str | None = None
    effective_status: str
    effective_label: str
    eligible: bool
    skip_reason: str | None = None
    source_kind: RepostSourceKind | None = None
    reel_id: int | None = None
    fb_reel_id: str | None = None
    content_item_id: int | None = None
    published_at: datetime | None = None
    views: int = 0
    has_local_video: bool = False
    will_auto_download: bool = False
    caption_preview: str = ""
    first_chapter_url: str = ""
    permalink_url: str | None = None


class BulkTopViewPreviewResponse(BaseModel):
    token_group_id: int | None = None
    token_group_name: str | None = None
    token_distribution_mode: TokenDistributionMode = "round_robin"
    selection_mode: RepostSortMode = "top_views"
    period: str
    total_pages: int
    eligible_count: int
    ready_local_count: int
    auto_download_count: int
    skipped_locked_count: int
    skipped_no_reel_count: int
    rows: list[BulkTopViewPreviewRowOut] = Field(default_factory=list)


class AutoPostItemOut(BaseModel):
    id: int
    campaign_id: int
    page_id: int
    page_name: str
    fb_page_id: str
    token_id: int | None = None
    token_name: str | None = None
    content_item_id: int | None = None
    content_title: str | None = None
    source_id: int | None = None
    reel_id: int | None = None
    video_path: str
    video_filename: str
    caption_used: str
    first_chapter_url: str
    comment_text: str | None = None
    is_repost: bool = False
    status: AutoPostItemStatus
    fb_reel_id: str | None = None
    permalink_url: str | None = None
    comment_id: str | None = None
    comment_error: str | None = None
    avatar_updated: bool = False
    avatar_error: str | None = None
    error_type: AutoPostErrorType
    error_message: str | None = None
    published_at: datetime | None = None
    created_at: datetime
    active_phase: ItemActivePhase = "idle"
    progress_percent: int | None = None
    estimated_total_seconds: float | None = None
    estimated_remaining_seconds: float | None = None
    delay_remaining_seconds: float | None = None
    delay_total_seconds: float | None = None
    stage_label: str | None = None
    failover_note: str | None = None


class AutoPostCampaignOut(BaseModel):
    id: int
    name: str
    mode: AutoPostMode
    token_group_id: int | None = None
    token_group_name: str | None = None
    cooldown_hours: float
    comment_enabled: bool
    comment_prefix: str
    comment_mode: CommentMode = "after_all"
    is_ai_generated: bool = False
    strip_link_from_caption: bool = False
    token_distribution_mode: TokenDistributionMode = "round_robin"
    delay_min_seconds: int
    delay_max_seconds: int
    scheduled_at: datetime | None = None
    status: CampaignStatus
    queue_position: int | None = None
    total_items: int
    succeeded_items: int
    failed_items: int
    skipped_items: int
    started_at: datetime | None = None
    finished_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    runtime_activity: RuntimeActivityType = "idle"
    runtime_message: str | None = None
    active_item_id: int | None = None
    active_progress_percent: int | None = None
    active_estimated_remaining_seconds: float | None = None
    delay_remaining_seconds: float | None = None
    delay_total_seconds: float | None = None
    server_time: datetime | None = None
    items: list[AutoPostItemOut] = Field(default_factory=list)


class BulkDeleteAutoPostItemsRequest(BaseModel):
    item_ids: list[int] = Field(..., min_length=1, max_length=100)
    remove_local_if_missing_on_fb: bool = False

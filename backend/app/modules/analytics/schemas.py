from datetime import datetime
from typing import Any, Literal
from pydantic import BaseModel, Field


# --- Page Groups ---


class PageGroupCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=500)
    color: str = Field(default="#10b981", max_length=32)
    sort_order: int = 0


class PageGroupUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=500)
    color: str | None = Field(default=None, max_length=32)
    sort_order: int | None = None


class PageGroupOut(BaseModel):
    id: int
    name: str
    description: str | None = None
    color: str
    sort_order: int
    page_count: int = 0
    ready_count: int = 0
    locked_count: int = 0
    total_reel_views: int = 0
    created_at: datetime
    updated_at: datetime


class BulkAssignPageGroupRequest(BaseModel):
    page_ids: list[int] = Field(..., min_length=1)
    page_group_id: int | None = None


# --- Effective Page Status & Locking ---


PageStatusLiteral = Literal[
    "ready",
    "partial_token_lock",
    "locked_by_token",
    "locked_manual",
    "locked_post_cooldown",
    "locked_post_error",
    "unavailable",
]


class TokenLockNoteOut(BaseModel):
    token_id: int
    token_name: str
    group_name: str | None = None
    lock_source: str | None = None
    lock_reason: str | None = None
    locked_at: datetime | None = None
    note: str


class PageEffectiveStatusOut(BaseModel):
    status: PageStatusLiteral
    label: str
    can_manual_unlock: bool
    active_token_count: int
    total_enabled_token_count: int
    locked_tokens: list[TokenLockNoteOut] = Field(default_factory=list)
    lock_type: str = "none"
    locked_at: datetime | None = None
    locked_until: datetime | None = None
    remaining_minutes: int | None = None
    lock_reason: str | None = None


class PageLockRequest(BaseModel):
    duration_hours: float | None = Field(default=None, gt=0, le=720)
    reason: str | None = Field(default=None, max_length=500)


class BulkPageLockRequest(BaseModel):
    page_ids: list[int] = Field(..., min_length=1)
    duration_hours: float | None = Field(default=None, gt=0, le=720)
    reason: str | None = Field(default=None, max_length=500)


class BulkPageUnlockRequest(BaseModel):
    page_ids: list[int] = Field(..., min_length=1)


class BulkActionResponse(BaseModel):
    affected_count: int
    skipped_count: int = 0
    message: str


class PageVerifyUnlockResponse(BaseModel):
    page: "AnalyticsPageSummaryOut"
    verified: bool
    unlocked: bool
    message: str
    error: str | None = None


# --- Analytics Page Summaries & Reels ---


class PageLinkedTokenOut(BaseModel):
    token_id: int
    token_name: str
    group_name: str | None = None
    group_color: str | None = None
    priority: int = 1
    is_enabled: bool = True
    is_locked: bool = False
    fb_user_id: str | None = None
    can_remote_unassign: bool = False
    remote_unassign_via: str | None = None


class AnalyticsPageSummaryOut(BaseModel):
    id: int
    fb_page_id: str
    name: str
    category: str | None = None
    avatar_url: str | None = None
    page_url: str
    followers_count: int = 0
    fan_count: int = 0
    page_group_id: int | None = None
    page_group_name: str | None = None
    page_group_color: str | None = None
    reels_count: int = 0
    total_reel_views: int = 0
    total_reel_engagements: int = 0
    views_delta_24h: int = 0
    viral_reels_count: int = 0
    last_synced_at: datetime | None = None
    last_error: str | None = None
    effective_status: PageEffectiveStatusOut
    linked_tokens: list[PageLinkedTokenOut] = Field(default_factory=list)


class AnalyticsPagesListResponse(BaseModel):
    total_pages: int
    ready_count: int
    partial_token_lock_count: int
    locked_by_token_count: int
    locked_manual_count: int
    locked_cooldown_count: int
    locked_post_error_count: int = 0
    total_reel_views: int
    total_viral_reels: int
    pages: list[AnalyticsPageSummaryOut] = Field(default_factory=list)


class ReelOut(BaseModel):
    id: int
    page_id: int
    fb_reel_id: str
    description: str | None = None
    permalink_url: str | None = None
    thumbnail_url: str | None = None
    length_seconds: float | None = None
    published_at: datetime | None = None
    views: int = 0
    plays: int = 0
    replays: int = 0
    reach: int = 0
    likes: int = 0
    comments: int = 0
    shares: int = 0
    avg_watch_time_ms: int = 0
    engagement_rate: float = 0.0
    views_delta_last: int = 0
    views_delta_24h: int = 0
    is_viral: bool = False
    last_synced_at: datetime | None = None


class PageDetailOut(BaseModel):
    page: AnalyticsPageSummaryOut
    top_reels: list[ReelOut] = Field(default_factory=list)
    reels: list[ReelOut] = Field(default_factory=list)


class GrowthSeriesMeta(BaseModel):
    data_key: str
    reel_id: int
    fb_reel_id: str
    label: str
    color: str
    total_views: int
    views_delta_24h: int
    is_viral: bool


class PageGrowthResponse(BaseModel):
    page_id: int
    mode: Literal["cumulative", "delta"]
    range: Literal["24h", "7d", "30d", "all"]
    snapshot_count: int
    series: list[GrowthSeriesMeta] = Field(default_factory=list)
    points: list[dict[str, Any]] = Field(default_factory=list)


class TopReelItemOut(ReelOut):
    page_name: str
    page_fb_id: str
    page_avatar_url: str | None = None
    page_group_name: str | None = None
    page_group_color: str | None = None


# --- Auto-Sync Settings & Jobs ---


SyncModeLiteral = Literal["fast", "full"]


class AnalyticsSettingsOut(BaseModel):
    auto_sync_enabled: bool
    sync_interval_minutes: int
    reels_limit_per_page: int
    default_sync_mode: SyncModeLiteral = "fast"
    sync_per_token_concurrency: int = 2
    last_auto_sync_at: datetime | None = None
    next_auto_sync_at: datetime | None = None


class AnalyticsSettingsUpdate(BaseModel):
    auto_sync_enabled: bool | None = None
    sync_interval_minutes: int | None = Field(default=None, ge=60, le=1440)
    reels_limit_per_page: int | None = Field(default=None, ge=10, le=100)
    default_sync_mode: SyncModeLiteral | None = None
    sync_per_token_concurrency: int | None = Field(default=None, ge=1, le=4)


class SyncTriggerRequest(BaseModel):
    page_ids: list[int] | None = None
    page_group_id: int | None = None
    sync_mode: SyncModeLiteral | None = None


class SyncJobOut(BaseModel):
    id: int
    trigger_type: str
    scope_label: str
    sync_mode: str = "fast"
    status: str
    total_pages: int
    processed_pages: int
    succeeded_pages: int
    failed_pages: int
    skipped_pages: int
    current_page_name: str | None = None
    error_summary: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    created_at: datetime


# --- Safe Page Detach from Token ---


PageDetachMode = Literal["meta_and_local", "local_only"]
PageDetachPace = Literal["safe", "ultra_safe"]


class PageDetachPreviewRequest(BaseModel):
    page_ids: list[int] = Field(..., min_length=1)


class PageDetachPreviewPageOut(BaseModel):
    page_id: int
    fb_page_id: str
    page_name: str
    avatar_url: str | None = None
    has_active_autopost: bool = False
    bm_conn_id: int | None = None
    business_id: str | None = None
    bm_name: str | None = None
    bm_ownership_type: str | None = None
    can_remove_from_bm: bool = False
    linked_tokens: list[PageLinkedTokenOut] = Field(default_factory=list)


class PageDetachPreviewTokenOut(BaseModel):
    token_id: int
    token_name: str
    group_name: str | None = None
    group_color: str | None = None
    is_locked: bool = False
    fb_user_id: str | None = None
    page_count_in_selection: int = 0
    remote_supported_count: int = 0
    remote_unassign_via: str | None = None


class PageDetachPreviewResponse(BaseModel):
    pages: list[PageDetachPreviewPageOut] = Field(default_factory=list)
    tokens: list[PageDetachPreviewTokenOut] = Field(default_factory=list)
    total_pairs: int = 0
    remote_supported_pairs: int = 0
    local_only_pairs: int = 0
    bm_removable_pages_count: int = 0
    bm_owned_pages_count: int = 0
    max_pairs_per_job: int = 50
    exceeds_batch_limit: bool = False
    estimated_seconds_safe: int = 0
    estimated_seconds_ultra_safe: int = 0
    warnings: list[str] = Field(default_factory=list)


class PageDetachExecuteRequest(BaseModel):
    page_ids: list[int] = Field(..., min_length=1)
    token_ids: list[int] | None = None
    mode: PageDetachMode = "meta_and_local"
    remove_from_bm: bool = False
    pace_preset: PageDetachPace = "safe"
    purge_orphan_pages: bool = True
    reason: str | None = Field(default=None, max_length=500)


class PageDetachItemResultOut(BaseModel):
    action_type: Literal["token_unassign", "bm_remove"] = "token_unassign"
    page_id: int
    fb_page_id: str
    page_name: str
    token_id: int | None = None
    token_name: str
    business_id: str | None = None
    status: Literal["succeeded", "failed", "skipped"]
    remote_removed: bool = False
    bm_removed: bool = False
    page_purged: bool = False
    error_code: int | None = None
    via: str | None = None
    message: str


class PageDetachJobOut(BaseModel):
    id: int
    mode: str
    remove_from_bm: bool = False
    pace_preset: str
    status: str
    total_items: int
    processed_items: int
    succeeded_items: int
    failed_items: int
    skipped_items: int
    current_page_name: str | None = None
    current_token_name: str | None = None
    results: list[PageDetachItemResultOut] = Field(default_factory=list)
    error_summary: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    created_at: datetime


# --- Bulk Delete Reels / Posts on Facebook ---


class BulkDeleteReelsRequest(BaseModel):
    reel_ids: list[int] = Field(..., min_length=1, max_length=100)
    remove_local_if_missing_on_fb: bool = False


class DeletePostItemResultOut(BaseModel):
    target_id: int
    page_id: int | None = None
    page_name: str
    fb_object_id: str | None = None
    title: str
    status: Literal["deleted", "failed", "skipped"]
    removed_on_fb: bool = False
    removed_locally: bool = False
    not_found_on_fb: bool = False
    token_used: str | None = None
    error_code: int | None = None
    message: str


class BulkDeletePostsResponse(BaseModel):
    total_requested: int
    deleted_count: int
    failed_count: int
    skipped_count: int
    aborted_by_rate_limit: bool = False
    results: list[DeletePostItemResultOut] = Field(default_factory=list)
    message: str


# --- Bulk Page Refresh (Delete All Reels + Reset Page State) ---


PageRefreshPace = Literal["safe", "ultra_safe"]


class PageRefreshPreviewRequest(BaseModel):
    page_ids: list[int] = Field(..., min_length=1)


class PageRefreshPreviewPageOut(BaseModel):
    page_id: int
    fb_page_id: str
    page_name: str
    avatar_url: str | None = None
    reels_count: int = 0
    total_reel_views: int = 0
    active_token_count: int = 0
    token_names: list[str] = Field(default_factory=list)
    has_active_autopost: bool = False
    eligible: bool = True
    skip_reason: str | None = None


class PageRefreshPreviewResponse(BaseModel):
    pages: list[PageRefreshPreviewPageOut] = Field(default_factory=list)
    total_pages: int = 0
    eligible_pages: int = 0
    skipped_pages: int = 0
    total_reels_to_delete: int = 0
    estimated_seconds_safe: int = 0
    estimated_seconds_ultra_safe: int = 0
    warnings: list[str] = Field(default_factory=list)


class PageRefreshExecuteRequest(BaseModel):
    page_ids: list[int] = Field(..., min_length=1)
    pace_preset: PageRefreshPace = "safe"
    clear_cooldown_lock: bool = True
    remove_local_if_missing_on_fb: bool = True
    reset_avatar_flag: bool = False
    release_content_ownership: bool = False


class PageRefreshItemResultOut(BaseModel):
    page_id: int
    fb_page_id: str
    page_name: str
    status: Literal["succeeded", "partial", "failed", "skipped"]
    reels_total: int = 0
    reels_deleted: int = 0
    reels_failed: int = 0
    cooldown_cleared: bool = False
    avatar_reset: bool = False
    content_released_count: int = 0
    tokens_used: list[str] = Field(default_factory=list)
    message: str


class PageRefreshJobOut(BaseModel):
    id: int
    status: str
    pace_preset: str
    reset_avatar_flag: bool = False
    release_content_ownership: bool = False
    clear_cooldown_lock: bool = True
    remove_local_if_missing_on_fb: bool = True
    total_pages: int = 0
    processed_pages: int = 0
    succeeded_pages: int = 0
    failed_pages: int = 0
    skipped_pages: int = 0
    total_reels: int = 0
    deleted_reels: int = 0
    failed_reels: int = 0
    skipped_reels: int = 0
    current_page_name: str | None = None
    current_token_name: str | None = None
    results: list[PageRefreshItemResultOut] = Field(default_factory=list)
    error_summary: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    created_at: datetime

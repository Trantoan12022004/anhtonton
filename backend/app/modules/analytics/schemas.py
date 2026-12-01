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


class AnalyticsSettingsOut(BaseModel):
    auto_sync_enabled: bool
    sync_interval_minutes: int
    reels_limit_per_page: int
    last_auto_sync_at: datetime | None = None
    next_auto_sync_at: datetime | None = None


class AnalyticsSettingsUpdate(BaseModel):
    auto_sync_enabled: bool | None = None
    sync_interval_minutes: int | None = Field(default=None, ge=60, le=1440)
    reels_limit_per_page: int | None = Field(default=None, ge=10, le=100)


class SyncTriggerRequest(BaseModel):
    page_ids: list[int] | None = None
    page_group_id: int | None = None


class SyncJobOut(BaseModel):
    id: int
    trigger_type: str
    scope_label: str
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

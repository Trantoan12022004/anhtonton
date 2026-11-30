from datetime import datetime
from typing import Any, Literal
from pydantic import BaseModel, Field


# --- Token Groups ---


class TokenGroupCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=500)
    color: str = Field(default="#6366f1", max_length=32)
    sort_order: int = 0


class TokenGroupUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=500)
    color: str | None = Field(default=None, max_length=32)
    sort_order: int | None = None


class TokenGroupOut(BaseModel):
    id: int
    name: str
    description: str | None = None
    color: str
    sort_order: int
    token_count: int = 0
    locked_token_count: int = 0
    total_page_links: int = 0
    unique_page_count: int = 0
    duplicate_page_ids_in_group: list[str] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


# --- Insights Sample & Verification ---


class InsightMetricSample(BaseModel):
    name: str
    period: str
    value: Any = None
    end_time: str | None = None


class PostCheckResult(BaseModel):
    status: Literal["passed", "failed", "skipped"]
    fb_page_id: str | None = None
    page_name: str | None = None
    post_id: str | None = None
    published: bool = False
    deleted: bool = False
    message: str
    error_code: int | None = None
    checked_at: datetime


class InsightsCheckResult(BaseModel):
    status: Literal["passed", "failed", "skipped"]
    fb_page_id: str | None = None
    page_name: str | None = None
    metrics_tested: list[str] = Field(default_factory=list)
    sample_metrics: list[InsightMetricSample] = Field(default_factory=list)
    message: str
    error_code: int | None = None
    checked_at: datetime


# --- System User Tokens ---


class TokenCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=150)
    access_token: str = Field(..., min_length=10)
    group_id: int | None = None
    app_label: str | None = Field(default=None, max_length=150)


class TokenUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=150)
    group_id: int | None = None
    clear_group: bool = False
    app_label: str | None = Field(default=None, max_length=150)


class TokenOut(BaseModel):
    id: int
    group_id: int | None = None
    group_name: str | None = None
    group_color: str | None = None
    name: str
    app_label: str | None = None
    masked_token: str
    fb_user_id: str | None = None
    fb_user_name: str | None = None
    granted_scopes: list[str] = Field(default_factory=list)
    missing_recommended_scopes: list[str] = Field(default_factory=list)
    status: str
    is_locked: bool
    locked_at: datetime | None = None
    lock_reason: str | None = None
    lock_source: str | None = None
    last_error: str | None = None
    last_synced_at: datetime | None = None
    page_count: int = 0
    enabled_page_count: int = 0
    post_check_status: str = "untested"
    post_check_page_id: str | None = None
    post_check_message: str | None = None
    post_checked_at: datetime | None = None
    insights_check_status: str = "untested"
    insights_check_page_id: str | None = None
    insights_check_message: str | None = None
    insights_sample: list[InsightMetricSample] = Field(default_factory=list)
    insights_checked_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class TokenSyncResponse(BaseModel):
    success: bool
    token: TokenOut
    synced_page_count: int = 0
    added_page_count: int = 0
    removed_page_count: int = 0
    locked_now: bool = False
    error: str | None = None
    warning: str | None = None


class GroupSyncResponse(BaseModel):
    group_id: int
    group_name: str
    total_tokens: int
    synced_count: int
    failed_count: int
    skipped_locked_count: int
    results: list[TokenSyncResponse] = Field(default_factory=list)


class TokenVerifyRequest(BaseModel):
    fb_page_id: str | None = None
    test_post: bool = True
    post_mode: Literal["unpublished", "public"] = "unpublished"
    auto_delete_post: bool = True
    test_insights: bool = True
    auto_lock_on_error: bool = True


class TokenVerifyResponse(BaseModel):
    token_id: int
    token_name: str
    success: bool
    skipped: bool = False
    skip_reason: str | None = None
    locked_now: bool = False
    post_check: PostCheckResult | None = None
    insights_check: InsightsCheckResult | None = None
    token: TokenOut


class TokenBatchVerifyRequest(BaseModel):
    token_ids: list[int] | None = None
    group_id: int | None = None
    include_locked: bool = False
    test_post: bool = True
    post_mode: Literal["unpublished", "public"] = "unpublished"
    auto_delete_post: bool = True
    test_insights: bool = True
    auto_lock_on_error: bool = True


class TokenBatchVerifyResponse(BaseModel):
    total_requested: int
    checked_count: int
    passed_count: int
    failed_count: int
    locked_count: int
    skipped_locked_count: int
    results: list[TokenVerifyResponse] = Field(default_factory=list)


class TokenLockRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=500)


class TokenUnlockRequest(BaseModel):
    verify_after_unlock: bool = False
    fb_page_id: str | None = None
    test_post: bool = True
    post_mode: Literal["unpublished", "public"] = "unpublished"
    auto_delete_post: bool = True
    test_insights: bool = True
    auto_lock_on_error: bool = True


class TokenUnlockResponse(BaseModel):
    token: TokenOut
    verify_result: TokenVerifyResponse | None = None


# --- Pages & Coverage ---


class TokenPageLinkOut(BaseModel):
    link_id: int
    page_id: int
    fb_page_id: str
    name: str
    category: str | None = None
    avatar_url: str | None = None
    followers_count: int = 0
    fan_count: int = 0
    tasks: list[str] = Field(default_factory=list)
    is_enabled: bool = True
    duplicate_in_group: bool = False
    last_synced_at: datetime | None = None


class TokenPageToggleRequest(BaseModel):
    is_enabled: bool


class PageTokenAssignmentOut(BaseModel):
    token_id: int
    token_name: str
    group_id: int | None = None
    group_name: str | None = None
    group_color: str | None = None
    app_label: str | None = None
    is_enabled: bool
    is_locked: bool
    locked_at: datetime | None = None
    post_check_status: str
    insights_check_status: str
    tasks: list[str] = Field(default_factory=list)


class PageMasterOut(BaseModel):
    id: int
    fb_page_id: str
    name: str
    category: str | None = None
    avatar_url: str | None = None
    followers_count: int = 0
    fan_count: int = 0
    token_count: int
    enabled_token_count: int
    active_token_count: int
    locked_token_count: int
    expected_token_count: int
    coverage_status: Literal["complete", "missing", "excess_or_duplicate"]
    duplicate_group_names: list[str] = Field(default_factory=list)
    missing_group_names: list[str] = Field(default_factory=list)
    assignments: list[PageTokenAssignmentOut] = Field(default_factory=list)


class PagesOverviewResponse(BaseModel):
    expected_token_count: int
    total_pages: int
    complete_count: int
    missing_count: int
    excess_or_duplicate_count: int
    pages_with_locked_tokens: int
    pages: list[PageMasterOut] = Field(default_factory=list)


# --- BM Admin Center (Independent Tab) ---


class BmConnectionCreate(BaseModel):
    name: str | None = Field(default=None, max_length=150)
    access_token: str = Field(..., min_length=10)
    business_id: str | None = Field(default=None, max_length=512)


class BmConnectionUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=150)
    access_token: str | None = Field(default=None, min_length=10)


class BmConnectionOut(BaseModel):
    id: int
    name: str
    business_id: str
    business_name: str
    admin_fb_user_id: str
    admin_fb_user_name: str
    admin_role: str
    primary_app_id: str | None = None
    primary_app_name: str | None = None
    masked_token: str
    granted_scopes: list[str] = Field(default_factory=list)
    status: str
    is_locked: bool
    lock_reason: str | None = None
    last_error: str | None = None
    last_synced_at: datetime | None = None
    total_system_users: int = 0
    total_apps: int = 0
    total_pages: int = 0
    unassigned_pages_count: int = 0
    excluded_pages_count: int = 0
    created_at: datetime
    updated_at: datetime


class BmSyncResponse(BaseModel):
    connection: BmConnectionOut
    system_users_count: int
    apps_count: int
    pages_count: int
    unassigned_pages_count: int
    excluded_pages_count: int
    message: str


class BmAppAssignedUserOut(BaseModel):
    user_id: str
    name: str
    tasks: list[str] = Field(default_factory=list)


class BmAppOut(BaseModel):
    id: int
    bm_id: int
    fb_app_id: str
    name: str
    ownership_type: str
    link: str | None = None
    icon_url: str | None = None
    is_primary_admin_app: bool = False
    has_app_secret: bool = False
    masked_app_secret: str | None = None
    app_secret_verified: bool = False
    assigned_users: list[BmAppAssignedUserOut] = Field(default_factory=list)
    last_synced_at: datetime | None = None


class BmAppCreateRequest(BaseModel):
    fb_app_id: str = Field(..., min_length=3, max_length=64)


class BmAppSecretSaveRequest(BaseModel):
    app_secret: str = Field(..., min_length=8, max_length=256)
    verify_with_meta: bool = True


class BmAppUserActionRequest(BaseModel):
    fb_system_user_id: str = Field(..., min_length=1, max_length=64)
    tasks: list[str] = Field(default_factory=lambda: ["MANAGE"])


class BmSystemUserPageAssetOut(BaseModel):
    fb_page_id: str
    name: str
    followers_count: int = 0
    ownership_type: str = "owned"
    tasks: list[str] = Field(default_factory=list)
    is_excluded: bool = False


class BmSystemUserAppAssetOut(BaseModel):
    fb_app_id: str
    name: str
    ownership_type: str = "owned"
    tasks: list[str] = Field(default_factory=list)


class BmSystemUserOut(BaseModel):
    id: int
    bm_id: int
    fb_system_user_id: str
    name: str
    role: str
    meta_created_time: str | None = None
    pages_count: int = 0
    apps_count: int = 0
    pages: list[BmSystemUserPageAssetOut] = Field(default_factory=list)
    apps: list[BmSystemUserAppAssetOut] = Field(default_factory=list)
    last_synced_at: datetime | None = None


class BmSystemUserCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=150)
    role: Literal["EMPLOYEE", "ADMIN"] = "EMPLOYEE"


class BmGenTokenRequest(BaseModel):
    fb_app_id: str = Field(..., min_length=1, max_length=64)
    scopes: list[str] = Field(
        default_factory=lambda: [
            "pages_show_list",
            "pages_read_engagement",
            "pages_manage_posts",
            "pages_manage_metadata",
            "read_insights",
            "business_management",
        ]
    )
    app_secret_override: str | None = None
    expiring_token: bool = False


class BmGenTokenResponse(BaseModel):
    fb_system_user_id: str
    system_user_name: str
    fb_app_id: str
    app_name: str
    scopes: list[str]
    access_token: str
    masked_token: str


class BmPageAssignedUserOut(BaseModel):
    fb_system_user_id: str
    name: str
    role: str = "EMPLOYEE"
    tasks: list[str] = Field(default_factory=list)


class BmPageOut(BaseModel):
    id: int
    bm_id: int
    fb_page_id: str
    name: str
    category: str | None = None
    avatar_url: str | None = None
    followers_count: int = 0
    fan_count: int = 0
    ownership_type: str
    assigned_users: list[BmPageAssignedUserOut] = Field(default_factory=list)
    assigned_count: int = 0
    is_unassigned: bool = True
    is_excluded: bool = False
    excluded_at: datetime | None = None
    excluded_reason: str | None = None
    last_synced_at: datetime | None = None


class BmPageExcludeRequest(BaseModel):
    exclude: bool = True
    reason: str | None = Field(default=None, max_length=300)


class BmPagesBulkExcludeRequest(BaseModel):
    fb_page_ids: list[str] = Field(..., min_length=1)
    exclude: bool = True
    reason: str | None = Field(default=None, max_length=300)


class BmPagesBulkAssignRequest(BaseModel):
    fb_system_user_id: str = Field(..., min_length=1, max_length=64)
    fb_page_ids: list[str] = Field(..., min_length=1)
    tasks: list[str] = Field(
        default_factory=lambda: ["MANAGE", "CREATE_CONTENT", "MODERATE", "ADVERTISE", "ANALYZE"]
    )
    delay_seconds: float = Field(default=2.5, ge=0.0, le=15.0)


class BmPagesBulkRemoveRequest(BaseModel):
    fb_system_user_id: str = Field(..., min_length=1, max_length=64)
    fb_page_ids: list[str] = Field(..., min_length=1)
    delay_seconds: float = Field(default=2.5, ge=0.0, le=15.0)


class BmPageMutationItemResult(BaseModel):
    fb_page_id: str
    page_name: str
    status: Literal["succeeded", "failed", "stopped"]
    message: str


class BmPagesBatchResultOut(BaseModel):
    action: Literal["assign", "remove"]
    fb_system_user_id: str
    system_user_name: str
    total_requested: int
    succeeded_count: int
    failed_count: int
    stopped_count: int
    stopped_due_to_block: bool = False
    stop_reason: str | None = None
    results: list[BmPageMutationItemResult] = Field(default_factory=list)

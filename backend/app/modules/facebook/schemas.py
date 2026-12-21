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
    last_auto_post_date: str | None = None
    last_auto_post_campaign_id: int | None = None
    last_auto_post_at: datetime | None = None
    used_today: bool = False
    days_rested: int | None = None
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
    priority: int = 1
    role_label: str = "Chính"
    duplicate_in_group: bool = False
    last_synced_at: datetime | None = None


class TokenPageToggleRequest(BaseModel):
    is_enabled: bool


class PageTokenPriorityUpdateRequest(BaseModel):
    token_ids_in_order: list[int] = Field(..., min_length=1)


class TokenPromotePrimaryResponse(BaseModel):
    token_id: int
    token_name: str
    updated_pages_count: int
    message: str


class TokenDailyUsageResetResponse(BaseModel):
    reset_count: int
    message: str


class PageTokenAssignmentOut(BaseModel):
    token_id: int
    token_name: str
    group_id: int | None = None
    group_name: str | None = None
    group_color: str | None = None
    app_label: str | None = None
    is_enabled: bool
    priority: int = 1
    role_label: str = "Chính"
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
    avatar_auto_set_at: datetime | None = None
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


# --- BM Read-Only Directory & Local Exclusion (Independent Tab) ---


class BmConnectionCreate(BaseModel):
    name: str | None = Field(default=None, max_length=150)
    access_token: str = Field(..., min_length=10)
    business_id: str | None = Field(default=None, max_length=512)
    exchange_long_lived: bool = False
    fb_app_id: str | None = Field(default=None, max_length=64)
    app_secret: str | None = Field(default=None, max_length=256)


class BmConnectionUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=150)
    access_token: str | None = Field(default=None, min_length=10)
    exchange_long_lived: bool = False
    fb_app_id: str | None = Field(default=None, max_length=64)
    app_secret: str | None = Field(default=None, max_length=256)


class BmConnectionOut(BaseModel):
    id: int
    name: str
    business_id: str
    business_name: str
    admin_fb_user_id: str
    admin_fb_user_name: str
    admin_role: str
    is_human_admin: bool = False
    masked_token: str
    granted_scopes: list[str] = Field(default_factory=list)
    status: str
    is_locked: bool
    lock_reason: str | None = None
    last_error: str | None = None
    last_synced_at: datetime | None = None
    total_system_users: int = 0
    total_pages: int = 0
    unassigned_pages_count: int = 0
    excluded_pages_count: int = 0
    created_at: datetime
    updated_at: datetime


class BmSyncResponse(BaseModel):
    connection: BmConnectionOut
    system_users_count: int
    pages_count: int
    unassigned_pages_count: int
    excluded_pages_count: int
    message: str


class BmSystemUserPageAssetOut(BaseModel):
    fb_page_id: str
    name: str
    followers_count: int = 0
    ownership_type: str = "owned"
    tasks: list[str] = Field(default_factory=list)
    is_excluded: bool = False


class BmSystemUserOut(BaseModel):
    id: int
    bm_id: int
    fb_system_user_id: str
    name: str
    role: str
    meta_created_time: str | None = None
    pages_count: int = 0
    pages: list[BmSystemUserPageAssetOut] = Field(default_factory=list)
    last_synced_at: datetime | None = None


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


# --- Safe Bulk Page Assign to Token (POST /{page_id}/assigned_users & Graph Batch API) ---


PageAssignPace = Literal["batch_fast", "safe", "ultra_safe"]
PageAssignDistributionMode = Literal["all_to_all", "distribute_balanced"]


class AssignablePageOut(BaseModel):
    fb_page_id: str
    page_id: int | None = None
    name: str
    avatar_url: str | None = None
    followers_count: int = 0
    bm_id: int | None = None
    bm_name: str | None = None
    business_id: str | None = None
    ownership_type: str | None = None
    is_excluded: bool = False
    linked_token_ids: list[int] = Field(default_factory=list)
    assigned_su_ids: list[str] = Field(default_factory=list)


class AssignableTokenOut(BaseModel):
    token_id: int
    token_name: str
    group_name: str | None = None
    group_color: str | None = None
    fb_user_id: str | None = None
    is_locked: bool = False
    page_count: int = 0
    can_remote_assign: bool = False
    remote_assign_via: str | None = None
    bm_conn_id: int | None = None
    business_id: str | None = None


class AssignableCatalogResponse(BaseModel):
    pages: list[AssignablePageOut] = Field(default_factory=list)
    tokens: list[AssignableTokenOut] = Field(default_factory=list)
    has_active_bm_admin: bool = False


class PageAssignPreviewRequest(BaseModel):
    fb_page_ids: list[str] = Field(..., min_length=1, max_length=500)
    token_ids: list[int] = Field(..., min_length=1, max_length=50)
    distribution_mode: PageAssignDistributionMode = "all_to_all"
    max_pages_per_token: int = Field(default=100, ge=1, le=500)


class PageAssignPreviewPairOut(BaseModel):
    fb_page_id: str
    page_name: str
    token_id: int
    token_name: str
    fb_user_id: str | None = None
    already_assigned: bool = False
    can_remote_assign: bool = False
    remote_assign_via: str | None = None
    business_id: str | None = None


class PageAssignPreviewResponse(BaseModel):
    pairs: list[PageAssignPreviewPairOut] = Field(default_factory=list)
    total_requested_pairs: int = 0
    new_pairs_count: int = 0
    already_assigned_count: int = 0
    remote_supported_count: int = 0
    missing_bm_count: int = 0
    skipped_by_cap_count: int = 0
    distribution_mode: PageAssignDistributionMode = "all_to_all"
    max_pages_per_token: int = 100
    max_pairs_per_job: int = 500
    exceeds_batch_limit: bool = False
    estimated_seconds_batch_fast: int = 0
    estimated_seconds_safe: int = 0
    estimated_seconds_ultra_safe: int = 0
    warnings: list[str] = Field(default_factory=list)


class PageAssignExecuteRequest(BaseModel):
    fb_page_ids: list[str] = Field(..., min_length=1, max_length=500)
    token_ids: list[int] = Field(..., min_length=1, max_length=50)
    tasks: list[str] = Field(
        default_factory=lambda: ["MANAGE", "CREATE_CONTENT", "MODERATE", "ADVERTISE", "ANALYZE"]
    )
    pace_preset: PageAssignPace = "safe"
    distribution_mode: PageAssignDistributionMode = "all_to_all"
    max_pages_per_token: int = Field(default=100, ge=1, le=500)
    auto_sync_tokens: bool = True


class PageAssignItemResultOut(BaseModel):
    fb_page_id: str
    page_name: str
    token_id: int
    token_name: str
    status: Literal["succeeded", "failed", "skipped"]
    remote_assigned: bool = False
    error_code: int | None = None
    via: str | None = None
    message: str


class PageAssignJobOut(BaseModel):
    id: int
    pace_preset: str
    tasks: list[str] = Field(default_factory=list)
    status: str
    total_items: int
    processed_items: int
    succeeded_items: int
    failed_items: int
    skipped_items: int
    current_page_name: str | None = None
    current_token_name: str | None = None
    results: list[PageAssignItemResultOut] = Field(default_factory=list)
    error_summary: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    created_at: datetime


# --- BM Apps & 1-Click Auto-Provision System User Token (Way 2: EMPLOYEE default) ---


class BmAppOut(BaseModel):
    id: int
    bm_id: int
    fb_app_id: str
    name: str
    ownership_type: str = "owned"
    link: str | None = None
    icon_url: str | None = None
    has_app_secret: bool = False
    masked_app_secret: str | None = None
    app_secret_verified: bool = False
    last_synced_at: datetime | None = None


class BmAppSecretSaveRequest(BaseModel):
    app_secret: str = Field(..., min_length=8, max_length=256)
    app_name: str | None = Field(default=None, max_length=200)


class BmAutoProvisionTokenRequest(BaseModel):
    fb_app_id: str = Field(..., min_length=4, max_length=64)
    app_secret: str | None = Field(default=None, max_length=256)
    save_app_secret: bool = True
    app_name: str | None = Field(default=None, max_length=200)
    system_user_mode: Literal["create", "existing"] = "create"
    new_system_user_name: str | None = Field(default=None, max_length=120)
    new_system_user_role: Literal["EMPLOYEE", "ADMIN"] = "EMPLOYEE"
    existing_system_user_id: str | None = Field(default=None, max_length=64)
    token_name: str | None = Field(default=None, max_length=150)
    group_id: int | None = None
    scopes: list[str] = Field(
        default_factory=lambda: [
            "pages_show_list",
            "pages_read_engagement",
            "pages_manage_posts",
            "pages_manage_metadata",
            "pages_read_user_content",
            "read_insights",
        ]
    )
    assign_pages_mode: Literal["none", "unassigned_n", "explicit"] = "none"
    assign_page_count: int = Field(default=100, ge=0, le=500)
    fb_page_ids: list[str] = Field(default_factory=list, max_length=500)
    tasks: list[str] = Field(
        default_factory=lambda: ["MANAGE", "CREATE_CONTENT", "MODERATE", "ADVERTISE", "ANALYZE"]
    )
    pace_preset: PageAssignPace = "batch_fast"
    auto_sync_tokens: bool = True


class BmAutoProvisionTokenResponse(BaseModel):
    token: TokenOut
    system_user_id: str
    system_user_name: str
    system_user_created: bool = False
    fb_app_id: str
    masked_generated_token: str
    assign_job: PageAssignJobOut | None = None
    assigned_pages_queued: int = 0
    warnings: list[str] = Field(default_factory=list)
    message: str


# --- Token & Suspended Page Error History Logs ---


TokenErrorEventType = Literal[
    "page_suspended_purged",
    "page_suspended_locked",
    "page_access_lost",
    "token_locked",
    "page_error_368",
]


class TokenErrorLogOut(BaseModel):
    id: int
    event_type: str
    source: str
    token_id: int | None = None
    token_name: str | None = None
    fb_page_id: str | None = None
    page_name: str | None = None
    campaign_id: int | None = None
    error_code: int | None = None
    error_subcode: int | None = None
    error_message: str
    action_taken: str
    created_at: datetime


class TokenErrorLogListResponse(BaseModel):
    total: int
    purged_pages_count: int
    token_locked_count: int
    page_368_count: int
    access_lost_count: int
    items: list[TokenErrorLogOut] = Field(default_factory=list)


class TokenErrorLogClearResponse(BaseModel):
    deleted_count: int
    message: str

from pydantic import BaseModel, Field


class LicenseEntitlementsOut(BaseModel):
    auto_reels_daily_limit: int = 50
    auto_reels_max_urls_per_job: int = 8
    auto_reels_max_presets_per_job: int = 2
    max_concurrency: int = 2
    allow_enhance_hd_fast: bool = True
    allow_ai_subtitles: bool = True
    allow_full_features: bool = False
    stories_daily_limit: int = 50
    offline_grace_hours: int = 24


class LicenseUsageTodayOut(BaseModel):
    date_vn: str
    auto_reels_links: int = 0
    auto_reels_jobs: int = 0
    stories_scraped: int = 0
    videos_rendered: int = 0


class LicensePlanOut(BaseModel):
    plan_code: str
    name: str
    duration_days: int
    price_label: str = ""
    description: str = ""
    is_active: bool = True
    sort_order: int = 1
    tier: str = "basic"
    entitlements: LicenseEntitlementsOut = Field(default_factory=LicenseEntitlementsOut)


class LicenseStatusOut(BaseModel):
    machine_id: str
    device_name: str
    app_edition: str
    app_version: str
    status: str  # unlicensed | pending | active | expired | revoked | rejected
    is_unlocked: bool
    full_features_enabled: bool = False
    enforcement_enabled: bool
    sheet_configured: bool
    offline_grace_active: bool = False
    clock_tampered: bool = False
    days_remaining: int | None = None
    plan_code: str | None = None
    plan_name: str | None = None
    plan_days: int | None = None
    tier: str | None = None
    entitlements: LicenseEntitlementsOut | None = None
    usage_today: LicenseUsageTodayOut | None = None
    user_name: str | None = None
    contact: str | None = None
    user_note: str | None = None
    admin_note: str | None = None
    requested_at: str | None = None
    activated_at: str | None = None
    expires_at: str | None = None
    revoked_at: str | None = None
    pending_renewal_plan: str | None = None
    pending_renewal_days: int | None = None
    pending_renewal_at: str | None = None
    last_verified_at: str | None = None
    message: str | None = None


class LicenseRequestIn(BaseModel):
    plan_code: str = Field(default="basic_30d", min_length=1, max_length=64)
    user_name: str = Field(..., min_length=1, max_length=120)
    contact: str = Field(..., min_length=1, max_length=120)
    user_note: str | None = Field(default=None, max_length=500)


class LicensePlansResponse(BaseModel):
    plans: list[LicensePlanOut]
    sheet_configured: bool
    from_fallback: bool = False

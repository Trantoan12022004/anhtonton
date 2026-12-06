from pydantic import BaseModel, Field


class LicensePlanOut(BaseModel):
    plan_code: str
    name: str
    duration_days: int
    price_label: str = ""
    description: str = ""
    is_active: bool = True
    sort_order: int = 1


class LicenseStatusOut(BaseModel):
    machine_id: str
    device_name: str
    app_edition: str
    app_version: str
    status: str  # unlicensed | pending | active | expired | revoked | rejected
    is_unlocked: bool
    enforcement_enabled: bool
    sheet_configured: bool
    offline_grace_active: bool = False
    clock_tampered: bool = False
    days_remaining: int | None = None
    plan_code: str | None = None
    plan_name: str | None = None
    plan_days: int | None = None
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
    plan_code: str = Field(default="plan_30d", min_length=1, max_length=64)
    user_name: str = Field(..., min_length=1, max_length=120)
    contact: str = Field(..., min_length=1, max_length=120)
    user_note: str | None = Field(default=None, max_length=500)


class LicensePlansResponse(BaseModel):
    plans: list[LicensePlanOut]
    sheet_configured: bool
    from_fallback: bool = False

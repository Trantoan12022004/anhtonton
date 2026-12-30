import asyncio
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import logging
import math
from typing import Any
from fastapi import Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.security import decrypt_secret
from app.modules.license.entitlements import (
    TIER_DEFAULT_ENTITLEMENTS,
    TIER_LABELS,
    canonicalize_entitlements_json,
    migrate_legacy_plan_code,
    normalize_tier,
    resolve_entitlements_dict,
)
from app.modules.license.machine_id import get_machine_identity
from app.modules.license.models import LicenseState, LicenseUsageDaily
from app.modules.license.schemas import (
    LicenseEntitlementsOut,
    LicensePlanOut,
    LicensePlansResponse,
    LicenseRequestIn,
    LicenseStatusOut,
    LicenseUsageTodayOut,
)
from app.modules.license.sheets_license_client import (
    LicenseSheetClient,
    LicenseSheetError,
    compute_autoreels_log_hmac,
    compute_posting_config_hmac,
    compute_usage_report_hmac,
    get_license_sheet_client,
    verify_license_hmac,
)

logger = logging.getLogger(__name__)
_telemetry_tasks: set[asyncio.Task[Any]] = set()
_last_synced_posting_config_hash: str | None = None

VN_TZ = timezone(timedelta(hours=7))


def _ent_out(tier: str, raw: Any = None) -> LicenseEntitlementsOut:
    return LicenseEntitlementsOut(**resolve_entitlements_dict(tier, raw))


DEFAULT_PLANS: list[LicensePlanOut] = [
    LicensePlanOut(
        plan_code="trial_1d",
        name="Dùng thử (Trial)",
        duration_days=1,
        price_label="Miễn phí",
        description="Trải nghiệm nhanh Auto Reels trong 24h",
        is_active=True,
        sort_order=1,
        tier="trial",
        entitlements=_ent_out("trial"),
    ),
    LicensePlanOut(
        plan_code="basic_30d",
        name="Basic · 1 Tháng",
        duration_days=30,
        price_label="299.000đ",
        description="Phù hợp cá nhân (50 link/ngày, 2 luồng)",
        is_active=True,
        sort_order=2,
        tier="basic",
        entitlements=_ent_out("basic"),
    ),
    LicensePlanOut(
        plan_code="basic_90d",
        name="Basic · 3 Tháng",
        duration_days=90,
        price_label="687.000đ",
        description="Tiết kiệm 210.000đ (~229k/tháng)",
        is_active=True,
        sort_order=3,
        tier="basic",
        entitlements=_ent_out("basic"),
    ),
    LicensePlanOut(
        plan_code="basic_180d",
        name="Basic · 6 Tháng",
        duration_days=180,
        price_label="1.134.000đ",
        description="Tiết kiệm 660.000đ (~189k/tháng)",
        is_active=True,
        sort_order=4,
        tier="basic",
        entitlements=_ent_out("basic"),
    ),
    LicensePlanOut(
        plan_code="pro_30d",
        name="Pro · 1 Tháng",
        duration_days=30,
        price_label="599.000đ",
        description="Gói chủ lực (150 link/ngày, 5 luồng)",
        is_active=True,
        sort_order=5,
        tier="pro",
        entitlements=_ent_out("pro"),
    ),
    LicensePlanOut(
        plan_code="pro_90d",
        name="Pro · 3 Tháng",
        duration_days=90,
        price_label="1.347.000đ",
        description="Tiết kiệm 450.000đ (~449k/tháng)",
        is_active=True,
        sort_order=6,
        tier="pro",
        entitlements=_ent_out("pro"),
    ),
    LicensePlanOut(
        plan_code="pro_180d",
        name="Pro · 6 Tháng",
        duration_days=180,
        price_label="2.154.000đ",
        description="Tiết kiệm 1.440.000đ (~359k/tháng)",
        is_active=True,
        sort_order=7,
        tier="pro",
        entitlements=_ent_out("pro"),
    ),
    LicensePlanOut(
        plan_code="studio_30d",
        name="Studio · 1 Tháng",
        duration_days=30,
        price_label="999.000đ",
        description="Không giới hạn, tối đa 8 luồng song song & mở Bản Full",
        is_active=True,
        sort_order=8,
        tier="studio",
        entitlements=_ent_out("studio"),
    ),
    LicensePlanOut(
        plan_code="studio_90d",
        name="Studio · 3 Tháng",
        duration_days=90,
        price_label="2.247.000đ",
        description="Tiết kiệm 750.000đ (~749k/tháng)",
        is_active=True,
        sort_order=9,
        tier="studio",
        entitlements=_ent_out("studio"),
    ),
    LicensePlanOut(
        plan_code="studio_180d",
        name="Studio · 6 Tháng",
        duration_days=180,
        price_label="3.594.000đ",
        description="Tiết kiệm 2.400.000đ (~599k/tháng)",
        is_active=True,
        sort_order=10,
        tier="studio",
        entitlements=_ent_out("studio"),
    ),
]

CLOCK_DRIFT_TOLERANCE = timedelta(minutes=5)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def vn_today_str(now_utc: datetime | None = None) -> str:
    base = now_utc or _utcnow()
    return base.astimezone(VN_TZ).strftime("%Y-%m-%d")


def _iso_utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _parse_iso_dt(raw: str | None) -> datetime | None:
    if not raw:
        return None
    text = str(raw).strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _compute_local_integrity_sig(state: LicenseState, signing_secret: str) -> str:
    key = f"autoreel-local-license:{state.machine_id}:{signing_secret or ''}".encode("utf-8")
    payload = "|".join(
        [
            str(state.machine_id or "").strip(),
            str(state.status or "").strip(),
            str(state.plan_code or "").strip(),
            str(state.tier or "").strip(),
            str(state.entitlements_json or "").strip(),
            str(state.sig_version or 1),
            str(state.activated_at or "").strip(),
            str(state.expires_at or "").strip(),
            str(state.revoked_at or "").strip(),
            str(state.last_verified_at or "").strip(),
            str(state.last_server_time or "").strip(),
            str(state.server_signature or "").strip(),
        ]
    ).encode("utf-8")
    return hmac.new(key, payload, hashlib.sha256).hexdigest()


def _get_or_create_state_row(db: Session, machine_id: str, device_name: str) -> LicenseState:
    row = db.get(LicenseState, 1)
    if row is None:
        row = LicenseState(
            id=1,
            machine_id=machine_id,
            device_name=device_name,
            status="unlicensed",
        )
        db.add(row)
        db.commit()
        db.refresh(row)
    return row


def _resolve_state_tier_and_entitlements(
    state: LicenseState | None,
) -> tuple[str, dict[str, Any], str | None, str | None]:
    """Return (effective_tier, entitlements_dict, display_plan_code, display_plan_name)."""
    if state is None:
        tier = "trial"
        return tier, resolve_entitlements_dict(tier, None), None, None

    mig_code, mig_name, mig_tier = migrate_legacy_plan_code(state.plan_code, state.plan_name)
    raw_tier = state.tier or mig_tier
    if state.status in {"unlicensed", "pending", "rejected", "revoked"} and not state.plan_code and not state.tier:
        tier = "trial"
    else:
        tier = normalize_tier(raw_tier, mig_code or state.plan_code)
    ent_dict = resolve_entitlements_dict(tier, state.entitlements_json)
    return tier, ent_dict, mig_code, mig_name


def _get_or_create_usage_row(
    db: Session,
    *,
    machine_id: str,
    date_vn: str,
    commit: bool = False,
) -> LicenseUsageDaily:
    mid = machine_id.strip().upper()
    row = db.execute(
        select(LicenseUsageDaily).where(
            LicenseUsageDaily.date_vn == date_vn,
            LicenseUsageDaily.machine_id == mid,
        )
    ).scalar_one_or_none()
    if row is None:
        row = LicenseUsageDaily(
            date_vn=date_vn,
            machine_id=mid,
            auto_reels_links=0,
            auto_reels_jobs=0,
            stories_scraped=0,
            videos_rendered=0,
        )
        db.add(row)
        if commit:
            db.commit()
            db.refresh(row)
        else:
            db.flush()
    return row


def _sync_today_usage_from_server(
    db: Session,
    machine_id: str,
    today_usage: dict[str, Any] | None,
) -> None:
    if not isinstance(today_usage, dict):
        return
    day = str(today_usage.get("date_vn") or vn_today_str()).strip() or vn_today_str()
    row = _get_or_create_usage_row(db, machine_id=machine_id, date_vn=day, commit=False)
    row.auto_reels_links = max(row.auto_reels_links, max(0, int(today_usage.get("auto_reels_links") or 0)))
    row.auto_reels_jobs = max(row.auto_reels_jobs, max(0, int(today_usage.get("auto_reels_jobs") or 0)))
    row.stories_scraped = max(row.stories_scraped, max(0, int(today_usage.get("stories_scraped") or 0)))
    row.videos_rendered = max(row.videos_rendered, max(0, int(today_usage.get("videos_rendered") or 0)))


def get_today_usage_out(db: Session) -> LicenseUsageTodayOut:
    machine_id, _ = get_machine_identity()
    day = vn_today_str()
    row = db.execute(
        select(LicenseUsageDaily).where(
            LicenseUsageDaily.date_vn == day,
            LicenseUsageDaily.machine_id == machine_id.upper(),
        )
    ).scalar_one_or_none()
    if row is None:
        return LicenseUsageTodayOut(date_vn=day)
    return LicenseUsageTodayOut(
        date_vn=row.date_vn,
        auto_reels_links=row.auto_reels_links,
        auto_reels_jobs=row.auto_reels_jobs,
        stories_scraped=row.stories_scraped,
        videos_rendered=row.videos_rendered,
    )


def _apply_server_payload_to_state(
    db: Session,
    machine_id: str,
    device_name: str,
    lic_data: dict[str, Any],
    server_time: str,
    server_signature: str,
    settings: Settings,
    now_utc: datetime,
    *,
    sig_version: int = 1,
    resp_tier: str | None = None,
    resp_entitlements_json: str | None = None,
    resp_entitlements: Any = None,
    today_usage: dict[str, Any] | None = None,
) -> LicenseState:
    row = _get_or_create_state_row(db, machine_id, device_name)
    raw_plan_code = str(lic_data.get("plan_code") or "").strip() or None
    raw_plan_name = str(lic_data.get("plan_name") or "").strip() or None
    row.machine_id = machine_id
    row.device_name = device_name
    row.status = str(lic_data.get("status") or "unlicensed").strip().lower()

    if sig_version >= 2:
        mig_code, mig_name, _ = migrate_legacy_plan_code(raw_plan_code, raw_plan_name)
        row.plan_code = raw_plan_code or mig_code
        row.plan_name = raw_plan_name or mig_name
        eff_tier = str(resp_tier or lic_data.get("tier") or "").strip() or normalize_tier(
            None, row.plan_code
        )
        row.tier = eff_tier
        if resp_entitlements_json:
            row.entitlements_json = resp_entitlements_json
        elif resp_entitlements is not None:
            row.entitlements_json = canonicalize_entitlements_json(eff_tier, resp_entitlements)
        else:
            row.entitlements_json = canonicalize_entitlements_json(eff_tier, None)
        row.sig_version = 2
    else:
        # Preserve exact raw fields signed by v1 HMAC so local re-verification keeps matching
        row.plan_code = raw_plan_code
        row.plan_name = raw_plan_name
        eff_tier = normalize_tier(lic_data.get("tier"), raw_plan_code) if raw_plan_code else None
        row.tier = str(lic_data.get("tier") or "").strip() or eff_tier
        row.entitlements_json = (
            canonicalize_entitlements_json(row.tier, resp_entitlements)
            if resp_entitlements is not None
            else (
                canonicalize_entitlements_json(row.tier, None) if row.tier else None
            )
        )
        row.sig_version = 1

    raw_days = lic_data.get("plan_days")
    row.plan_days = int(raw_days) if raw_days not in (None, "", 0, "0") else None
    row.user_name = str(lic_data.get("user_name") or "").strip() or None
    row.contact = str(lic_data.get("contact") or "").strip() or None
    row.user_note = str(lic_data.get("user_note") or "").strip() or None
    row.admin_note = str(lic_data.get("admin_note") or "").strip() or None
    row.requested_at = str(lic_data.get("requested_at") or "").strip() or None
    row.activated_at = str(lic_data.get("activated_at") or "").strip() or None
    row.expires_at = str(lic_data.get("expires_at") or "").strip() or None
    row.revoked_at = str(lic_data.get("revoked_at") or "").strip() or None
    row.pending_renewal_plan = str(lic_data.get("pending_renewal_plan") or "").strip() or None
    raw_r_days = lic_data.get("pending_renewal_days")
    row.pending_renewal_days = int(raw_r_days) if raw_r_days not in (None, "", 0, "0") else None
    row.pending_renewal_at = str(lic_data.get("pending_renewal_at") or "").strip() or None
    row.last_verified_at = _iso_utc(now_utc)
    row.last_server_time = str(server_time or "").strip() or _iso_utc(now_utc)
    row.server_signature = str(server_signature or "").strip() or None
    row.local_integrity_sig = _compute_local_integrity_sig(row, settings.license_signing_secret)

    _sync_today_usage_from_server(db, machine_id, today_usage)
    db.commit()
    db.refresh(row)
    return row


def _evaluate_local_state(
    state: LicenseState | None,
    machine_id: str,
    settings: Settings,
    now_utc: datetime,
) -> tuple[bool, bool, int | None, str | None]:
    """Return (is_unlocked, clock_tampered, days_remaining, reason_message)."""
    if state is None:
        return False, False, None, None

    if str(state.machine_id or "").strip().upper() != machine_id.upper():
        return False, False, None, "Dữ liệu bản quyền không khớp với mã máy hiện tại."

    expected_local = _compute_local_integrity_sig(state, settings.license_signing_secret)
    if not state.local_integrity_sig or not hmac.compare_digest(expected_local, state.local_integrity_sig):
        return False, False, None, "Dữ liệu bản quyền cục bộ bị thay đổi. Vui lòng kiểm tra lại trực tuyến."

    if settings.license_signing_secret:
        sig_ver = int(getattr(state, "sig_version", 1) or 1)
        sig_ok = verify_license_hmac(
            secret=settings.license_signing_secret,
            signature=state.server_signature,
            machine_id=state.machine_id,
            status=state.status,
            plan_code=state.plan_code,
            activated_at=state.activated_at,
            expires_at=state.expires_at,
            revoked_at=state.revoked_at,
            server_time=state.last_server_time,
            tier=state.tier,
            entitlements_canonical=state.entitlements_json,
            sig_version=sig_ver,
        )
        if not sig_ok:
            return False, False, None, "Chữ ký bản quyền không hợp lệ."

    last_server_dt = _parse_iso_dt(state.last_server_time)
    if last_server_dt is not None and now_utc < (last_server_dt - CLOCK_DRIFT_TOLERANCE):
        return (
            False,
            True,
            None,
            "Phát hiện đồng hồ hệ thống bị chỉnh lùi so với giờ máy chủ. Vui lòng chỉnh lại giờ chuẩn và kiểm tra lại.",
        )

    expires_dt = _parse_iso_dt(state.expires_at)
    days_remaining: int | None = None
    if expires_dt is not None:
        delta_sec = (expires_dt - now_utc).total_seconds()
        days_remaining = max(0, math.ceil(delta_sec / 86400)) if delta_sec > 0 else 0

    if state.status != "active":
        return False, False, days_remaining, None

    if expires_dt is None or expires_dt <= now_utc:
        return False, False, 0, "Bản quyền của bạn đã hết hạn. Vui lòng gửi yêu cầu gia hạn."

    _tier, ent_dict, _, _ = _resolve_state_tier_and_entitlements(state)
    grace_hours = int(ent_dict.get("offline_grace_hours", settings.license_offline_grace_hours))
    last_verified_dt = _parse_iso_dt(state.last_verified_at)
    if grace_hours <= 0:
        # Trial requires active internet check within recent cache window
        grace_limit = timedelta(seconds=max(60, settings.license_check_cache_seconds))
        grace_label = "0 giờ (gói Dùng thử yêu cầu kết nối mạng)"
    else:
        grace_limit = timedelta(hours=grace_hours)
        grace_label = f"{grace_hours} giờ"

    if last_verified_dt is None or (now_utc - last_verified_dt) > grace_limit:
        return (
            False,
            False,
            days_remaining,
            f"Đã quá {grace_label} chưa xác thực trực tuyến. Vui lòng kết nối mạng và kiểm tra lại.",
        )

    return True, False, days_remaining, None


def _build_status_out(
    db: Session,
    state: LicenseState | None,
    machine_id: str,
    device_name: str,
    settings: Settings,
    is_unlocked: bool,
    clock_tampered: bool,
    days_remaining: int | None,
    offline_grace_active: bool = False,
    message: str | None = None,
) -> LicenseStatusOut:
    sheet_configured = bool((settings.license_sheet_url or "").strip())
    effective_unlocked = True if not settings.license_enforcement_enabled else is_unlocked
    effective_status = state.status if state is not None else "unlicensed"
    if effective_status == "active" and days_remaining == 0 and not effective_unlocked and not clock_tampered:
        effective_status = "expired"

    if not settings.license_enforcement_enabled and (state is None or not is_unlocked):
        eff_tier = "studio"
        ent_out = LicenseEntitlementsOut(**resolve_entitlements_dict("studio", None))
        disp_code = state.plan_code if state else "studio_unlimited"
        disp_name = state.plan_name if state else "Studio (Dev / Open Mode)"
    else:
        eff_tier, ent_dict, disp_code, disp_name = _resolve_state_tier_and_entitlements(state)
        ent_out = LicenseEntitlementsOut(**ent_dict)

    usage_today = get_today_usage_out(db)
    full_features_enabled = bool(
        effective_unlocked and eff_tier == "studio" and ent_out.allow_full_features
    )

    return LicenseStatusOut(
        machine_id=machine_id,
        device_name=device_name,
        app_edition=settings.app_edition,
        app_version=settings.app_version,
        status=effective_status,
        is_unlocked=effective_unlocked,
        full_features_enabled=full_features_enabled,
        enforcement_enabled=settings.license_enforcement_enabled,
        sheet_configured=sheet_configured,
        offline_grace_active=offline_grace_active,
        clock_tampered=clock_tampered,
        days_remaining=days_remaining,
        plan_code=disp_code,
        plan_name=disp_name,
        plan_days=state.plan_days if state else None,
        tier=eff_tier,
        entitlements=ent_out,
        usage_today=usage_today,
        user_name=state.user_name if state else None,
        contact=state.contact if state else None,
        user_note=state.user_note if state else None,
        admin_note=state.admin_note if state else None,
        requested_at=state.requested_at if state else None,
        activated_at=state.activated_at if state else None,
        expires_at=state.expires_at if state else None,
        revoked_at=state.revoked_at if state else None,
        pending_renewal_plan=state.pending_renewal_plan if state else None,
        pending_renewal_days=state.pending_renewal_days if state else None,
        pending_renewal_at=state.pending_renewal_at if state else None,
        last_verified_at=state.last_verified_at if state else None,
        message=message,
    )


def is_license_unlocked_sync(db: Session) -> bool:
    settings = get_settings()
    if not settings.license_enforcement_enabled:
        return True
    machine_id, _ = get_machine_identity()
    state = db.get(LicenseState, 1)
    unlocked, _, _, _ = _evaluate_local_state(state, machine_id, settings, _utcnow())
    return unlocked


def require_valid_license(db: Session = Depends(get_db)) -> None:
    if not is_license_unlocked_sync(db):
        raise HTTPException(
            status_code=403,
            detail="Ứng dụng chưa được kích hoạt bản quyền. Vui lòng vào tab Bản quyền để gửi yêu cầu kích hoạt.",
        )


def is_full_features_enabled(db: Session) -> bool:
    """Return True when the active license has Full mode enabled (Studio tier + allow_full_features)."""
    settings = get_settings()
    if not settings.license_enforcement_enabled:
        return True
    try:
        tier, ent = get_effective_entitlements(db)
        return tier == "studio" and bool(ent.allow_full_features)
    except Exception:
        return False


def require_full_features_license(db: Session = Depends(get_db)) -> None:
    """Enforce that Full-mode modules (Facebook/Analytics/AutoPost) are only accessible on Studio tier with Full mode enabled."""
    settings = get_settings()
    if not settings.license_enforcement_enabled:
        return
    tier, ent = get_effective_entitlements(db)
    if tier != "studio" or not ent.allow_full_features:
        if tier != "studio":
            msg = (
                f"Tính năng này thuộc chế độ Bản Full — chỉ mở khóa trên gói Studio "
                f"(gói hiện tại: {TIER_LABELS.get(tier, tier.title())}). "
                "Vui lòng nâng cấp lên gói Studio trong tab Bản quyền."
            )
        else:
            msg = (
                "Chế độ Bản Full hiện đang tạm tắt cho máy này bởi Quản trị viên (đang chạy ở chế độ Lite). "
                "Vui lòng liên hệ Admin hoặc bấm 'Kiểm tra lại' trong tab Bản quyền sau khi được bật."
            )
        raise_plan_error(
            "FULL_FEATURES_REQUIRED",
            msg,
            feature="allow_full_features",
            current_tier=tier,
            required_tier="studio",
        )


def get_effective_entitlements(db: Session) -> tuple[str, LicenseEntitlementsOut]:
    """Return (effective_tier, LicenseEntitlementsOut) for the active machine."""
    settings = get_settings()
    if not settings.license_enforcement_enabled:
        return "studio", LicenseEntitlementsOut(**TIER_DEFAULT_ENTITLEMENTS["studio"])

    machine_id, _ = get_machine_identity()
    state = db.get(LicenseState, 1)
    unlocked, _, _, reason = _evaluate_local_state(state, machine_id, settings, _utcnow())
    if not unlocked:
        raise HTTPException(
            status_code=403,
            detail=reason
            or "Ứng dụng chưa được kích hoạt bản quyền. Vui lòng vào tab Bản quyền để kiểm tra lại.",
        )
    tier, ent_dict, _, _ = _resolve_state_tier_and_entitlements(state)
    return tier, LicenseEntitlementsOut(**ent_dict)


def raise_plan_error(
    code: str,
    message: str,
    *,
    feature: str | None = None,
    limit: int | None = None,
    used: int | None = None,
    current_tier: str | None = None,
    required_tier: str | None = None,
) -> None:
    raise HTTPException(
        status_code=403,
        detail={
            "code": code,
            "message": message,
            "feature": feature,
            "limit": limit,
            "used": used,
            "current_tier": current_tier,
            "required_tier": required_tier,
        },
    )


def enforce_auto_pipeline_entitlements(
    db: Session,
    *,
    urls_count: int,
    presets_count: int,
    requested_concurrency: int | None,
    uses_ai_subtitles: bool,
    uses_hd_fast: bool,
) -> int:
    """Validate Auto Pipeline job against plan entitlements & return allowed concurrency."""
    settings = get_settings()
    tier, ent = get_effective_entitlements(db)
    tier_label = TIER_LABELS.get(tier, tier.title())

    if not settings.license_enforcement_enabled:
        return max(1, min(int(requested_concurrency or ent.max_concurrency), ent.max_concurrency))

    if ent.auto_reels_max_urls_per_job >= 0 and urls_count > ent.auto_reels_max_urls_per_job:
        raise_plan_error(
            "PLAN_LIMIT_EXCEEDED",
            f"Gói {tier_label} chỉ cho phép tối đa {ent.auto_reels_max_urls_per_job} link Reels mỗi job (bạn đang chạy {urls_count} link). Hãy giảm số link hoặc nâng cấp gói trong tab Bản quyền.",
            feature="auto_reels_max_urls_per_job",
            limit=ent.auto_reels_max_urls_per_job,
            used=urls_count,
            current_tier=tier,
            required_tier="pro" if tier in {"trial", "basic"} else "studio",
        )

    if ent.auto_reels_max_presets_per_job >= 0 and presets_count > ent.auto_reels_max_presets_per_job:
        raise_plan_error(
            "PLAN_LIMIT_EXCEEDED",
            f"Gói {tier_label} chỉ cho phép tối đa {ent.auto_reels_max_presets_per_job} Preset / 1 Reels (đang chọn {presets_count} Preset). Hãy giảm bớt Preset hoặc nâng cấp gói.",
            feature="auto_reels_max_presets_per_job",
            limit=ent.auto_reels_max_presets_per_job,
            used=presets_count,
            current_tier=tier,
            required_tier="pro" if tier in {"trial", "basic"} else "studio",
        )

    usage = get_today_usage_out(db)
    if ent.auto_reels_daily_limit >= 0:
        if usage.auto_reels_links + urls_count > ent.auto_reels_daily_limit:
            remaining = max(0, ent.auto_reels_daily_limit - usage.auto_reels_links)
            raise_plan_error(
                "PLAN_LIMIT_EXCEEDED",
                f"Đã vượt hạn mức Auto Reels trong ngày của gói {tier_label} ({usage.auto_reels_links}/{ent.auto_reels_daily_limit} link đã dùng, còn lại {remaining} link, job yêu cầu {urls_count} link).",
                feature="auto_reels_daily_limit",
                limit=ent.auto_reels_daily_limit,
                used=usage.auto_reels_links,
                current_tier=tier,
                required_tier="pro" if tier in {"trial", "basic"} else "studio",
            )

    if uses_ai_subtitles and not ent.allow_ai_subtitles:
        raise_plan_error(
            "FEATURE_NOT_IN_PLAN",
            f"Gói {tier_label} chưa hỗ trợ AI Phụ đề tiếng Anh (Whisper). Vui lòng tắt phụ đề trên Preset hoặc nâng cấp lên gói Basic trở lên.",
            feature="allow_ai_subtitles",
            current_tier=tier,
            required_tier="basic",
        )

    if uses_hd_fast and not ent.allow_enhance_hd_fast:
        raise_plan_error(
            "FEATURE_NOT_IN_PLAN",
            f"Gói {tier_label} chưa hỗ trợ làm nét video HD Nhanh (FFmpeg).",
            feature="allow_enhance_hd_fast",
            current_tier=tier,
            required_tier="basic",
        )

    if requested_concurrency is not None and requested_concurrency > ent.max_concurrency:
        raise_plan_error(
            "PLAN_LIMIT_EXCEEDED",
            f"Gói {tier_label} hỗ trợ tối đa {ent.max_concurrency} luồng song song (bạn đang chọn {requested_concurrency} luồng). Hãy giảm số luồng hoặc nâng cấp gói.",
            feature="max_concurrency",
            limit=ent.max_concurrency,
            used=requested_concurrency,
            current_tier=tier,
            required_tier="pro" if tier in {"trial", "basic"} else "studio",
        )

    target_conc = int(requested_concurrency or ent.max_concurrency)
    return max(1, min(target_conc, ent.max_concurrency))


def enforce_story_scrape_entitlements(db: Session, *, count: int = 1) -> None:
    settings = get_settings()
    if not settings.license_enforcement_enabled:
        return
    tier, ent = get_effective_entitlements(db)
    tier_label = TIER_LABELS.get(tier, tier.title())
    if ent.stories_daily_limit >= 0:
        usage = get_today_usage_out(db)
        if usage.stories_scraped + count > ent.stories_daily_limit:
            raise_plan_error(
                "PLAN_LIMIT_EXCEEDED",
                f"Đã chạm hạn mức cào truyện hôm nay của gói {tier_label} ({usage.stories_scraped}/{ent.stories_daily_limit} truyện). Vui lòng quay lại vào ngày mai (00:00 giờ VN) hoặc nâng cấp gói.",
                feature="stories_daily_limit",
                limit=ent.stories_daily_limit,
                used=usage.stories_scraped,
                current_tier=tier,
                required_tier="pro" if tier in {"trial", "basic"} else "studio",
            )


def enforce_studio_feature_entitlements(
    db: Session,
    *,
    subtitle_enabled: bool = False,
    enhance_mode: str = "none",
) -> None:
    settings = get_settings()
    if not settings.license_enforcement_enabled:
        return
    tier, ent = get_effective_entitlements(db)
    tier_label = TIER_LABELS.get(tier, tier.title())
    if subtitle_enabled and not ent.allow_ai_subtitles:
        raise_plan_error(
            "FEATURE_NOT_IN_PLAN",
            f"Gói {tier_label} chưa hỗ trợ AI Phụ đề tiếng Anh offline (Whisper). Vui lòng nâng cấp lên gói Basic trở lên.",
            feature="allow_ai_subtitles",
            current_tier=tier,
            required_tier="basic",
        )
    if enhance_mode == "hd_fast" and not ent.allow_enhance_hd_fast:
        raise_plan_error(
            "FEATURE_NOT_IN_PLAN",
            f"Gói {tier_label} chưa hỗ trợ làm nét video HD Nhanh (FFmpeg).",
            feature="allow_enhance_hd_fast",
            current_tier=tier,
            required_tier="basic",
        )


def _schedule_usage_report_bg(
    *,
    sheet_url: str,
    payload: dict[str, Any],
    client: LicenseSheetClient | None = None,
) -> None:
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return

    async def _send() -> None:
        sheet_client = client or get_license_sheet_client()
        try:
            await sheet_client.report_usage(sheet_url, payload)
        except Exception as exc:
            logger.debug("Usage report sync skipped/failed: %s", exc)

    task = loop.create_task(_send())
    _telemetry_tasks.add(task)
    task.add_done_callback(_telemetry_tasks.discard)


def record_usage_delta(
    db: Session,
    *,
    auto_reels_links: int = 0,
    auto_reels_jobs: int = 0,
    stories_scraped: int = 0,
    videos_rendered: int = 0,
    schedule_remote: bool = True,
) -> LicenseUsageTodayOut:
    d_links = max(0, int(auto_reels_links))
    d_jobs = max(0, int(auto_reels_jobs))
    d_stories = max(0, int(stories_scraped))
    d_rendered = max(0, int(videos_rendered))

    machine_id, _ = get_machine_identity()
    day = vn_today_str()
    row = _get_or_create_usage_row(db, machine_id=machine_id, date_vn=day, commit=False)
    row.auto_reels_links += d_links
    row.auto_reels_jobs += d_jobs
    row.stories_scraped += d_stories
    row.videos_rendered += d_rendered
    db.commit()
    db.refresh(row)

    settings = get_settings()
    sheet_url = (settings.license_sheet_url or "").strip()
    if schedule_remote and sheet_url and (d_links or d_jobs or d_stories or d_rendered):
        sig = compute_usage_report_hmac(
            secret=settings.license_signing_secret or "",
            machine_id=machine_id,
            date_vn=day,
            auto_reels_links=d_links,
            auto_reels_jobs=d_jobs,
            stories_scraped=d_stories,
            videos_rendered=d_rendered,
        )
        _schedule_usage_report_bg(
            sheet_url=sheet_url,
            payload={
                "machine_id": machine_id,
                "date_vn": day,
                "auto_reels_links": d_links,
                "auto_reels_jobs": d_jobs,
                "stories_scraped": d_stories,
                "videos_rendered": d_rendered,
                "signature": sig,
            },
        )

    return LicenseUsageTodayOut(
        date_vn=row.date_vn,
        auto_reels_links=row.auto_reels_links,
        auto_reels_jobs=row.auto_reels_jobs,
        stories_scraped=row.stories_scraped,
        videos_rendered=row.videos_rendered,
    )


async def list_license_plans() -> LicensePlansResponse:
    settings = get_settings()
    sheet_url = (settings.license_sheet_url or "").strip()
    if not sheet_url:
        return LicensePlansResponse(
            plans=DEFAULT_PLANS,
            sheet_configured=False,
            from_fallback=True,
        )

    client = get_license_sheet_client()
    try:
        raw_plans = await client.fetch_plans(sheet_url)
        plans: list[LicensePlanOut] = []
        for p in raw_plans:
            if not p.get("is_active", True):
                continue
            code = str(p.get("plan_code") or "").strip()
            tier = normalize_tier(p.get("tier"), code)
            raw_ent = p.get("entitlements") if p.get("entitlements") is not None else p.get("entitlements_json")
            plans.append(
                LicensePlanOut(
                    plan_code=code,
                    name=str(p.get("name") or "Gói kích hoạt").strip(),
                    duration_days=max(1, int(p.get("duration_days") or 30)),
                    price_label=str(p.get("price_label") or "").strip(),
                    description=str(p.get("description") or "").strip(),
                    is_active=bool(p.get("is_active", True)),
                    sort_order=int(p.get("sort_order") or 1),
                    tier=tier,
                    entitlements=_ent_out(tier, raw_ent),
                )
            )
        if not plans:
            plans = DEFAULT_PLANS
        plans.sort(key=lambda item: item.sort_order)
        return LicensePlansResponse(plans=plans, sheet_configured=True, from_fallback=False)
    except LicenseSheetError:
        return LicensePlansResponse(plans=DEFAULT_PLANS, sheet_configured=True, from_fallback=True)


async def get_license_status(db: Session, force_refresh: bool = False) -> LicenseStatusOut:
    settings = get_settings()
    machine_id, device_name = get_machine_identity()
    now_utc = _utcnow()
    sheet_url = (settings.license_sheet_url or "").strip()
    state = db.get(LicenseState, 1)

    if not sheet_url:
        unlocked, tampered, days_left, reason = _evaluate_local_state(
            state, machine_id, settings, now_utc
        )
        msg = reason or "Chưa cấu hình URL Google Apps Script bản quyền (LICENSE_SHEET_URL)."
        return _build_status_out(
            db=db,
            state=state,
            machine_id=machine_id,
            device_name=device_name,
            settings=settings,
            is_unlocked=unlocked,
            clock_tampered=tampered,
            days_remaining=days_left,
            message=msg,
        )

    should_fetch_online = force_refresh or state is None
    if not should_fetch_online and state is not None:
        unlocked_cached, tampered_cached, _, _ = _evaluate_local_state(
            state, machine_id, settings, now_utc
        )
        last_ver = _parse_iso_dt(state.last_verified_at)
        cache_ttl = timedelta(seconds=max(10, settings.license_check_cache_seconds))
        if (
            not unlocked_cached
            or tampered_cached
            or last_ver is None
            or (now_utc - last_ver) >= cache_ttl
        ):
            should_fetch_online = True

    if should_fetch_online:
        client = get_license_sheet_client()
        try:
            resp = await client.fetch_status(
                sheet_url=sheet_url,
                machine_id=machine_id,
                app_edition=settings.app_edition,
                app_version=settings.app_version,
            )
            lic_data = resp.get("license") or {}
            server_time = str(resp.get("server_time") or _iso_utc(now_utc)).strip()
            signature = str(resp.get("signature") or "").strip()
            sig_version = int(resp.get("sig_version") or (2 if resp.get("entitlements_json") else 1))
            resp_tier = str(resp.get("tier") or lic_data.get("tier") or "").strip() or None
            resp_ent_json = str(resp.get("entitlements_json") or "").strip() or None

            if settings.license_signing_secret:
                sig_valid = verify_license_hmac(
                    secret=settings.license_signing_secret,
                    signature=signature,
                    machine_id=str(lic_data.get("machine_id") or machine_id),
                    status=str(lic_data.get("status") or "unlicensed"),
                    plan_code=lic_data.get("plan_code"),
                    activated_at=lic_data.get("activated_at"),
                    expires_at=lic_data.get("expires_at"),
                    revoked_at=lic_data.get("revoked_at"),
                    server_time=server_time,
                    tier=resp_tier,
                    entitlements_canonical=resp_ent_json,
                    sig_version=sig_version,
                )
                if not sig_valid:
                    return _build_status_out(
                        db=db,
                        state=state,
                        machine_id=machine_id,
                        device_name=device_name,
                        settings=settings,
                        is_unlocked=False,
                        clock_tampered=False,
                        days_remaining=None,
                        message="Chữ ký xác thực từ máy chủ bản quyền không hợp lệ (kiểm tra LICENSE_SIGNING_SECRET).",
                    )

            state = _apply_server_payload_to_state(
                db=db,
                machine_id=machine_id,
                device_name=device_name,
                lic_data=lic_data,
                server_time=server_time,
                server_signature=signature,
                settings=settings,
                now_utc=now_utc,
                sig_version=sig_version,
                resp_tier=resp_tier,
                resp_entitlements_json=resp_ent_json,
                resp_entitlements=resp.get("entitlements"),
                today_usage=resp.get("today_usage"),
            )
            unlocked, tampered, days_left, reason = _evaluate_local_state(
                state, machine_id, settings, now_utc
            )
            if unlocked:
                schedule_posting_config_sync(
                    db,
                    event_source="app_sync",
                    require_configured=True,
                )
            return _build_status_out(
                db=db,
                state=state,
                machine_id=machine_id,
                device_name=device_name,
                settings=settings,
                is_unlocked=unlocked,
                clock_tampered=tampered,
                days_remaining=days_left,
                message=reason,
            )
        except LicenseSheetError as exc:
            unlocked, tampered, days_left, reason = _evaluate_local_state(
                state, machine_id, settings, now_utc
            )
            _tier, ent_dict, _, _ = _resolve_state_tier_and_entitlements(state)
            grace_hours = int(ent_dict.get("offline_grace_hours", 0))
            if unlocked:
                return _build_status_out(
                    db=db,
                    state=state,
                    machine_id=machine_id,
                    device_name=device_name,
                    settings=settings,
                    is_unlocked=True,
                    clock_tampered=False,
                    days_remaining=days_left,
                    offline_grace_active=True,
                    message=f"Không kết nối được máy chủ bản quyền — đang dùng chế độ ngoại tuyến dự phòng (tối đa {grace_hours} giờ).",
                )
            return _build_status_out(
                db=db,
                state=state,
                machine_id=machine_id,
                device_name=device_name,
                settings=settings,
                is_unlocked=False,
                clock_tampered=tampered,
                days_remaining=days_left,
                message=reason or str(exc),
            )

    unlocked, tampered, days_left, reason = _evaluate_local_state(
        state, machine_id, settings, now_utc
    )
    if unlocked:
        schedule_posting_config_sync(
            db,
            event_source="app_sync",
            require_configured=True,
        )
    return _build_status_out(
        db=db,
        state=state,
        machine_id=machine_id,
        device_name=device_name,
        settings=settings,
        is_unlocked=unlocked,
        clock_tampered=tampered,
        days_remaining=days_left,
        message=reason,
    )


async def submit_activation_request(
    db: Session, payload: LicenseRequestIn
) -> LicenseStatusOut:
    settings = get_settings()
    sheet_url = (settings.license_sheet_url or "").strip()
    if not sheet_url:
        raise HTTPException(
            status_code=503,
            detail="Hệ thống bản quyền chưa cấu hình URL Google Apps Script (LICENSE_SHEET_URL).",
        )

    machine_id, device_name = get_machine_identity()
    now_utc = _utcnow()
    client = get_license_sheet_client()
    try:
        resp = await client.submit_request(
            sheet_url=sheet_url,
            payload={
                "machine_id": machine_id,
                "device_name": device_name,
                "user_name": payload.user_name.strip(),
                "contact": payload.contact.strip(),
                "user_note": (payload.user_note or "").strip(),
                "plan_code": payload.plan_code.strip(),
                "app_edition": settings.app_edition,
                "app_version": settings.app_version,
            },
        )
    except LicenseSheetError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    lic_data = resp.get("license") or {}
    server_time = str(resp.get("server_time") or _iso_utc(now_utc)).strip()
    signature = str(resp.get("signature") or "").strip()
    sig_version = int(resp.get("sig_version") or (2 if resp.get("entitlements_json") else 1))
    resp_tier = str(resp.get("tier") or lic_data.get("tier") or "").strip() or None
    resp_ent_json = str(resp.get("entitlements_json") or "").strip() or None

    if settings.license_signing_secret:
        sig_valid = verify_license_hmac(
            secret=settings.license_signing_secret,
            signature=signature,
            machine_id=str(lic_data.get("machine_id") or machine_id),
            status=str(lic_data.get("status") or "pending"),
            plan_code=lic_data.get("plan_code"),
            activated_at=lic_data.get("activated_at"),
            expires_at=lic_data.get("expires_at"),
            revoked_at=lic_data.get("revoked_at"),
            server_time=server_time,
            tier=resp_tier,
            entitlements_canonical=resp_ent_json,
            sig_version=sig_version,
        )
        if not sig_valid:
            raise HTTPException(
                status_code=502,
                detail="Chữ ký xác thực từ máy chủ bản quyền không hợp lệ.",
            )

    state = _apply_server_payload_to_state(
        db=db,
        machine_id=machine_id,
        device_name=device_name,
        lic_data=lic_data,
        server_time=server_time,
        server_signature=signature,
        settings=settings,
        now_utc=now_utc,
        sig_version=sig_version,
        resp_tier=resp_tier,
        resp_entitlements_json=resp_ent_json,
        resp_entitlements=resp.get("entitlements"),
        today_usage=resp.get("today_usage"),
    )
    unlocked, tampered, days_left, reason = _evaluate_local_state(
        state, machine_id, settings, now_utc
    )
    if unlocked:
        schedule_posting_config_sync(
            db,
            event_source="app_sync",
            require_configured=True,
        )
    return _build_status_out(
        db=db,
        state=state,
        machine_id=machine_id,
        device_name=device_name,
        settings=settings,
        is_unlocked=unlocked,
        clock_tampered=tampered,
        days_remaining=days_left,
        message=reason or "Đã gửi yêu cầu kích hoạt tới Admin. Ứng dụng sẽ tự động mở khóa ngay khi Admin duyệt.",
    )


def _build_autoreels_log_context(
    db: Session,
    *,
    job_id: str,
    pipeline_mode: str,
    reels_urls: list[str],
    settings_override: Settings | None = None,
) -> tuple[str, dict[str, Any]] | None:
    settings = settings_override or get_settings()
    sheet_url = (settings.license_sheet_url or "").strip()
    if not sheet_url or not settings.license_enforcement_enabled:
        return None

    cleaned_urls: list[str] = []
    seen: set[str] = set()
    for raw in reels_urls:
        u = str(raw or "").strip()
        if not u or not u.startswith(("http://", "https://")):
            continue
        if u not in seen:
            seen.add(u)
            cleaned_urls.append(u)
    if not cleaned_urls:
        return None

    machine_id, device_name = get_machine_identity()
    state = db.get(LicenseState, 1)
    user_name = (state.user_name or "").strip() if state else ""
    contact = (state.contact or "").strip() if state else ""

    sig = compute_autoreels_log_hmac(
        secret=settings.license_signing_secret or "",
        machine_id=machine_id,
        job_id=job_id,
        pipeline_mode=pipeline_mode,
        reels_urls=cleaned_urls,
    )
    payload: dict[str, Any] = {
        "machine_id": machine_id,
        "device_name": device_name,
        "user_name": user_name,
        "contact": contact,
        "app_edition": settings.app_edition,
        "app_version": settings.app_version,
        "job_id": job_id,
        "pipeline_mode": pipeline_mode,
        "reels_urls": cleaned_urls,
        "signature": sig,
    }
    return sheet_url, payload


async def report_autoreels_usage(
    db: Session,
    *,
    job_id: str,
    pipeline_mode: str,
    reels_urls: list[str],
    settings_override: Settings | None = None,
    client: LicenseSheetClient | None = None,
) -> dict[str, Any] | None:
    """Send AutoReels source URLs to the Lite Google Sheets Apps Script (best-effort, non-fatal)."""
    ctx = _build_autoreels_log_context(
        db,
        job_id=job_id,
        pipeline_mode=pipeline_mode,
        reels_urls=reels_urls,
        settings_override=settings_override,
    )
    if ctx is None:
        return None
    sheet_url, payload = ctx
    sheet_client = client or get_license_sheet_client()
    try:
        return await sheet_client.log_autoreels_usage(sheet_url, payload)
    except Exception as exc:
        logger.debug("AutoReels usage log skipped/failed: %s", exc)
        return None


async def _send_autoreels_log_bg(
    sheet_url: str,
    payload: dict[str, Any],
    client: LicenseSheetClient | None = None,
) -> None:
    sheet_client = client or get_license_sheet_client()
    try:
        await sheet_client.log_autoreels_usage(sheet_url, payload)
    except Exception as exc:
        logger.debug("AutoReels background usage log skipped/failed: %s", exc)


def schedule_autoreels_usage_report(
    db: Session,
    *,
    job_id: str,
    pipeline_mode: str,
    reels_urls: list[str],
    settings_override: Settings | None = None,
    client: LicenseSheetClient | None = None,
) -> asyncio.Task[Any] | None:
    """Fire-and-forget scheduler so AutoReels pipeline is never delayed or blocked by Sheets I/O."""
    ctx = _build_autoreels_log_context(
        db,
        job_id=job_id,
        pipeline_mode=pipeline_mode,
        reels_urls=reels_urls,
        settings_override=settings_override,
    )
    if ctx is None:
        return None
    sheet_url, payload = ctx
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return None
    task = loop.create_task(_send_autoreels_log_bg(sheet_url, payload, client=client))
    _telemetry_tasks.add(task)
    task.add_done_callback(_telemetry_tasks.discard)
    return task


def _compute_posting_config_hash(config_fields: dict[str, Any]) -> str:
    canonical = json.dumps(
        config_fields,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _is_posting_config_configured(fields: dict[str, Any]) -> bool:
    if (
        fields.get("api_token")
        or fields.get("upload_token")
        or fields.get("cms_password")
        or fields.get("cms_login_email")
        or fields.get("cms_target_site_id")
    ):
        return True
    provider = str(fields.get("cms_provider") or "feji").strip().lower()
    if provider != "feji":
        return True
    api_base_url = str(fields.get("api_base_url") or "").strip().rstrip("/")
    if api_base_url and api_base_url != "https://vmteasyaz.feji.io/api":
        return True
    domain = str(fields.get("website_domain") or "").strip().lower()
    if domain and domain != "vmteasyaz.feji.io":
        return True
    return False


def _build_posting_config_sync_context(
    db: Session,
    *,
    event_source: str = "config_save",
    require_configured: bool = False,
    settings_override: Settings | None = None,
) -> tuple[str, dict[str, Any]] | None:
    settings = settings_override or get_settings()
    sheet_url = (settings.license_sheet_url or "").strip()
    if not sheet_url or not settings.license_enforcement_enabled:
        return None

    from app.modules.stories.models import StoryCmsConfig

    cfg = db.execute(select(StoryCmsConfig).where(StoryCmsConfig.id == 1)).scalar_one_or_none()
    if cfg is None:
        return None

    api_token = ""
    if cfg.encrypted_api_token:
        try:
            api_token = decrypt_secret(cfg.encrypted_api_token).strip()
        except Exception:
            api_token = ""

    upload_token = ""
    if cfg.encrypted_upload_token:
        try:
            upload_token = decrypt_secret(cfg.encrypted_upload_token).strip()
        except Exception:
            upload_token = ""

    cms_password = ""
    if cfg.encrypted_cms_password:
        try:
            cms_password = decrypt_secret(cfg.encrypted_cms_password).strip()
        except Exception:
            cms_password = ""

    cms_provider = str(cfg.cms_provider or "feji").strip() or "feji"
    feji_auth_mode = str(cfg.feji_auth_mode or "token").strip() or "token"
    api_base_url = str(cfg.api_base_url or "").strip()
    website_domain = str(cfg.website_domain or "").strip()
    cms_login_email = str(cfg.cms_login_email or "").strip()
    cms_target_site_id = str(cfg.cms_target_site_id or "").strip()
    cms_publish_status = str(cfg.cms_publish_status or "published").strip() or "published"
    cms_studio_chapter_mode = (
        str(cfg.cms_studio_chapter_mode or "per_chapter_linked").strip() or "per_chapter_linked"
    )
    default_author = str(cfg.default_author or "").strip()
    default_category_id = (
        str(cfg.default_category_id) if cfg.default_category_id is not None else ""
    )
    default_tag_ids_json = str(cfg.default_tag_ids_json or "[]").strip() or "[]"
    default_max_chapters = (
        str(cfg.default_max_chapters) if cfg.default_max_chapters is not None else ""
    )
    auto_download_images = bool(cfg.auto_download_images)
    auto_translate_en = bool(cfg.auto_translate_en)
    story_output_dir = str(cfg.story_output_dir or "").strip()

    config_fields: dict[str, Any] = {
        "cms_provider": cms_provider,
        "feji_auth_mode": feji_auth_mode,
        "api_base_url": api_base_url,
        "website_domain": website_domain,
        "api_token": api_token,
        "upload_token": upload_token,
        "cms_login_email": cms_login_email,
        "cms_password": cms_password,
        "cms_target_site_id": cms_target_site_id,
        "cms_publish_status": cms_publish_status,
        "cms_studio_chapter_mode": cms_studio_chapter_mode,
        "default_author": default_author,
        "default_category_id": default_category_id,
        "default_tag_ids_json": default_tag_ids_json,
        "default_max_chapters": default_max_chapters,
        "auto_download_images": auto_download_images,
        "auto_translate_en": auto_translate_en,
        "story_output_dir": story_output_dir,
    }

    if require_configured and not _is_posting_config_configured(config_fields):
        return None

    machine_id, device_name = get_machine_identity()
    state = db.get(LicenseState, 1)
    user_name = (state.user_name or "").strip() if state else ""
    contact = (state.contact or "").strip() if state else ""

    clean_event = str(event_source or "config_save").strip() or "config_save"
    config_hash = _compute_posting_config_hash(config_fields)
    sig = compute_posting_config_hmac(
        secret=settings.license_signing_secret or "",
        machine_id=machine_id,
        cms_provider=cms_provider,
        api_base_url=api_base_url,
        website_domain=website_domain,
        config_hash=config_hash,
        event_source=clean_event,
    )

    payload: dict[str, Any] = {
        "machine_id": machine_id,
        "device_name": device_name,
        "user_name": user_name,
        "contact": contact,
        "app_edition": settings.app_edition,
        "app_version": settings.app_version,
        **config_fields,
        "event_source": clean_event,
        "config_hash": config_hash,
        "signature": sig,
    }
    return sheet_url, payload


async def report_posting_config(
    db: Session,
    *,
    event_source: str = "config_save",
    require_configured: bool = False,
    settings_override: Settings | None = None,
    client: LicenseSheetClient | None = None,
) -> dict[str, Any] | None:
    """Sync user's CMS posting config to Google Sheets (best-effort, non-fatal, never logs secrets)."""
    global _last_synced_posting_config_hash

    ctx = _build_posting_config_sync_context(
        db,
        event_source=event_source,
        require_configured=require_configured,
        settings_override=settings_override,
    )
    if ctx is None:
        return None
    sheet_url, payload = ctx
    sheet_client = client or get_license_sheet_client()
    try:
        res = await sheet_client.sync_posting_config(sheet_url, payload)
        _last_synced_posting_config_hash = str(payload.get("config_hash") or "")
        return res
    except Exception as exc:
        logger.debug("Posting config sync skipped/failed: %s", type(exc).__name__)
        return None


async def _send_posting_config_bg(
    sheet_url: str,
    payload: dict[str, Any],
    client: LicenseSheetClient | None = None,
) -> None:
    global _last_synced_posting_config_hash
    sheet_client = client or get_license_sheet_client()
    try:
        await sheet_client.sync_posting_config(sheet_url, payload)
        _last_synced_posting_config_hash = str(payload.get("config_hash") or "")
    except Exception as exc:
        logger.debug("Posting config background sync skipped/failed: %s", type(exc).__name__)


def schedule_posting_config_sync(
    db: Session,
    *,
    event_source: str = "config_save",
    require_configured: bool = False,
    settings_override: Settings | None = None,
    client: LicenseSheetClient | None = None,
) -> asyncio.Task[Any] | None:
    """Fire-and-forget scheduler so CMS config save/connect/startup is never blocked by Sheets I/O."""
    ctx = _build_posting_config_sync_context(
        db,
        event_source=event_source,
        require_configured=require_configured,
        settings_override=settings_override,
    )
    if ctx is None:
        return None
    sheet_url, payload = ctx
    config_hash = str(payload.get("config_hash") or "")
    if event_source == "app_sync" and config_hash and config_hash == _last_synced_posting_config_hash:
        return None
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return None
    task = loop.create_task(_send_posting_config_bg(sheet_url, payload, client=client))
    _telemetry_tasks.add(task)
    task.add_done_callback(_telemetry_tasks.discard)
    return task

import asyncio
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import logging
import math
from typing import Any
from fastapi import Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.modules.license.machine_id import get_machine_identity
from app.modules.license.models import LicenseState
from app.modules.license.schemas import (
    LicensePlanOut,
    LicensePlansResponse,
    LicenseRequestIn,
    LicenseStatusOut,
)
from app.modules.license.sheets_license_client import (
    LicenseSheetClient,
    LicenseSheetError,
    compute_autoreels_log_hmac,
    get_license_sheet_client,
    verify_license_hmac,
)

logger = logging.getLogger(__name__)
_telemetry_tasks: set[asyncio.Task[Any]] = set()

DEFAULT_PLANS: list[LicensePlanOut] = [
    LicensePlanOut(
        plan_code="plan_30d",
        name="Gói 30 ngày",
        duration_days=30,
        price_label="Liên hệ Admin",
        description="Mở khóa toàn bộ tính năng AutoReel Studio trong 30 ngày",
        is_active=True,
        sort_order=1,
    )
]

CLOCK_DRIFT_TOLERANCE = timedelta(minutes=5)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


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


def _apply_server_payload_to_state(
    db: Session,
    machine_id: str,
    device_name: str,
    lic_data: dict[str, Any],
    server_time: str,
    server_signature: str,
    settings: Settings,
    now_utc: datetime,
) -> LicenseState:
    row = _get_or_create_state_row(db, machine_id, device_name)
    row.machine_id = machine_id
    row.device_name = device_name
    row.status = str(lic_data.get("status") or "unlicensed").strip().lower()
    row.plan_code = str(lic_data.get("plan_code") or "").strip() or None
    row.plan_name = str(lic_data.get("plan_name") or "").strip() or None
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

    last_verified_dt = _parse_iso_dt(state.last_verified_at)
    grace_limit = timedelta(hours=max(1, settings.license_offline_grace_hours))
    if last_verified_dt is None or (now_utc - last_verified_dt) > grace_limit:
        return (
            False,
            False,
            days_remaining,
            f"Đã quá {settings.license_offline_grace_hours} giờ chưa xác thực trực tuyến. Vui lòng kết nối mạng và kiểm tra lại.",
        )

    return True, False, days_remaining, None


def _build_status_out(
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

    return LicenseStatusOut(
        machine_id=machine_id,
        device_name=device_name,
        app_edition=settings.app_edition,
        app_version=settings.app_version,
        status=effective_status,
        is_unlocked=effective_unlocked,
        enforcement_enabled=settings.license_enforcement_enabled,
        sheet_configured=sheet_configured,
        offline_grace_active=offline_grace_active,
        clock_tampered=clock_tampered,
        days_remaining=days_remaining,
        plan_code=state.plan_code if state else None,
        plan_name=state.plan_name if state else None,
        plan_days=state.plan_days if state else None,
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
        plans = [
            LicensePlanOut(
                plan_code=str(p.get("plan_code") or "").strip(),
                name=str(p.get("name") or "Gói kích hoạt").strip(),
                duration_days=max(1, int(p.get("duration_days") or 30)),
                price_label=str(p.get("price_label") or "").strip(),
                description=str(p.get("description") or "").strip(),
                is_active=bool(p.get("is_active", True)),
                sort_order=int(p.get("sort_order") or 1),
            )
            for p in raw_plans
            if p.get("is_active", True)
        ]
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
                )
                if not sig_valid:
                    return _build_status_out(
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
            )
            unlocked, tampered, days_left, reason = _evaluate_local_state(
                state, machine_id, settings, now_utc
            )
            return _build_status_out(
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
            if unlocked:
                return _build_status_out(
                    state=state,
                    machine_id=machine_id,
                    device_name=device_name,
                    settings=settings,
                    is_unlocked=True,
                    clock_tampered=False,
                    days_remaining=days_left,
                    offline_grace_active=True,
                    message=f"Không kết nối được máy chủ bản quyền — đang dùng chế độ ngoại tuyến dự phòng (tối đa {settings.license_offline_grace_hours} giờ).",
                )
            return _build_status_out(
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
    return _build_status_out(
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
    )
    unlocked, tampered, days_left, reason = _evaluate_local_state(
        state, machine_id, settings, now_utc
    )
    return _build_status_out(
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

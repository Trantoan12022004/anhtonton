import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import inspect
from pathlib import Path
import random
import re
import time
from typing import Any, Callable, Literal
import unicodedata
from fastapi import HTTPException, status
from sqlalchemy import desc, or_, select
from sqlalchemy.orm import Session, selectinload, sessionmaker

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.core.meta_rate_guard import meta_rate_guard
from app.core.proxy import (
    ProxyConfigurationError,
    parse_proxy_string,
    set_meta_proxy_runtime,
    test_outbound_proxy,
)
from app.core.security import decrypt_secret, encrypt_secret
from app.core.time_utils import (
    days_since_gmt7_date,
    gmt7_today_str,
    now_gmt7,
    to_gmt7_date_str,
)
from app.modules.analytics import service as analytics_service
from app.modules.analytics.models import FbPageGroup, FbPageState, FbReel
from app.modules.autopost.models import AutoPostCampaign, AutoPostItem, AutoPostSettings
from app.modules.autopost.publisher import (
    MetaReelsPublisher,
    classify_publish_error,
    get_reels_publisher,
    is_meta_368_error,
    should_halt_campaign,
)
from app.modules.autopost.schemas import (
    AutoPostCampaignCreateRequest,
    AutoPostCampaignOut,
    AutoPostItemOut,
    AutoPostPageGroupOut,
    AutoPostPreviewRequest,
    AutoPostPreviewResponse,
    AutoPostPreviewRowOut,
    AutoPostProxyTestRequest,
    AutoPostProxyTestResponse,
    AutoPostSettingsOut,
    AutoPostSettingsUpdate,
    AutoPostSingleRepostRequest,
    AutoPostTargetPageOut,
    AutoPostTargetsResponse,
    AutoPostTokenGroupOut,
    AutoPostTokenOptionOut,
    BulkTopViewPreviewResponse,
    BulkTopViewPreviewRowOut,
    BulkTopViewRepostRequest,
    ImportTopViewLocalRequest,
    ImportTopViewLocalResponse,
    PageTopViewItemOut,
    PageTopViewsResponse,
)
from app.modules.content import service as content_service
from app.modules.content.exporter import extract_clean_caption
from app.modules.content.models import ContentItem
from app.modules.content.schemas import ContentItemCreate
from app.modules.facebook import service as facebook_service
from app.modules.facebook.graph_client import MetaGraphError
from app.modules.facebook.models import FbPage, FbToken, FbTokenGroup, FbTokenPage
from app.modules.media.downloader import VideoDownloadError, VideoDownloader, get_video_downloader
from app.modules.media.video_utils import extract_video_avatar_frame

_running_campaign_tasks: dict[int, asyncio.Task] = {}
_campaign_wake_events: dict[int, asyncio.Event] = {}
_URL_RE = re.compile(r"https?://[^\s<>'\"()\[\]]+", re.IGNORECASE)


@dataclass
class CampaignRuntimeState:
    activity: str = "idle"
    message: str | None = None
    active_item_id: int | None = None
    stage_label: str | None = None
    started_at: datetime | None = None
    estimated_total_seconds: float | None = None
    reported_percent: int | None = None
    reported_remaining_seconds: float | None = None
    wait_until: datetime | None = None
    wait_total_seconds: float | None = None
    item_failover_notes: dict[int, str] = field(default_factory=dict)


_campaign_runtime_state: dict[int, CampaignRuntimeState] = {}
_avg_upload_bps: float = 1.5 * 1024 * 1024  # 1.5 MB/s initial moving estimate
_avg_publish_overhead_s: float = 7.0
_avg_comment_s: float = 4.0


def _get_runtime_state(campaign_id: int) -> CampaignRuntimeState:
    rt = _campaign_runtime_state.get(campaign_id)
    if rt is None:
        rt = CampaignRuntimeState()
        _campaign_runtime_state[campaign_id] = rt
    return rt


def _estimate_publish_seconds(video_path: Path) -> float:
    try:
        if video_path.is_file():
            file_size = video_path.stat().st_size
            upload_s = file_size / max(_avg_upload_bps, 200_000.0)
            return round(max(4.0, min(180.0, _avg_publish_overhead_s + upload_s)), 1)
    except OSError:
        pass
    return 12.0


def _update_publish_speed_estimate(file_size: int, elapsed_s: float) -> None:
    global _avg_upload_bps, _avg_publish_overhead_s
    if elapsed_s <= 0.1 or file_size <= 0:
        return
    effective_upload_s = max(0.5, elapsed_s - 4.0)
    observed_bps = file_size / effective_upload_s
    observed_bps = max(150_000.0, min(25_000_000.0, observed_bps))
    _avg_upload_bps = _avg_upload_bps * 0.7 + observed_bps * 0.3
    _avg_publish_overhead_s = max(3.0, min(15.0, _avg_publish_overhead_s * 0.8 + min(elapsed_s, 10.0) * 0.2))


def _update_comment_speed_estimate(elapsed_s: float) -> None:
    global _avg_comment_s
    if elapsed_s <= 0.1:
        return
    clamped = max(1.5, min(20.0, elapsed_s))
    _avg_comment_s = round(_avg_comment_s * 0.7 + clamped * 0.3, 2)


def _supports_kwarg(fn: Any, name: str) -> bool:
    try:
        sig = inspect.signature(fn)
        if name in sig.parameters:
            return True
        return any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())
    except (ValueError, TypeError):
        return False


def _wake_campaign(campaign_id: int) -> None:
    ev = _campaign_wake_events.get(campaign_id)
    if ev is not None:
        ev.set()


def _compute_live_metrics(
    rt: CampaignRuntimeState | None, now: datetime
) -> tuple[int | None, float | None, float | None, float | None]:
    """Return (progress_percent, est_remaining_sec, delay_remaining_sec, delay_total_sec)."""
    if rt is None:
        return None, None, None, None
    if rt.activity in ("delay_post", "delay_comment", "delay_hourly_quota", "delay_avatar") and rt.wait_until is not None:
        rem = max(0.0, (rt.wait_until - now).total_seconds())
        tot = rt.wait_total_seconds if rt.wait_total_seconds is not None else rem
        return None, None, round(rem, 1), round(max(tot, rem), 1)
    if rt.activity in ("downloading", "setting_avatar", "publishing", "commenting") and rt.started_at is not None:
        elapsed = max(0.0, (now - rt.started_at).total_seconds())
        est_tot = max(1.0, float(rt.estimated_total_seconds or 10.0))
        time_pct = min(96, int((elapsed / est_tot) * 96))
        rep_pct = rt.reported_percent
        if rep_pct is not None and rep_pct >= 100:
            pct = 100
        else:
            pct = max(time_pct, int(rep_pct or 0))
            pct = max(1, min(99, pct))
        if rt.reported_remaining_seconds is not None:
            rem_s = max(0.0, float(rt.reported_remaining_seconds))
        else:
            rem_s = max(0.5, est_tot - elapsed)
        return pct, round(rem_s, 1), None, None
    return None, None, None, None


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _build_first_comment(
    enabled: bool, prefix: str, first_chapter_url: str | None
) -> str | None:
    if not enabled:
        return None
    link = (first_chapter_url or "").strip()
    if not link:
        return None
    clean_prefix = (prefix or "FULL STORY").strip().rstrip(":").strip() or "FULL STORY"
    return f"{clean_prefix}: {link}"


def _extract_first_url(text: str | None) -> str:
    if not text:
        return ""
    m = _URL_RE.search(text)
    return m.group(0).rstrip(".,;:!?…\"'”’)") if m else ""


def _resolve_caption_and_chapter_url(
    raw_caption: str | None,
    raw_first_chapter_url: str | None,
    *,
    strip_link_from_caption: bool,
) -> tuple[str, str]:
    """Extract first_chapter_url BEFORE optionally stripping URLs from caption so First Comment stays intact."""
    cap_raw = raw_caption or ""
    ch1 = (raw_first_chapter_url or "").strip() or _extract_first_url(cap_raw)
    final_cap = extract_clean_caption(cap_raw, ch1) if strip_link_from_caption else cap_raw
    return final_cap, ch1


ACTIVE_CAMPAIGN_STATUSES = ("scheduled", "queued", "running", "paused")
ACTIVE_ITEM_STATUSES = ("pending", "uploading")


def _normalize_comment_mode(value: str | None) -> str:
    return "immediate" if (value or "").strip().lower() == "immediate" else "after_all"


def _normalize_token_distribution_mode(value: str | None) -> str:
    norm = (value or "").strip().lower()
    if norm == "daily_single_token":
        return "daily_single_token"
    if norm == "priority_failover":
        return "priority_failover"
    return "round_robin"


def _clamp_368_threshold(value: int | None) -> int:
    try:
        return max(1, min(5, int(value if value is not None else 2)))
    except (TypeError, ValueError):
        return 2


def _get_active_campaign_pages_map(
    db: Session, *, exclude_campaign_id: int | None = None
) -> dict[int, tuple[int, str, str]]:
    """Return {page_id: (campaign_id, campaign_name, campaign_status)} for pages locked in active campaigns."""
    stmt = (
        select(
            AutoPostItem.page_id,
            AutoPostCampaign.id,
            AutoPostCampaign.name,
            AutoPostCampaign.status,
        )
        .join(AutoPostCampaign, AutoPostItem.campaign_id == AutoPostCampaign.id)
        .where(
            AutoPostCampaign.status.in_(ACTIVE_CAMPAIGN_STATUSES),
            AutoPostItem.status.in_(ACTIVE_ITEM_STATUSES),
        )
        .order_by(AutoPostCampaign.id.asc())
    )
    if exclude_campaign_id is not None:
        stmt = stmt.where(AutoPostCampaign.id != exclude_campaign_id)
    rows = db.execute(stmt).all()
    result: dict[int, tuple[int, str, str]] = {}
    for pid, cid, cname, cstatus in rows:
        if int(pid) not in result:
            result[int(pid)] = (int(cid), str(cname), str(cstatus))
    return result


def _get_active_campaign_content_map(
    db: Session, *, exclude_campaign_id: int | None = None
) -> dict[int, tuple[int, str, str]]:
    """Return {content_item_id: (campaign_id, campaign_name, campaign_status)} for content locked in active campaigns."""
    stmt = (
        select(
            AutoPostItem.content_item_id,
            AutoPostCampaign.id,
            AutoPostCampaign.name,
            AutoPostCampaign.status,
        )
        .join(AutoPostCampaign, AutoPostItem.campaign_id == AutoPostCampaign.id)
        .where(
            AutoPostItem.content_item_id.is_not(None),
            AutoPostCampaign.status.in_(ACTIVE_CAMPAIGN_STATUSES),
            AutoPostItem.status.in_(ACTIVE_ITEM_STATUSES),
        )
        .order_by(AutoPostCampaign.id.asc())
    )
    if exclude_campaign_id is not None:
        stmt = stmt.where(AutoPostCampaign.id != exclude_campaign_id)
    rows = db.execute(stmt).all()
    result: dict[int, tuple[int, str, str]] = {}
    for content_id, cid, cname, cstatus in rows:
        if content_id is not None and int(content_id) not in result:
            result[int(content_id)] = (int(cid), str(cname), str(cstatus))
    return result


def _reserve_content_items_for_campaign(
    db: Session, content_item_ids: list[int | None]
) -> None:
    """Move ready ContentItems into 'queued' status so other campaigns cannot pick them."""
    unique_ids = list(dict.fromkeys(int(cid) for cid in content_item_ids if cid is not None))
    if not unique_ids:
        return
    now = _utcnow()
    items = (
        db.execute(select(ContentItem).where(ContentItem.id.in_(unique_ids)))
        .scalars()
        .all()
    )
    source_ids: set[int] = set()
    for ci in items:
        if ci.status == "ready":
            ci.status = "queued"
            ci.updated_at = now
            if ci.source_id is not None:
                source_ids.add(ci.source_id)
    for sid in source_ids:
        content_service.sync_source_status(db, sid)


def _release_content_items_if_unclaimed(
    db: Session, content_item_ids: list[int | None]
) -> None:
    """Return queued ContentItems to 'ready' if no active campaign still holds them."""
    unique_ids = list(dict.fromkeys(int(cid) for cid in content_item_ids if cid is not None))
    if not unique_ids:
        return
    db.flush()
    still_claimed = set(
        db.execute(
            select(AutoPostItem.content_item_id)
            .join(AutoPostCampaign, AutoPostItem.campaign_id == AutoPostCampaign.id)
            .where(
                AutoPostItem.content_item_id.in_(unique_ids),
                AutoPostCampaign.status.in_(ACTIVE_CAMPAIGN_STATUSES),
                AutoPostItem.status.in_(ACTIVE_ITEM_STATUSES),
            )
        )
        .scalars()
        .all()
    )
    now = _utcnow()
    items = (
        db.execute(select(ContentItem).where(ContentItem.id.in_(unique_ids)))
        .scalars()
        .all()
    )
    source_ids: set[int] = set()
    for ci in items:
        if ci.status == "queued" and ci.id not in still_claimed:
            ci.status = "ready"
            ci.updated_at = now
            if ci.source_id is not None:
                source_ids.add(ci.source_id)
    for sid in source_ids:
        content_service.sync_source_status(db, sid)


# --- Settings ---


def get_or_create_settings(db: Session) -> AutoPostSettings:
    row = db.get(AutoPostSettings, 1)
    if row is None:
        row = AutoPostSettings(
            id=1,
            default_cooldown_hours=5.0,
            default_top_views_limit=3,
            default_comment_enabled=True,
            default_comment_prefix="FULL STORY",
            default_comment_mode="after_all",
            default_is_ai_generated=True,
            default_strip_link_from_caption=False,
            delay_min_seconds=60,
            delay_max_seconds=120,
            comment_delay_min_seconds=30,
            comment_delay_max_seconds=60,
            max_posts_per_token_per_hour=8,
            token_distribution_mode="round_robin",
            error_368_token_lock_threshold=2,
            auto_set_avatar_on_first_post=True,
            avatar_crop_mode="square_center",
            avatar_delay_min_seconds=30,
            avatar_delay_max_seconds=60,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
    return row


def get_settings_out(db: Session) -> AutoPostSettingsOut:
    s = get_or_create_settings(db)
    crop_mode = s.avatar_crop_mode if s.avatar_crop_mode in ("square_center", "original_frame") else "square_center"

    proxy_configured = False
    proxy_host: str | None = None
    proxy_port: int | None = None
    proxy_username: str | None = None
    proxy_masked = s.proxy_masked
    raw_proxy = decrypt_secret(s.encrypted_proxy_url or "") if s.encrypted_proxy_url else ""
    if raw_proxy.strip():
        try:
            parsed = parse_proxy_string(raw_proxy)
            proxy_configured = True
            proxy_host = parsed.host
            proxy_port = parsed.port
            proxy_username = parsed.username
            proxy_masked = parsed.masked_display
        except ProxyConfigurationError:
            proxy_configured = False

    return AutoPostSettingsOut(
        default_cooldown_hours=s.default_cooldown_hours,
        default_top_views_limit=s.default_top_views_limit,
        default_comment_enabled=s.default_comment_enabled,
        default_comment_prefix=s.default_comment_prefix,
        default_comment_mode=_normalize_comment_mode(s.default_comment_mode),  # type: ignore[arg-type]
        default_is_ai_generated=bool(s.default_is_ai_generated),
        default_strip_link_from_caption=bool(getattr(s, "default_strip_link_from_caption", False)),
        delay_min_seconds=s.delay_min_seconds,
        delay_max_seconds=s.delay_max_seconds,
        comment_delay_min_seconds=s.comment_delay_min_seconds,
        comment_delay_max_seconds=s.comment_delay_max_seconds,
        max_posts_per_token_per_hour=s.max_posts_per_token_per_hour,
        token_distribution_mode=_normalize_token_distribution_mode(
            getattr(s, "token_distribution_mode", None)
        ),  # type: ignore[arg-type]
        error_368_token_lock_threshold=_clamp_368_threshold(
            getattr(s, "error_368_token_lock_threshold", 2)
        ),
        auto_delete_suspended_pages=bool(getattr(s, "auto_delete_suspended_pages", True)),
        auto_set_avatar_on_first_post=bool(s.auto_set_avatar_on_first_post),
        avatar_crop_mode=crop_mode,  # type: ignore[arg-type]
        avatar_delay_min_seconds=int(s.avatar_delay_min_seconds),
        avatar_delay_max_seconds=int(s.avatar_delay_max_seconds),
        proxy_enabled=bool(s.proxy_enabled),
        proxy_configured=proxy_configured,
        proxy_host=proxy_host,
        proxy_port=proxy_port,
        proxy_username=proxy_username,
        proxy_masked=proxy_masked,
        updated_at=s.updated_at,
    )


def update_settings(db: Session, payload: AutoPostSettingsUpdate) -> AutoPostSettingsOut:
    s = get_or_create_settings(db)
    if payload.default_cooldown_hours is not None:
        s.default_cooldown_hours = payload.default_cooldown_hours
    if payload.default_top_views_limit is not None:
        s.default_top_views_limit = payload.default_top_views_limit
    if payload.default_comment_enabled is not None:
        s.default_comment_enabled = payload.default_comment_enabled
    if payload.default_comment_prefix is not None:
        s.default_comment_prefix = payload.default_comment_prefix.strip() or "FULL STORY"
    if payload.default_comment_mode is not None:
        s.default_comment_mode = _normalize_comment_mode(payload.default_comment_mode)
    if payload.default_is_ai_generated is not None:
        s.default_is_ai_generated = bool(payload.default_is_ai_generated)
    if payload.default_strip_link_from_caption is not None:
        s.default_strip_link_from_caption = bool(payload.default_strip_link_from_caption)
    if payload.delay_min_seconds is not None:
        s.delay_min_seconds = payload.delay_min_seconds
    if payload.delay_max_seconds is not None:
        s.delay_max_seconds = payload.delay_max_seconds
    if s.delay_max_seconds < s.delay_min_seconds:
        s.delay_max_seconds = s.delay_min_seconds
    if payload.comment_delay_min_seconds is not None:
        s.comment_delay_min_seconds = payload.comment_delay_min_seconds
    if payload.comment_delay_max_seconds is not None:
        s.comment_delay_max_seconds = payload.comment_delay_max_seconds
    if s.comment_delay_max_seconds < s.comment_delay_min_seconds:
        s.comment_delay_max_seconds = s.comment_delay_min_seconds
    if payload.max_posts_per_token_per_hour is not None:
        s.max_posts_per_token_per_hour = payload.max_posts_per_token_per_hour
    if payload.token_distribution_mode is not None:
        s.token_distribution_mode = _normalize_token_distribution_mode(payload.token_distribution_mode)
    if payload.error_368_token_lock_threshold is not None:
        s.error_368_token_lock_threshold = _clamp_368_threshold(payload.error_368_token_lock_threshold)
    if payload.auto_delete_suspended_pages is not None:
        s.auto_delete_suspended_pages = bool(payload.auto_delete_suspended_pages)
    if payload.auto_set_avatar_on_first_post is not None:
        s.auto_set_avatar_on_first_post = bool(payload.auto_set_avatar_on_first_post)
    if payload.avatar_crop_mode is not None:
        s.avatar_crop_mode = payload.avatar_crop_mode
    if payload.avatar_delay_min_seconds is not None:
        s.avatar_delay_min_seconds = payload.avatar_delay_min_seconds
    if payload.avatar_delay_max_seconds is not None:
        s.avatar_delay_max_seconds = payload.avatar_delay_max_seconds
    if s.avatar_delay_max_seconds < s.avatar_delay_min_seconds:
        s.avatar_delay_max_seconds = s.avatar_delay_min_seconds

    if payload.clear_proxy:
        s.encrypted_proxy_url = None
        s.proxy_masked = None
        s.proxy_enabled = False
    elif payload.proxy_raw is not None and payload.proxy_raw.strip():
        try:
            parsed_proxy = parse_proxy_string(payload.proxy_raw.strip())
        except ProxyConfigurationError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        s.encrypted_proxy_url = encrypt_secret(payload.proxy_raw.strip())
        s.proxy_masked = parsed_proxy.masked_display

    if payload.proxy_enabled is not None:
        s.proxy_enabled = bool(payload.proxy_enabled)

    if s.proxy_enabled:
        effective_raw = decrypt_secret(s.encrypted_proxy_url or "") if s.encrypted_proxy_url else ""
        if not effective_raw.strip():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Vui lòng nhập cấu hình Proxy hợp lệ (dạng host:port:user:pass) trước khi bật Proxy.",
            )
        try:
            parse_proxy_string(effective_raw)
        except ProxyConfigurationError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    s.updated_at = _utcnow()
    db.commit()
    db.refresh(s)
    effective_proxy = decrypt_secret(s.encrypted_proxy_url or "") if s.encrypted_proxy_url else None
    set_meta_proxy_runtime(bool(s.proxy_enabled), effective_proxy or None)
    return get_settings_out(db)


async def test_proxy_connection(
    db: Session, payload: AutoPostProxyTestRequest
) -> AutoPostProxyTestResponse:
    raw = (payload.proxy_raw or "").strip()
    if not raw:
        s = get_or_create_settings(db)
        raw = (decrypt_secret(s.encrypted_proxy_url or "") if s.encrypted_proxy_url else "").strip()
    if not raw:
        return AutoPostProxyTestResponse(
            ok=False,
            message="Chưa nhập hoặc chưa lưu cấu hình Proxy để kiểm tra.",
        )
    res = await test_outbound_proxy(raw)
    return AutoPostProxyTestResponse(
        ok=res.ok,
        outbound_ip=res.outbound_ip,
        latency_ms=res.latency_ms,
        meta_reachable=res.meta_reachable,
        meta_latency_ms=res.meta_latency_ms,
        proxy_masked=res.proxy_masked,
        message=res.message,
    )


# --- Token Selection Helpers (Priority Primary -> Backup #2, #3) ---


def _get_ordered_token_links_for_page(
    page: FbPage,
    token_group_id: int | None = None,
    excluded_token_ids: set[int] | None = None,
    preferred_token_id: int | None = None,
) -> tuple[list[FbTokenPage], list[FbTokenPage], str | None]:
    """Return (active_links, all_matching_links, error_reason) ordered by (preferred, priority ASC, id ASC).

    When `token_group_id` is None (default), all enabled tokens managing this Page are considered
    in priority order: Preferred Token (if requested) -> #1 Primary -> #2 Backup -> #3 Backup...
    """
    matching = [
        lnk
        for lnk in (page.token_links or [])
        if lnk.is_enabled
        and lnk.token is not None
        and (token_group_id is None or lnk.token.group_id == token_group_id)
    ]
    matching.sort(
        key=lambda lnk: (
            0 if (preferred_token_id is not None and lnk.token_id == preferred_token_id) else 1,
            int(lnk.priority or 1),
            lnk.id,
        )
    )
    if not matching:
        if token_group_id is not None:
            return [], [], "Page không thuộc Nhóm Token đang chọn."
        return [], [], "Page chưa có Token nào đang bật."

    excluded = excluded_token_ids or set()
    active = [
        lnk
        for lnk in matching
        if lnk.token is not None and not lnk.token.is_locked and lnk.token.id not in excluded
    ]
    if not active:
        names = ", ".join(lnk.token.name for lnk in matching if lnk.token)
        if token_group_id is not None:
            return [], matching, f"Token trong nhóm này đang bị khóa ({names})."
        return [], matching, f"Tất cả Token quản lý Page này đang bị khóa ({names})."
    return active, matching, None


def _compute_token_recent_load_map(
    db: Session,
    token_ids: set[int] | list[int],
    *,
    now: datetime | None = None,
) -> dict[int, int]:
    """Count published/deleted posts per token in the rolling last 60 minutes."""
    unique_ids = [int(tid) for tid in set(token_ids) if tid is not None]
    if not unique_ids:
        return {}
    ref_now = _ensure_utc(now) or _utcnow()
    window_start = ref_now - timedelta(hours=1)
    rows = (
        db.execute(
            select(AutoPostItem.token_id)
            .where(
                AutoPostItem.token_id.in_(unique_ids),
                AutoPostItem.status.in_(("published", "deleted")),
                AutoPostItem.published_at.is_not(None),
                AutoPostItem.published_at >= window_start,
            )
        )
        .scalars()
        .all()
    )
    counts: dict[int, int] = {tid: 0 for tid in unique_ids}
    for tid in rows:
        if tid is not None:
            counts[int(tid)] = counts.get(int(tid), 0) + 1
    return counts


def _get_daily_used_token_ids(
    db: Session,
    *,
    exclude_campaign_id: int | None = None,
    today_str: str | None = None,
) -> set[int]:
    """Return token_ids that already used their single GMT+7 daily Auto Post slot in another campaign.

    Considers:
    1. Tokens stamped with `last_auto_post_date == today_gmt7` (excluding `exclude_campaign_id`).
    2. Tokens currently reserved/used by another active campaign (`running`/`queued`/`paused`/today's `scheduled`).
    """
    today = today_str or gmt7_today_str()
    used: set[int] = set()

    stmt_tok = select(FbToken.id, FbToken.last_auto_post_campaign_id).where(
        FbToken.last_auto_post_date == today
    )
    for tid, last_cid in db.execute(stmt_tok).all():
        if exclude_campaign_id is not None and last_cid is not None and int(last_cid) == exclude_campaign_id:
            continue
        used.add(int(tid))

    stmt_active = (
        select(
            AutoPostItem.token_id,
            AutoPostCampaign.id,
            AutoPostCampaign.status,
            AutoPostCampaign.scheduled_at,
            AutoPostCampaign.created_at,
        )
        .join(AutoPostCampaign, AutoPostItem.campaign_id == AutoPostCampaign.id)
        .where(
            AutoPostItem.token_id.is_not(None),
            AutoPostCampaign.status.in_(ACTIVE_CAMPAIGN_STATUSES),
            AutoPostItem.status.in_(("pending", "uploading", "published", "deleted")),
        )
    )
    if exclude_campaign_id is not None:
        stmt_active = stmt_active.where(AutoPostCampaign.id != exclude_campaign_id)
    for tok_id, _cid, c_status, sched_at, created_at in db.execute(stmt_active).all():
        if tok_id is None:
            continue
        if c_status == "scheduled":
            if to_gmt7_date_str(sched_at) == today:
                used.add(int(tok_id))
        elif c_status == "running" or to_gmt7_date_str(created_at) == today:
            used.add(int(tok_id))

    return used


def _token_daily_lru_key(lnk: FbTokenPage) -> tuple[str, float, int, int]:
    """Sort key placing never-used / longest-rested (oldest GMT+7 date) tokens first."""
    tok = lnk.token
    last_date = (getattr(tok, "last_auto_post_date", None) or "0000-00-00") if tok is not None else "9999-99-99"
    last_at = _ensure_utc(getattr(tok, "last_auto_post_at", None)) if tok is not None else None
    last_ts = last_at.timestamp() if last_at is not None else 0.0
    return (last_date, last_ts, int(lnk.priority or 1), lnk.id)


def _order_active_links_for_distribution(
    active_links: list[FbTokenPage],
    *,
    distribution_mode: str,
    recent_load: dict[int, int] | None = None,
    session_load: dict[int, int] | None = None,
    last_used_seq: dict[int, int] | None = None,
    preferred_token_id: int | None = None,
    daily_used_token_ids: set[int] | None = None,
    campaign_sticky_token_ids: set[int] | None = None,
) -> list[FbTokenPage]:
    """Order active token links according to `daily_single_token`, `round_robin`, or `priority_failover`.

    If `preferred_token_id` is explicitly provided, that token is always placed first while remaining
    tokens follow the configured distribution order.
    """
    if len(active_links) <= 1:
        return list(active_links)
    mode = _normalize_token_distribution_mode(distribution_mode)
    if mode == "daily_single_token":
        daily_used = daily_used_token_ids or set()
        sticky = campaign_sticky_token_ids or set()
        return sorted(
            active_links,
            key=lambda lnk: (
                0 if (preferred_token_id is not None and lnk.token_id == preferred_token_id) else 1,
                0 if lnk.token_id in sticky else 1,
                0 if lnk.token_id not in daily_used else 1,
                _token_daily_lru_key(lnk),
            ),
        )
    if mode != "round_robin":
        return sorted(
            active_links,
            key=lambda lnk: (
                0 if (preferred_token_id is not None and lnk.token_id == preferred_token_id) else 1,
                int(lnk.priority or 1),
                lnk.id,
            ),
        )
    rec = recent_load or {}
    ses = session_load or {}
    seq = last_used_seq or {}
    return sorted(
        active_links,
        key=lambda lnk: (
            0 if (preferred_token_id is not None and lnk.token_id == preferred_token_id) else 1,
            rec.get(lnk.token_id, 0) + ses.get(lnk.token_id, 0),
            seq.get(lnk.token_id, 0),
            int(lnk.priority or 1),
            lnk.id,
        ),
    )


def _pick_token_link_for_page(
    page: FbPage,
    token_group_id: int | None = None,
    excluded_token_ids: set[int] | None = None,
    preferred_token_id: int | None = None,
    *,
    distribution_mode: str = "priority_failover",
    recent_load: dict[int, int] | None = None,
    session_load: dict[int, int] | None = None,
    last_used_seq: dict[int, int] | None = None,
    daily_used_token_ids: set[int] | None = None,
    campaign_sticky_token_ids: set[int] | None = None,
    strict_daily_block: bool = True,
) -> tuple[FbTokenPage | None, list[FbTokenPage], str | None]:
    active, matching, err = _get_ordered_token_links_for_page(
        page,
        token_group_id=token_group_id,
        excluded_token_ids=excluded_token_ids,
        preferred_token_id=preferred_token_id,
    )
    if active:
        mode = _normalize_token_distribution_mode(distribution_mode)
        ordered = _order_active_links_for_distribution(
            active,
            distribution_mode=mode,
            recent_load=recent_load,
            session_load=session_load,
            last_used_seq=last_used_seq,
            preferred_token_id=preferred_token_id,
            daily_used_token_ids=daily_used_token_ids,
            campaign_sticky_token_ids=campaign_sticky_token_ids,
        )
        if mode == "daily_single_token" and strict_daily_block and preferred_token_id is None:
            daily_used = daily_used_token_ids or set()
            sticky = campaign_sticky_token_ids or set()
            has_available = any(
                (lnk.token_id in sticky) or (lnk.token_id not in daily_used)
                for lnk in ordered
            )
            if not has_available:
                names = ", ".join(lnk.token.name for lnk in ordered if lnk.token)
                return (
                    ordered[0],
                    ordered[1:],
                    (
                        f"Tất cả {len(ordered)} Token của Page này ({names}) đã dùng xong lượt hôm nay (GMT+7) — "
                        "tự mở lại lúc 00:00 ngày mai (hoặc bấm Reset lượt hôm nay / chọn đích danh Token ưu tiên)."
                    ),
                )
        return ordered[0], ordered[1:], None
    return (matching[0] if matching else None), [], err


def _pick_token_link_for_page_in_group(
    page: FbPage, token_group_id: int | None
) -> tuple[FbTokenPage | None, str | None]:
    lnk, _backups, err = _pick_token_link_for_page(page, token_group_id=token_group_id)
    return lnk, err


def _load_pages_with_links(db: Session, page_ids: list[int] | None = None) -> list[FbPage]:
    stmt = select(FbPage).options(
        selectinload(FbPage.token_links)
        .selectinload(FbTokenPage.token)
        .selectinload(FbToken.group)
    )
    if page_ids is not None:
        if not page_ids:
            return []
        stmt = stmt.where(FbPage.id.in_(page_ids))
    return list(db.execute(stmt.order_by(FbPage.name.asc())).scalars().all())


# --- Targets Overview ---


def _normalize_shift_text(value: str) -> str:
    stripped = unicodedata.normalize("NFD", value)
    without_marks = "".join(ch for ch in stripped if unicodedata.category(ch) != "Mn")
    return without_marks.replace("đ", "d").replace("Đ", "d").lower().strip()


def pick_default_token_group_id(
    tg_outs: list[AutoPostTokenGroupOut],
    reference_hour: int | None = None,
) -> int | None:
    if not tg_outs:
        return None
    hour = now_gmt7().hour if reference_hour is None else reference_hour
    if 5 <= hour < 12:
        keyword_groups = [("sang", "morning", "am")]
    elif 12 <= hour < 18:
        keyword_groups = [("chieu", "trua", "afternoon", "pm")]
    elif 18 <= hour < 22:
        keyword_groups = [("toi", "evening"), ("dem", "night", "khuya")]
    else:
        keyword_groups = [("dem", "night", "khuya"), ("toi", "evening")]

    for keywords in keyword_groups:
        matches = [
            tg for tg in tg_outs if any(kw in _normalize_shift_text(tg.name) for kw in keywords)
        ]
        if matches:
            active_match = next((tg for tg in matches if tg.active_token_count > 0), None)
            return (active_match or matches[0]).id

    active_any = next((tg for tg in tg_outs if tg.active_token_count > 0), None)
    return (active_any or tg_outs[0]).id


def get_autopost_targets(
    db: Session,
    *,
    token_group_id: int | None = None,
    reference_hour: int | None = None,
    token_distribution_mode: str | None = None,
) -> AutoPostTargetsResponse:
    groups = (
        db.execute(
            select(FbTokenGroup)
            .options(selectinload(FbTokenGroup.tokens).selectinload(FbToken.page_links))
            .order_by(FbTokenGroup.sort_order.asc(), FbTokenGroup.id.asc())
        )
        .scalars()
        .all()
    )
    tg_outs: list[AutoPostTokenGroupOut] = []
    for g in groups:
        toks = g.tokens or []
        active_c = sum(1 for t in toks if not t.is_locked)
        locked_c = sum(1 for t in toks if t.is_locked)
        unique_pids = {lnk.page_id for t in toks for lnk in (t.page_links or []) if lnk.is_enabled}
        tg_outs.append(
            AutoPostTokenGroupOut(
                id=g.id,
                name=g.name,
                color=g.color,
                token_count=len(toks),
                active_token_count=active_c,
                locked_token_count=locked_c,
                unique_page_count=len(unique_pids),
            )
        )

    all_tokens = (
        db.execute(
            select(FbToken)
            .options(selectinload(FbToken.group), selectinload(FbToken.page_links))
            .order_by(FbToken.name.asc(), FbToken.id.asc())
        )
        .scalars()
        .all()
    )
    today_gmt7 = gmt7_today_str()
    daily_used_ids = _get_daily_used_token_ids(db, today_str=today_gmt7)
    target_settings = get_or_create_settings(db)
    target_dist_mode = _normalize_token_distribution_mode(
        token_distribution_mode
        if token_distribution_mode is not None
        else getattr(target_settings, "token_distribution_mode", None)
    )
    token_outs = [
        AutoPostTokenOptionOut(
            id=tok.id,
            name=tok.name,
            group_id=tok.group_id,
            group_name=tok.group.name if tok.group else None,
            is_locked=bool(tok.is_locked),
            page_count=len({lnk.page_id for lnk in (tok.page_links or []) if lnk.is_enabled}),
            used_today=(tok.id in daily_used_ids),
            last_auto_post_date=getattr(tok, "last_auto_post_date", None),
            last_auto_post_campaign_id=getattr(tok, "last_auto_post_campaign_id", None),
            days_rested=days_since_gmt7_date(
                getattr(tok, "last_auto_post_date", None), today_str=today_gmt7
            ),
        )
        for tok in all_tokens
    ]

    selected_tg_id = token_group_id

    page_groups = (
        db.execute(select(FbPageGroup).order_by(FbPageGroup.sort_order.asc(), FbPageGroup.id.asc()))
        .scalars()
        .all()
    )
    states = (
        db.execute(select(FbPageState).options(selectinload(FbPageState.page_group)))
        .scalars()
        .all()
    )
    state_by_page = {s.page_id: s for s in states}
    pg_counts: dict[int, int] = {}
    for s in states:
        if s.page_group_id is not None:
            pg_counts[s.page_group_id] = pg_counts.get(s.page_group_id, 0) + 1

    pg_outs = [
        AutoPostPageGroupOut(
            id=pg.id,
            name=pg.name,
            color=pg.color,
            page_count=pg_counts.get(pg.id, 0),
        )
        for pg in page_groups
    ]

    # Count owned ContentItems per Page (for Repost overview)
    owned_rows = db.execute(
        select(ContentItem.owner_page_id).where(ContentItem.owner_page_id.is_not(None))
    ).scalars().all()
    owned_counts: dict[int, int] = {}
    for pid in owned_rows:
        owned_counts[int(pid)] = owned_counts.get(int(pid), 0) + 1

    pages = _load_pages_with_links(db)
    active_pages_map = _get_active_campaign_pages_map(db)
    page_outs: list[AutoPostTargetPageOut] = []
    for p in pages:
        st = state_by_page.get(p.id)
        eff = analytics_service.compute_page_effective_status(db, p, st)
        active_links, all_matching, tok_err = _get_ordered_token_links_for_page(
            p, token_group_id=selected_tg_id
        )
        if target_dist_mode == "daily_single_token" and tok_err is None:
            picked_lnk, backup_links_ordered, daily_err = _pick_token_link_for_page(
                p,
                token_group_id=selected_tg_id,
                distribution_mode="daily_single_token",
                daily_used_token_ids=daily_used_ids,
                strict_daily_block=True,
            )
            primary_lnk = picked_lnk
            backup_names = [
                lnk.token.name for lnk in backup_links_ordered if lnk.token is not None
            ]
            tok_err = daily_err
        else:
            primary_lnk = active_links[0] if active_links else (all_matching[0] if all_matching else None)
            backup_names = [
                lnk.token.name for lnk in active_links[1:] if lnk.token is not None
            ]
        tok_id: int | None = primary_lnk.token.id if (primary_lnk and primary_lnk.token) else None
        tok_name: str | None = primary_lnk.token.name if (primary_lnk and primary_lnk.token) else None
        tok_locked = bool(primary_lnk.token.is_locked) if (primary_lnk and primary_lnk.token) else False
        eligible = tok_err is None
        reason: str | None = tok_err

        active_camp = active_pages_map.get(p.id)
        if active_camp is not None:
            eligible = False
            reason = f"Đang chờ đăng trong chiến dịch '{active_camp[1]}'"
        elif eff.status in ("locked_manual", "locked_post_cooldown", "locked_post_error"):
            eligible = False
            reason = eff.lock_reason or eff.label
        elif eff.status in ("locked_by_token", "unavailable") and eligible:
            eligible = False
            reason = eff.lock_reason or eff.label

        page_outs.append(
            AutoPostTargetPageOut(
                id=p.id,
                fb_page_id=p.fb_page_id,
                name=p.name,
                avatar_url=p.avatar_url,
                page_group_id=st.page_group_id if st else None,
                page_group_name=st.page_group.name if (st and st.page_group) else None,
                page_group_color=st.page_group.color if (st and st.page_group) else None,
                effective_status=eff.status,
                effective_label=eff.label,
                can_manual_unlock=eff.can_manual_unlock,
                remaining_minutes=eff.remaining_minutes,
                lock_reason=eff.lock_reason,
                token_id_for_group=tok_id,
                token_name_for_group=tok_name,
                token_locked_for_group=tok_locked,
                primary_token_id=tok_id,
                primary_token_name=tok_name,
                backup_token_names=backup_names,
                linked_token_ids=sorted(
                    {lnk.token_id for lnk in all_matching if lnk.token is not None}
                ),
                active_token_count=len(active_links),
                total_token_count=len(all_matching),
                eligible_for_post=eligible,
                ineligible_reason=reason,
                in_active_campaign=active_camp is not None,
                active_campaign_id=active_camp[0] if active_camp else None,
                active_campaign_name=active_camp[1] if active_camp else None,
                active_campaign_status=active_camp[2] if active_camp else None,
                reels_count=st.reels_count if st else 0,
                total_reel_views=st.total_reel_views if st else 0,
                views_delta_24h=st.views_delta_24h if st else 0,
                viral_reels_count=st.viral_reels_count if st else 0,
                followers_count=p.followers_count or 0,
                owned_content_count=owned_counts.get(p.id, 0),
            )
        )
    db.commit()

    return AutoPostTargetsResponse(
        token_groups=tg_outs,
        tokens=token_outs,
        page_groups=pg_outs,
        selected_token_group_id=selected_tg_id,
        pages=page_outs,
    )


# --- Per-Page Top N Views (for Page's "Đăng lại Top View" Popup) ---


def _find_local_content_for_reel(
    db: Session, page_id: int, reel: FbReel
) -> ContentItem | None:
    # 1. Exact link via AutoPostItem history (published fb_reel_id or reel_id)
    ap = db.execute(
        select(AutoPostItem)
        .where(
            AutoPostItem.page_id == page_id,
            AutoPostItem.content_item_id.is_not(None),
            (AutoPostItem.fb_reel_id == reel.fb_reel_id) | (AutoPostItem.reel_id == reel.id),
        )
        .order_by(desc(AutoPostItem.id))
        .limit(1)
    ).scalar_one_or_none()
    if ap is not None and ap.content_item_id is not None:
        ci = db.get(ContentItem, ap.content_item_id)
        if ci is not None and (ci.owner_page_id is None or ci.owner_page_id == page_id):
            return ci

    # 2. Match ContentItem owned by this Page whose source_reels_url contains fb_reel_id
    candidates = (
        db.execute(
            select(ContentItem)
            .where(ContentItem.owner_page_id == page_id)
            .order_by(desc(ContentItem.id))
        )
        .scalars()
        .all()
    )
    for ci in candidates:
        if ci.source_reels_url and reel.fb_reel_id in ci.source_reels_url:
            return ci
    return None


@dataclass
class _LatestPostCandidate:
    source_kind: Literal["fb_reel", "autopost_history", "content_warehouse"]
    page_id: int
    page_name: str
    reel: FbReel | None = None
    content_item: ContentItem | None = None
    source_item: AutoPostItem | None = None
    fb_reel_id: str | None = None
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
    video_path: str | None = None
    video_exists: bool = False
    can_auto_download: bool = False
    caption: str = ""
    first_chapter_url: str = ""
    posted_count: int = 1
    last_posted_at: datetime | None = None
    sort_tiebreaker: int = 0


def _collect_page_latest_candidates(
    db: Session,
    page: FbPage,
    *,
    period: str = "all",
    now: datetime | None = None,
) -> list[_LatestPostCandidate]:
    """Smart hybrid latest-post collector combining FB Reels, AutoPost history, and owned ContentItems."""
    ref_now = now or _utcnow()
    cutoff: datetime | None = None
    if period == "7d":
        cutoff = ref_now - timedelta(days=7)
    elif period == "30d":
        cutoff = ref_now - timedelta(days=30)

    reels = (
        db.execute(
            select(FbReel)
            .where(FbReel.page_id == page.id)
            .order_by(desc(FbReel.published_at), desc(FbReel.id))
        )
        .scalars()
        .all()
    )
    published_items = (
        db.execute(
            select(AutoPostItem)
            .where(
                AutoPostItem.page_id == page.id,
                AutoPostItem.status == "published",
            )
            .order_by(desc(AutoPostItem.published_at), desc(AutoPostItem.id))
        )
        .scalars()
        .all()
    )
    owned_contents = (
        db.execute(
            select(ContentItem)
            .where(ContentItem.owner_page_id == page.id)
            .order_by(desc(ContentItem.last_posted_at), desc(ContentItem.id))
        )
        .scalars()
        .all()
    )

    ci_by_id: dict[int, ContentItem] = {ci.id: ci for ci in owned_contents}
    ap_by_fb_reel_id: dict[str, AutoPostItem] = {}
    for ap in published_items:
        if ap.fb_reel_id and ap.fb_reel_id not in ap_by_fb_reel_id:
            ap_by_fb_reel_id[ap.fb_reel_id] = ap

    candidates: list[_LatestPostCandidate] = []
    seen_fb_reel_ids: set[str] = set()
    seen_reel_ids: set[int] = set()
    covered_ci_latest_ts: dict[int, datetime] = {}

    def _record_ci_ts(cid: int | None, ts: datetime | None) -> None:
        if cid is None or ts is None:
            return
        prev = covered_ci_latest_ts.get(cid)
        if prev is None or ts > prev:
            covered_ci_latest_ts[cid] = ts

    # 1. Synced Facebook Reels (fused with local ContentItem & matching AutoPostItem if any)
    for r in reels:
        matched_ap = ap_by_fb_reel_id.get(r.fb_reel_id)
        ci = _find_local_content_for_reel(db, page.id, r)
        if ci is None and matched_ap is not None and matched_ap.content_item_id is not None:
            cand_ci = ci_by_id.get(matched_ap.content_item_id) or db.get(
                ContentItem, matched_ap.content_item_id
            )
            if cand_ci is not None and (cand_ci.owner_page_id is None or cand_ci.owner_page_id == page.id):
                ci = cand_ci

        pub_ts = (
            _ensure_utc(r.published_at)
            or (_ensure_utc(matched_ap.published_at) if matched_ap is not None else None)
            or _ensure_utc(r.created_at)
        )
        seen_fb_reel_ids.add(r.fb_reel_id)
        seen_reel_ids.add(r.id)
        if ci is not None:
            _record_ci_ts(ci.id, pub_ts)
            if matched_ap is not None:
                _record_ci_ts(ci.id, _ensure_utc(matched_ap.published_at))

        if cutoff is not None and (pub_ts is None or pub_ts < cutoff):
            continue

        vpath: str | None = None
        vexists = False
        if ci is not None and ci.video_path and Path(ci.video_path).is_file():
            vpath = ci.video_path
            vexists = True
        elif matched_ap is not None and matched_ap.video_path and Path(matched_ap.video_path).is_file():
            vpath = matched_ap.video_path
            vexists = True
        else:
            vpath = (
                (ci.video_path if ci is not None else None)
                or (matched_ap.video_path if matched_ap is not None else None)
            )

        permalink = r.permalink_url or f"https://www.facebook.com/reel/{r.fb_reel_id}"
        cap = (
            (ci.caption if ci is not None and ci.caption else None)
            or (matched_ap.caption_used if matched_ap is not None and matched_ap.caption_used else None)
            or (r.description or "")
        )
        ch1 = (
            (ci.first_chapter_url if ci is not None and ci.first_chapter_url else None)
            or (
                matched_ap.first_chapter_url
                if matched_ap is not None and matched_ap.first_chapter_url
                else None
            )
            or _extract_first_url(cap)
        )

        candidates.append(
            _LatestPostCandidate(
                source_kind="fb_reel",
                page_id=page.id,
                page_name=page.name,
                reel=r,
                content_item=ci,
                source_item=matched_ap,
                fb_reel_id=r.fb_reel_id,
                title=ci.title if ci is not None else None,
                description=r.description,
                permalink_url=permalink,
                thumbnail_url=r.thumbnail_url,
                views=int(r.views or 0),
                views_delta_24h=int(r.views_delta_24h or 0),
                likes=int(r.likes or 0),
                comments=int(r.comments or 0),
                shares=int(r.shares or 0),
                published_at=pub_ts,
                is_viral=bool(r.is_viral),
                video_path=vpath,
                video_exists=vexists,
                can_auto_download=bool(permalink),
                caption=cap,
                first_chapter_url=ch1,
                posted_count=max(1, int(ci.posted_count or 0)) if ci is not None else 1,
                last_posted_at=pub_ts,
                sort_tiebreaker=r.id,
            )
        )

    # 2. Published AutoPost history items not yet synced into fb_reels
    for ap in published_items:
        if ap.fb_reel_id and ap.fb_reel_id in seen_fb_reel_ids:
            continue
        if not ap.fb_reel_id and ap.reel_id and ap.reel_id in seen_reel_ids:
            continue

        pub_ts = _ensure_utc(ap.published_at) or _ensure_utc(ap.created_at)
        ci: ContentItem | None = None
        if ap.content_item_id is not None:
            cand_ci = ci_by_id.get(ap.content_item_id) or db.get(ContentItem, ap.content_item_id)
            if cand_ci is not None and (cand_ci.owner_page_id is None or cand_ci.owner_page_id == page.id):
                ci = cand_ci

        if ap.fb_reel_id:
            seen_fb_reel_ids.add(ap.fb_reel_id)
        if ci is not None:
            _record_ci_ts(ci.id, pub_ts)

        if cutoff is not None and (pub_ts is None or pub_ts < cutoff):
            continue

        vpath = None
        vexists = False
        if ci is not None and ci.video_path and Path(ci.video_path).is_file():
            vpath = ci.video_path
            vexists = True
        elif ap.video_path and Path(ap.video_path).is_file():
            vpath = ap.video_path
            vexists = True
        else:
            vpath = (ci.video_path if ci is not None else None) or ap.video_path or None

        permalink = (
            ap.permalink_url
            or (f"https://www.facebook.com/reel/{ap.fb_reel_id}" if ap.fb_reel_id else None)
            or (ci.source_reels_url if ci is not None and ci.source_reels_url else None)
        )
        # Can auto-download if we have a downloadable reel URL and either a ContentItem or source_item
        can_dl = bool(permalink and (ci is not None or ap.fb_reel_id or ap.permalink_url))
        cap = ap.caption_used or (ci.caption if ci is not None else "") or ""
        ch1 = ap.first_chapter_url or (ci.first_chapter_url if ci is not None else "") or _extract_first_url(cap)

        candidates.append(
            _LatestPostCandidate(
                source_kind="autopost_history",
                page_id=page.id,
                page_name=page.name,
                reel=None,
                content_item=ci,
                source_item=ap,
                fb_reel_id=ap.fb_reel_id,
                title=ci.title if ci is not None else None,
                description=cap or None,
                permalink_url=permalink,
                thumbnail_url=None,
                views=0,
                views_delta_24h=0,
                likes=0,
                comments=0,
                shares=0,
                published_at=pub_ts,
                is_viral=False,
                video_path=vpath,
                video_exists=vexists,
                can_auto_download=can_dl,
                caption=cap,
                first_chapter_url=ch1,
                posted_count=max(1, int(ci.posted_count or 0)) if ci is not None else 1,
                last_posted_at=pub_ts,
                sort_tiebreaker=ap.id,
            )
        )

    # 3. Owned ContentItems with posting metadata not already represented by FbReel / AutoPostItem
    for ci in owned_contents:
        if int(ci.posted_count or 0) <= 0 and ci.last_posted_at is None:
            continue
        pub_ts = _ensure_utc(ci.last_posted_at) or _ensure_utc(ci.updated_at)
        prev_ts = covered_ci_latest_ts.get(ci.id)
        if prev_ts is not None and (pub_ts is None or prev_ts + timedelta(seconds=120) >= pub_ts):
            continue
        if cutoff is not None and (pub_ts is None or pub_ts < cutoff):
            continue

        vpath = ci.video_path or None
        vexists = bool(vpath and Path(vpath).is_file())
        permalink = ci.source_reels_url or None
        cap = ci.caption or ""
        ch1 = ci.first_chapter_url or _extract_first_url(cap)

        candidates.append(
            _LatestPostCandidate(
                source_kind="content_warehouse",
                page_id=page.id,
                page_name=page.name,
                reel=None,
                content_item=ci,
                source_item=None,
                fb_reel_id=None,
                title=ci.title,
                description=cap or None,
                permalink_url=permalink,
                thumbnail_url=ci.cover_image_url,
                views=0,
                views_delta_24h=0,
                likes=0,
                comments=0,
                shares=0,
                published_at=pub_ts,
                is_viral=False,
                video_path=vpath,
                video_exists=vexists,
                can_auto_download=bool(permalink),
                caption=cap,
                first_chapter_url=ch1,
                posted_count=max(1, int(ci.posted_count or 0)),
                last_posted_at=pub_ts,
                sort_tiebreaker=ci.id,
            )
        )

    min_dt = datetime.min.replace(tzinfo=timezone.utc)
    candidates.sort(
        key=lambda c: (
            c.published_at or min_dt,
            1 if c.video_exists else 0,
            c.views,
            c.sort_tiebreaker,
        ),
        reverse=True,
    )
    return candidates


def get_page_top_views(
    db: Session,
    page_id: int,
    *,
    limit: int | None = None,
    period: str = "all",
    sort_by: str = "top_views",
) -> PageTopViewsResponse:
    pages = _load_pages_with_links(db, [page_id])
    if not pages:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy Fanpage.")
    page = pages[0]
    st = db.execute(
        select(FbPageState).options(selectinload(FbPageState.page_group)).where(FbPageState.page_id == page_id)
    ).scalar_one_or_none()
    eff = analytics_service.compute_page_effective_status(db, page, st)
    db.commit()

    settings = get_or_create_settings(db)
    eff_limit = max(1, min(limit if limit is not None else settings.default_top_views_limit, 50))
    eff_sort = "latest" if sort_by == "latest" else "top_views"

    items: list[PageTopViewItemOut] = []
    if eff_sort == "latest":
        candidates = _collect_page_latest_candidates(db, page, period=period)
        for c in candidates[:eff_limit]:
            items.append(
                PageTopViewItemOut(
                    reel_id=c.reel.id if c.reel is not None else None,
                    fb_reel_id=c.fb_reel_id,
                    page_id=page.id,
                    page_name=page.name,
                    source_kind=c.source_kind,
                    source_item_id=c.source_item.id if c.source_item is not None else None,
                    title=c.title,
                    description=c.description,
                    permalink_url=c.permalink_url,
                    thumbnail_url=c.thumbnail_url,
                    views=c.views,
                    views_delta_24h=c.views_delta_24h,
                    likes=c.likes,
                    comments=c.comments,
                    shares=c.shares,
                    published_at=c.published_at,
                    is_viral=c.is_viral,
                    has_local_content=bool(c.video_exists),
                    content_item_id=c.content_item.id if c.content_item is not None else None,
                    video_path=c.video_path,
                    video_exists=c.video_exists,
                    can_auto_download=c.can_auto_download,
                    caption=c.caption,
                    first_chapter_url=c.first_chapter_url,
                    posted_count=c.posted_count,
                    last_posted_at=c.last_posted_at,
                )
            )
    else:
        stmt = select(FbReel).where(FbReel.page_id == page_id)
        now = _utcnow()
        if period == "7d":
            stmt = stmt.where(FbReel.published_at >= now - timedelta(days=7))
        elif period == "30d":
            stmt = stmt.where(FbReel.published_at >= now - timedelta(days=30))

        reels = (
            db.execute(
                stmt.order_by(desc(FbReel.views), desc(FbReel.views_delta_24h)).limit(eff_limit)
            )
            .scalars()
            .all()
        )

        for r in reels:
            ci = _find_local_content_for_reel(db, page_id, r)
            vpath = ci.video_path if ci else None
            vexists = bool(vpath and Path(vpath).is_file())
            permalink = r.permalink_url or f"https://www.facebook.com/reel/{r.fb_reel_id}"
            items.append(
                PageTopViewItemOut(
                    reel_id=r.id,
                    fb_reel_id=r.fb_reel_id,
                    page_id=page.id,
                    page_name=page.name,
                    source_kind="fb_reel",
                    source_item_id=None,
                    title=ci.title if ci else None,
                    description=r.description,
                    permalink_url=permalink,
                    thumbnail_url=r.thumbnail_url,
                    views=int(r.views or 0),
                    views_delta_24h=int(r.views_delta_24h or 0),
                    likes=int(r.likes or 0),
                    comments=int(r.comments or 0),
                    shares=int(r.shares or 0),
                    published_at=_ensure_utc(r.published_at),
                    is_viral=bool(r.is_viral),
                    has_local_content=bool(ci is not None and vexists),
                    content_item_id=ci.id if ci else None,
                    video_path=vpath,
                    video_exists=vexists,
                    can_auto_download=bool(permalink),
                    caption=(ci.caption if ci else (r.description or "")),
                    first_chapter_url=(
                        ci.first_chapter_url if ci else _extract_first_url(r.description)
                    ),
                    posted_count=int(ci.posted_count or 0) if ci else 1,
                    last_posted_at=_ensure_utc(ci.last_posted_at) if ci else _ensure_utc(r.published_at),
                )
            )

    return PageTopViewsResponse(
        page_id=page.id,
        page_name=page.name,
        fb_page_id=page.fb_page_id,
        effective_status=eff.status,
        effective_label=eff.label,
        remaining_minutes=eff.remaining_minutes,
        limit=eff_limit,
        period=period,
        sort_by=eff_sort,  # type: ignore[arg-type]
        items=items,
    )


async def _download_reel_file_async(
    page_id: int,
    fb_reel_id: str,
    reel_url: str,
    downloader: VideoDownloader | None = None,
) -> tuple[Path, str | None]:
    dl = downloader or get_video_downloader()
    out_dir = (get_settings().resolved_media_dir / "repost_imports" / f"page_{page_id}").resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = f"reel_{fb_reel_id}" if fb_reel_id else f"reel_page_{page_id}"
    res = await dl.download_highest_quality(
        url=reel_url,
        output_dir=out_dir,
        stem_name=stem,
    )
    return res.saved_path.resolve(), res.caption


def _bind_downloaded_reel_to_content(
    db: Session,
    *,
    page_id: int,
    reel: FbReel | None,
    reel_url: str,
    local_path: Path,
    existing_ci: ContentItem | None,
    caption_val: str,
    ch1_url: str,
) -> ContentItem:
    if existing_ci is not None and (existing_ci.owner_page_id is None or existing_ci.owner_page_id == page_id):
        existing_ci.owner_page_id = page_id
        existing_ci.video_path = str(local_path)
        if not existing_ci.caption and caption_val:
            existing_ci.caption = caption_val
        if not existing_ci.first_chapter_url and ch1_url:
            existing_ci.first_chapter_url = ch1_url
        if not existing_ci.source_reels_url and reel_url:
            existing_ci.source_reels_url = reel_url
        existing_ci.updated_at = _utcnow()
        db.commit()
        db.refresh(existing_ci)
        return existing_ci

    short_ref = reel.fb_reel_id[-6:] if (reel and reel.fb_reel_id) else "top"
    title_line = (caption_val.splitlines()[0] if caption_val else f"Top Reel #{short_ref}")[:180]
    ci = content_service.create_content_record(
        db,
        ContentItemCreate(
            owner_page_id=page_id,
            title=title_line or f"Top Reel #{short_ref}",
            video_path=str(local_path),
            caption=caption_val,
            first_chapter_url=ch1_url,
            source_reels_url=reel_url,
            origin_mode="manual",
            status="used",
        ),
        commit=True,
    )
    ci.posted_count = max(1, int(ci.posted_count or 0))
    ci.last_posted_at = (reel.published_at if reel else None) or _utcnow()
    db.commit()
    db.refresh(ci)
    return ci


async def import_top_view_to_local_content(
    db: Session,
    reel_id: int,
    payload: ImportTopViewLocalRequest,
    downloader: VideoDownloader | None = None,
) -> ImportTopViewLocalResponse:
    """Download an existing Page Reel (or attach a manual file) and bind it exclusively to `reel.page_id`."""
    reel = db.get(FbReel, reel_id)
    if reel is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy bài Reel.")
    page = db.get(FbPage, reel.page_id)
    if page is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy Fanpage.")

    reel_url = (reel.permalink_url or f"https://www.facebook.com/reel/{reel.fb_reel_id}").strip()
    caption_val = (
        payload.caption
        if payload.caption is not None
        else (reel.description or "")
    )
    ch1_url = (
        payload.first_chapter_url.strip()
        if payload.first_chapter_url is not None
        else _extract_first_url(caption_val)
    )
    existing_ci = _find_local_content_for_reel(db, page.id, reel)
    page_id = page.id
    page_name = page.name
    fb_reel_id = reel.fb_reel_id
    db.commit()

    if payload.manual_video_path and payload.manual_video_path.strip():
        local_path = Path(payload.manual_video_path.strip()).resolve()
        if not local_path.is_file():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Không tìm thấy file video tại đường dẫn: {local_path}",
            )
    else:
        try:
            local_path, downloaded_caption = await _download_reel_file_async(
                page_id, fb_reel_id, reel_url, downloader=downloader
            )
            if not caption_val and downloaded_caption:
                caption_val = downloaded_caption
                if not ch1_url:
                    ch1_url = _extract_first_url(caption_val)
        except (VideoDownloadError, Exception) as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Không tải được video từ link Reel: {exc}",
            ) from exc

    reel_fresh = db.get(FbReel, reel_id)
    existing_fresh = db.get(ContentItem, existing_ci.id) if existing_ci is not None else None
    ci = _bind_downloaded_reel_to_content(
        db,
        page_id=page_id,
        reel=reel_fresh,
        reel_url=reel_url,
        local_path=local_path,
        existing_ci=existing_fresh,
        caption_val=caption_val,
        ch1_url=ch1_url,
    )

    return ImportTopViewLocalResponse(
        reel_id=reel_id,
        content_item_id=ci.id,
        video_path=ci.video_path,
        caption=ci.caption,
        first_chapter_url=ci.first_chapter_url,
        message=f"Đã tải và gắn bài Top View vào Kho Content của Page '{page_name}' — sẵn sàng Đăng lại!",
    )


# --- Preview & Campaign Creation (Enforcing 1 Video = 1 Page) ---


def preview_campaign(db: Session, payload: AutoPostPreviewRequest) -> AutoPostPreviewResponse:
    tg: FbTokenGroup | None = None
    if payload.token_group_id is not None:
        tg = db.get(FbTokenGroup, payload.token_group_id)
        if tg is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy Nhóm Token.")
    tg_id = tg.id if tg is not None else None

    # Resolve target pages (from page_group_ids + explicit page_ids + explicit_pairs)
    target_page_ids: list[int] = list(payload.page_ids)
    if payload.page_group_ids:
        pg_page_ids = list(
            db.execute(
                select(FbPageState.page_id).where(
                    FbPageState.page_group_id.in_(payload.page_group_ids)
                )
            )
            .scalars()
            .all()
        )
        target_page_ids.extend(pg_page_ids)
    for ep in payload.explicit_pairs:
        target_page_ids.append(ep.page_id)
    target_page_ids = list(dict.fromkeys(target_page_ids))

    pages = _load_pages_with_links(db, target_page_ids)
    pages_by_id = {p.id: p for p in pages}
    states = (
        db.execute(
            select(FbPageState)
            .options(selectinload(FbPageState.page_group))
            .where(FbPageState.page_id.in_(target_page_ids))
        )
        .scalars()
        .all()
        if target_page_ids
        else []
    )
    state_by_page = {s.page_id: s for s in states}

    # Build pairs: either explicit_pairs OR Smart 1-to-1 pairing of eligible Pages x unassigned ContentItems
    settings_prev = get_or_create_settings(db)
    prev_strip_link = (
        bool(payload.strip_link_from_caption)
        if payload.strip_link_from_caption is not None
        else bool(getattr(settings_prev, "default_strip_link_from_caption", False))
    )
    prev_dist_mode = _normalize_token_distribution_mode(
        payload.token_distribution_mode
        if payload.token_distribution_mode is not None
        else getattr(settings_prev, "token_distribution_mode", None)
    )
    all_prev_tok_ids = {
        lnk.token_id for p in pages for lnk in (p.token_links or []) if lnk.is_enabled and lnk.token is not None
    }
    prev_recent_load = _compute_token_recent_load_map(db, all_prev_tok_ids)
    prev_daily_used = (
        _get_daily_used_token_ids(db) if prev_dist_mode == "daily_single_token" else set()
    )
    prev_sticky_token_ids: set[int] = set()
    prev_session_load: dict[int, int] = {}
    prev_last_seq: dict[int, int] = {}
    prev_seq = 0

    active_pages_map = _get_active_campaign_pages_map(db)
    active_content_map = _get_active_campaign_content_map(db)
    rows: list[AutoPostPreviewRowOut] = []
    used_content_ids: set[int] = set()
    used_source_per_page: set[tuple[int, int]] = set()
    ready_c = 0
    blocked_c = 0
    unmatched_c = 0

    def _build_row(page: FbPage, ci: ContentItem | None, cap_ov: str | None = None, ch1_ov: str | None = None) -> AutoPostPreviewRowOut:
        nonlocal ready_c, blocked_c, unmatched_c, prev_seq
        st = state_by_page.get(page.id)
        eff = analytics_service.compute_page_effective_status(db, page, st)
        lnk, backup_links, grp_err = _pick_token_link_for_page(
            page,
            token_group_id=tg_id,
            preferred_token_id=payload.preferred_token_id,
            distribution_mode=prev_dist_mode,
            recent_load=prev_recent_load,
            session_load=prev_session_load,
            last_used_seq=prev_last_seq,
            daily_used_token_ids=prev_daily_used,
            campaign_sticky_token_ids=prev_sticky_token_ids,
            strict_daily_block=True,
        )
        tok_id = lnk.token.id if (lnk and lnk.token) else None
        tok_name = lnk.token.name if (lnk and lnk.token) else None
        backup_names = [b.token.name for b in backup_links if b.token is not None]
        if tok_id is not None and grp_err is None and ci is not None:
            prev_seq += 1
            prev_session_load[tok_id] = prev_session_load.get(tok_id, 0) + 1
            prev_last_seq[tok_id] = prev_seq
            if prev_dist_mode == "daily_single_token":
                prev_sticky_token_ids.add(tok_id)

        warnings: list[str] = []
        active_page_camp = active_pages_map.get(page.id)
        if active_page_camp is not None:
            warnings.append(f"Fanpage đang chờ đăng trong chiến dịch '{active_page_camp[1]}'.")
        if grp_err:
            warnings.append(grp_err)
        if eff.status in ("locked_manual", "locked_post_cooldown", "locked_post_error"):
            warnings.append(eff.lock_reason or eff.label)

        if ci is None:
            if warnings:
                blocked_c += 1
            else:
                unmatched_c += 1
            return AutoPostPreviewRowOut(
                page_id=page.id,
                page_name=page.name,
                page_group_name=st.page_group.name if (st and st.page_group) else None,
                token_id=tok_id,
                token_name=tok_name,
                backup_token_names=backup_names,
                ready=False,
                warning=" · ".join(warnings) if warnings else "Không đủ video chưa gán Page để ghép cho Page này.",
            )

        # Enforce strict 1 Video = 1 Page rule & active campaign lock
        if ci.status == "queued" or ci.id in active_content_map:
            ac = active_content_map.get(ci.id)
            if ac is not None:
                warnings.append(f"Content đang ở trạng thái chờ trong chiến dịch '{ac[1]}'.")
            else:
                warnings.append("Content đang ở trạng thái chờ đăng trong chiến dịch khác.")
        if ci.owner_page_id is not None and ci.owner_page_id != page.id:
            warnings.append("Video này đã thuộc Page khác (quy tắc 1 Video = 1 Page).")
        if ci.id in used_content_ids:
            warnings.append("Video bị chọn trùng cho ≥ 2 Page trong cùng đợt (cấm đăng trùng).")
        if not Path(ci.video_path).is_file():
            warnings.append("Không tìm thấy file video trên ổ đĩa.")
        if ci.source_id is not None and (page.id, ci.source_id) in used_source_per_page:
            warnings.append("Trùng cùng Gói Nguồn/Truyện trên cùng 1 Page trong đợt này.")

        used_content_ids.add(ci.id)
        if ci.source_id is not None:
            used_source_per_page.add((page.id, ci.source_id))

        raw_cap = cap_ov if cap_ov is not None else (ci.caption or "")
        raw_ch1 = ch1_ov if ch1_ov is not None else (ci.first_chapter_url or "")
        cap, ch1 = _resolve_caption_and_chapter_url(
            raw_cap, raw_ch1, strip_link_from_caption=prev_strip_link
        )
        comment_prev = _build_first_comment(payload.comment_enabled, payload.comment_prefix, ch1)
        is_ready = len(warnings) == 0
        if is_ready:
            ready_c += 1
        else:
            blocked_c += 1

        return AutoPostPreviewRowOut(
            page_id=page.id,
            page_name=page.name,
            page_group_name=st.page_group.name if (st and st.page_group) else None,
            token_id=tok_id,
            token_name=tok_name,
            backup_token_names=backup_names,
            content_item_id=ci.id,
            content_title=ci.title,
            source_id=ci.source_id,
            video_filename=Path(ci.video_path).name,
            caption_preview=cap,
            comment_preview=comment_prev,
            ready=is_ready,
            warning=" · ".join(warnings) if warnings else None,
        )

    if payload.explicit_pairs:
        cids = list({ep.content_item_id for ep in payload.explicit_pairs})
        ci_map = {
            c.id: c
            for c in db.execute(select(ContentItem).where(ContentItem.id.in_(cids))).scalars().all()
        }
        for ep in payload.explicit_pairs:
            p = pages_by_id.get(ep.page_id)
            if p is None:
                continue
            rows.append(
                _build_row(
                    p,
                    ci_map.get(ep.content_item_id),
                    ep.caption_override,
                    ep.first_chapter_url_override,
                )
            )
    else:
        # Smart 1-to-1 pairing: only pick ready unassigned content items not locked in another campaign
        if payload.content_item_ids:
            ci_rows = (
                db.execute(
                    select(ContentItem).where(ContentItem.id.in_(payload.content_item_ids))
                )
                .scalars()
                .all()
            )
            ci_by_id = {c.id: c for c in ci_rows}
            available_items = [
                ci_by_id[cid]
                for cid in payload.content_item_ids
                if cid in ci_by_id
                and ci_by_id[cid].owner_page_id is None
                and ci_by_id[cid].status == "ready"
                and cid not in active_content_map
            ]
        else:
            ci_stmt = select(ContentItem).where(
                ContentItem.status == "ready",
                ContentItem.owner_page_id.is_(None),
            )
            if payload.content_project_id and payload.content_project_id != "all":
                proj_clean = str(payload.content_project_id).strip().lower()
                if proj_clean in ("unassigned", "none", "null", "0"):
                    ci_stmt = ci_stmt.where(ContentItem.project_id.is_(None))
                elif proj_clean.isdigit():
                    ci_stmt = ci_stmt.where(ContentItem.project_id == int(proj_clean))
            if payload.content_origin_mode and payload.content_origin_mode != "all":
                ci_stmt = ci_stmt.where(ContentItem.origin_mode == payload.content_origin_mode)
            if payload.content_preset_name and payload.content_preset_name != "all":
                ci_stmt = ci_stmt.where(ContentItem.preset_name == payload.content_preset_name)
            if payload.content_batch_id and payload.content_batch_id != "all":
                ci_stmt = ci_stmt.where(ContentItem.batch_id == payload.content_batch_id)
            if payload.content_search and payload.content_search.strip():
                needle = f"%{payload.content_search.strip()}%"
                ci_stmt = ci_stmt.where(
                    or_(
                        ContentItem.title.ilike(needle),
                        ContentItem.caption.ilike(needle),
                        ContentItem.first_chapter_url.ilike(needle),
                        ContentItem.preset_name.ilike(needle),
                        ContentItem.video_path.ilike(needle),
                        ContentItem.batch_id.ilike(needle),
                    )
                )

            pick_strategy = (payload.content_pick_strategy or "order_asc").strip().lower()
            if pick_strategy == "newest":
                ci_stmt = ci_stmt.order_by(ContentItem.created_at.desc(), ContentItem.id.desc())
            elif pick_strategy == "oldest":
                ci_stmt = ci_stmt.order_by(ContentItem.created_at.asc(), ContentItem.id.asc())
            else:
                ci_stmt = ci_stmt.order_by(
                    ContentItem.sort_order.asc(),
                    ContentItem.created_at.asc(),
                    ContentItem.id.asc(),
                )

            available_items = [
                ci
                for ci in db.execute(ci_stmt).scalars().all()
                if ci.id not in active_content_map
            ]
            if pick_strategy == "random" and len(available_items) > 1:
                random.shuffle(available_items)

        # Pair eligible pages first so blocked pages don't waste ready videos!
        ordered_pages = [pages_by_id[pid] for pid in target_page_ids if pid in pages_by_id]
        eligible_pages: list[FbPage] = []
        ineligible_pages: list[FbPage] = []
        for p in ordered_pages:
            st = state_by_page.get(p.id)
            eff = analytics_service.compute_page_effective_status(db, p, st)
            _lnk, _bks, grp_err = _pick_token_link_for_page(
                p,
                token_group_id=tg_id,
                preferred_token_id=payload.preferred_token_id,
                distribution_mode=prev_dist_mode,
                daily_used_token_ids=prev_daily_used,
                campaign_sticky_token_ids=prev_sticky_token_ids,
                strict_daily_block=True,
            )
            if (
                p.id in active_pages_map
                or grp_err
                or eff.status in ("locked_manual", "locked_post_cooldown", "locked_post_error")
            ):
                ineligible_pages.append(p)
            else:
                eligible_pages.append(p)

        pool = list(available_items)
        for p in eligible_pages:
            ci = pool.pop(0) if pool else None
            rows.append(_build_row(p, ci))
        for p in ineligible_pages:
            rows.append(_build_row(p, None))

    db.commit()
    return AutoPostPreviewResponse(
        token_group_id=tg_id,
        token_group_name=tg.name if tg is not None else "Tự động (Chính → Dự phòng)",
        token_distribution_mode=prev_dist_mode,  # type: ignore[arg-type]
        ready_count=ready_c,
        blocked_count=blocked_c,
        unmatched_pages_count=unmatched_c,
        rows=rows,
    )


def _compute_queue_positions(db: Session) -> dict[int, int]:
    queued_ids = list(
        db.execute(
            select(AutoPostCampaign.id)
            .where(AutoPostCampaign.status == "queued")
            .order_by(AutoPostCampaign.created_at.asc(), AutoPostCampaign.id.asc())
        )
        .scalars()
        .all()
    )
    return {cid: idx for idx, cid in enumerate(queued_ids, start=1)}


def _serialize_campaign(
    db: Session,
    camp: AutoPostCampaign,
    *,
    queue_positions: dict[int, int] | None = None,
) -> AutoPostCampaignOut:
    items_rows = (
        db.execute(
            select(AutoPostItem)
            .where(AutoPostItem.campaign_id == camp.id)
            .order_by(AutoPostItem.id.asc())
        )
        .scalars()
        .all()
    )
    page_ids = {i.page_id for i in items_rows}
    token_ids = {i.token_id for i in items_rows if i.token_id is not None}
    ci_ids = {i.content_item_id for i in items_rows if i.content_item_id is not None}

    pages_map = (
        {p.id: p for p in db.execute(select(FbPage).where(FbPage.id.in_(page_ids))).scalars().all()}
        if page_ids
        else {}
    )
    tokens_map = (
        {t.id: t for t in db.execute(select(FbToken).where(FbToken.id.in_(token_ids))).scalars().all()}
        if token_ids
        else {}
    )
    cis_map = (
        {c.id: c for c in db.execute(select(ContentItem).where(ContentItem.id.in_(ci_ids))).scalars().all()}
        if ci_ids
        else {}
    )
    tg = db.get(FbTokenGroup, camp.token_group_id) if camp.token_group_id else None

    now = _utcnow()
    qpos_map = queue_positions if queue_positions is not None else (
        _compute_queue_positions(db) if camp.status == "queued" else {}
    )
    q_pos = qpos_map.get(camp.id) if camp.status == "queued" else None

    rt = _campaign_runtime_state.get(camp.id) if camp.status == "running" else None
    rt_pct, rt_est_rem, rt_delay_rem, rt_delay_tot = _compute_live_metrics(rt, now)

    runtime_activity: str = "idle"
    runtime_message: str | None = None
    active_item_id: int | None = None
    if camp.status == "queued":
        runtime_activity = "queued"
        runtime_message = (
            f"Hàng chờ #{q_pos} — Đợi chiến dịch đang chạy hoàn thành để tự động bắt đầu."
            if q_pos is not None
            else "Đang trong hàng chờ."
        )
    elif camp.status == "paused":
        runtime_activity = "paused"
        pending_c = sum(1 for i in items_rows if i.status in ("pending", "uploading"))
        pending_cmt = sum(
            1
            for i in items_rows
            if i.status == "published"
            and i.comment_text
            and i.comment_text.strip()
            and not i.comment_id
            and not i.comment_error
        )
        parts: list[str] = []
        if pending_c > 0:
            parts.append(f"{pending_c} bài chưa đăng")
        if pending_cmt > 0:
            parts.append(f"{pending_cmt} bình luận chờ")
        detail = " · ".join(parts) if parts else "sẵn sàng tiếp tục"
        runtime_message = f"Đang tạm dừng ({detail})."
    elif camp.status == "running" and rt is not None:
        runtime_activity = rt.activity
        runtime_message = rt.message
        active_item_id = rt.active_item_id

    failover_notes = rt.item_failover_notes if rt is not None else {}

    out_items: list[AutoPostItemOut] = []
    for it in items_rows:
        p = pages_map.get(it.page_id)
        t = tokens_map.get(it.token_id) if it.token_id else None
        ci = cis_map.get(it.content_item_id) if it.content_item_id else None

        item_phase: str = "idle"
        item_pct: int | None = None
        item_est_tot: float | None = None
        item_est_rem: float | None = None
        item_delay_rem: float | None = None
        item_delay_tot: float | None = None
        item_stage_label: str | None = None

        if camp.status == "running" and rt is not None and rt.active_item_id == it.id:
            if rt.activity == "downloading":
                item_phase = "downloading"
                item_pct = rt_pct
                item_est_tot = rt.estimated_total_seconds
                item_est_rem = rt_est_rem
                item_stage_label = rt.stage_label or "Đang tự tải video..."
            elif rt.activity == "setting_avatar":
                item_phase = "setting_avatar"
                item_pct = rt_pct
                item_est_tot = rt.estimated_total_seconds
                item_est_rem = rt_est_rem
                item_stage_label = rt.stage_label or "Đang cắt frame preview & đổi Avatar Page mới..."
            elif rt.activity == "delay_avatar":
                item_phase = "waiting_avatar"
                item_delay_rem = rt_delay_rem
                item_delay_tot = rt_delay_tot
                item_stage_label = rt.stage_label or "Nghỉ chờ sau khi đổi Avatar trước khi đăng bài đầu tiên"
            elif rt.activity == "publishing":
                item_phase = "publishing"
                item_pct = rt_pct
                item_est_tot = rt.estimated_total_seconds
                item_est_rem = rt_est_rem
                item_stage_label = rt.stage_label or "Đang đăng Reels..."
            elif rt.activity == "commenting":
                item_phase = "commenting"
                item_pct = rt_pct
                item_est_tot = rt.estimated_total_seconds
                item_est_rem = rt_est_rem
                item_stage_label = rt.stage_label or "Đang gửi bình luận Chương 1..."
            elif rt.activity == "delay_post":
                item_phase = "waiting_post"
                item_delay_rem = rt_delay_rem
                item_delay_tot = rt_delay_tot
                item_stage_label = rt.stage_label or "Chờ giãn cách trước khi đăng"
            elif rt.activity == "delay_comment":
                item_phase = "waiting_comment"
                item_delay_rem = rt_delay_rem
                item_delay_tot = rt_delay_tot
                item_stage_label = rt.stage_label or "Chờ giãn cách trước khi bình luận"
            elif rt.activity == "delay_hourly_quota":
                item_phase = "waiting_quota"
                item_delay_rem = rt_delay_rem
                item_delay_tot = rt_delay_tot
                item_stage_label = rt.stage_label or "Chờ giới hạn bài/giờ của Token"

        out_items.append(
            AutoPostItemOut(
                id=it.id,
                campaign_id=it.campaign_id,
                page_id=it.page_id,
                page_name=p.name if p else f"Page #{it.page_id}",
                fb_page_id=p.fb_page_id if p else "",
                token_id=it.token_id,
                token_name=t.name if t else None,
                content_item_id=it.content_item_id,
                content_title=ci.title if ci else None,
                source_id=it.source_id,
                reel_id=it.reel_id,
                video_path=it.video_path,
                video_filename=Path(it.video_path).name if it.video_path else "",
                caption_used=it.caption_used,
                first_chapter_url=it.first_chapter_url,
                comment_text=it.comment_text,
                is_repost=bool(it.is_repost),
                status=it.status,  # type: ignore[arg-type]
                fb_reel_id=it.fb_reel_id,
                permalink_url=it.permalink_url,
                comment_id=it.comment_id,
                comment_error=it.comment_error,
                avatar_updated=bool(it.avatar_updated),
                avatar_error=it.avatar_error,
                error_type=it.error_type,  # type: ignore[arg-type]
                error_message=it.error_message,
                published_at=_ensure_utc(it.published_at),
                created_at=_ensure_utc(it.created_at) or now,
                active_phase=item_phase,  # type: ignore[arg-type]
                progress_percent=item_pct,
                estimated_total_seconds=item_est_tot,
                estimated_remaining_seconds=item_est_rem,
                delay_remaining_seconds=item_delay_rem,
                delay_total_seconds=item_delay_tot,
                stage_label=item_stage_label,
                failover_note=failover_notes.get(it.id),
            )
        )

    camp_dist_mode = _normalize_token_distribution_mode(
        getattr(camp, "token_distribution_mode", None)
        or getattr(get_or_create_settings(db), "token_distribution_mode", None)
    )
    return AutoPostCampaignOut(
        id=camp.id,
        name=camp.name,
        mode=camp.mode,  # type: ignore[arg-type]
        token_group_id=camp.token_group_id,
        token_group_name=tg.name if tg else None,
        cooldown_hours=camp.cooldown_hours,
        comment_enabled=bool(camp.comment_enabled),
        comment_prefix=camp.comment_prefix,
        comment_mode=_normalize_comment_mode(camp.comment_mode),  # type: ignore[arg-type]
        is_ai_generated=bool(camp.is_ai_generated),
        strip_link_from_caption=bool(getattr(camp, "strip_link_from_caption", False)),
        token_distribution_mode=camp_dist_mode,  # type: ignore[arg-type]
        delay_min_seconds=camp.delay_min_seconds,
        delay_max_seconds=camp.delay_max_seconds,
        scheduled_at=_ensure_utc(camp.scheduled_at),
        status=camp.status,  # type: ignore[arg-type]
        queue_position=q_pos,
        total_items=camp.total_items,
        succeeded_items=camp.succeeded_items,
        failed_items=camp.failed_items,
        skipped_items=camp.skipped_items,
        started_at=_ensure_utc(camp.started_at),
        finished_at=_ensure_utc(camp.finished_at),
        created_at=_ensure_utc(camp.created_at) or now,
        updated_at=_ensure_utc(camp.updated_at) or now,
        runtime_activity=runtime_activity,  # type: ignore[arg-type]
        runtime_message=runtime_message,
        active_item_id=active_item_id,
        active_progress_percent=rt_pct,
        active_estimated_remaining_seconds=rt_est_rem,
        delay_remaining_seconds=rt_delay_rem,
        delay_total_seconds=rt_delay_tot,
        server_time=now,
        items=out_items,
    )


def _refresh_campaign_counters(
    db: Session,
    campaign_id: int,
    *,
    force_done: bool = False,
    allow_complete: bool = True,
) -> None:
    camp = db.get(AutoPostCampaign, campaign_id)
    if camp is None:
        return
    items = (
        db.execute(select(AutoPostItem).where(AutoPostItem.campaign_id == campaign_id))
        .scalars()
        .all()
    )
    ok_c = sum(1 for i in items if i.status in ("published", "deleted"))
    fail_c = sum(1 for i in items if i.status == "failed")
    skip_c = sum(1 for i in items if i.status == "skipped")
    active_c = sum(1 for i in items if i.status in ("pending", "uploading"))

    camp.total_items = len(items)
    camp.succeeded_items = ok_c
    camp.failed_items = fail_c
    camp.skipped_items = skip_c

    if camp.status == "cancelled":
        if camp.finished_at is None:
            camp.finished_at = _utcnow()
    elif camp.status in ("paused", "queued", "scheduled"):
        # Never overwrite paused/queued/scheduled with completed
        pass
    elif force_done or (allow_complete and active_c == 0):
        if ok_c == len(items) and len(items) > 0:
            camp.status = "completed"
        elif ok_c > 0:
            camp.status = "partial"
        else:
            camp.status = "failed"
        camp.finished_at = _utcnow()
    camp.updated_at = _utcnow()
    db.commit()


def compute_token_hourly_wait_seconds(
    db: Session,
    token_id: int,
    limit_per_hour: int,
    *,
    now: datetime | None = None,
) -> int:
    """Return how many seconds a Token must wait before publishing again under its hourly cap."""
    if limit_per_hour <= 0:
        return 0
    ref_now = _ensure_utc(now) or _utcnow()
    window_start = ref_now - timedelta(hours=1)
    recent_times = list(
        db.execute(
            select(AutoPostItem.published_at)
            .where(
                AutoPostItem.token_id == token_id,
                AutoPostItem.status.in_(("published", "deleted")),
                AutoPostItem.published_at.is_not(None),
                AutoPostItem.published_at >= window_start,
            )
            .order_by(AutoPostItem.published_at.asc())
        )
        .scalars()
        .all()
    )
    normalized = [t for t in (_ensure_utc(ts) for ts in recent_times) if t is not None and t >= window_start]
    if len(normalized) < limit_per_hour:
        return 0
    # Wait until the oldest counted post exits the rolling 60-minute window
    oldest_counted = normalized[len(normalized) - limit_per_hour]
    release_at = oldest_counted + timedelta(hours=1)
    return max(1, int((release_at - ref_now).total_seconds()))


async def _interruptible_sleep(
    campaign_id: int,
    total_seconds: float,
    session_factory: sessionmaker,
) -> Literal["completed", "paused", "cancelled"]:
    """Sleep with instant wake-up via asyncio.Event when campaign is paused or cancelled."""
    remaining = max(0.0, float(total_seconds))
    ev = _campaign_wake_events.get(campaign_id)
    if ev is None:
        ev = asyncio.Event()
        _campaign_wake_events[campaign_id] = ev
    ev.clear()

    while remaining > 0:
        with session_factory() as db:
            camp = db.get(AutoPostCampaign, campaign_id)
            if camp is None or camp.status == "cancelled":
                return "cancelled"
            if camp.status == "paused":
                return "paused"

        step = min(1.0, remaining)
        t0 = time.monotonic()
        try:
            await asyncio.wait_for(ev.wait(), timeout=step)
            ev.clear()
        except asyncio.TimeoutError:
            pass
        remaining -= max(0.0, time.monotonic() - t0)

    with session_factory() as db:
        camp = db.get(AutoPostCampaign, campaign_id)
        if camp is None or camp.status == "cancelled":
            return "cancelled"
        if camp.status == "paused":
            return "paused"
    return "completed"


def _halt_remaining_campaign_items(db: Session, campaign_id: int, reason: str) -> None:
    pending = (
        db.execute(
            select(AutoPostItem).where(
                AutoPostItem.campaign_id == campaign_id,
                AutoPostItem.status == "pending",
            )
        )
        .scalars()
        .all()
    )
    now = _utcnow()
    released_cids: list[int | None] = []
    for rem in pending:
        rem.status = "skipped"
        rem.error_type = "token_error"
        rem.error_message = reason
        rem.updated_at = now
        if rem.content_item_id is not None:
            released_cids.append(rem.content_item_id)
    if released_cids:
        _release_content_items_if_unclaimed(db, released_cids)


def _any_remaining_item_has_active_token(
    db: Session,
    campaign_id: int,
    *,
    token_group_id: int | None,
    locked_token_ids: set[int],
) -> bool:
    rem_page_ids = list(
        db.execute(
            select(AutoPostItem.page_id)
            .where(
                AutoPostItem.campaign_id == campaign_id,
                AutoPostItem.status == "pending",
            )
            .distinct()
        )
        .scalars()
        .all()
    )
    if not rem_page_ids:
        return False
    rem_pages = _load_pages_with_links(db, rem_page_ids)
    for rp in rem_pages:
        active_links, _, _ = _get_ordered_token_links_for_page(
            rp, token_group_id=token_group_id, excluded_token_ids=locked_token_ids
        )
        if active_links:
            return True
    return False


def _has_running_campaign(
    db: Session, *, exclude_campaign_id: int | None = None
) -> bool:
    stmt = select(AutoPostCampaign.id).where(AutoPostCampaign.status == "running")
    if exclude_campaign_id is not None:
        stmt = stmt.where(AutoPostCampaign.id != exclude_campaign_id)
    return db.execute(stmt.limit(1)).scalar_one_or_none() is not None


def dispatch_next_queued_campaign(
    *,
    session_factory: sessionmaker = SessionLocal,
    publisher: MetaReelsPublisher | None = None,
    downloader: VideoDownloader | None = None,
) -> int | None:
    """Start the oldest queued campaign if no campaign is currently running."""
    next_id: int | None = None
    with session_factory() as db:
        if _has_running_campaign(db):
            return None
        next_camp = db.execute(
            select(AutoPostCampaign)
            .where(AutoPostCampaign.status == "queued")
            .order_by(AutoPostCampaign.created_at.asc(), AutoPostCampaign.id.asc())
            .limit(1)
        ).scalar_one_or_none()
        if next_camp is None:
            return None
        now = _utcnow()
        next_camp.status = "running"
        next_camp.started_at = next_camp.started_at or now
        next_camp.finished_at = None
        next_camp.updated_at = now
        db.commit()
        next_id = next_camp.id

    if next_id is not None and next_id not in _running_campaign_tasks:
        _launch_campaign_task(
            next_id,
            publisher=publisher,
            downloader=downloader,
            session_factory=session_factory,
        )
    return next_id


# --- Execution Worker (2-Phase: Publish All Reels first -> Post First Comments second) ---


async def run_campaign_by_id(
    campaign_id: int,
    publisher: MetaReelsPublisher | None = None,
    *,
    downloader: VideoDownloader | None = None,
    session_factory: sessionmaker = SessionLocal,
    skip_delays: bool = False,
    auto_dispatch_next: bool = True,
) -> None:
    pub = publisher or get_reels_publisher()
    dl = downloader or get_video_downloader()
    supports_pub_progress = _supports_kwarg(pub.publish_reel, "on_progress")
    supports_pub_ai_flag = _supports_kwarg(pub.publish_reel, "is_ai_generated")
    supports_pub_defer_368 = _supports_kwarg(pub.publish_reel, "defer_368_breaker")
    supports_cmt_progress = _supports_kwarg(pub.post_first_comment, "on_progress")
    supports_cmt_defer_368 = _supports_kwarg(pub.post_first_comment, "defer_368_breaker")
    rt = _get_runtime_state(campaign_id)
    _campaign_wake_events.setdefault(campaign_id, asyncio.Event())

    try:
        with session_factory() as db:
            camp = db.get(AutoPostCampaign, campaign_id)
            if camp is None or camp.status in ("cancelled", "completed", "paused"):
                return
            settings = get_or_create_settings(db)
            camp.status = "running"
            camp.started_at = camp.started_at or _utcnow()
            camp.finished_at = None
            camp.updated_at = _utcnow()
            token_group_id = camp.token_group_id
            cooldown_hours = float(camp.cooldown_hours)
            comment_enabled = bool(camp.comment_enabled)
            comment_prefix = camp.comment_prefix or "FULL STORY"
            camp_comment_mode = _normalize_comment_mode(camp.comment_mode)
            camp_is_ai_generated = bool(camp.is_ai_generated)
            camp_strip_link = bool(getattr(camp, "strip_link_from_caption", False))
            delay_min = max(0, int(camp.delay_min_seconds))
            delay_max = max(delay_min, int(camp.delay_max_seconds))
            comment_delay_min = max(0, int(settings.comment_delay_min_seconds))
            comment_delay_max = max(comment_delay_min, int(settings.comment_delay_max_seconds))
            max_posts_per_hour = max(0, int(settings.max_posts_per_token_per_hour))
            token_distribution_mode = _normalize_token_distribution_mode(
                getattr(camp, "token_distribution_mode", None)
                or getattr(settings, "token_distribution_mode", None)
            )
            error_368_threshold = _clamp_368_threshold(
                getattr(settings, "error_368_token_lock_threshold", 2)
            )
            auto_delete_suspended = bool(getattr(settings, "auto_delete_suspended_pages", True))
            auto_avatar_enabled = bool(settings.auto_set_avatar_on_first_post)
            avatar_crop_mode = (
                settings.avatar_crop_mode
                if settings.avatar_crop_mode in ("square_center", "original_frame")
                else "square_center"
            )
            avatar_delay_min = max(0, int(settings.avatar_delay_min_seconds))
            avatar_delay_max = max(avatar_delay_min, int(settings.avatar_delay_max_seconds))
            camp_mode = camp.mode
            item_ids = list(
                db.execute(
                    select(AutoPostItem.id)
                    .where(
                        AutoPostItem.campaign_id == campaign_id,
                        AutoPostItem.status == "pending",
                    )
                    .order_by(AutoPostItem.id.asc())
                )
                .scalars()
                .all()
            )
            db.commit()

        locked_token_ids_this_run: set[int] = set()
        token_368_pages: dict[int, set[int]] = {}
        session_token_load: dict[int, int] = {}
        session_token_last_seq: dict[int, int] = {}
        session_publish_seq = 0
        campaign_sticky_token_ids: set[int] = set()
        with session_factory() as db:
            prev_pub_tids = (
                db.execute(
                    select(AutoPostItem.token_id)
                    .where(
                        AutoPostItem.campaign_id == campaign_id,
                        AutoPostItem.status.in_(("published", "deleted")),
                        AutoPostItem.token_id.is_not(None),
                    )
                    .distinct()
                )
                .scalars()
                .all()
            )
            for ptid in prev_pub_tids:
                if ptid is not None:
                    campaign_sticky_token_ids.add(int(ptid))
        halted_campaign = False
        published_or_attempted_any = False

        async def _run_comment_for_item(c_item_id: int) -> bool:
            """Post the first comment for a single published item. Returns False if campaign paused/cancelled."""
            with session_factory() as db:
                camp_c = db.get(AutoPostCampaign, campaign_id)
                if camp_c is None or camp_c.status in ("cancelled", "paused"):
                    return False
                it_c = db.get(AutoPostItem, c_item_id)
                if (
                    it_c is None
                    or it_c.status != "published"
                    or not it_c.fb_reel_id
                    or not (it_c.comment_text or "").strip()
                    or it_c.comment_id is not None
                ):
                    return True
                c_pages = _load_pages_with_links(db, [it_c.page_id])
                if not c_pages:
                    return True
                c_page = c_pages[0]
                c_page_id = c_page.id
                c_page_name = c_page.name
                c_fb_page_id = c_page.fb_page_id
                c_fb_reel_id = it_c.fb_reel_id
                c_fb_post_id = it_c.fb_post_id
                c_text = (it_c.comment_text or "").strip()
                preferred_tok_id = it_c.token_id

                c_active_links, _, c_tok_err = _get_ordered_token_links_for_page(
                    c_page,
                    token_group_id=token_group_id,
                    excluded_token_ids=locked_token_ids_this_run,
                )
                if not c_active_links:
                    it_c.comment_error = c_tok_err or "Bỏ qua bình luận do không còn Token dự phòng khả dụng."
                    it_c.updated_at = _utcnow()
                    db.commit()
                    return True

                if token_distribution_mode == "daily_single_token":
                    c_daily_used = _get_daily_used_token_ids(db, exclude_campaign_id=campaign_id)
                    ordered_c_links = _order_active_links_for_distribution(
                        c_active_links,
                        distribution_mode="daily_single_token",
                        preferred_token_id=preferred_tok_id,
                        daily_used_token_ids=c_daily_used,
                        campaign_sticky_token_ids=campaign_sticky_token_ids - locked_token_ids_this_run,
                    )
                else:
                    ordered_c_links = sorted(
                        c_active_links,
                        key=lambda lnk: (
                            0 if (preferred_tok_id and lnk.token_id == preferred_tok_id) else 1,
                            int(lnk.priority or 1),
                            lnk.id,
                        ),
                    )
                c_candidates = [
                    {
                        "token_id": lnk.token.id,
                        "token_name": lnk.token.name,
                        "page_token": decrypt_secret(lnk.encrypted_page_access_token),
                    }
                    for lnk in ordered_c_links
                    if lnk.token is not None
                ]

            if not skip_delays and comment_delay_max > 0:
                c_wait = random.uniform(comment_delay_min, comment_delay_max)
                if c_wait > 0:
                    now_cw = _utcnow()
                    rt.activity = "delay_comment"
                    rt.active_item_id = c_item_id
                    rt.stage_label = f"Chờ giãn cách trước khi bình luận trên {c_page_name}"
                    rt.message = f"Đang chờ giãn cách bình luận ({c_page_name})"
                    rt.started_at = now_cw
                    rt.wait_until = now_cw + timedelta(seconds=c_wait)
                    rt.wait_total_seconds = c_wait
                    rt.reported_percent = None
                    rt.reported_remaining_seconds = None
                    sleep_res_c = await _interruptible_sleep(campaign_id, c_wait, session_factory)
                    if sleep_res_c != "completed":
                        return False

            comment_id: str | None = None
            comment_err: str | None = None
            for c_idx, cc in enumerate(c_candidates):
                cc_tok_id = int(cc["token_id"])
                cc_tok_name = str(cc["token_name"])
                if cc_tok_id in locked_token_ids_this_run:
                    continue

                rt.activity = "commenting"
                rt.active_item_id = c_item_id
                rt.stage_label = f"Đang gửi bình luận Chương 1 ({cc_tok_name})..."
                rt.message = f"Đang bình luận bài trên {c_page_name} ({cc_tok_name})"
                rt.started_at = _utcnow()
                rt.estimated_total_seconds = _avg_comment_s
                rt.reported_percent = 15
                rt.reported_remaining_seconds = _avg_comment_s
                rt.wait_until = None
                rt.wait_total_seconds = None

                def _on_cmt_progress(
                    _stage: str, pct: int, eta_rem: float | None, label: str
                ) -> None:
                    rt.reported_percent = pct
                    if eta_rem is not None:
                        rt.reported_remaining_seconds = eta_rem
                    rt.stage_label = label

                cmt_t0 = time.monotonic()
                try:
                    if supports_cmt_progress:
                        comment_id = await pub.post_first_comment(
                            str(cc["page_token"]),
                            c_fb_reel_id,
                            c_text,
                            fb_page_id=c_fb_page_id,
                            fb_post_id=c_fb_post_id,
                            on_progress=_on_cmt_progress,
                        )
                    else:
                        comment_id = await pub.post_first_comment(
                            str(cc["page_token"]),
                            c_fb_reel_id,
                            c_text,
                            fb_page_id=c_fb_page_id,
                            fb_post_id=c_fb_post_id,
                        )
                    _update_comment_speed_estimate(time.monotonic() - cmt_t0)
                    comment_err = None
                    rt.reported_percent = 100
                    rt.reported_remaining_seconds = 0.0
                    break
                except MetaGraphError as exc:
                    comment_err = exc.format_short()
                    err_kind = classify_publish_error(exc)
                    if err_kind == "page_suspended":
                        with session_factory() as db:
                            if auto_delete_suspended:
                                facebook_service.purge_suspended_page_locally(
                                    db,
                                    c_page_id,
                                    reason=f"Page bị đình chỉ / không truy cập được khi bình luận: {comment_err}",
                                    source="autopost",
                                    token_id=cc_tok_id,
                                    token_name=cc_tok_name,
                                    campaign_id=campaign_id,
                                    error_code=exc.code,
                                    error_subcode=exc.subcode,
                                    error_message=comment_err,
                                )
                                db.commit()
                                _refresh_campaign_counters(db, campaign_id, allow_complete=False)
                                return True
                            else:
                                analytics_service.apply_post_error_lock(
                                    db, c_page_id, f"Page bị đình chỉ/không truy cập được: {comment_err}"
                                )
                                facebook_service.record_token_error_log(
                                    db,
                                    event_type="page_suspended_locked",
                                    source="autopost",
                                    token_id=cc_tok_id,
                                    token_name=cc_tok_name,
                                    fb_page_id=c_fb_page_id,
                                    page_name=c_page_name,
                                    campaign_id=campaign_id,
                                    error_code=exc.code,
                                    error_subcode=exc.subcode,
                                    error_message=comment_err,
                                    action_taken="Giữ Token sống & khóa riêng Page bị đình chỉ (tắt tự xóa).",
                                )
                                db.commit()
                        break
                    if err_kind == "page_access_lost":
                        if c_idx + 1 < len(c_candidates):
                            continue
                        break
                    if err_kind == "token_error" or should_halt_campaign(exc):
                        with session_factory() as db:
                            tok = db.get(FbToken, cc_tok_id)
                            if tok is not None:
                                tok.is_locked = True
                                tok.status = "locked"
                                tok.locked_at = _utcnow()
                                tok.lock_source = "autopost"
                                tok.lock_reason = f"Lỗi bình luận: {comment_err}"
                                tok.last_error = comment_err
                            facebook_service.record_token_error_log(
                                db,
                                event_type="token_locked",
                                source="autopost",
                                token_id=cc_tok_id,
                                token_name=cc_tok_name,
                                fb_page_id=c_fb_page_id,
                                page_name=c_page_name,
                                campaign_id=campaign_id,
                                error_code=exc.code,
                                error_subcode=exc.subcode,
                                error_message=comment_err,
                                action_taken=f"Khóa Token '{cc_tok_name}' do lỗi bình luận.",
                            )
                            db.commit()
                        locked_token_ids_this_run.add(cc_tok_id)
                        if c_idx + 1 < len(c_candidates):
                            continue
                    break
                except Exception as exc:
                    comment_err = str(exc)
                    break

            with session_factory() as db:
                it_c = db.get(AutoPostItem, c_item_id)
                if it_c is not None:
                    it_c.comment_id = comment_id
                    it_c.comment_error = comment_err
                    it_c.updated_at = _utcnow()
                db.commit()

            with session_factory() as db:
                camp_c = db.get(AutoPostCampaign, campaign_id)
                if camp_c is None or camp_c.status in ("cancelled", "paused"):
                    return False
            return True

        # ===================== PHASE 1: PUBLISH REELS (AND OPTIONAL IMMEDIATE COMMENT) =====================
        for idx, item_id in enumerate(item_ids):
            if halted_campaign:
                break

            with session_factory() as db:
                camp = db.get(AutoPostCampaign, campaign_id)
                if camp is None or camp.status in ("cancelled", "paused"):
                    return
                it_peek = db.get(AutoPostItem, item_id)
                if it_peek is None or it_peek.status != "pending":
                    continue
                page_peek = db.get(FbPage, it_peek.page_id)
                peek_page_name = page_peek.name if page_peek else f"Page #{it_peek.page_id}"

            # Natural jitter delay between pages (skip before first item or in inline test mode)
            if idx > 0 and published_or_attempted_any and not skip_delays and delay_max > 0:
                wait_s = random.uniform(delay_min, delay_max)
                if wait_s > 0:
                    now_w = _utcnow()
                    rt.activity = "delay_post"
                    rt.active_item_id = item_id
                    rt.stage_label = f"Chờ giãn cách trước khi đăng lên {peek_page_name}"
                    rt.message = f"Đang chờ giãn cách trước bài tiếp theo ({peek_page_name})"
                    rt.started_at = now_w
                    rt.wait_until = now_w + timedelta(seconds=wait_s)
                    rt.wait_total_seconds = wait_s
                    rt.reported_percent = None
                    rt.reported_remaining_seconds = None
                    sleep_res = await _interruptible_sleep(campaign_id, wait_s, session_factory)
                    if sleep_res != "completed":
                        return

            # Prepare item & candidate tokens in priority order (#1 Primary -> #2 Backup -> #3 Backup)
            need_download_url: str | None = None
            need_download_fb_reel_id: str = ""
            need_download_reel_id: int | None = None
            need_download_ci_id: int | None = None
            existing_caption: str = ""
            existing_ch1: str = ""
            candidates: list[dict[str, Any]] = []
            fb_page_id = ""
            page_id = 0
            page_name = peek_page_name
            video_path = Path("")
            caption_used = ""
            comment_text: str | None = None
            content_item_id: int | None = None
            should_set_avatar = False

            with session_factory() as db:
                camp = db.get(AutoPostCampaign, campaign_id)
                if camp is None or camp.status in ("cancelled", "paused"):
                    return
                it = db.get(AutoPostItem, item_id)
                if it is None or it.status != "pending":
                    continue

                pages = _load_pages_with_links(db, [it.page_id])
                if not pages:
                    it.status = "skipped"
                    it.error_message = "Fanpage không còn tồn tại trong hệ thống."
                    _release_content_items_if_unclaimed(db, [it.content_item_id])
                    db.commit()
                    _refresh_campaign_counters(db, campaign_id, allow_complete=False)
                    continue
                page = pages[0]
                page_name = page.name
                st = db.execute(
                    select(FbPageState).where(FbPageState.page_id == page.id)
                ).scalar_one_or_none()
                eff = analytics_service.compute_page_effective_status(db, page, st)
                if eff.status in ("locked_manual", "locked_post_cooldown", "locked_post_error"):
                    it.status = "skipped"
                    it.error_message = eff.lock_reason or f"Page đang ở trạng thái: {eff.label}."
                    _release_content_items_if_unclaimed(db, [it.content_item_id])
                    db.commit()
                    _refresh_campaign_counters(db, campaign_id, allow_complete=False)
                    continue

                active_links, _all_matching, tok_err = _get_ordered_token_links_for_page(
                    page,
                    token_group_id=token_group_id,
                    excluded_token_ids=locked_token_ids_this_run,
                    preferred_token_id=it.token_id,
                )
                if not active_links:
                    it.status = "failed"
                    it.error_type = "token_error"
                    it.error_message = tok_err or "Không còn Token dự phòng khả dụng để đăng bài."
                    _release_content_items_if_unclaimed(db, [it.content_item_id])
                    db.commit()
                    _refresh_campaign_counters(db, campaign_id, allow_complete=False)
                    continue

                campaign_sticky_token_ids -= locked_token_ids_this_run
                if token_distribution_mode == "daily_single_token" and len(active_links) > 1:
                    live_daily_used = _get_daily_used_token_ids(
                        db, exclude_campaign_id=campaign_id
                    )
                    has_sticky_for_page = any(
                        lnk.token_id in campaign_sticky_token_ids for lnk in active_links
                    )
                    has_unused_for_page = any(
                        lnk.token_id not in live_daily_used for lnk in active_links
                    )
                    if has_sticky_for_page:
                        pref_tid = None
                    elif (
                        it.token_id is not None
                        and it.token_id not in locked_token_ids_this_run
                        and it.token_id not in live_daily_used
                    ):
                        pref_tid = it.token_id
                    elif has_unused_for_page:
                        pref_tid = None
                    else:
                        pref_tid = (
                            it.token_id
                            if (it.token_id is not None and it.token_id not in locked_token_ids_this_run)
                            else None
                        )
                    active_links = _order_active_links_for_distribution(
                        active_links,
                        distribution_mode="daily_single_token",
                        preferred_token_id=pref_tid,
                        daily_used_token_ids=live_daily_used,
                        campaign_sticky_token_ids=campaign_sticky_token_ids,
                    )
                elif token_distribution_mode == "round_robin" and len(active_links) > 1:
                    live_recent_load = _compute_token_recent_load_map(
                        db, {lnk.token_id for lnk in active_links if lnk.token is not None}
                    )
                    pref_tid = (
                        it.token_id
                        if (it.token_id is not None and it.token_id not in locked_token_ids_this_run)
                        else None
                    )
                    active_links = _order_active_links_for_distribution(
                        active_links,
                        distribution_mode="round_robin",
                        recent_load=live_recent_load,
                        session_load=session_token_load,
                        last_used_seq=session_token_last_seq,
                        preferred_token_id=pref_tid,
                    )

                for rank, lnk in enumerate(active_links, start=1):
                    if lnk.token is None:
                        continue
                    candidates.append(
                        {
                            "token_id": lnk.token.id,
                            "token_name": lnk.token.name,
                            "priority": int(lnk.priority or rank),
                            "page_token": decrypt_secret(lnk.encrypted_page_access_token),
                        }
                    )

                fb_page_id = page.fb_page_id
                page_id = page.id
                video_path_str = (it.video_path or "").strip()
                video_path = Path(video_path_str) if video_path_str else Path("")
                caption_used = it.caption_used
                comment_text = it.comment_text
                content_item_id = it.content_item_id
                should_set_avatar = (
                    auto_avatar_enabled
                    and camp_mode == "normal"
                    and not bool(it.is_repost)
                    and page.avatar_auto_set_at is None
                    and (st is None or int(st.reels_count or 0) == 0)
                    and db.execute(
                        select(AutoPostItem.id)
                        .where(
                            AutoPostItem.page_id == page.id,
                            AutoPostItem.status == "published",
                        )
                        .limit(1)
                    ).scalar_one_or_none()
                    is None
                    and db.execute(
                        select(FbReel.id)
                        .where(FbReel.page_id == page.id)
                        .limit(1)
                    ).scalar_one_or_none()
                    is None
                )

                if not video_path_str or not video_path.is_file():
                    reel_obj = db.get(FbReel, it.reel_id) if it.reel_id is not None else None
                    ci_obj = db.get(ContentItem, it.content_item_id) if it.content_item_id is not None else None
                    if reel_obj is not None:
                        need_download_reel_id = reel_obj.id
                        need_download_fb_reel_id = reel_obj.fb_reel_id
                        need_download_url = (
                            reel_obj.permalink_url or f"https://www.facebook.com/reel/{reel_obj.fb_reel_id}"
                        ).strip()
                    elif ci_obj is not None and ci_obj.source_reels_url:
                        need_download_url = ci_obj.source_reels_url.strip()
                        need_download_fb_reel_id = f"ci_{ci_obj.id}"
                    need_download_ci_id = ci_obj.id if ci_obj is not None else None
                    existing_caption = caption_used or (reel_obj.description if reel_obj else "") or ""
                    existing_ch1 = it.first_chapter_url or _extract_first_url(existing_caption)

                    if not need_download_url:
                        it.status = "failed"
                        it.error_type = "transient"
                        it.error_message = "Không tìm thấy file video gốc trên ổ đĩa và không có link Reel để tự tải lại."
                        _release_content_items_if_unclaimed(db, [it.content_item_id])
                        db.commit()
                        _refresh_campaign_counters(db, campaign_id, allow_complete=False)
                        continue

                it.token_id = candidates[0]["token_id"]
                it.status = "uploading"
                it.error_type = "none"
                it.error_message = None
                it.updated_at = _utcnow()
                db.commit()

            published_or_attempted_any = True

            # ---- Auto-download video via Reels Downloader API if missing on disk (NO open DB tx!) ----
            if need_download_url:
                rt.activity = "downloading"
                rt.active_item_id = item_id
                rt.stage_label = f"Đang tự tải video gốc cho {page_name}..."
                rt.message = f"Đang tự tải video Reels cho {page_name}..."
                rt.started_at = _utcnow()
                rt.estimated_total_seconds = 15.0
                rt.reported_percent = 10
                rt.reported_remaining_seconds = 14.0
                rt.wait_until = None
                rt.wait_total_seconds = None
                try:
                    downloaded_path, downloaded_caption = await _download_reel_file_async(
                        page_id,
                        need_download_fb_reel_id,
                        need_download_url,
                        downloader=dl,
                    )
                except (VideoDownloadError, Exception) as exc:
                    with session_factory() as db:
                        it = db.get(AutoPostItem, item_id)
                        if it is not None:
                            it.status = "failed"
                            it.error_type = "transient"
                            it.error_message = f"Không tự tải được video Reels: {exc}"
                            it.updated_at = _utcnow()
                            _release_content_items_if_unclaimed(db, [it.content_item_id])
                            db.commit()
                        _refresh_campaign_counters(db, campaign_id, allow_complete=False)
                    continue

                with session_factory() as db:
                    reel_obj = db.get(FbReel, need_download_reel_id) if need_download_reel_id is not None else None
                    ci_obj = db.get(ContentItem, need_download_ci_id) if need_download_ci_id is not None else None
                    final_cap = existing_caption or downloaded_caption or ""
                    final_ch1 = existing_ch1 or _extract_first_url(final_cap)
                    bound_ci = _bind_downloaded_reel_to_content(
                        db,
                        page_id=page_id,
                        reel=reel_obj,
                        reel_url=need_download_url,
                        local_path=downloaded_path,
                        existing_ci=ci_obj,
                        caption_val=final_cap,
                        ch1_url=final_ch1,
                    )
                    it = db.get(AutoPostItem, item_id)
                    if it is not None:
                        it.content_item_id = bound_ci.id
                        it.video_path = bound_ci.video_path
                        if not it.caption_used and final_cap:
                            it.caption_used = (
                                extract_clean_caption(final_cap, final_ch1)
                                if camp_strip_link
                                else final_cap
                            )
                        elif camp_strip_link and it.caption_used:
                            it.caption_used = extract_clean_caption(
                                it.caption_used, final_ch1 or it.first_chapter_url
                            )
                        if not it.first_chapter_url and final_ch1:
                            it.first_chapter_url = final_ch1
                        if not it.comment_text and comment_enabled and it.first_chapter_url:
                            it.comment_text = _build_first_comment(
                                comment_enabled, comment_prefix, it.first_chapter_url
                            )
                        db.commit()
                        video_path = Path(it.video_path)
                        caption_used = it.caption_used
                        comment_text = it.comment_text
                        content_item_id = it.content_item_id

            # ---- First-post Auto-Set Page Avatar from video preview frame (new Pages only) ----
            update_avatar_fn = getattr(pub, "update_page_avatar", None)
            if should_set_avatar and callable(update_avatar_fn) and video_path.is_file():
                rt.activity = "setting_avatar"
                rt.active_item_id = item_id
                rt.stage_label = f"Đang cắt frame preview & đặt Avatar cho Page mới ({page_name})..."
                rt.message = f"Đặt Avatar Page mới từ frame preview video ({page_name})"
                rt.started_at = _utcnow()
                rt.estimated_total_seconds = 6.0
                rt.reported_percent = 20
                rt.reported_remaining_seconds = 5.0
                rt.wait_until = None
                rt.wait_total_seconds = None

                tmp_avatar_path: Path | None = None
                avatar_ok = False
                avatar_err_msg: str | None = None
                page_purged_during_avatar = False
                try:
                    cfg_app = get_settings()
                    tmp_avatar_path = await asyncio.to_thread(
                        extract_video_avatar_frame,
                        video_path,
                        cfg_app.resolved_thumbs_dir,
                        cfg_app.ffmpeg_path,
                        crop_mode=avatar_crop_mode,
                    )
                    rt.reported_percent = 55
                    rt.stage_label = f"Đang tải ảnh Avatar lên Fanpage {page_name}..."

                    for a_idx, a_cand in enumerate(candidates):
                        a_tid = int(a_cand["token_id"])
                        a_tname = str(a_cand["token_name"])
                        a_ptoken = str(a_cand["page_token"])
                        if a_tid in locked_token_ids_this_run:
                            continue
                        if meta_rate_guard.get_cooldown(a_ptoken) is not None:
                            locked_token_ids_this_run.add(a_tid)
                            continue
                        try:
                            new_avatar_url = await update_avatar_fn(a_ptoken, fb_page_id, tmp_avatar_path)
                            avatar_ok = True
                            avatar_err_msg = None
                            rt.reported_percent = 100
                            rt.reported_remaining_seconds = 0.0
                            with session_factory() as db:
                                now_av = _utcnow()
                                p_row = db.get(FbPage, page_id)
                                if p_row is not None:
                                    p_row.avatar_auto_set_at = now_av
                                    if isinstance(new_avatar_url, str) and new_avatar_url.strip():
                                        p_row.avatar_url = new_avatar_url.strip()
                                    p_row.updated_at = now_av
                                it_av = db.get(AutoPostItem, item_id)
                                if it_av is not None:
                                    it_av.avatar_updated = True
                                    it_av.avatar_error = None
                                    it_av.updated_at = now_av
                                db.commit()
                            break
                        except MetaGraphError as exc:
                            err_short = exc.format_short()
                            av_kind = classify_publish_error(exc)
                            avatar_err_msg = f"Đổi Avatar thất bại ({a_tname}): {err_short}"
                            if av_kind == "page_suspended":
                                with session_factory() as db:
                                    if auto_delete_suspended:
                                        facebook_service.purge_suspended_page_locally(
                                            db,
                                            page_id,
                                            reason=f"Page bị đình chỉ / không truy cập được khi đổi Avatar: {err_short}",
                                            source="autopost",
                                            token_id=a_tid,
                                            token_name=a_tname,
                                            campaign_id=campaign_id,
                                            error_code=exc.code,
                                            error_subcode=exc.subcode,
                                            error_message=err_short,
                                        )
                                        _release_content_items_if_unclaimed(db, [content_item_id])
                                        db.commit()
                                        _refresh_campaign_counters(db, campaign_id, allow_complete=False)
                                        rt.message = f"Page '{page_name}' bị đình chỉ — đã tự xóa & chuyển sang Page tiếp theo"
                                    else:
                                        it_av = db.get(AutoPostItem, item_id)
                                        if it_av is not None:
                                            it_av.token_id = a_tid
                                            it_av.status = "failed"
                                            it_av.error_type = "page_error"
                                            it_av.error_message = f"[Page bị đình chỉ — giữ Token sống] {err_short}"
                                            it_av.updated_at = _utcnow()
                                        _release_content_items_if_unclaimed(db, [content_item_id])
                                        analytics_service.apply_post_error_lock(
                                            db, page_id, f"Page bị đình chỉ/không truy cập được: {err_short}"
                                        )
                                        facebook_service.record_token_error_log(
                                            db,
                                            event_type="page_suspended_locked",
                                            source="autopost",
                                            token_id=a_tid,
                                            token_name=a_tname,
                                            fb_page_id=fb_page_id,
                                            page_name=page_name,
                                            campaign_id=campaign_id,
                                            error_code=exc.code,
                                            error_subcode=exc.subcode,
                                            error_message=err_short,
                                            action_taken="Giữ Token sống & khóa riêng Page bị đình chỉ (tắt tự xóa).",
                                        )
                                        db.commit()
                                        _refresh_campaign_counters(db, campaign_id, allow_complete=False)
                                page_purged_during_avatar = True
                                break
                            if av_kind == "page_access_lost":
                                if a_idx + 1 < len(candidates):
                                    continue
                                break
                            if should_halt_campaign(exc):
                                with session_factory() as db:
                                    tok = db.get(FbToken, a_tid)
                                    if tok is not None:
                                        tok.is_locked = True
                                        tok.status = "locked"
                                        tok.locked_at = _utcnow()
                                        tok.lock_source = "autopost"
                                        tok.lock_reason = f"Lỗi đổi Avatar Page: {err_short}"
                                        tok.last_error = err_short
                                    facebook_service.record_token_error_log(
                                        db,
                                        event_type="token_locked",
                                        source="autopost",
                                        token_id=a_tid,
                                        token_name=a_tname,
                                        fb_page_id=fb_page_id,
                                        page_name=page_name,
                                        campaign_id=campaign_id,
                                        error_code=exc.code,
                                        error_subcode=exc.subcode,
                                        error_message=err_short,
                                        action_taken=f"Khóa Token '{a_tname}' do lỗi đổi Avatar Page.",
                                    )
                                    db.commit()
                                locked_token_ids_this_run.add(a_tid)
                                if a_idx + 1 < len(candidates):
                                    continue
                            # Non-fatal avatar error (e.g. #100 / #200 missing metadata scope) -> keep token active and continue publishing Reel
                            break
                        except Exception as exc:
                            avatar_err_msg = f"Lỗi đổi Avatar Page: {exc}"
                            break
                except Exception as exc:
                    avatar_err_msg = f"Lỗi cắt frame preview làm Avatar: {exc}"
                finally:
                    if tmp_avatar_path is not None:
                        try:
                            tmp_avatar_path.unlink(missing_ok=True)
                        except OSError:
                            pass

                if page_purged_during_avatar:
                    continue

                if not avatar_ok and avatar_err_msg:
                    with session_factory() as db:
                        it_av = db.get(AutoPostItem, item_id)
                        if it_av is not None:
                            it_av.avatar_error = avatar_err_msg
                            it_av.updated_at = _utcnow()
                            db.commit()

                # Wait after setting avatar before publishing the first Reel
                if avatar_ok and not skip_delays and avatar_delay_max > 0:
                    av_wait = random.uniform(avatar_delay_min, avatar_delay_max)
                    if av_wait > 0:
                        now_aw = _utcnow()
                        rt.activity = "delay_avatar"
                        rt.active_item_id = item_id
                        rt.stage_label = f"Đã đổi Avatar {page_name} · nghỉ chờ trước khi đăng bài đầu tiên"
                        rt.message = f"Nghỉ chờ sau khi đổi Avatar ({page_name})"
                        rt.started_at = now_aw
                        rt.wait_until = now_aw + timedelta(seconds=av_wait)
                        rt.wait_total_seconds = av_wait
                        rt.reported_percent = None
                        rt.reported_remaining_seconds = None
                        sleep_res = await _interruptible_sleep(campaign_id, av_wait, session_factory)
                        if sleep_res != "completed":
                            with session_factory() as db:
                                it_av = db.get(AutoPostItem, item_id)
                                if it_av is not None and it_av.status == "uploading":
                                    it_av.status = "pending" if sleep_res == "paused" else "skipped"
                                    if sleep_res == "cancelled":
                                        it_av.error_message = "Chiến dịch đã bị hủy bởi người dùng."
                                        _release_content_items_if_unclaimed(db, [it_av.content_item_id])
                                    db.commit()
                            return

            # ---- Try publishing across ordered candidate tokens (Round-Robin or Priority Failover) ----
            pub_res = None
            used_token_id: int | None = None
            used_token_name: str | None = None
            paused_during_quota = False
            failover_history: list[str] = []
            first_368_candidate: dict[str, Any] | None = None
            first_368_exc: MetaGraphError | None = None
            access_lost_candidates: list[tuple[dict[str, Any], MetaGraphError]] = []

            for cand_idx, cand in enumerate(candidates):
                cand_token_id = int(cand["token_id"])
                cand_token_name = str(cand["token_name"])
                cand_page_token = str(cand["page_token"])

                if cand_token_id in locked_token_ids_this_run:
                    continue

                # Check Meta Usage > 70% cooldown before sending HTTP
                guard_cd = meta_rate_guard.get_cooldown(cand_page_token)
                if guard_cd is not None:
                    err_short = f"[Meta #613] {guard_cd.reason}"
                    locked_token_ids_this_run.add(cand_token_id)
                    if cand_idx + 1 < len(candidates):
                        next_name = candidates[cand_idx + 1]["token_name"]
                        failover_history.append(
                            f"Token '{cand_token_name}' đang cooldown ({err_short}) → chuyển sang dự phòng '{next_name}'"
                        )
                        rt.item_failover_notes[item_id] = failover_history[-1]
                        continue
                    with session_factory() as db:
                        it = db.get(AutoPostItem, item_id)
                        if it is not None:
                            it.token_id = cand_token_id
                            it.status = "skipped"
                            it.error_type = "token_error"
                            it.error_message = err_short
                            it.updated_at = _utcnow()
                            _release_content_items_if_unclaimed(db, [it.content_item_id])
                        if not _any_remaining_item_has_active_token(
                            db,
                            campaign_id,
                            token_group_id=token_group_id,
                            locked_token_ids=locked_token_ids_this_run,
                        ):
                            _halt_remaining_campaign_items(
                                db,
                                campaign_id,
                                f"Dừng khẩn cấp chiến dịch do Meta Usage > 70% / Circuit Breaker ({err_short}).",
                            )
                            halted_campaign = True
                        db.commit()
                        _refresh_campaign_counters(db, campaign_id, allow_complete=False)
                    break

                # Check per-token rolling 60-minute quota:
                # - In round_robin / priority_failover: switch immediately to another free token if available.
                # - In daily_single_token: NEVER wake up a second token just for hourly quota — Auto-Wait on the same token!
                hourly_wait_seconds = 0
                if max_posts_per_hour > 0:
                    with session_factory() as db:
                        hourly_wait_seconds = compute_token_hourly_wait_seconds(
                            db, cand_token_id, max_posts_per_hour
                        )
                        if hourly_wait_seconds > 0 and token_distribution_mode != "daily_single_token":
                            # Prefer failing over to any remaining candidate token that is NOT at hourly cap
                            free_backup_name: str | None = None
                            for alt_cand in candidates[cand_idx + 1 :]:
                                alt_tid = int(alt_cand["token_id"])
                                if alt_tid in locked_token_ids_this_run:
                                    continue
                                if meta_rate_guard.get_cooldown(str(alt_cand["page_token"])) is not None:
                                    continue
                                if compute_token_hourly_wait_seconds(db, alt_tid, max_posts_per_hour) == 0:
                                    free_backup_name = str(alt_cand["token_name"])
                                    break
                            if free_backup_name is not None:
                                note = (
                                    f"Token '{cand_token_name}' đã chạm giới hạn {max_posts_per_hour} bài/giờ → "
                                    f"chuyển ngay sang Token rảnh '{free_backup_name}'"
                                )
                                failover_history.append(note)
                                rt.item_failover_notes[item_id] = note
                                rt.stage_label = note
                                continue
                if hourly_wait_seconds > 0 and not skip_delays:
                    total_q_wait = hourly_wait_seconds + random.uniform(10.0, 30.0)
                    now_q = _utcnow()
                    rt.activity = "delay_hourly_quota"
                    rt.active_item_id = item_id
                    rt.stage_label = f"Chờ mở giới hạn {max_posts_per_hour} bài/giờ của Token '{cand_token_name}'"
                    rt.message = f"Auto-Wait giới hạn giờ cho Token '{cand_token_name}' ({page_name})"
                    rt.started_at = now_q
                    rt.wait_until = now_q + timedelta(seconds=total_q_wait)
                    rt.wait_total_seconds = total_q_wait
                    rt.reported_percent = None
                    rt.reported_remaining_seconds = None
                    sleep_res = await _interruptible_sleep(campaign_id, total_q_wait, session_factory)
                    if sleep_res != "completed":
                        with session_factory() as db:
                            it = db.get(AutoPostItem, item_id)
                            if it is not None and it.status == "uploading":
                                it.status = "pending" if sleep_res == "paused" else "skipped"
                                if sleep_res == "cancelled":
                                    it.error_message = "Chiến dịch đã bị hủy bởi người dùng."
                                    _release_content_items_if_unclaimed(db, [it.content_item_id])
                                db.commit()
                        paused_during_quota = True
                        return

                # Update current candidate token on item before uploading
                if cand_idx > 0:
                    with session_factory() as db:
                        it = db.get(AutoPostItem, item_id)
                        if it is not None:
                            it.token_id = cand_token_id
                            it.updated_at = _utcnow()
                            db.commit()

                # Estimate publish duration & configure progress callback
                est_total_s = _estimate_publish_seconds(video_path)
                file_size_bytes = video_path.stat().st_size if video_path.is_file() else 0
                rt.activity = "publishing"
                rt.active_item_id = item_id
                role_tag = "Chính" if cand_idx == 0 else f"Dự phòng #{cand_idx + 1}"
                rt.stage_label = f"Đang khởi tạo tải Reels ({role_tag}: {cand_token_name})..."
                rt.message = f"Đang đăng Reels lên {page_name} ({role_tag}: {cand_token_name})"
                rt.started_at = _utcnow()
                rt.estimated_total_seconds = est_total_s
                rt.reported_percent = 5
                rt.reported_remaining_seconds = est_total_s
                rt.wait_until = None
                rt.wait_total_seconds = None

                def _on_pub_progress(
                    _stage: str, pct: int, eta_rem: float | None, label: str
                ) -> None:
                    rt.reported_percent = pct
                    if eta_rem is not None:
                        rt.reported_remaining_seconds = eta_rem
                    rt.stage_label = label

                pub_t0 = time.monotonic()
                try:
                    pub_kwargs: dict[str, Any] = {}
                    if supports_pub_progress:
                        pub_kwargs["on_progress"] = _on_pub_progress
                    if supports_pub_ai_flag:
                        pub_kwargs["is_ai_generated"] = camp_is_ai_generated
                    if supports_pub_defer_368 and error_368_threshold > 1:
                        pub_kwargs["defer_368_breaker"] = True
                    pub_res = await pub.publish_reel(
                        cand_page_token,
                        fb_page_id,
                        video_path,
                        caption_used,
                        **pub_kwargs,
                    )
                    _update_publish_speed_estimate(file_size_bytes, time.monotonic() - pub_t0)
                    used_token_id = cand_token_id
                    used_token_name = cand_token_name
                    # This token succeeded -> clear any prior #368 suspicion streak on it
                    token_368_pages.pop(cand_token_id, None)
                    # If previous token(s) lost admin access on THIS page while this token succeeded,
                    # detach only the bad (token, page) link so that token stays healthy for all other pages!
                    if access_lost_candidates:
                        with session_factory() as db:
                            for bad_cand, bad_exc in access_lost_candidates:
                                bad_tid = int(bad_cand["token_id"])
                                bad_tname = str(bad_cand["token_name"])
                                bad_err = bad_exc.format_short()
                                facebook_service.detach_page_link_locally(
                                    db,
                                    bad_tid,
                                    page_id,
                                    record_exclusion=True,
                                    purge_orphan=False,
                                    reason=f"Mất quyền quản trị trên Page '{page_name}': {bad_err}",
                                    sync_bm_cache=False,
                                )
                                facebook_service.record_token_error_log(
                                    db,
                                    event_type="page_access_lost",
                                    source="autopost",
                                    token_id=bad_tid,
                                    token_name=bad_tname,
                                    fb_page_id=fb_page_id,
                                    page_name=page_name,
                                    campaign_id=campaign_id,
                                    error_code=bad_exc.code,
                                    error_subcode=bad_exc.subcode,
                                    error_message=bad_err,
                                    action_taken=(
                                        f"Gỡ liên kết Page '{page_name}' khỏi Token '{bad_tname}' "
                                        f"(giữ Token sống, đăng thành công bằng '{cand_token_name}')."
                                    ),
                                )
                            db.commit()
                    # If a previous token hit #368 on THIS EXACT PAGE while this token succeeded,
                    # that proves the previous token itself is genuinely #368-blocked -> lock it now!
                    if first_368_candidate is not None and first_368_exc is not None:
                        prev_tid = int(first_368_candidate["token_id"])
                        prev_tname = str(first_368_candidate["token_name"])
                        prev_ptok = str(first_368_candidate["page_token"])
                        prev_err = first_368_exc.format_short()
                        with session_factory() as db:
                            tok = db.get(FbToken, prev_tid)
                            if tok is not None:
                                tok.is_locked = True
                                tok.status = "locked"
                                tok.locked_at = _utcnow()
                                tok.lock_source = "autopost"
                                tok.lock_reason = f"Lỗi đăng Reels: {prev_err}"
                                tok.last_error = prev_err
                            facebook_service.record_token_error_log(
                                db,
                                event_type="token_locked",
                                source="autopost",
                                token_id=prev_tid,
                                token_name=prev_tname,
                                fb_page_id=fb_page_id,
                                page_name=page_name,
                                campaign_id=campaign_id,
                                error_code=first_368_exc.code,
                                error_subcode=first_368_exc.subcode,
                                error_message=prev_err,
                                action_taken=(
                                    f"Xác nhận Token '{prev_tname}' bị #368 (vì '{cand_token_name}' "
                                    f"đăng được trên '{page_name}') → đã khóa Token."
                                ),
                            )
                            db.commit()
                        locked_token_ids_this_run.add(prev_tid)
                        meta_rate_guard.trip_circuit_breaker(prev_ptok, prev_err)
                        failover_history.append(
                            f"Đã xác nhận Token '{prev_tname}' bị #368 (vì '{cand_token_name}' đăng thành công trên '{page_name}') → khóa Token '{prev_tname}'"
                        )
                    rt.reported_percent = 100
                    rt.reported_remaining_seconds = 0.0
                    break
                except MetaGraphError as exc:
                    err_kind = classify_publish_error(exc)
                    err_short = exc.format_short()
                    halt_now = should_halt_campaign(exc)
                    is_368 = is_meta_368_error(exc)

                    # ---- Page Suspended / Inaccessible (e.g. #190 "Page that is not accessible") ----
                    # NEVER lock any Token and NEVER burn backup tokens on a dead/suspended Page!
                    if err_kind == "page_suspended":
                        with session_factory() as db:
                            if auto_delete_suspended:
                                facebook_service.purge_suspended_page_locally(
                                    db,
                                    page_id,
                                    reason=f"Page bị đình chỉ / không truy cập được khi đăng Reels: {err_short}",
                                    source="autopost",
                                    token_id=cand_token_id,
                                    token_name=cand_token_name,
                                    campaign_id=campaign_id,
                                    error_code=exc.code,
                                    error_subcode=exc.subcode,
                                    error_message=err_short,
                                )
                                _release_content_items_if_unclaimed(db, [content_item_id])
                                db.commit()
                                _refresh_campaign_counters(db, campaign_id, allow_complete=False)
                                rt.message = (
                                    f"Page '{page_name}' bị đình chỉ — đã tự động xóa khỏi App & chuyển sang Page tiếp theo"
                                )
                            else:
                                it = db.get(AutoPostItem, item_id)
                                if it is not None:
                                    it.token_id = cand_token_id
                                    it.status = "failed"
                                    it.error_type = "page_error"
                                    it.error_message = (
                                        f"[Page bị đình chỉ / không truy cập được — giữ Token '{cand_token_name}' sống] {err_short}"
                                    )
                                    it.updated_at = _utcnow()
                                _release_content_items_if_unclaimed(db, [content_item_id])
                                analytics_service.apply_post_error_lock(
                                    db, page_id, f"Page bị đình chỉ / không truy cập được: {err_short}"
                                )
                                facebook_service.record_token_error_log(
                                    db,
                                    event_type="page_suspended_locked",
                                    source="autopost",
                                    token_id=cand_token_id,
                                    token_name=cand_token_name,
                                    fb_page_id=fb_page_id,
                                    page_name=page_name,
                                    campaign_id=campaign_id,
                                    error_code=exc.code,
                                    error_subcode=exc.subcode,
                                    error_message=err_short,
                                    action_taken="Giữ Token sống & khóa riêng Page bị đình chỉ (tắt tự xóa).",
                                )
                                db.commit()
                                _refresh_campaign_counters(db, campaign_id, allow_complete=False)
                        break

                    # ---- Page Impersonation Denied (#190 subcode 492: lost admin/editor role on THIS Page) ----
                    # NEVER lock the Token globally; try other backup tokens first, and only purge Page if ALL tokens fail!
                    if err_kind == "page_access_lost":
                        access_lost_candidates.append((cand, exc))
                        has_next_backup = any(
                            int(c["token_id"]) not in locked_token_ids_this_run
                            for c in candidates[cand_idx + 1 :]
                        )
                        if has_next_backup:
                            next_c = next(
                                c
                                for c in candidates[cand_idx + 1 :]
                                if int(c["token_id"]) not in locked_token_ids_this_run
                            )
                            note = (
                                f"Token '{cand_token_name}' mất quyền trên '{page_name}' → "
                                f"giữ Token sống, thử Dự phòng '{next_c['token_name']}'"
                            )
                            failover_history.append(note)
                            rt.item_failover_notes[item_id] = note
                            rt.stage_label = note
                            continue

                        with session_factory() as db:
                            if auto_delete_suspended:
                                facebook_service.purge_suspended_page_locally(
                                    db,
                                    page_id,
                                    reason=f"Tất cả Token đều mất quyền truy cập Page '{page_name}': {err_short}",
                                    source="autopost",
                                    token_id=cand_token_id,
                                    token_name=cand_token_name,
                                    campaign_id=campaign_id,
                                    error_code=exc.code,
                                    error_subcode=exc.subcode,
                                    error_message=err_short,
                                )
                                _release_content_items_if_unclaimed(db, [content_item_id])
                                db.commit()
                                _refresh_campaign_counters(db, campaign_id, allow_complete=False)
                                rt.message = (
                                    f"Page '{page_name}' mất toàn bộ quyền truy cập — đã tự xóa & chuyển sang Page tiếp theo"
                                )
                            else:
                                it = db.get(AutoPostItem, item_id)
                                if it is not None:
                                    it.token_id = cand_token_id
                                    it.status = "failed"
                                    it.error_type = "page_error"
                                    it.error_message = (
                                        f"[Mất quyền quản trị trên Page — giữ Token sống] {err_short}"
                                    )
                                    it.updated_at = _utcnow()
                                _release_content_items_if_unclaimed(db, [content_item_id])
                                analytics_service.apply_post_error_lock(
                                    db, page_id, f"Tất cả Token mất quyền trên Page: {err_short}"
                                )
                                facebook_service.record_token_error_log(
                                    db,
                                    event_type="page_access_lost",
                                    source="autopost",
                                    token_id=cand_token_id,
                                    token_name=cand_token_name,
                                    fb_page_id=fb_page_id,
                                    page_name=page_name,
                                    campaign_id=campaign_id,
                                    error_code=exc.code,
                                    error_subcode=exc.subcode,
                                    error_message=err_short,
                                    action_taken="Tất cả Token mất quyền trên Page — giữ Token sống & khóa riêng Page.",
                                )
                                db.commit()
                                _refresh_campaign_counters(db, campaign_id, allow_complete=False)
                        break

                    # ---- Smart #368 Page-vs-Token Discrimination (when threshold >= 2) ----
                    if is_368 and error_368_threshold > 1:
                        if first_368_candidate is None:
                            first_368_candidate = cand
                            first_368_exc = exc
                            next_backup = next(
                                (
                                    c
                                    for c in candidates[cand_idx + 1 :]
                                    if int(c["token_id"]) not in locked_token_ids_this_run
                                ),
                                None,
                            )
                            if next_backup is not None:
                                # Verify on this exact page using backup token before locking first token
                                note = (
                                    f"Token '{cand_token_name}' gặp #368 trên '{page_name}' → "
                                    f"thử xác minh bằng Token '{next_backup['token_name']}' để phân biệt lỗi Page hay Token..."
                                )
                                failover_history.append(note)
                                rt.item_failover_notes[item_id] = note
                                rt.stage_label = note
                                if not skip_delays:
                                    v_sleep = await _interruptible_sleep(
                                        campaign_id, random.uniform(5.0, 8.0), session_factory
                                    )
                                    if v_sleep != "completed":
                                        with session_factory() as db:
                                            it = db.get(AutoPostItem, item_id)
                                            if it is not None and it.status == "uploading":
                                                it.status = "pending" if v_sleep == "paused" else "skipped"
                                                if v_sleep == "cancelled":
                                                    it.error_message = "Chiến dịch đã bị hủy bởi người dùng."
                                                    _release_content_items_if_unclaimed(
                                                        db, [it.content_item_id]
                                                    )
                                                db.commit()
                                        return
                                continue

                            # Single-token page (e.g. Elizabeth Brown): track distinct #368 pages on this token
                            streak_set = token_368_pages.setdefault(cand_token_id, set())
                            streak_set.add(page_id)
                            if len(streak_set) < error_368_threshold:
                                page_lock_reason = (
                                    f"Cô lập nghi ngờ #368 cấp Page/nội dung "
                                    f"(Token '{cand_token_name}' lần {len(streak_set)}/{error_368_threshold}): {err_short}"
                                )
                                with session_factory() as db:
                                    it = db.get(AutoPostItem, item_id)
                                    if it is not None:
                                        it.token_id = cand_token_id
                                        it.status = "failed"
                                        it.error_type = "page_error"
                                        it.error_message = (
                                            f"[Cô lập Page #368 — giữ Token '{cand_token_name}' sống kiểm chứng] {err_short}"
                                        )
                                        it.updated_at = _utcnow()
                                        _release_content_items_if_unclaimed(db, [it.content_item_id])
                                    db.commit()
                                    analytics_service.apply_post_error_lock(db, page_id, page_lock_reason)
                                    facebook_service.record_token_error_log(
                                        db,
                                        event_type="page_error_368",
                                        source="autopost",
                                        token_id=cand_token_id,
                                        token_name=cand_token_name,
                                        fb_page_id=fb_page_id,
                                        page_name=page_name,
                                        campaign_id=campaign_id,
                                        error_code=exc.code,
                                        error_subcode=exc.subcode,
                                        error_message=err_short,
                                        action_taken=f"Cô lập Page #368 — giữ Token '{cand_token_name}' sống kiểm chứng.",
                                    )
                                    db.commit()
                                    _refresh_campaign_counters(db, campaign_id, allow_complete=False)
                                break
                            # Reached threshold (e.g. 2nd distinct page hit #368 on same token) -> lock token below!
                            meta_rate_guard.trip_circuit_breaker(cand_page_token, err_short)
                        else:
                            # BOTH Token A and Token B got #368 on this EXACT SAME page -> Page/content-level #368!
                            prev_tname = str(first_368_candidate["token_name"])
                            page_lock_reason = (
                                f"Xác nhận lỗi #368 cấp Page/nội dung (cả Token '{prev_tname}' và '{cand_token_name}' "
                                f"đều bị #368 trên Page này): {err_short}"
                            )
                            with session_factory() as db:
                                it = db.get(AutoPostItem, item_id)
                                if it is not None:
                                    it.token_id = cand_token_id
                                    it.status = "failed"
                                    it.error_type = "page_error"
                                    it.error_message = (
                                        f"[Lỗi #368 cấp Page/nội dung — giữ cả 2 Token sống] {err_short}"
                                    )
                                    it.updated_at = _utcnow()
                                    _release_content_items_if_unclaimed(db, [it.content_item_id])
                                db.commit()
                                analytics_service.apply_post_error_lock(db, page_id, page_lock_reason)
                                facebook_service.record_token_error_log(
                                    db,
                                    event_type="page_error_368",
                                    source="autopost",
                                    token_id=cand_token_id,
                                    token_name=cand_token_name,
                                    fb_page_id=fb_page_id,
                                    page_name=page_name,
                                    campaign_id=campaign_id,
                                    error_code=exc.code,
                                    error_subcode=exc.subcode,
                                    error_message=err_short,
                                    action_taken=f"Xác nhận #368 cấp Page — giữ cả Token '{prev_tname}' & '{cand_token_name}' sống.",
                                )
                                db.commit()
                                _refresh_campaign_counters(db, campaign_id, allow_complete=False)
                            break

                    if err_kind == "token_error" or halt_now:
                        with session_factory() as db:
                            tok = db.get(FbToken, cand_token_id)
                            if tok is not None:
                                tok.is_locked = True
                                tok.status = "locked"
                                tok.locked_at = _utcnow()
                                tok.lock_source = "autopost"
                                tok.lock_reason = f"Lỗi đăng Reels: {err_short}"
                                tok.last_error = err_short
                            facebook_service.record_token_error_log(
                                db,
                                event_type="token_locked",
                                source="autopost",
                                token_id=cand_token_id,
                                token_name=cand_token_name,
                                fb_page_id=fb_page_id,
                                page_name=page_name,
                                campaign_id=campaign_id,
                                error_code=exc.code,
                                error_subcode=exc.subcode,
                                error_message=err_short,
                                action_taken=f"Khóa Token '{cand_token_name}' do lỗi đăng Reels.",
                            )
                            db.commit()
                        locked_token_ids_this_run.add(cand_token_id)

                        # Check if a backup token exists for this Page
                        has_next_backup = any(
                            int(c["token_id"]) not in locked_token_ids_this_run
                            for c in candidates[cand_idx + 1 :]
                        )
                        if has_next_backup:
                            next_c = next(
                                c
                                for c in candidates[cand_idx + 1 :]
                                if int(c["token_id"]) not in locked_token_ids_this_run
                            )
                            note = (
                                f"Token '{cand_token_name}' lỗi ({err_short}) → "
                                f"tự chuyển sang Dự phòng '{next_c['token_name']}'"
                            )
                            failover_history.append(note)
                            rt.item_failover_notes[item_id] = note
                            rt.stage_label = note
                            continue

                        # No backup token left for this Page -> mark item failed
                        with session_factory() as db:
                            it = db.get(AutoPostItem, item_id)
                            if it is not None:
                                it.token_id = cand_token_id
                                it.status = "failed"
                                it.error_type = "token_error"
                                it.error_message = (
                                    f"{err_short} (không còn Token dự phòng)"
                                    if failover_history
                                    else err_short
                                )
                                it.updated_at = _utcnow()
                                _release_content_items_if_unclaimed(db, [it.content_item_id])
                            # If remaining pending items have NO active unlocked token left, halt immediately
                            if not _any_remaining_item_has_active_token(
                                db,
                                campaign_id,
                                token_group_id=token_group_id,
                                locked_token_ids=locked_token_ids_this_run,
                            ):
                                halt_reason = (
                                    f"Dừng khẩn cấp toàn bộ chiến dịch do Circuit Breaker từ Meta ({err_short}) và không còn Token dự phòng."
                                    if halt_now
                                    else f"Ngừng đăng bài do không còn Token dự phòng khả dụng ({err_short})."
                                )
                                _halt_remaining_campaign_items(db, campaign_id, halt_reason)
                                halted_campaign = True
                            db.commit()
                            _refresh_campaign_counters(db, campaign_id, allow_complete=False)
                        break

                    elif err_kind == "page_error":
                        with session_factory() as db:
                            it = db.get(AutoPostItem, item_id)
                            if it is not None:
                                it.token_id = cand_token_id
                                it.status = "failed"
                                it.error_type = "page_error"
                                it.error_message = err_short
                                it.updated_at = _utcnow()
                                _release_content_items_if_unclaimed(db, [it.content_item_id])
                            db.commit()
                            _refresh_campaign_counters(db, campaign_id, allow_complete=False)
                        break
                    else:
                        with session_factory() as db:
                            it = db.get(AutoPostItem, item_id)
                            if it is not None:
                                it.token_id = cand_token_id
                                it.status = "failed"
                                it.error_type = "transient"
                                it.error_message = err_short
                                it.updated_at = _utcnow()
                                _release_content_items_if_unclaimed(db, [it.content_item_id])
                                db.commit()
                            _refresh_campaign_counters(db, campaign_id, allow_complete=False)
                        break
                except Exception as exc:
                    with session_factory() as db:
                        it = db.get(AutoPostItem, item_id)
                        if it is not None:
                            it.token_id = cand_token_id
                            it.status = "failed"
                            it.error_type = "transient"
                            it.error_message = str(exc)
                            it.updated_at = _utcnow()
                            _release_content_items_if_unclaimed(db, [it.content_item_id])
                            db.commit()
                        _refresh_campaign_counters(db, campaign_id, allow_complete=False)
                    break

            if paused_during_quota:
                return

            if pub_res is not None:
                # ---- Persist Publish Success + 1-Video-1-Page Ownership + Page Cooldown ----
                now = _utcnow()
                if used_token_id is not None:
                    session_publish_seq += 1
                    session_token_load[used_token_id] = session_token_load.get(used_token_id, 0) + 1
                    session_token_last_seq[used_token_id] = session_publish_seq
                    campaign_sticky_token_ids.add(used_token_id)
                if failover_history:
                    rt.item_failover_notes[item_id] = f"Đã dùng dự phòng '{used_token_name}' ({failover_history[-1]})"
                with session_factory() as db:
                    if used_token_id is not None:
                        tok_used = db.get(FbToken, used_token_id)
                        if tok_used is not None:
                            tok_used.last_auto_post_date = to_gmt7_date_str(now)
                            tok_used.last_auto_post_campaign_id = campaign_id
                            tok_used.last_auto_post_at = now
                    it = db.get(AutoPostItem, item_id)
                    if it is not None:
                        it.token_id = used_token_id
                        it.status = "published"
                        it.fb_reel_id = pub_res.fb_reel_id
                        it.fb_post_id = pub_res.fb_post_id
                        it.permalink_url = pub_res.permalink_url
                        it.published_at = now
                        it.updated_at = now

                    if content_item_id is not None:
                        ci = db.get(ContentItem, content_item_id)
                        if ci is not None:
                            if ci.owner_page_id is None:
                                ci.owner_page_id = page_id
                            ci.status = "used"
                            ci.posted_count = int(ci.posted_count or 0) + 1
                            ci.last_posted_at = now
                            ci.updated_at = now
                            content_service.sync_source_status(db, ci.source_id)

                    db.commit()

                    if cooldown_hours > 0:
                        analytics_service.apply_post_cooldown_lock(
                            db,
                            page_id,
                            cooldown_hours,
                            reason=f"Nghỉ giãn cách {cooldown_hours:g}h sau khi đăng Reels.",
                        )

                    _refresh_campaign_counters(db, campaign_id, allow_complete=False)

            # Check if user paused or cancelled while this item was uploading
            with session_factory() as db:
                camp = db.get(AutoPostCampaign, campaign_id)
                if camp is None or camp.status in ("cancelled", "paused"):
                    return

            # Immediate comment mode: post first comment right after each published Reel
            if (
                pub_res is not None
                and camp_comment_mode == "immediate"
                and not halted_campaign
                and comment_enabled
                and (comment_text or "").strip()
            ):
                keep_running = await _run_comment_for_item(item_id)
                if not keep_running:
                    return

        # ===================== PHASE 2: POST REMAINING FIRST COMMENTS (Resumable from DB + Failover) =====================
        if not halted_campaign:
            with session_factory() as db:
                comment_item_ids = list(
                    db.execute(
                        select(AutoPostItem.id)
                        .where(
                            AutoPostItem.campaign_id == campaign_id,
                            AutoPostItem.status == "published",
                            AutoPostItem.fb_reel_id.is_not(None),
                            AutoPostItem.comment_text.is_not(None),
                            AutoPostItem.comment_text != "",
                            AutoPostItem.comment_id.is_(None),
                            AutoPostItem.comment_error.is_(None),
                        )
                        .order_by(AutoPostItem.id.asc())
                    )
                    .scalars()
                    .all()
                )

            for c_item_id in comment_item_ids:
                keep_running = await _run_comment_for_item(c_item_id)
                if not keep_running:
                    return

        with session_factory() as db:
            camp = db.get(AutoPostCampaign, campaign_id)
            if camp is not None and camp.status not in ("paused", "cancelled"):
                _refresh_campaign_counters(db, campaign_id, force_done=True)
    finally:
        _running_campaign_tasks.pop(campaign_id, None)
        _campaign_runtime_state.pop(campaign_id, None)
        _campaign_wake_events.pop(campaign_id, None)
        aclose = getattr(pub, "aclose", None)
        if callable(aclose):
            try:
                await aclose()
            except Exception:
                pass
        if auto_dispatch_next:
            should_dispatch = False
            with session_factory() as db:
                camp_after = db.get(AutoPostCampaign, campaign_id)
                if camp_after is None or camp_after.status in ("completed", "partial", "failed", "cancelled"):
                    should_dispatch = True
            if should_dispatch:
                dispatch_next_queued_campaign(session_factory=session_factory)


def _launch_campaign_task(
    campaign_id: int,
    publisher: MetaReelsPublisher | None = None,
    downloader: VideoDownloader | None = None,
    *,
    session_factory: sessionmaker = SessionLocal,
) -> None:
    task = asyncio.create_task(
        run_campaign_by_id(
            campaign_id,
            publisher=publisher,
            downloader=downloader,
            session_factory=session_factory,
        )
    )
    _running_campaign_tasks[campaign_id] = task


async def _activate_or_enqueue_campaign(
    db: Session,
    camp_id: int,
    *,
    is_scheduled: bool,
    inline: bool,
    publisher: MetaReelsPublisher | None = None,
    downloader: VideoDownloader | None = None,
) -> None:
    if is_scheduled:
        return

    camp = db.get(AutoPostCampaign, camp_id)
    if camp is None:
        return

    if _has_running_campaign(db, exclude_campaign_id=camp_id):
        camp.status = "queued"
        camp.started_at = None
        camp.finished_at = None
        camp.updated_at = _utcnow()
        db.commit()
        return

    camp.status = "running"
    camp.started_at = camp.started_at or _utcnow()
    camp.finished_at = None
    camp.updated_at = _utcnow()
    db.commit()

    if inline:
        inline_factory = sessionmaker(bind=db.get_bind(), autoflush=False, autocommit=False)
        await run_campaign_by_id(
            camp_id,
            publisher=publisher,
            downloader=downloader,
            session_factory=inline_factory,
            skip_delays=True,
            auto_dispatch_next=False,
        )
        db.expire_all()
    else:
        _launch_campaign_task(camp_id, publisher=publisher, downloader=downloader)


async def create_campaign(
    db: Session,
    payload: AutoPostCampaignCreateRequest,
    *,
    inline: bool = False,
    publisher: MetaReelsPublisher | None = None,
) -> AutoPostCampaignOut:
    tg: FbTokenGroup | None = None
    if payload.token_group_id is not None:
        tg = db.get(FbTokenGroup, payload.token_group_id)
        if tg is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy Nhóm Token.")
    tg_id = tg.id if tg is not None else None

    settings = get_or_create_settings(db)
    cooldown_h = (
        payload.cooldown_hours
        if payload.cooldown_hours is not None
        else settings.default_cooldown_hours
    )
    d_min = (
        payload.delay_min_seconds
        if payload.delay_min_seconds is not None
        else settings.delay_min_seconds
    )
    d_max = (
        payload.delay_max_seconds
        if payload.delay_max_seconds is not None
        else settings.delay_max_seconds
    )
    if d_max < d_min:
        d_max = d_min

    # Validate strict 1 Video = 1 Page rule & active campaign locks BEFORE creating campaign!
    active_pages_map = _get_active_campaign_pages_map(db)
    active_content_map = _get_active_campaign_content_map(db)
    seen_page_ids: set[int] = set()
    seen_cids: set[int] = set()
    seen_page_source: set[tuple[int, int]] = set()
    resolved_items: list[tuple[FbPage, ContentItem, str, str, bool]] = []

    page_ids = list({p.page_id for p in payload.pairs})
    pages_by_id = {p.id: p for p in _load_pages_with_links(db, page_ids)}
    ci_ids = list({p.content_item_id for p in payload.pairs})
    ci_by_id = {
        c.id: c
        for c in db.execute(select(ContentItem).where(ContentItem.id.in_(ci_ids))).scalars().all()
    }

    for pair in payload.pairs:
        page = pages_by_id.get(pair.page_id)
        if page is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Không tìm thấy Fanpage #{pair.page_id}.",
            )
        if page.id in seen_page_ids:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Fanpage '{page.name}' bị chọn trùng trong cùng một chiến dịch.",
            )
        if page.id in active_pages_map:
            ac_id, ac_name, _ac_st = active_pages_map[page.id]
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Fanpage '{page.name}' đang nằm trong chiến dịch '{ac_name}' (#{ac_id}), không thể chọn lại cho tới khi đăng lỗi hoặc hoàn tất.",
            )
        ci = ci_by_id.get(pair.content_item_id)
        if ci is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Không tìm thấy Content #{pair.content_item_id}.",
            )
        if ci.id in seen_cids:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Video '{ci.title}' bị chọn trùng cho nhiều Page (quy tắc 1 Video = 1 Page).",
            )
        if ci.status == "queued" or ci.id in active_content_map:
            ac = active_content_map.get(ci.id)
            detail_msg = (
                f"Content '{ci.title}' đang ở trạng thái chờ trong chiến dịch '{ac[1]}' (#{ac[0]}), không thể chọn."
                if ac is not None
                else f"Content '{ci.title}' đang ở trạng thái chờ đăng trong chiến dịch khác, không thể chọn."
            )
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=detail_msg,
            )
        if ci.owner_page_id is not None and ci.owner_page_id != page.id:
            owner_p = db.get(FbPage, ci.owner_page_id)
            owner_name = owner_p.name if owner_p else f"Page #{ci.owner_page_id}"
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Video '{ci.title}' đã thuộc Page '{owner_name}', không được đăng sang Page '{page.name}' (quy tắc 1 Video = 1 Page).",
            )
        if ci.source_id is not None and (page.id, ci.source_id) in seen_page_source:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Không thể đăng 2 video cùng 1 nguồn truyện lên cùng Page '{page.name}' trong 1 đợt.",
            )
        if not Path(ci.video_path).is_file():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Không tìm thấy file video của '{ci.title}' trên ổ đĩa.",
            )

        seen_page_ids.add(page.id)
        seen_cids.add(ci.id)
        if ci.source_id is not None:
            seen_page_source.add((page.id, ci.source_id))
        raw_cap = pair.caption_override if pair.caption_override is not None else (ci.caption or "")
        raw_ch1 = (
            pair.first_chapter_url_override
            if pair.first_chapter_url_override is not None
            else (ci.first_chapter_url or "")
        )
        is_repost = ci.owner_page_id == page.id
        resolved_items.append((page, ci, raw_cap, raw_ch1, is_repost))

    now = _utcnow()
    sched = _ensure_utc(payload.scheduled_at)
    is_scheduled = bool(sched is not None and sched > now)
    already_running = (not is_scheduled) and _has_running_campaign(db)
    initial_status = "scheduled" if is_scheduled else ("queued" if already_running else "running")
    label_suffix = f" · {tg.name}" if tg is not None else ""
    camp_name = (payload.name or "").strip() or (
        f"Auto Post{label_suffix} · {len(resolved_items)} Page ({now_gmt7().strftime('%H:%M %d/%m')})"
    )

    is_ai_gen = (
        bool(payload.is_ai_generated)
        if payload.is_ai_generated is not None
        else bool(settings.default_is_ai_generated)
    )
    strip_link = (
        bool(payload.strip_link_from_caption)
        if payload.strip_link_from_caption is not None
        else bool(getattr(settings, "default_strip_link_from_caption", False))
    )
    comment_mode_val = _normalize_comment_mode(
        payload.comment_mode if payload.comment_mode is not None else settings.default_comment_mode
    )
    dist_mode = _normalize_token_distribution_mode(
        payload.token_distribution_mode
        if payload.token_distribution_mode is not None
        else getattr(settings, "token_distribution_mode", None)
    )
    camp = AutoPostCampaign(
        name=camp_name[:200],
        mode="normal",
        token_group_id=tg_id,
        cooldown_hours=cooldown_h,
        comment_enabled=payload.comment_enabled,
        comment_prefix=payload.comment_prefix.strip() or "FULL STORY",
        comment_mode=comment_mode_val,
        is_ai_generated=is_ai_gen,
        strip_link_from_caption=strip_link,
        token_distribution_mode=dist_mode,
        delay_min_seconds=d_min,
        delay_max_seconds=d_max,
        scheduled_at=sched if is_scheduled else None,
        status=initial_status,
        total_items=len(resolved_items),
        started_at=now if initial_status == "running" else None,
    )
    db.add(camp)
    db.flush()

    all_create_tok_ids = {
        lnk.token_id
        for page, _, _, _, _ in resolved_items
        for lnk in (page.token_links or [])
        if lnk.is_enabled and lnk.token is not None
    }
    create_recent_load = _compute_token_recent_load_map(db, all_create_tok_ids)
    create_daily_used = (
        _get_daily_used_token_ids(db) if dist_mode == "daily_single_token" else set()
    )
    create_sticky_token_ids: set[int] = set()
    create_session_load: dict[int, int] = {}
    create_last_seq: dict[int, int] = {}
    create_seq = 0

    picked_links_for_items: list[FbTokenPage | None] = []
    for page, _ci, _cap, _ch1, _is_rep in resolved_items:
        lnk, _, pick_err = _pick_token_link_for_page(
            page,
            token_group_id=tg_id,
            preferred_token_id=payload.preferred_token_id,
            distribution_mode=dist_mode,
            recent_load=create_recent_load,
            session_load=create_session_load,
            last_used_seq=create_last_seq,
            daily_used_token_ids=create_daily_used,
            campaign_sticky_token_ids=create_sticky_token_ids,
            strict_daily_block=True,
        )
        if dist_mode == "daily_single_token" and pick_err and payload.preferred_token_id is None:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Fanpage '{page.name}': {pick_err}",
            )
        if lnk and lnk.token:
            create_seq += 1
            create_session_load[lnk.token.id] = create_session_load.get(lnk.token.id, 0) + 1
            create_last_seq[lnk.token.id] = create_seq
            if dist_mode == "daily_single_token":
                create_sticky_token_ids.add(lnk.token.id)
        picked_links_for_items.append(lnk)

    for (page, ci, raw_cap, raw_ch1, is_rep), lnk in zip(resolved_items, picked_links_for_items):
        cap, ch1 = _resolve_caption_and_chapter_url(
            raw_cap, raw_ch1, strip_link_from_caption=strip_link
        )
        comment_text = _build_first_comment(
            camp.comment_enabled, camp.comment_prefix, ch1
        )
        db.add(
            AutoPostItem(
                campaign_id=camp.id,
                page_id=page.id,
                token_id=lnk.token.id if (lnk and lnk.token) else None,
                content_item_id=ci.id,
                source_id=ci.source_id,
                video_path=ci.video_path,
                caption_used=cap,
                first_chapter_url=ch1,
                comment_text=comment_text,
                is_repost=is_rep,
                status="pending",
            )
        )

    _reserve_content_items_for_campaign(db, [ci.id for _, ci, _, _, _ in resolved_items])
    db.commit()
    camp_id = camp.id

    await _activate_or_enqueue_campaign(
        db, camp_id, is_scheduled=is_scheduled, inline=inline, publisher=publisher
    )

    loaded = db.get(AutoPostCampaign, camp_id)
    assert loaded is not None
    return _serialize_campaign(db, loaded)


async def create_single_repost(
    db: Session,
    payload: AutoPostSingleRepostRequest,
    *,
    inline: bool = False,
    publisher: MetaReelsPublisher | None = None,
    downloader: VideoDownloader | None = None,
) -> AutoPostCampaignOut:
    """Repost a previously published article or Top View Reel onto the EXACT SAME Fanpage."""
    tg: FbTokenGroup | None = None
    if payload.token_group_id is not None:
        tg = db.get(FbTokenGroup, payload.token_group_id)
        if tg is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy Nhóm Token.")
    tg_id = tg.id if tg is not None else None

    pages = _load_pages_with_links(db, [payload.page_id])
    if not pages:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy Fanpage.")
    page = pages[0]

    active_pages_map = _get_active_campaign_pages_map(db)
    if page.id in active_pages_map:
        ac_id, ac_name, _ = active_pages_map[page.id]
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Fanpage '{page.name}' đang nằm trong chiến dịch '{ac_name}' (#{ac_id}), không thể tạo thêm chiến dịch.",
        )

    ci: ContentItem | None = None
    reel: FbReel | None = None
    src_ap: AutoPostItem | None = None

    if payload.source_item_id is not None:
        src_ap = db.get(AutoPostItem, payload.source_item_id)
        if src_ap is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Không tìm thấy lịch sử bài đăng gốc.",
            )
        if src_ap.page_id != page.id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Bài đăng gốc thuộc Fanpage khác. Chế độ Đăng lại chỉ cho phép đăng lại trên chính Fanpage đó.",
            )

    if payload.reel_id is not None:
        reel = db.get(FbReel, payload.reel_id)
        if reel is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy bài Reel.")
        if reel.page_id != page.id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Bài Reel này thuộc Fanpage khác. Chế độ Đăng lại chỉ cho phép đăng lại trên chính Fanpage đó.",
            )
        ci = _find_local_content_for_reel(db, page.id, reel)

    if payload.content_item_id is not None:
        ci = db.get(ContentItem, payload.content_item_id)
        if ci is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy Content.")
    elif ci is None and src_ap is not None and src_ap.content_item_id is not None:
        cand_ci = db.get(ContentItem, src_ap.content_item_id)
        if cand_ci is not None and (cand_ci.owner_page_id is None or cand_ci.owner_page_id == page.id):
            ci = cand_ci

    if ci is None and reel is None and src_ap is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Vui lòng chọn bài viết hoặc bài Reel cần đăng lại.",
        )

    if ci is not None:
        active_content_map = _get_active_campaign_content_map(db)
        if ci.status == "queued" or ci.id in active_content_map:
            ac = active_content_map.get(ci.id)
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Content '{ci.title}' đang ở trạng thái chờ trong chiến dịch '{ac[1]}' (#{ac[0]}), không thể chọn."
                    if ac is not None
                    else f"Content '{ci.title}' đang ở trạng thái chờ đăng trong chiến dịch khác, không thể chọn."
                ),
            )

    # Strict 1 Video = 1 Page check!
    if ci is not None and ci.owner_page_id is not None and ci.owner_page_id != page.id:
        owner_p = db.get(FbPage, ci.owner_page_id)
        owner_name = owner_p.name if owner_p else f"Page #{ci.owner_page_id}"
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Video này thuộc Page '{owner_name}', không được đăng lại sang Page '{page.name}' (quy tắc 1 Video = 1 Page).",
        )

    # Resolve available local video path (ContentItem first, fallback to AutoPostItem history path)
    resolved_local_path: str | None = None
    if ci is not None and ci.video_path and Path(ci.video_path).is_file():
        resolved_local_path = ci.video_path
    elif src_ap is not None and src_ap.video_path and Path(src_ap.video_path).is_file():
        resolved_local_path = src_ap.video_path

    # Auto-prepare (download via Reels Downloader API) if no local file or file was deleted from disk
    if resolved_local_path is None:
        source_url = ""
        fb_reel_ref = ""
        if reel is not None:
            source_url = (reel.permalink_url or f"https://www.facebook.com/reel/{reel.fb_reel_id}").strip()
            fb_reel_ref = reel.fb_reel_id
        elif src_ap is not None and (src_ap.permalink_url or src_ap.fb_reel_id):
            source_url = (
                src_ap.permalink_url or f"https://www.facebook.com/reel/{src_ap.fb_reel_id}"
            ).strip()
            fb_reel_ref = src_ap.fb_reel_id or f"ap_{src_ap.id}"
        elif ci is not None and ci.source_reels_url:
            source_url = ci.source_reels_url.strip()
            fb_reel_ref = f"ci_{ci.id}"
        elif ci is not None:
            latest_ap = db.execute(
                select(AutoPostItem)
                .where(
                    AutoPostItem.page_id == page.id,
                    AutoPostItem.content_item_id == ci.id,
                    AutoPostItem.status == "published",
                )
                .order_by(desc(AutoPostItem.published_at), desc(AutoPostItem.id))
                .limit(1)
            ).scalar_one_or_none()
            if latest_ap is not None and (latest_ap.permalink_url or latest_ap.fb_reel_id):
                source_url = (
                    latest_ap.permalink_url
                    or f"https://www.facebook.com/reel/{latest_ap.fb_reel_id}"
                ).strip()
                fb_reel_ref = latest_ap.fb_reel_id or f"ci_{ci.id}"

        if not source_url:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Không tìm thấy file video gốc trên ổ đĩa và không có link Reel nguồn để tự tải lại.",
            )

        page_id_val = page.id
        tg_id_val = tg_id
        reel_id_val = reel.id if reel is not None else None
        existing_ci_id = ci.id if ci is not None else None
        src_ap_id_val = src_ap.id if src_ap is not None else None
        fallback_cap = payload.caption_override if payload.caption_override is not None else (
            (ci.caption if ci is not None and ci.caption else None)
            or (src_ap.caption_used if src_ap is not None and src_ap.caption_used else None)
            or (reel.description if reel is not None else "")
        ) or ""
        fallback_ch1 = (
            payload.first_chapter_url_override
            if payload.first_chapter_url_override is not None
            else (
                (ci.first_chapter_url if ci is not None and ci.first_chapter_url else None)
                or (src_ap.first_chapter_url if src_ap is not None and src_ap.first_chapter_url else None)
                or _extract_first_url(fallback_cap)
            )
        ) or ""
        db.commit()  # Release SQLite transaction before network download

        try:
            downloaded_path, downloaded_caption = await _download_reel_file_async(
                page_id_val, fb_reel_ref, source_url, downloader=downloader
            )
        except (VideoDownloadError, Exception) as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Không tự tải được video từ link Reel: {exc}",
            ) from exc

        final_cap = fallback_cap or downloaded_caption or ""
        final_ch1 = fallback_ch1 or _extract_first_url(final_cap)
        reel = db.get(FbReel, reel_id_val) if reel_id_val is not None else None
        existing_ci_obj = db.get(ContentItem, existing_ci_id) if existing_ci_id is not None else None
        src_ap = db.get(AutoPostItem, src_ap_id_val) if src_ap_id_val is not None else None
        ci = _bind_downloaded_reel_to_content(
            db,
            page_id=page_id_val,
            reel=reel,
            reel_url=source_url,
            local_path=downloaded_path,
            existing_ci=existing_ci_obj,
            caption_val=final_cap,
            ch1_url=final_ch1,
        )
        resolved_local_path = ci.video_path
        page = _load_pages_with_links(db, [page_id_val])[0]
        tg = db.get(FbTokenGroup, tg_id_val) if tg_id_val is not None else None

    settings = get_or_create_settings(db)
    cooldown_h = (
        payload.cooldown_hours
        if payload.cooldown_hours is not None
        else settings.default_cooldown_hours
    )
    strip_link = (
        bool(payload.strip_link_from_caption)
        if payload.strip_link_from_caption is not None
        else bool(getattr(settings, "default_strip_link_from_caption", False))
    )
    raw_cap = (
        payload.caption_override
        if payload.caption_override is not None
        else (
            (ci.caption if ci is not None and ci.caption else None)
            or (src_ap.caption_used if src_ap is not None and src_ap.caption_used else None)
            or (reel.description if reel is not None else "")
            or ""
        )
    )
    raw_ch1 = (
        payload.first_chapter_url_override
        if payload.first_chapter_url_override is not None
        else (
            (ci.first_chapter_url if ci is not None and ci.first_chapter_url else None)
            or (src_ap.first_chapter_url if src_ap is not None and src_ap.first_chapter_url else None)
            or ""
        )
    )
    cap, ch1 = _resolve_caption_and_chapter_url(
        raw_cap, raw_ch1, strip_link_from_caption=strip_link
    )
    comment_text = _build_first_comment(payload.comment_enabled, payload.comment_prefix, ch1)
    repost_dist_mode = _normalize_token_distribution_mode(
        payload.token_distribution_mode
        if payload.token_distribution_mode is not None
        else getattr(settings, "token_distribution_mode", None)
    )
    repost_daily_used = (
        _get_daily_used_token_ids(db) if repost_dist_mode == "daily_single_token" else set()
    )
    lnk, _, repost_tok_err = _pick_token_link_for_page(
        page,
        token_group_id=tg_id,
        distribution_mode=repost_dist_mode,
        daily_used_token_ids=repost_daily_used,
        strict_daily_block=True,
    )
    if repost_dist_mode == "daily_single_token" and repost_tok_err:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Fanpage '{page.name}': {repost_tok_err}",
        )

    now = _utcnow()
    sched = _ensure_utc(payload.scheduled_at)
    is_scheduled = bool(sched is not None and sched > now)
    already_running = (not is_scheduled) and _has_running_campaign(db)
    initial_status = "scheduled" if is_scheduled else ("queued" if already_running else "running")
    mode_val = payload.mode_hint or ("top_views" if reel is not None else "repost")
    is_ai_gen = (
        bool(payload.is_ai_generated)
        if payload.is_ai_generated is not None
        else bool(settings.default_is_ai_generated)
    )
    comment_mode_val = _normalize_comment_mode(
        payload.comment_mode if payload.comment_mode is not None else settings.default_comment_mode
    )

    title_label = (
        (ci.title if ci is not None and ci.title else None)
        or (cap.splitlines()[0].strip()[:80] if cap.strip() else None)
        or (f"Reel {reel.fb_reel_id}" if reel is not None else Path(resolved_local_path).name)
    )
    name_prefix = "Đăng lại mới nhất" if mode_val == "latest_posts" else "Đăng lại"

    camp = AutoPostCampaign(
        name=f"{name_prefix} · {page.name} · {title_label[:80]}"[:200],
        mode=mode_val,
        token_group_id=tg_id,
        cooldown_hours=cooldown_h,
        comment_enabled=payload.comment_enabled,
        comment_prefix=payload.comment_prefix.strip() or "FULL STORY",
        comment_mode=comment_mode_val,
        is_ai_generated=is_ai_gen,
        strip_link_from_caption=strip_link,
        token_distribution_mode=repost_dist_mode,
        delay_min_seconds=0,
        delay_max_seconds=0,
        scheduled_at=sched if is_scheduled else None,
        status=initial_status,
        total_items=1,
        started_at=now if initial_status == "running" else None,
    )
    db.add(camp)
    db.flush()

    db.add(
        AutoPostItem(
            campaign_id=camp.id,
            page_id=page.id,
            token_id=lnk.token.id if (lnk and lnk.token) else None,
            content_item_id=ci.id if ci is not None else None,
            source_id=ci.source_id if ci is not None else None,
            reel_id=reel.id if reel else None,
            video_path=resolved_local_path,
            caption_used=cap,
            first_chapter_url=ch1,
            comment_text=comment_text,
            is_repost=True,
            status="pending",
        )
    )
    if ci is not None:
        _reserve_content_items_for_campaign(db, [ci.id])
    db.commit()
    camp_id = camp.id

    await _activate_or_enqueue_campaign(
        db,
        camp_id,
        is_scheduled=is_scheduled,
        inline=inline,
        publisher=publisher,
        downloader=downloader,
    )

    loaded = db.get(AutoPostCampaign, camp_id)
    assert loaded is not None
    return _serialize_campaign(db, loaded)


@dataclass
class _BulkRepostExecutableItem:
    page: FbPage
    reel: FbReel | None
    content_item: ContentItem | None
    token_link: Any
    video_path: str
    has_local_video: bool
    caption: str
    first_chapter_url: str
    download_url: str | None = None


def _collect_bulk_top_views_plan(
    db: Session,
    payload: BulkTopViewRepostRequest,
) -> tuple[
    FbTokenGroup | None,
    BulkTopViewPreviewResponse,
    list[_BulkRepostExecutableItem],
]:
    tg: FbTokenGroup | None = None
    if payload.token_group_id is not None:
        tg = db.get(FbTokenGroup, payload.token_group_id)
        if tg is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy Nhóm Token.")
    tg_id = tg.id if tg is not None else None
    selection_mode: Literal["top_views", "latest"] = (
        "latest" if payload.selection_mode == "latest" else "top_views"
    )

    target_page_ids: list[int] | None = None
    if payload.page_ids:
        target_page_ids = list(dict.fromkeys(payload.page_ids))
    elif payload.page_group_id is not None:
        target_page_ids = list(
            db.execute(
                select(FbPageState.page_id).where(FbPageState.page_group_id == payload.page_group_id)
            )
            .scalars()
            .all()
        )

    pages = _load_pages_with_links(db, target_page_ids)
    page_ids = [p.id for p in pages]
    states = (
        db.execute(
            select(FbPageState)
            .options(selectinload(FbPageState.page_group))
            .where(FbPageState.page_id.in_(page_ids))
        )
        .scalars()
        .all()
        if page_ids
        else []
    )
    state_by_page = {s.page_id: s for s in states}

    now = _utcnow()
    tv_settings = get_or_create_settings(db)
    tv_strip_link = (
        bool(payload.strip_link_from_caption)
        if payload.strip_link_from_caption is not None
        else bool(getattr(tv_settings, "default_strip_link_from_caption", False))
    )
    tv_dist_mode = _normalize_token_distribution_mode(
        payload.token_distribution_mode
        if payload.token_distribution_mode is not None
        else getattr(tv_settings, "token_distribution_mode", None)
    )
    tv_tok_ids = {
        lnk.token_id for p in pages for lnk in (p.token_links or []) if lnk.is_enabled and lnk.token is not None
    }
    tv_recent_load = _compute_token_recent_load_map(db, tv_tok_ids, now=now)
    tv_daily_used = (
        _get_daily_used_token_ids(db) if tv_dist_mode == "daily_single_token" else set()
    )
    tv_sticky_token_ids: set[int] = set()
    tv_session_load: dict[int, int] = {}
    tv_last_seq: dict[int, int] = {}
    tv_seq = 0

    active_pages_map = _get_active_campaign_pages_map(db)
    active_content_map = _get_active_campaign_content_map(db)
    rows: list[BulkTopViewPreviewRowOut] = []
    executable_items: list[_BulkRepostExecutableItem] = []
    ready_local_count = 0
    auto_download_count = 0
    skipped_locked_count = 0
    skipped_no_reel_count = 0

    for p in pages:
        st = state_by_page.get(p.id)
        pg_name = st.page_group.name if (st and st.page_group) else None
        eff = analytics_service.compute_page_effective_status(db, p, st)
        lnk, _, grp_err = _pick_token_link_for_page(
            p,
            token_group_id=tg_id,
            distribution_mode=tv_dist_mode,
            recent_load=tv_recent_load,
            session_load=tv_session_load,
            last_used_seq=tv_last_seq,
            daily_used_token_ids=tv_daily_used,
            campaign_sticky_token_ids=tv_sticky_token_ids,
            strict_daily_block=True,
        )

        if p.id in active_pages_map:
            skipped_locked_count += 1
            rows.append(
                BulkTopViewPreviewRowOut(
                    page_id=p.id,
                    page_name=p.name,
                    page_group_name=pg_name,
                    effective_status=eff.status,
                    effective_label="Đang chờ đăng",
                    eligible=False,
                    skip_reason=f"Fanpage đang chờ đăng trong chiến dịch '{active_pages_map[p.id][1]}'.",
                )
            )
            continue

        if eff.status in ("locked_manual", "locked_post_cooldown", "locked_post_error", "locked_by_token"):
            skipped_locked_count += 1
            rows.append(
                BulkTopViewPreviewRowOut(
                    page_id=p.id,
                    page_name=p.name,
                    page_group_name=pg_name,
                    effective_status=eff.status,
                    effective_label=eff.label,
                    eligible=False,
                    skip_reason=eff.lock_reason or f"Page đang ở trạng thái: {eff.label}.",
                )
            )
            continue

        if grp_err or lnk is None:
            skipped_locked_count += 1
            rows.append(
                BulkTopViewPreviewRowOut(
                    page_id=p.id,
                    page_name=p.name,
                    page_group_name=pg_name,
                    effective_status=eff.status,
                    effective_label=eff.label,
                    eligible=False,
                    skip_reason=grp_err or "Page chưa có Token hợp lệ.",
                )
            )
            continue

        if selection_mode == "latest":
            candidates = _collect_page_latest_candidates(db, p, period=payload.period, now=now)
            chosen: _LatestPostCandidate | None = None
            has_unrepostable = False
            for cand in candidates:
                cand_ci = cand.content_item
                if cand_ci is not None and (
                    cand_ci.status == "queued" or cand_ci.id in active_content_map
                ):
                    continue
                can_dl_bulk = bool(
                    cand.reel is not None
                    or (cand_ci is not None and cand.permalink_url)
                )
                if cand.video_exists or can_dl_bulk:
                    chosen = cand
                    break
                has_unrepostable = True

            if chosen is None:
                skipped_no_reel_count += 1
                skip_msg = (
                    "Bài mới nhất bị mất file video trên ổ đĩa và không có link Reel để tự tải lại."
                    if has_unrepostable
                    else "Chưa có bài đăng nào (Auto Post / Reel) trong khoảng thời gian đã chọn."
                )
                rows.append(
                    BulkTopViewPreviewRowOut(
                        page_id=p.id,
                        page_name=p.name,
                        page_group_name=pg_name,
                        effective_status=eff.status,
                        effective_label=eff.label,
                        eligible=False,
                        skip_reason=skip_msg,
                    )
                )
                continue

            vexists = bool(chosen.video_exists and chosen.video_path)
            if vexists:
                ready_local_count += 1
            else:
                auto_download_count += 1

            cap, ch1 = _resolve_caption_and_chapter_url(
                chosen.caption or "",
                chosen.first_chapter_url or "",
                strip_link_from_caption=tv_strip_link,
            )
            permalink = chosen.permalink_url
            chosen_ci = chosen.content_item

            rows.append(
                BulkTopViewPreviewRowOut(
                    page_id=p.id,
                    page_name=p.name,
                    page_group_name=pg_name,
                    token_id=lnk.token.id if (lnk and lnk.token) else None,
                    token_name=lnk.token.name if (lnk and lnk.token) else None,
                    effective_status=eff.status,
                    effective_label=eff.label,
                    eligible=True,
                    source_kind=chosen.source_kind,
                    reel_id=chosen.reel.id if chosen.reel is not None else None,
                    fb_reel_id=chosen.fb_reel_id,
                    content_item_id=chosen_ci.id if chosen_ci is not None else None,
                    published_at=chosen.published_at,
                    views=int(chosen.views or 0),
                    has_local_video=vexists,
                    will_auto_download=not vexists,
                    caption_preview=cap,
                    first_chapter_url=ch1,
                    permalink_url=permalink,
                )
            )
            executable_items.append(
                _BulkRepostExecutableItem(
                    page=p,
                    reel=chosen.reel,
                    content_item=chosen_ci if (vexists or chosen.reel is None) else None,
                    token_link=lnk,
                    video_path=chosen.video_path if vexists and chosen.video_path else "",
                    has_local_video=vexists,
                    caption=cap,
                    first_chapter_url=ch1,
                    download_url=permalink if not vexists else None,
                )
            )
        else:
            reel_stmt = select(FbReel).where(FbReel.page_id == p.id)
            if payload.period == "7d":
                reel_stmt = reel_stmt.where(FbReel.published_at >= now - timedelta(days=7))
            elif payload.period == "30d":
                reel_stmt = reel_stmt.where(FbReel.published_at >= now - timedelta(days=30))
            top_reel = db.execute(
                reel_stmt.order_by(desc(FbReel.views), desc(FbReel.views_delta_24h)).limit(1)
            ).scalar_one_or_none()

            if top_reel is None:
                skipped_no_reel_count += 1
                rows.append(
                    BulkTopViewPreviewRowOut(
                        page_id=p.id,
                        page_name=p.name,
                        page_group_name=pg_name,
                        effective_status=eff.status,
                        effective_label=eff.label,
                        eligible=False,
                        skip_reason="Chưa có bài Reel nào trong khoảng thời gian đã chọn.",
                    )
                )
                continue

            ci = _find_local_content_for_reel(db, p.id, top_reel)
            vexists = bool(ci is not None and ci.video_path and Path(ci.video_path).is_file())
            if vexists:
                ready_local_count += 1
            else:
                auto_download_count += 1

            raw_cap = (ci.caption if ci else None) or (top_reel.description or "")
            raw_ch1 = (ci.first_chapter_url if ci else None) or ""
            cap, ch1 = _resolve_caption_and_chapter_url(
                raw_cap, raw_ch1, strip_link_from_caption=tv_strip_link
            )
            permalink = top_reel.permalink_url or f"https://www.facebook.com/reel/{top_reel.fb_reel_id}"

            rows.append(
                BulkTopViewPreviewRowOut(
                    page_id=p.id,
                    page_name=p.name,
                    page_group_name=pg_name,
                    token_id=lnk.token.id if (lnk and lnk.token) else None,
                    token_name=lnk.token.name if (lnk and lnk.token) else None,
                    effective_status=eff.status,
                    effective_label=eff.label,
                    eligible=True,
                    source_kind="fb_reel",
                    reel_id=top_reel.id,
                    fb_reel_id=top_reel.fb_reel_id,
                    content_item_id=ci.id if ci is not None else None,
                    published_at=_ensure_utc(top_reel.published_at),
                    views=int(top_reel.views or 0),
                    has_local_video=vexists,
                    will_auto_download=not vexists,
                    caption_preview=cap,
                    first_chapter_url=ch1,
                    permalink_url=permalink,
                )
            )
            executable_items.append(
                _BulkRepostExecutableItem(
                    page=p,
                    reel=top_reel,
                    content_item=ci if vexists else None,
                    token_link=lnk,
                    video_path=ci.video_path if (vexists and ci is not None) else "",
                    has_local_video=vexists,
                    caption=cap,
                    first_chapter_url=ch1,
                    download_url=permalink if not vexists else None,
                )
            )

        if lnk and lnk.token:
            tv_seq += 1
            tv_session_load[lnk.token.id] = tv_session_load.get(lnk.token.id, 0) + 1
            tv_last_seq[lnk.token.id] = tv_seq
            if tv_dist_mode == "daily_single_token":
                tv_sticky_token_ids.add(lnk.token.id)

    db.commit()
    preview = BulkTopViewPreviewResponse(
        token_group_id=tg_id,
        token_group_name=tg.name if tg is not None else "Tự động (Chính → Dự phòng)",
        token_distribution_mode=tv_dist_mode,  # type: ignore[arg-type]
        selection_mode=selection_mode,
        period=payload.period,
        total_pages=len(pages),
        eligible_count=len(executable_items),
        ready_local_count=ready_local_count,
        auto_download_count=auto_download_count,
        skipped_locked_count=skipped_locked_count,
        skipped_no_reel_count=skipped_no_reel_count,
        rows=rows,
    )
    return tg, preview, executable_items


def preview_bulk_top_views_repost(
    db: Session,
    payload: BulkTopViewRepostRequest,
) -> BulkTopViewPreviewResponse:
    _, preview, _ = _collect_bulk_top_views_plan(db, payload)
    return preview


async def create_bulk_top_views_repost(
    db: Session,
    payload: BulkTopViewRepostRequest,
    *,
    inline: bool = False,
    publisher: MetaReelsPublisher | None = None,
    downloader: VideoDownloader | None = None,
) -> AutoPostCampaignOut:
    """Repost each unlocked Page's #1 Top View or Latest post; missing local videos auto-download via Reels API."""
    selection_mode: Literal["top_views", "latest"] = (
        "latest" if payload.selection_mode == "latest" else "top_views"
    )
    tg, tv_preview, executable_items = _collect_bulk_top_views_plan(db, payload)
    if not executable_items:
        empty_msg = (
            "Không có Fanpage mở khóa nào đủ điều kiện (có Token hợp lệ và có bài đăng mới nhất) để đăng lại."
            if selection_mode == "latest"
            else "Không có Fanpage mở khóa nào đủ điều kiện (có Token hợp lệ và có bài Top View Reel) để đăng lại."
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=empty_msg,
        )

    settings = get_or_create_settings(db)
    cooldown_h = (
        payload.cooldown_hours
        if payload.cooldown_hours is not None
        else settings.default_cooldown_hours
    )
    d_min = (
        payload.delay_min_seconds
        if payload.delay_min_seconds is not None
        else settings.delay_min_seconds
    )
    d_max = (
        payload.delay_max_seconds
        if payload.delay_max_seconds is not None
        else settings.delay_max_seconds
    )
    if d_max < d_min:
        d_max = d_min

    now = _utcnow()
    sched = _ensure_utc(payload.scheduled_at)
    is_scheduled = bool(sched is not None and sched > now)
    already_running = (not is_scheduled) and _has_running_campaign(db)
    initial_status = "scheduled" if is_scheduled else ("queued" if already_running else "running")
    tg_suffix = f" · {tg.name}" if tg is not None else ""
    is_ai_gen = (
        bool(payload.is_ai_generated)
        if payload.is_ai_generated is not None
        else bool(settings.default_is_ai_generated)
    )
    strip_link = (
        bool(payload.strip_link_from_caption)
        if payload.strip_link_from_caption is not None
        else bool(getattr(settings, "default_strip_link_from_caption", False))
    )
    comment_mode_val = _normalize_comment_mode(
        payload.comment_mode if payload.comment_mode is not None else settings.default_comment_mode
    )

    camp_name = (
        f"Đăng lại bài mới nhất ({len(executable_items)} Page{tg_suffix})"[:200]
        if selection_mode == "latest"
        else f"Top View toàn bộ Page ({len(executable_items)} Page{tg_suffix})"[:200]
    )
    camp_mode = "latest_posts" if selection_mode == "latest" else "top_views"

    camp = AutoPostCampaign(
        name=camp_name,
        mode=camp_mode,
        token_group_id=tg.id if tg is not None else None,
        cooldown_hours=cooldown_h,
        comment_enabled=payload.comment_enabled,
        comment_prefix=payload.comment_prefix.strip() or "FULL STORY",
        comment_mode=comment_mode_val,
        is_ai_generated=is_ai_gen,
        strip_link_from_caption=strip_link,
        token_distribution_mode=tv_preview.token_distribution_mode,
        delay_min_seconds=d_min,
        delay_max_seconds=d_max,
        scheduled_at=sched if is_scheduled else None,
        status=initial_status,
        total_items=len(executable_items),
        started_at=now if initial_status == "running" else None,
    )
    db.add(camp)
    db.flush()

    reserved_cids: list[int | None] = []
    for exec_item in executable_items:
        page = exec_item.page
        reel = exec_item.reel
        ci = exec_item.content_item
        lnk = exec_item.token_link
        cap = exec_item.caption
        ch1 = exec_item.first_chapter_url
        # Ensure ContentItem carries source_reels_url when auto-downloading without an FbReel row
        if (
            not exec_item.has_local_video
            and reel is None
            and ci is not None
            and not ci.source_reels_url
            and exec_item.download_url
        ):
            ci.source_reels_url = exec_item.download_url
            ci.updated_at = now
        comment_text = _build_first_comment(payload.comment_enabled, payload.comment_prefix, ch1)
        if ci is not None:
            reserved_cids.append(ci.id)
        db.add(
            AutoPostItem(
                campaign_id=camp.id,
                page_id=page.id,
                token_id=lnk.token.id if (lnk and lnk.token) else None,
                content_item_id=ci.id if ci is not None else None,
                source_id=ci.source_id if ci is not None else None,
                reel_id=reel.id if reel is not None else None,
                video_path=exec_item.video_path if exec_item.has_local_video else "",
                caption_used=cap,
                first_chapter_url=ch1,
                comment_text=comment_text,
                is_repost=True,
                status="pending",
            )
        )
    _reserve_content_items_for_campaign(db, reserved_cids)
    db.commit()
    camp_id = camp.id

    await _activate_or_enqueue_campaign(
        db,
        camp_id,
        is_scheduled=is_scheduled,
        inline=inline,
        publisher=publisher,
        downloader=downloader,
    )

    loaded = db.get(AutoPostCampaign, camp_id)
    assert loaded is not None
    return _serialize_campaign(db, loaded)


def list_campaigns(db: Session, *, limit: int = 30) -> list[AutoPostCampaignOut]:
    rows = (
        db.execute(
            select(AutoPostCampaign)
            .order_by(desc(AutoPostCampaign.created_at), desc(AutoPostCampaign.id))
            .limit(max(1, min(limit, 100)))
        )
        .scalars()
        .all()
    )
    qpos = _compute_queue_positions(db)
    return [_serialize_campaign(db, r, queue_positions=qpos) for r in rows]


def get_campaign(db: Session, campaign_id: int) -> AutoPostCampaignOut:
    camp = db.get(AutoPostCampaign, campaign_id)
    if camp is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy chiến dịch.")
    return _serialize_campaign(db, camp)


def pause_campaign(db: Session, campaign_id: int) -> AutoPostCampaignOut:
    camp = db.get(AutoPostCampaign, campaign_id)
    if camp is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy chiến dịch.")
    if camp.status == "paused":
        return _serialize_campaign(db, camp)
    if camp.status not in ("running", "queued", "scheduled"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Không thể tạm dừng chiến dịch đang ở trạng thái '{camp.status}'.",
        )
    camp.status = "paused"
    camp.updated_at = _utcnow()
    db.commit()
    _wake_campaign(campaign_id)
    return _serialize_campaign(db, camp)


async def resume_campaign(
    db: Session,
    campaign_id: int,
    *,
    inline: bool = False,
    publisher: MetaReelsPublisher | None = None,
    downloader: VideoDownloader | None = None,
) -> AutoPostCampaignOut:
    camp = db.get(AutoPostCampaign, campaign_id)
    if camp is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy chiến dịch.")
    if camp.status != "paused":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Chỉ có thể tiếp tục chiến dịch đang tạm dừng.",
        )

    # Revert any stale 'uploading' item left over from an interrupted pause to 'pending'
    stale_uploading = (
        db.execute(
            select(AutoPostItem).where(
                AutoPostItem.campaign_id == campaign_id,
                AutoPostItem.status == "uploading",
            )
        )
        .scalars()
        .all()
    )
    if campaign_id not in _running_campaign_tasks:
        for it in stale_uploading:
            it.status = "pending"
            it.updated_at = _utcnow()
        db.commit()

    await _activate_or_enqueue_campaign(
        db,
        campaign_id,
        is_scheduled=False,
        inline=inline,
        publisher=publisher,
        downloader=downloader,
    )

    loaded = db.get(AutoPostCampaign, campaign_id)
    assert loaded is not None
    return _serialize_campaign(db, loaded)


async def start_queued_campaign_now(
    db: Session,
    campaign_id: int,
    *,
    inline: bool = False,
    publisher: MetaReelsPublisher | None = None,
    downloader: VideoDownloader | None = None,
) -> AutoPostCampaignOut:
    camp = db.get(AutoPostCampaign, campaign_id)
    if camp is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy chiến dịch.")
    if camp.status != "queued":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Chỉ có thể chạy ngay chiến dịch đang trong hàng chờ.",
        )
    if _has_running_campaign(db, exclude_campaign_id=campaign_id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Đang có chiến dịch khác chạy. Vui lòng đợi hoàn thành hoặc tạm dừng chiến dịch đó trước.",
        )
    await _activate_or_enqueue_campaign(
        db,
        campaign_id,
        is_scheduled=False,
        inline=inline,
        publisher=publisher,
        downloader=downloader,
    )
    loaded = db.get(AutoPostCampaign, campaign_id)
    assert loaded is not None
    return _serialize_campaign(db, loaded)


def cancel_campaign(db: Session, campaign_id: int) -> AutoPostCampaignOut:
    camp = db.get(AutoPostCampaign, campaign_id)
    if camp is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy chiến dịch.")
    if camp.status in ("completed", "failed", "cancelled"):
        return _serialize_campaign(db, camp)
    was_running = camp.status == "running"
    camp.status = "cancelled"
    camp.finished_at = _utcnow()
    pending_items = (
        db.execute(
            select(AutoPostItem).where(
                AutoPostItem.campaign_id == campaign_id,
                AutoPostItem.status.in_(["pending", "uploading"]),
            )
        )
        .scalars()
        .all()
    )
    released_cids: list[int | None] = []
    for it in pending_items:
        it.status = "skipped"
        it.error_message = "Chiến dịch đã bị hủy bởi người dùng."
        if it.content_item_id is not None:
            released_cids.append(it.content_item_id)
    _release_content_items_if_unclaimed(db, released_cids)
    db.commit()
    _wake_campaign(campaign_id)
    task = _running_campaign_tasks.get(campaign_id)
    if task is not None and not task.done():
        task.cancel()
    elif was_running:
        # No live task (e.g. test/orphaned) -> dispatch next queued campaign directly
        dispatch_next_queued_campaign(
            session_factory=sessionmaker(bind=db.get_bind(), autoflush=False, autocommit=False)
        )
    return _serialize_campaign(db, camp)


async def retry_failed_items(
    db: Session,
    campaign_id: int,
    *,
    token_group_id: int | None = None,
    inline: bool = False,
    publisher: MetaReelsPublisher | None = None,
    downloader: VideoDownloader | None = None,
) -> AutoPostCampaignOut:
    camp = db.get(AutoPostCampaign, campaign_id)
    if camp is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy chiến dịch.")
    if camp.status in ("running", "queued"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Chiến dịch đang chạy hoặc đang trong hàng chờ, vui lòng chờ hoàn tất trước khi thử lại.",
        )
    if token_group_id is not None:
        if db.get(FbTokenGroup, token_group_id) is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy Nhóm Token.")
        camp.token_group_id = token_group_id

    failed_items = (
        db.execute(
            select(AutoPostItem).where(
                AutoPostItem.campaign_id == campaign_id,
                AutoPostItem.status.in_(["failed", "skipped"]),
            )
        )
        .scalars()
        .all()
    )
    if not failed_items:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Không có bài lỗi hoặc bị bỏ qua nào để thử lại.",
        )

    active_pages_map = _get_active_campaign_pages_map(db, exclude_campaign_id=campaign_id)
    active_content_map = _get_active_campaign_content_map(db, exclude_campaign_id=campaign_id)
    for it in failed_items:
        if it.page_id in active_pages_map:
            ac_id, ac_name, _ = active_pages_map[it.page_id]
            p_obj = db.get(FbPage, it.page_id)
            p_name = p_obj.name if p_obj else f"Page #{it.page_id}"
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Fanpage '{p_name}' hiện đang nằm trong chiến dịch khác '{ac_name}' (#{ac_id}), không thể thử lại lúc này.",
            )
        if it.content_item_id is not None:
            ci_obj = db.get(ContentItem, it.content_item_id)
            if it.content_item_id in active_content_map or (ci_obj is not None and ci_obj.status == "queued"):
                ac = active_content_map.get(it.content_item_id)
                ci_title = ci_obj.title if ci_obj else f"Content #{it.content_item_id}"
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=(
                        f"Content '{ci_title}' hiện đang chờ đăng trong chiến dịch '{ac[1]}' (#{ac[0]}), không thể thử lại."
                        if ac is not None
                        else f"Content '{ci_title}' hiện đang chờ đăng trong chiến dịch khác, không thể thử lại."
                    ),
                )
            if ci_obj is not None and ci_obj.owner_page_id is not None and ci_obj.owner_page_id != it.page_id:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Content '{ci_obj.title}' đã được đăng cho Fanpage khác, không thể thử lại.",
                )

    retry_settings = get_or_create_settings(db)
    retry_dist_mode = _normalize_token_distribution_mode(
        getattr(camp, "token_distribution_mode", None)
        or getattr(retry_settings, "token_distribution_mode", None)
    )
    retry_pages_by_id = {
        p.id: p for p in _load_pages_with_links(db, list({it.page_id for it in failed_items}))
    }
    retry_tok_ids = {
        lnk.token_id
        for p in retry_pages_by_id.values()
        for lnk in (p.token_links or [])
        if lnk.is_enabled and lnk.token is not None
    }
    retry_recent_load = _compute_token_recent_load_map(db, retry_tok_ids)
    retry_daily_used = (
        _get_daily_used_token_ids(db, exclude_campaign_id=campaign_id)
        if retry_dist_mode == "daily_single_token"
        else set()
    )
    retry_sticky_token_ids: set[int] = set()
    retry_session_load: dict[int, int] = {}
    retry_last_seq: dict[int, int] = {}
    retry_seq = 0

    for it in failed_items:
        it.status = "pending"
        it.error_type = "none"
        it.error_message = None
        if retry_dist_mode in ("round_robin", "daily_single_token"):
            p_obj = retry_pages_by_id.get(it.page_id)
            if p_obj is not None:
                lnk, _, _ = _pick_token_link_for_page(
                    p_obj,
                    token_group_id=camp.token_group_id,
                    distribution_mode=retry_dist_mode,
                    recent_load=retry_recent_load,
                    session_load=retry_session_load,
                    last_used_seq=retry_last_seq,
                    daily_used_token_ids=retry_daily_used,
                    campaign_sticky_token_ids=retry_sticky_token_ids,
                    strict_daily_block=False,
                )
                if lnk and lnk.token:
                    it.token_id = lnk.token.id
                    retry_seq += 1
                    retry_session_load[lnk.token.id] = retry_session_load.get(lnk.token.id, 0) + 1
                    retry_last_seq[lnk.token.id] = retry_seq
                    if retry_dist_mode == "daily_single_token":
                        retry_sticky_token_ids.add(lnk.token.id)
    _reserve_content_items_for_campaign(db, [it.content_item_id for it in failed_items])
    camp.finished_at = None
    db.commit()

    await _activate_or_enqueue_campaign(
        db,
        campaign_id,
        is_scheduled=False,
        inline=inline,
        publisher=publisher,
        downloader=downloader,
    )

    loaded = db.get(AutoPostCampaign, campaign_id)
    assert loaded is not None
    return _serialize_campaign(db, loaded)


async def retry_item_comment(
    db: Session,
    item_id: int,
    publisher: MetaReelsPublisher | None = None,
) -> AutoPostItemOut:
    it = db.get(AutoPostItem, item_id)
    if it is None or not it.fb_reel_id or not it.comment_text:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Bài đăng này chưa xuất bản hoặc không có nội dung bình luận.",
        )
    camp = db.get(AutoPostCampaign, it.campaign_id)
    pages = _load_pages_with_links(db, [it.page_id])
    if not pages or camp is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy Fanpage hoặc chiến dịch.")

    active_links, _, err = _get_ordered_token_links_for_page(
        pages[0], token_group_id=camp.token_group_id
    )
    if not active_links or err:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=err or "Không có Token hợp lệ.")

    pub = publisher or get_reels_publisher()
    last_exc: MetaGraphError | None = None
    try:
        for lnk in active_links:
            if lnk.token is None:
                continue
            page_token = decrypt_secret(lnk.encrypted_page_access_token)
            try:
                cid = await pub.post_first_comment(
                    page_token,
                    it.fb_reel_id,
                    it.comment_text,
                    fb_page_id=pages[0].fb_page_id,
                    fb_post_id=it.fb_post_id,
                )
                it.token_id = lnk.token.id
                it.comment_id = cid
                it.comment_error = None
                db.commit()
                last_exc = None
                break
            except MetaGraphError as exc:
                last_exc = exc
                err_kind = classify_publish_error(exc)
                if err_kind == "token_error" or should_halt_campaign(exc):
                    tok = db.get(FbToken, lnk.token.id)
                    if tok is not None:
                        tok.is_locked = True
                        tok.status = "locked"
                        tok.locked_at = _utcnow()
                        tok.lock_source = "autopost"
                        tok.lock_reason = f"Lỗi bình luận: {exc.format_short()}"
                        tok.last_error = exc.format_short()
                    db.commit()
                    continue
                break

        if last_exc is not None:
            it.comment_error = last_exc.format_short()
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Thử comment lại thất bại: {last_exc.format_short()}",
            ) from last_exc
    finally:
        aclose = getattr(pub, "aclose", None)
        if callable(aclose):
            await aclose()

    camp_out = _serialize_campaign(db, camp)
    for item_out in camp_out.items:
        if item_out.id == it.id:
            return item_out
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy item.")


def list_page_posted_history(db: Session, page_id: int, *, limit: int = 50) -> list[AutoPostItemOut]:
    rows = (
        db.execute(
            select(AutoPostItem)
            .where(AutoPostItem.page_id == page_id, AutoPostItem.status == "published")
            .order_by(desc(AutoPostItem.published_at), desc(AutoPostItem.id))
            .limit(max(1, min(limit, 200)))
        )
        .scalars()
        .all()
    )
    if not rows:
        return []
    page = db.get(FbPage, page_id)
    token_ids = {r.token_id for r in rows if r.token_id}
    ci_ids = {r.content_item_id for r in rows if r.content_item_id}
    tokens_map = (
        {t.id: t for t in db.execute(select(FbToken).where(FbToken.id.in_(token_ids))).scalars().all()}
        if token_ids
        else {}
    )
    cis_map = (
        {c.id: c for c in db.execute(select(ContentItem).where(ContentItem.id.in_(ci_ids))).scalars().all()}
        if ci_ids
        else {}
    )
    return [
        AutoPostItemOut(
            id=it.id,
            campaign_id=it.campaign_id,
            page_id=it.page_id,
            page_name=page.name if page else f"Page #{it.page_id}",
            fb_page_id=page.fb_page_id if page else "",
            token_id=it.token_id,
            token_name=tokens_map[it.token_id].name if (it.token_id and it.token_id in tokens_map) else None,
            content_item_id=it.content_item_id,
            content_title=cis_map[it.content_item_id].title if (it.content_item_id and it.content_item_id in cis_map) else None,
            source_id=it.source_id,
            reel_id=it.reel_id,
            video_path=it.video_path,
            video_filename=Path(it.video_path).name if it.video_path else "",
            caption_used=it.caption_used,
            first_chapter_url=it.first_chapter_url,
            comment_text=it.comment_text,
            is_repost=bool(it.is_repost),
            status=it.status,  # type: ignore[arg-type]
            fb_reel_id=it.fb_reel_id,
            permalink_url=it.permalink_url,
            comment_id=it.comment_id,
            comment_error=it.comment_error,
            error_type=it.error_type,  # type: ignore[arg-type]
            error_message=it.error_message,
            published_at=_ensure_utc(it.published_at),
            created_at=_ensure_utc(it.created_at) or _utcnow(),
        )
        for it in rows
    ]


def recover_orphaned_campaigns(db: Session) -> int:
    running = (
        db.execute(select(AutoPostCampaign).where(AutoPostCampaign.status == "running"))
        .scalars()
        .all()
    )
    recovered = 0
    for camp in running:
        if camp.id in _running_campaign_tasks:
            continue
        pending = (
            db.execute(
                select(AutoPostItem).where(
                    AutoPostItem.campaign_id == camp.id,
                    AutoPostItem.status.in_(["pending", "uploading"]),
                )
            )
            .scalars()
            .all()
        )
        released_cids: list[int | None] = []
        for it in pending:
            it.status = "failed"
            it.error_type = "transient"
            it.error_message = "Bị gián đoạn do ứng dụng khởi động lại (bấm Thử lại để đăng tiếp)."
            if it.content_item_id is not None:
                released_cids.append(it.content_item_id)
        _release_content_items_if_unclaimed(db, released_cids)
        _refresh_campaign_counters(db, camp.id, force_done=True)
        recovered += 1
    return recovered


async def dispatch_due_scheduled_campaigns(
    *,
    session_factory: sessionmaker = SessionLocal,
    publisher: MetaReelsPublisher | None = None,
    downloader: VideoDownloader | None = None,
) -> int | None:
    """Move all due scheduled campaigns into the FIFO queue and start at most 1 if idle."""
    now = _utcnow()
    with session_factory() as db:
        due_camps = (
            db.execute(
                select(AutoPostCampaign)
                .where(
                    AutoPostCampaign.status == "scheduled",
                    AutoPostCampaign.scheduled_at.is_not(None),
                    AutoPostCampaign.scheduled_at <= now,
                )
                .order_by(AutoPostCampaign.scheduled_at.asc(), AutoPostCampaign.id.asc())
            )
            .scalars()
            .all()
        )
        for camp in due_camps:
            camp.status = "queued"
            camp.updated_at = now
        if due_camps:
            db.commit()
    return dispatch_next_queued_campaign(
        session_factory=session_factory,
        publisher=publisher,
        downloader=downloader,
    )

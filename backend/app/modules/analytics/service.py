import asyncio
from datetime import datetime, timedelta, timezone
import random
from typing import Any
from fastapi import HTTPException, status
from sqlalchemy import desc, select
from sqlalchemy.orm import Session, selectinload

from app.core.database import SessionLocal
from app.core.meta_rate_guard import (
    is_page_impersonation_denied_error,
    is_page_suspended_or_inaccessible_error,
    is_sync_abort_error,
)
from app.core.security import decrypt_secret
from app.modules.analytics.detach_service import (
    build_bm_resolution_maps,
    build_linked_tokens_for_page,
)
from app.modules.analytics.graph_analytics import MetaAnalyticsClient, get_analytics_client
from app.modules.analytics.models import (
    AnalyticsSettings,
    AnalyticsSyncJob,
    FbPageGroup,
    FbPageSnapshot,
    FbPageState,
    FbReel,
    FbReelSnapshot,
)
from app.modules.analytics.schemas import (
    AnalyticsPageSummaryOut,
    AnalyticsPagesListResponse,
    AnalyticsSettingsOut,
    AnalyticsSettingsUpdate,
    BulkActionResponse,
    GrowthSeriesMeta,
    PageDetailOut,
    PageEffectiveStatusOut,
    PageGroupCreate,
    PageGroupOut,
    PageGroupUpdate,
    PageGrowthResponse,
    PageLockRequest,
    ReelOut,
    SyncJobOut,
    TokenLockNoteOut,
    TopReelItemOut,
)
from app.modules.facebook.graph_client import MetaGraphError
from app.modules.facebook.models import FbPage, FbToken, FbTokenPage

CHART_COLORS = [
    "#6366f1",
    "#10b981",
    "#f59e0b",
    "#ec4899",
    "#06b6d4",
    "#a855f7",
    "#f97316",
    "#84cc16",
]


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _get_or_create_page_state(db: Session, page_id: int) -> FbPageState:
    state = db.execute(
        select(FbPageState)
        .options(selectinload(FbPageState.page_group))
        .where(FbPageState.page_id == page_id)
    ).scalar_one_or_none()
    if state is None:
        state = FbPageState(page_id=page_id)
        db.add(state)
        db.flush()
    return state


MIN_SYNC_INTERVAL_MINUTES = 60


def _normalize_sync_mode(value: str | None) -> str:
    return "full" if (value or "").strip().lower() == "full" else "fast"


def _clamp_per_token_concurrency(value: int | None) -> int:
    try:
        return max(1, min(4, int(value if value is not None else 2)))
    except (TypeError, ValueError):
        return 2


def get_or_create_settings(db: Session) -> AnalyticsSettings:
    settings = db.execute(select(AnalyticsSettings).where(AnalyticsSettings.id == 1)).scalar_one_or_none()
    if settings is None:
        settings = AnalyticsSettings(
            id=1,
            auto_sync_enabled=True,
            sync_interval_minutes=MIN_SYNC_INTERVAL_MINUTES,
            reels_limit_per_page=30,
            default_sync_mode="fast",
            sync_per_token_concurrency=2,
        )
        db.add(settings)
        db.commit()
        db.refresh(settings)
    elif settings.sync_interval_minutes < MIN_SYNC_INTERVAL_MINUTES:
        settings.sync_interval_minutes = MIN_SYNC_INTERVAL_MINUTES
        db.commit()
        db.refresh(settings)
    return settings


def _format_token_lock_note(tok: FbToken) -> TokenLockNoteOut:
    group_name = tok.group.name if tok.group else None
    prefix = f"{group_name} · {tok.name}" if group_name else tok.name
    if tok.lock_source == "user_manual":
        note = f"Do người dùng khóa Token '{prefix}'"
        if tok.lock_reason and tok.lock_reason not in ("Người dùng khóa thủ công.", "Khóa thủ công từ màn hình quản lý."):
            note = f"{note}: {tok.lock_reason}"
    else:
        reason = tok.lock_reason or tok.last_error or "Token gặp lỗi xác thực/quyền"
        note = f"Token '{prefix}' lỗi: {reason}"

    return TokenLockNoteOut(
        token_id=tok.id,
        token_name=tok.name,
        group_name=group_name,
        lock_source=tok.lock_source,
        lock_reason=tok.lock_reason,
        locked_at=_ensure_utc(tok.locked_at),
        note=note,
    )


def compute_page_effective_status(
    db: Session,
    page: FbPage,
    state: FbPageState | None,
) -> PageEffectiveStatusOut:
    now = _utcnow()

    # Auto-expire timed manual / cooldown locks
    if state is not None and state.lock_type in ("manual", "post_cooldown"):
        until = _ensure_utc(state.locked_until)
        if until is not None and until <= now:
            state.lock_type = "none"
            state.locked_at = None
            state.locked_until = None
            state.lock_reason = None
            db.flush()

    enabled_links = [link for link in (page.token_links or []) if link.is_enabled and link.token is not None]
    total_enabled = len(enabled_links)
    locked_token_notes: list[TokenLockNoteOut] = []
    active_count = 0

    for link in enabled_links:
        tok = link.token
        if tok.is_locked:
            locked_token_notes.append(_format_token_lock_note(tok))
        else:
            active_count += 1

    # 1. Explicit page-level lock (manual, post_cooldown, or post_error)
    if state is not None and state.lock_type in ("manual", "post_cooldown", "post_error"):
        until = _ensure_utc(state.locked_until)
        remaining_min = (
            max(1, int((until - now).total_seconds() // 60) + (1 if (until - now).total_seconds() % 60 > 0 else 0))
            if until is not None
            else None
        )
        if state.lock_type == "manual":
            status_val = "locked_manual"
            label_val = "Khóa thủ công"
            default_reason = "Người dùng khóa thủ công."
        elif state.lock_type == "post_error":
            status_val = "locked_post_error"
            label_val = "Khóa lỗi đăng bài"
            default_reason = "Page gặp lỗi khi đăng bài (cần kiểm tra lại để mở khóa)."
        else:
            status_val = "locked_post_cooldown"
            label_val = "Nghỉ sau đăng bài"
            default_reason = "Nghỉ giãn cách sau đăng bài."
        return PageEffectiveStatusOut(
            status=status_val,  # type: ignore[arg-type]
            label=label_val,
            can_manual_unlock=True,
            active_token_count=active_count,
            total_enabled_token_count=total_enabled,
            locked_tokens=locked_token_notes,
            lock_type=state.lock_type,
            locked_at=_ensure_utc(state.locked_at),
            locked_until=until,
            remaining_minutes=remaining_min,
            lock_reason=state.lock_reason or default_reason,
        )

    # 2. No enabled tokens at all
    if total_enabled == 0:
        return PageEffectiveStatusOut(
            status="unavailable",
            label="Chưa có Token bật",
            can_manual_unlock=False,
            active_token_count=0,
            total_enabled_token_count=0,
            locked_tokens=[],
            lock_type="none",
            lock_reason="Page chưa có Token nào đang bật bên tab Token.",
        )

    # 3. Option 2 (Flexible per shift): ALL enabled tokens locked -> full locked_by_token
    if active_count == 0:
        combined = " | ".join(item.note for item in locked_token_notes)
        earliest_lock = min((item.locked_at for item in locked_token_notes if item.locked_at), default=None)
        return PageEffectiveStatusOut(
            status="locked_by_token",
            label="Khóa do Token",
            can_manual_unlock=False,
            active_token_count=0,
            total_enabled_token_count=total_enabled,
            locked_tokens=locked_token_notes,
            lock_type="token",
            locked_at=earliest_lock,
            lock_reason=combined,
        )

    # 4. Option 2 (Flexible per shift): SOME tokens locked, SOME active -> partial_token_lock
    if locked_token_notes:
        combined = " | ".join(item.note for item in locked_token_notes)
        return PageEffectiveStatusOut(
            status="partial_token_lock",
            label=f"Cảnh báo ({active_count}/{total_enabled} Token sống)",
            can_manual_unlock=False,
            active_token_count=active_count,
            total_enabled_token_count=total_enabled,
            locked_tokens=locked_token_notes,
            lock_type="partial_token",
            lock_reason=combined,
        )

    # 5. Ready across all enabled tokens
    return PageEffectiveStatusOut(
        status="ready",
        label="Sẵn sàng",
        can_manual_unlock=False,
        active_token_count=active_count,
        total_enabled_token_count=total_enabled,
        locked_tokens=[],
        lock_type="none",
        lock_reason=None,
    )


def _serialize_page_summary(
    db: Session,
    page: FbPage,
    state: FbPageState | None,
    *,
    bm_maps: tuple[dict[str, Any], dict[str, Any]] | None = None,
) -> AnalyticsPageSummaryOut:
    eff = compute_page_effective_status(db, page, state)
    group = state.page_group if state else None
    bm_by_su_id, bm_by_page_id = bm_maps if bm_maps is not None else build_bm_resolution_maps(db)
    linked_tokens = build_linked_tokens_for_page(page, bm_by_su_id, bm_by_page_id)
    return AnalyticsPageSummaryOut(
        id=page.id,
        fb_page_id=page.fb_page_id,
        name=page.name,
        category=page.category,
        avatar_url=page.avatar_url,
        page_url=f"https://www.facebook.com/{page.fb_page_id}",
        followers_count=page.followers_count,
        fan_count=page.fan_count,
        page_group_id=group.id if group else None,
        page_group_name=group.name if group else None,
        page_group_color=group.color if group else None,
        reels_count=state.reels_count if state else 0,
        total_reel_views=state.total_reel_views if state else 0,
        total_reel_engagements=state.total_reel_engagements if state else 0,
        views_delta_24h=state.views_delta_24h if state else 0,
        viral_reels_count=state.viral_reels_count if state else 0,
        last_synced_at=_ensure_utc(state.last_synced_at) if state else None,
        last_error=state.last_error if state else None,
        effective_status=eff,
        linked_tokens=linked_tokens,
    )


def _serialize_reel(reel: FbReel) -> ReelOut:
    return ReelOut(
        id=reel.id,
        page_id=reel.page_id,
        fb_reel_id=reel.fb_reel_id,
        description=reel.description,
        permalink_url=reel.permalink_url or f"https://www.facebook.com/reel/{reel.fb_reel_id}",
        thumbnail_url=reel.thumbnail_url,
        length_seconds=reel.length_seconds,
        published_at=_ensure_utc(reel.published_at),
        views=reel.views,
        plays=reel.plays,
        replays=reel.replays,
        reach=reel.reach,
        likes=reel.likes,
        comments=reel.comments,
        shares=reel.shares,
        avg_watch_time_ms=reel.avg_watch_time_ms,
        engagement_rate=round(reel.engagement_rate, 2),
        views_delta_last=reel.views_delta_last,
        views_delta_24h=reel.views_delta_24h,
        is_viral=reel.is_viral,
        last_synced_at=_ensure_utc(reel.last_synced_at),
    )


def _load_all_pages_with_states(db: Session) -> tuple[list[FbPage], dict[int, FbPageState]]:
    pages = (
        db.execute(
            select(FbPage)
            .options(
                selectinload(FbPage.token_links)
                .selectinload(FbTokenPage.token)
                .selectinload(FbToken.group)
            )
            .order_by(FbPage.name.asc())
        )
        .scalars()
        .all()
    )
    states = (
        db.execute(select(FbPageState).options(selectinload(FbPageState.page_group)))
        .scalars()
        .all()
    )
    state_by_page = {s.page_id: s for s in states}
    return list(pages), state_by_page


# --- Page Groups CRUD ---


def list_page_groups(db: Session) -> list[PageGroupOut]:
    groups = (
        db.execute(select(FbPageGroup).order_by(FbPageGroup.sort_order.asc(), FbPageGroup.id.asc()))
        .scalars()
        .all()
    )
    pages, state_by_page = _load_all_pages_with_states(db)
    bm_maps = build_bm_resolution_maps(db)
    summaries = [_serialize_page_summary(db, p, state_by_page.get(p.id), bm_maps=bm_maps) for p in pages]
    db.commit()

    out: list[PageGroupOut] = []
    for g in groups:
        g_pages = [s for s in summaries if s.page_group_id == g.id]
        out.append(
            PageGroupOut(
                id=g.id,
                name=g.name,
                description=g.description,
                color=g.color,
                sort_order=g.sort_order,
                page_count=len(g_pages),
                ready_count=sum(
                    1
                    for s in g_pages
                    if s.effective_status.status in ("ready", "partial_token_lock")
                ),
                locked_count=sum(
                    1
                    for s in g_pages
                    if s.effective_status.status
                    in ("locked_by_token", "locked_manual", "locked_post_cooldown")
                ),
                total_reel_views=sum(s.total_reel_views for s in g_pages),
                created_at=g.created_at,
                updated_at=g.updated_at,
            )
        )
    return out


def create_page_group(db: Session, payload: PageGroupCreate) -> PageGroupOut:
    name = payload.name.strip()
    existing = db.execute(select(FbPageGroup).where(FbPageGroup.name == name)).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Nhóm Page '{name}' đã tồn tại.",
        )
    group = FbPageGroup(
        name=name,
        description=payload.description.strip() if payload.description else None,
        color=payload.color.strip() or "#10b981",
        sort_order=payload.sort_order,
    )
    db.add(group)
    db.commit()
    db.refresh(group)
    return PageGroupOut(
        id=group.id,
        name=group.name,
        description=group.description,
        color=group.color,
        sort_order=group.sort_order,
        created_at=group.created_at,
        updated_at=group.updated_at,
    )


def update_page_group(db: Session, group_id: int, payload: PageGroupUpdate) -> PageGroupOut:
    group = db.execute(select(FbPageGroup).where(FbPageGroup.id == group_id)).scalar_one_or_none()
    if group is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy Nhóm Page.")
    if payload.name is not None:
        cleaned = payload.name.strip()
        conflict = db.execute(
            select(FbPageGroup).where(FbPageGroup.name == cleaned, FbPageGroup.id != group_id)
        ).scalar_one_or_none()
        if conflict is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Nhóm Page '{cleaned}' đã tồn tại.",
            )
        group.name = cleaned
    if payload.description is not None:
        group.description = payload.description.strip() or None
    if payload.color is not None:
        group.color = payload.color.strip() or "#10b981"
    if payload.sort_order is not None:
        group.sort_order = payload.sort_order
    db.commit()
    for item in list_page_groups(db):
        if item.id == group_id:
            return item
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy Nhóm Page.")


def delete_page_group(db: Session, group_id: int) -> None:
    group = db.execute(select(FbPageGroup).where(FbPageGroup.id == group_id)).scalar_one_or_none()
    if group is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy Nhóm Page.")
    states = db.execute(select(FbPageState).where(FbPageState.page_group_id == group_id)).scalars().all()
    for st in states:
        st.page_group_id = None
    db.delete(group)
    db.commit()


def assign_pages_group(
    db: Session, page_ids: list[int], page_group_id: int | None
) -> BulkActionResponse:
    if page_group_id is not None:
        group = db.execute(
            select(FbPageGroup).where(FbPageGroup.id == page_group_id)
        ).scalar_one_or_none()
        if group is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Nhóm Page đích không tồn tại."
            )

    pages = db.execute(select(FbPage).where(FbPage.id.in_(page_ids))).scalars().all()
    for page in pages:
        state = _get_or_create_page_state(db, page.id)
        state.page_group_id = page_group_id
    db.commit()
    return BulkActionResponse(
        affected_count=len(pages),
        message=f"Đã cập nhật nhóm cho {len(pages)} Fanpage.",
    )


# --- Page List, Detail, Locking & Growth ---


def list_analytics_pages(
    db: Session,
    *,
    page_group_id: int | None = None,
    ungrouped_only: bool = False,
    status_filter: str | None = None,
    search: str | None = None,
) -> AnalyticsPagesListResponse:
    pages, state_by_page = _load_all_pages_with_states(db)
    bm_maps = build_bm_resolution_maps(db)
    all_summaries = [_serialize_page_summary(db, p, state_by_page.get(p.id), bm_maps=bm_maps) for p in pages]
    db.commit()

    ready_count = sum(1 for s in all_summaries if s.effective_status.status == "ready")
    partial_count = sum(1 for s in all_summaries if s.effective_status.status == "partial_token_lock")
    tok_locked_count = sum(1 for s in all_summaries if s.effective_status.status == "locked_by_token")
    manual_locked_count = sum(1 for s in all_summaries if s.effective_status.status == "locked_manual")
    cooldown_count = sum(1 for s in all_summaries if s.effective_status.status == "locked_post_cooldown")
    post_error_count = sum(1 for s in all_summaries if s.effective_status.status == "locked_post_error")
    total_views = sum(s.total_reel_views for s in all_summaries)
    total_viral = sum(s.viral_reels_count for s in all_summaries)

    filtered = all_summaries
    if ungrouped_only:
        filtered = [s for s in filtered if s.page_group_id is None]
    elif page_group_id is not None:
        filtered = [s for s in filtered if s.page_group_id == page_group_id]

    if status_filter == "all_locked":
        filtered = [
            s
            for s in filtered
            if s.effective_status.status
            in (
                "locked_by_token",
                "locked_manual",
                "locked_post_cooldown",
                "locked_post_error",
                "partial_token_lock",
            )
        ]
    elif status_filter and status_filter != "all":
        filtered = [s for s in filtered if s.effective_status.status == status_filter]

    if search:
        q = search.strip().lower()
        filtered = [
            s
            for s in filtered
            if q in s.name.lower()
            or q in s.fb_page_id.lower()
            or (s.category and q in s.category.lower())
            or (s.page_group_name and q in s.page_group_name.lower())
        ]

    return AnalyticsPagesListResponse(
        total_pages=len(all_summaries),
        ready_count=ready_count,
        partial_token_lock_count=partial_count,
        locked_by_token_count=tok_locked_count,
        locked_manual_count=manual_locked_count,
        locked_cooldown_count=cooldown_count,
        locked_post_error_count=post_error_count,
        total_reel_views=total_views,
        total_viral_reels=total_viral,
        pages=filtered,
    )


def get_page_detail(db: Session, page_id: int) -> PageDetailOut:
    page = db.execute(
        select(FbPage)
        .options(
            selectinload(FbPage.token_links)
            .selectinload(FbTokenPage.token)
            .selectinload(FbToken.group)
        )
        .where(FbPage.id == page_id)
    ).scalar_one_or_none()
    if page is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy Fanpage.")

    state = db.execute(
        select(FbPageState).options(selectinload(FbPageState.page_group)).where(FbPageState.page_id == page_id)
    ).scalar_one_or_none()
    summary = _serialize_page_summary(db, page, state)
    db.commit()

    reels = (
        db.execute(
            select(FbReel)
            .where(FbReel.page_id == page_id)
            .order_by(desc(FbReel.published_at), desc(FbReel.views))
        )
        .scalars()
        .all()
    )
    serialized = [_serialize_reel(r) for r in reels]
    top_reels = sorted(serialized, key=lambda r: (r.views, r.views_delta_24h), reverse=True)[:5]

    return PageDetailOut(page=summary, top_reels=top_reels, reels=serialized)


def lock_page_manual(
    db: Session, page_id: int, payload: PageLockRequest
) -> AnalyticsPageSummaryOut:
    page = db.execute(
        select(FbPage)
        .options(
            selectinload(FbPage.token_links)
            .selectinload(FbTokenPage.token)
            .selectinload(FbToken.group)
        )
        .where(FbPage.id == page_id)
    ).scalar_one_or_none()
    if page is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy Fanpage.")

    state = _get_or_create_page_state(db, page_id)
    now = _utcnow()
    state.lock_type = "manual"
    state.locked_at = now
    state.locked_until = (
        now + timedelta(hours=payload.duration_hours) if payload.duration_hours else None
    )
    state.lock_reason = (payload.reason or "").strip() or (
        f"Người dùng khóa thủ công ({payload.duration_hours:g} giờ)."
        if payload.duration_hours
        else "Người dùng khóa thủ công (vô thời hạn)."
    )
    db.commit()
    db.refresh(state)
    return _serialize_page_summary(db, page, state)


def apply_post_cooldown_lock(
    db: Session, page_id: int, duration_hours: float, reason: str | None = None
) -> AnalyticsPageSummaryOut:
    page = db.execute(
        select(FbPage)
        .options(
            selectinload(FbPage.token_links)
            .selectinload(FbTokenPage.token)
            .selectinload(FbToken.group)
        )
        .where(FbPage.id == page_id)
    ).scalar_one_or_none()
    if page is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy Fanpage.")

    state = _get_or_create_page_state(db, page_id)
    now = _utcnow()
    state.lock_type = "post_cooldown"
    state.locked_at = now
    state.locked_until = now + timedelta(hours=duration_hours)
    state.lock_reason = (reason or "").strip() or f"Nghỉ giãn cách sau khi đăng bài ({duration_hours:g} giờ)."
    db.commit()
    db.refresh(state)
    return _serialize_page_summary(db, page, state)


def apply_post_error_lock(
    db: Session, page_id: int, reason: str
) -> AnalyticsPageSummaryOut:
    page = db.execute(
        select(FbPage)
        .options(
            selectinload(FbPage.token_links)
            .selectinload(FbTokenPage.token)
            .selectinload(FbToken.group)
        )
        .where(FbPage.id == page_id)
    ).scalar_one_or_none()
    if page is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy Fanpage.")

    state = _get_or_create_page_state(db, page_id)
    state.lock_type = "post_error"
    state.locked_at = _utcnow()
    state.locked_until = None
    state.lock_reason = (reason or "").strip() or "Lỗi đăng bài từ phía Fanpage."
    db.commit()
    db.refresh(state)
    return _serialize_page_summary(db, page, state)


async def verify_and_unlock_page(
    db: Session,
    page_id: int,
    graph_client: Any,
) -> Any:
    """Test posting capability (unpublished test post + immediate delete) and unlock the Page if healthy."""
    from app.modules.analytics.schemas import PageVerifyUnlockResponse
    from app.modules.facebook.graph_client import MetaGraphError

    page = db.execute(
        select(FbPage)
        .options(
            selectinload(FbPage.token_links)
            .selectinload(FbTokenPage.token)
            .selectinload(FbToken.group)
        )
        .where(FbPage.id == page_id)
    ).scalar_one_or_none()
    if page is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy Fanpage.")

    candidates = _pick_candidate_page_tokens(page)
    if not candidates:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Page chưa có Token nào đang hoạt động (hoặc tất cả Token đã bị khóa). Hãy kiểm tra bên tab Token trước.",
        )

    _link, page_token = candidates[0]
    state = _get_or_create_page_state(db, page_id)
    try:
        post_id = await graph_client.publish_test_post(
            page_token,
            page.fb_page_id,
            "[AutoReel Studio] Kiểm tra mở khóa Page",
            published=False,
        )
        try:
            await graph_client.delete_post(page_token, post_id)
        except Exception:
            pass
    except MetaGraphError as exc:
        err_text = exc.format_short()
        state.lock_type = "post_error"
        state.locked_at = _utcnow()
        state.locked_until = None
        state.lock_reason = f"Kiểm tra lại vẫn lỗi: {err_text}"
        db.commit()
        db.refresh(state)
        return PageVerifyUnlockResponse(
            page=_serialize_page_summary(db, page, state),
            verified=False,
            unlocked=False,
            message=f"Page '{page.name}' vẫn chưa đăng được: {err_text}",
            error=err_text,
        )

    state.lock_type = "none"
    state.locked_at = None
    state.locked_until = None
    state.lock_reason = None
    db.commit()
    db.refresh(state)
    return PageVerifyUnlockResponse(
        page=_serialize_page_summary(db, page, state),
        verified=True,
        unlocked=True,
        message=f"Kiểm tra thành công! Đã mở khóa Fanpage '{page.name}'.",
    )


def unlock_page(db: Session, page_id: int) -> AnalyticsPageSummaryOut:
    page = db.execute(
        select(FbPage)
        .options(
            selectinload(FbPage.token_links)
            .selectinload(FbTokenPage.token)
            .selectinload(FbToken.group)
        )
        .where(FbPage.id == page_id)
    ).scalar_one_or_none()
    if page is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy Fanpage.")

    state = _get_or_create_page_state(db, page_id)
    eff = compute_page_effective_status(db, page, state)

    if eff.status == "locked_by_token":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Page đang bị khóa do toàn bộ Token quản lý đều bị khóa. Hãy mở khóa Token bên tab Token để Page tự động mở.",
        )

    if state.lock_type in ("manual", "post_cooldown", "post_error"):
        state.lock_type = "none"
        state.locked_at = None
        state.locked_until = None
        state.lock_reason = None
        db.commit()
        db.refresh(state)

    return _serialize_page_summary(db, page, state)


def bulk_lock_pages(
    db: Session, page_ids: list[int], duration_hours: float | None, reason: str | None
) -> BulkActionResponse:
    pages = db.execute(select(FbPage).where(FbPage.id.in_(page_ids))).scalars().all()
    now = _utcnow()
    until = now + timedelta(hours=duration_hours) if duration_hours else None
    text_reason = (reason or "").strip() or (
        f"Khóa hàng loạt ({duration_hours:g} giờ)." if duration_hours else "Khóa hàng loạt (vô thời hạn)."
    )
    for p in pages:
        state = _get_or_create_page_state(db, p.id)
        state.lock_type = "manual"
        state.locked_at = now
        state.locked_until = until
        state.lock_reason = text_reason
    db.commit()
    return BulkActionResponse(
        affected_count=len(pages),
        message=f"Đã khóa thủ công {len(pages)} Fanpage.",
    )


def bulk_unlock_pages(db: Session, page_ids: list[int]) -> BulkActionResponse:
    pages = (
        db.execute(
            select(FbPage)
            .options(
                selectinload(FbPage.token_links)
                .selectinload(FbTokenPage.token)
                .selectinload(FbToken.group)
            )
            .where(FbPage.id.in_(page_ids))
        )
        .scalars()
        .all()
    )
    unlocked = 0
    skipped = 0
    for p in pages:
        state = _get_or_create_page_state(db, p.id)
        eff = compute_page_effective_status(db, p, state)
        if state.lock_type in ("manual", "post_cooldown", "post_error"):
            state.lock_type = "none"
            state.locked_at = None
            state.locked_until = None
            state.lock_reason = None
            unlocked += 1
        elif eff.status in ("locked_by_token", "partial_token_lock"):
            skipped += 1
    db.commit()
    msg = f"Đã mở khóa {unlocked} Fanpage."
    if skipped > 0:
        msg += f" Bỏ qua {skipped} Fanpage đang bị khóa do Token (cần mở bên tab Token)."
    return BulkActionResponse(affected_count=unlocked, skipped_count=skipped, message=msg)


# --- Growth Chart & Top Reels ---


def get_page_growth(
    db: Session,
    page_id: int,
    *,
    reel_ids: list[int] | None = None,
    mode: str = "cumulative",
    time_range: str = "7d",
) -> PageGrowthResponse:
    page = db.execute(select(FbPage).where(FbPage.id == page_id)).scalar_one_or_none()
    if page is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy Fanpage.")

    if reel_ids:
        selected_reels = (
            db.execute(
                select(FbReel)
                .where(FbReel.page_id == page_id, FbReel.id.in_(reel_ids[:8]))
                .order_by(desc(FbReel.views))
            )
            .scalars()
            .all()
        )
    else:
        selected_reels = (
            db.execute(
                select(FbReel)
                .where(FbReel.page_id == page_id)
                .order_by(desc(FbReel.views), desc(FbReel.views_delta_24h))
                .limit(5)
            )
            .scalars()
            .all()
        )

    if not selected_reels:
        return PageGrowthResponse(
            page_id=page_id,
            mode="delta" if mode == "delta" else "cumulative",
            range=time_range if time_range in ("24h", "7d", "30d", "all") else "7d",  # type: ignore[arg-type]
            snapshot_count=0,
            series=[],
            points=[],
        )

    now = _utcnow()
    cutoff: datetime | None = None
    if time_range == "24h":
        cutoff = now - timedelta(hours=24)
    elif time_range == "7d":
        cutoff = now - timedelta(days=7)
    elif time_range == "30d":
        cutoff = now - timedelta(days=30)

    reel_id_list = [r.id for r in selected_reels]
    snap_stmt = (
        select(FbReelSnapshot)
        .where(FbReelSnapshot.reel_id.in_(reel_id_list))
        .order_by(FbReelSnapshot.captured_at.asc(), FbReelSnapshot.id.asc())
    )
    if cutoff is not None:
        snap_stmt = snap_stmt.where(FbReelSnapshot.captured_at >= cutoff)
    snapshots = db.execute(snap_stmt).scalars().all()

    series: list[GrowthSeriesMeta] = []
    for idx, reel in enumerate(selected_reels):
        raw_title = (reel.description or f"Reel {reel.fb_reel_id[-6:]}").strip()
        short_label = raw_title if len(raw_title) <= 34 else raw_title[:31] + "..."
        series.append(
            GrowthSeriesMeta(
                data_key=f"r_{reel.id}",
                reel_id=reel.id,
                fb_reel_id=reel.fb_reel_id,
                label=short_label,
                color=CHART_COLORS[idx % len(CHART_COLORS)],
                total_views=reel.views,
                views_delta_24h=reel.views_delta_24h,
                is_viral=reel.is_viral,
            )
        )

    # Group snapshots by second-level timestamp bucket (all reels synced in one run share same captured_at)
    buckets: dict[str, dict[int, int]] = {}
    bucket_dt: dict[str, datetime] = {}
    for snap in snapshots:
        dt = _ensure_utc(snap.captured_at) or now
        key = dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        buckets.setdefault(key, {})[snap.reel_id] = snap.views
        bucket_dt[key] = dt

    sorted_keys = sorted(buckets.keys())
    points: list[dict[str, Any]] = []
    prev_views: dict[int, int] = {}

    for key in sorted_keys:
        dt = bucket_dt[key]
        row: dict[str, Any] = {
            "timestamp": key,
            "label": dt.strftime("%H:%M %d/%m"),
        }
        reel_map = buckets[key]
        for reel in selected_reels:
            data_key = f"r_{reel.id}"
            if reel.id in reel_map:
                cur_val = reel_map[reel.id]
                if mode == "delta":
                    delta_val = max(0, cur_val - prev_views[reel.id]) if reel.id in prev_views else 0
                    row[data_key] = delta_val
                else:
                    row[data_key] = cur_val
                prev_views[reel.id] = cur_val
        points.append(row)

    return PageGrowthResponse(
        page_id=page_id,
        mode="delta" if mode == "delta" else "cumulative",
        range=time_range if time_range in ("24h", "7d", "30d", "all") else "7d",  # type: ignore[arg-type]
        snapshot_count=len(sorted_keys),
        series=series,
        points=points,
    )


def list_top_reels(
    db: Session,
    *,
    page_group_id: int | None = None,
    period: str = "all",
    sort_by: str = "views",
    viral_only: bool = False,
    limit: int = 30,
) -> list[TopReelItemOut]:
    pages, state_by_page = _load_all_pages_with_states(db)
    page_by_id = {p.id: p for p in pages}

    allowed_page_ids: set[int] | None = None
    if page_group_id is not None:
        allowed_page_ids = {
            pid for pid, st in state_by_page.items() if st.page_group_id == page_group_id
        }
        if not allowed_page_ids:
            return []

    stmt = select(FbReel)
    if allowed_page_ids is not None:
        stmt = stmt.where(FbReel.page_id.in_(allowed_page_ids))
    if viral_only:
        stmt = stmt.where(FbReel.is_viral.is_(True))

    now = _utcnow()
    if period == "24h":
        stmt = stmt.where(FbReel.published_at >= now - timedelta(hours=24))
    elif period == "7d":
        stmt = stmt.where(FbReel.published_at >= now - timedelta(days=7))
    elif period == "30d":
        stmt = stmt.where(FbReel.published_at >= now - timedelta(days=30))

    if sort_by == "delta_24h":
        stmt = stmt.order_by(desc(FbReel.views_delta_24h), desc(FbReel.views))
    elif sort_by == "engagement":
        stmt = stmt.order_by(desc(FbReel.engagement_rate), desc(FbReel.views))
    elif sort_by == "watch_time":
        stmt = stmt.order_by(desc(FbReel.avg_watch_time_ms), desc(FbReel.views))
    else:
        stmt = stmt.order_by(desc(FbReel.views), desc(FbReel.views_delta_24h))

    reels = db.execute(stmt.limit(limit)).scalars().all()
    results: list[TopReelItemOut] = []
    for reel in reels:
        page = page_by_id.get(reel.page_id)
        if page is None:
            continue
        state = state_by_page.get(page.id)
        group = state.page_group if state else None
        base = _serialize_reel(reel)
        results.append(
            TopReelItemOut(
                **base.model_dump(),
                page_name=page.name,
                page_fb_id=page.fb_page_id,
                page_avatar_url=page.avatar_url,
                page_group_name=group.name if group else None,
                page_group_color=group.color if group else None,
            )
        )
    return results


# --- Sync Engine (Background & Inline) ---

_active_sync_tasks: dict[int, asyncio.Task] = {}
SYNC_PAGE_CONCURRENCY = 2
SYNC_MAX_GLOBAL_CONCURRENCY = 16
REEL_INSIGHTS_CONCURRENCY = 2
SYNC_REQUEST_DELAY_MIN = 0.45
SYNC_REQUEST_DELAY_MAX = 0.90
FAST_SYNC_REQUEST_DELAY_MIN = 0.15
FAST_SYNC_REQUEST_DELAY_MAX = 0.35
STALE_ORPHAN_GRACE_SECONDS = 15


def register_sync_task(job_id: int, task: asyncio.Task) -> None:
    _active_sync_tasks[job_id] = task

    def _cleanup(_t: asyncio.Task) -> None:
        if _active_sync_tasks.get(job_id) is _t:
            _active_sync_tasks.pop(job_id, None)

    task.add_done_callback(_cleanup)


def recover_orphaned_sync_jobs(db: Session, *, force_all: bool = False) -> int:
    """Mark leftover pending/running sync jobs (e.g. after server reload/crash) as failed."""
    rows = (
        db.execute(
            select(AnalyticsSyncJob).where(
                AnalyticsSyncJob.status.in_(("pending", "running"))
            )
        )
        .scalars()
        .all()
    )
    if not rows:
        return 0
    now = _utcnow()
    recovered = 0
    for job in rows:
        task = _active_sync_tasks.get(job.id)
        if not force_all and task is not None and not task.done():
            continue
        if not force_all:
            ref_dt = _ensure_utc(job.started_at) or _ensure_utc(job.created_at) or now
            if (now - ref_dt).total_seconds() < STALE_ORPHAN_GRACE_SECONDS:
                continue
        job.status = "failed"
        job.current_page_name = None
        job.finished_at = now
        job.error_summary = (
            "Tiến trình đồng bộ bị gián đoạn (Backend khởi động lại). Bạn có thể bấm Làm mới lại."
        )
        recovered += 1
    if recovered:
        db.commit()
    return recovered


def cancel_sync_job(db: Session, job_id: int) -> SyncJobOut:
    job = db.execute(select(AnalyticsSyncJob).where(AnalyticsSyncJob.id == job_id)).scalar_one_or_none()
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy tiến trình đồng bộ.",
        )
    task = _active_sync_tasks.pop(job_id, None)
    if task is not None and not task.done():
        task.cancel()
    if job.status in ("pending", "running"):
        job.status = "failed"
        job.current_page_name = None
        job.finished_at = _utcnow()
        job.error_summary = "Đã hủy đồng bộ theo yêu cầu người dùng."
        db.commit()
        db.refresh(job)
    return _serialize_sync_job(job)


def _pick_candidate_page_tokens(page: FbPage) -> list[tuple[FbTokenPage, str]]:
    enabled = [
        link
        for link in (page.token_links or [])
        if link.is_enabled and link.token is not None and not link.token.is_locked
    ]
    # Prefer tokens that already passed insights verification
    enabled.sort(
        key=lambda l: (
            0 if l.token.insights_check_status == "passed" else 1,
            l.token.id,
        )
    )
    return [(link, decrypt_secret(link.encrypted_page_access_token)) for link in enabled]


def _recompute_viral_flags(reels: list[FbReel]) -> int:
    positive_deltas = [max(r.views_delta_24h, r.views_delta_last) for r in reels if max(r.views_delta_24h, r.views_delta_last) > 0]
    avg_delta = (sum(positive_deltas) / len(positive_deltas)) if positive_deltas else 0.0

    viral_count = 0
    for r in reels:
        delta = max(r.views_delta_24h, r.views_delta_last)
        base_views = max(1, r.views - delta)
        pct_growth = delta / base_views if delta > 0 else 0.0
        is_viral = (delta >= 300 and delta >= avg_delta * 2.0) or (
            delta >= 100 and pct_growth >= 0.20
        )
        r.is_viral = bool(is_viral)
        if r.is_viral:
            viral_count += 1
    return viral_count


async def _fetch_remote_page_bundle(
    fb_page_id: str,
    page_tokens: list[tuple[int, str]] | list[str],
    analytics_client: MetaAnalyticsClient,
    reels_limit: int,
    *,
    sync_mode: str = "fast",
    include_avatar: bool = False,
    aborted_token_ids: set[int] | None = None,
    skip_delays: bool = False,
) -> tuple[bool, Any, list[Any], str | None, bool]:
    """Fetch page stats + reels (+ paced insights fallback) with zero DB lock held.

    Uses single combined Graph API call (`fetch_page_bundle_combined`) when supported by the client,
    cutting Meta API round-trips in half and isolating rate-limit aborts per token.
    """
    normalized_tokens: list[tuple[int | None, str]] = []
    for entry in page_tokens:
        if isinstance(entry, tuple):
            normalized_tokens.append((int(entry[0]), str(entry[1])))
        else:
            normalized_tokens.append((None, str(entry)))

    if not normalized_tokens:
        return False, None, [], "SKIPPED_NO_ACTIVE_TOKEN", False

    mode = _normalize_sync_mode(sync_mode)
    d_min = FAST_SYNC_REQUEST_DELAY_MIN if mode == "fast" else SYNC_REQUEST_DELAY_MIN
    d_max = FAST_SYNC_REQUEST_DELAY_MAX if mode == "fast" else SYNC_REQUEST_DELAY_MAX
    combined_fn = getattr(analytics_client, "fetch_page_bundle_combined", None)
    use_combined = callable(combined_fn)

    last_exc: Exception | None = None
    saw_abort_error = False
    tried_any = False

    for tok_id, page_token in normalized_tokens:
        if tok_id is not None and aborted_token_ids is not None and tok_id in aborted_token_ids:
            continue
        tried_any = True
        try:
            if use_combined:
                stats, remote_reels = await combined_fn(
                    page_token,
                    fb_page_id,
                    limit=reels_limit,
                    sync_mode=mode,
                    include_avatar=include_avatar,
                )
            else:
                stats = await analytics_client.fetch_page_basic_stats(page_token, fb_page_id)
                if not skip_delays:
                    await asyncio.sleep(random.uniform(d_min, d_max))
                remote_reels = await analytics_client.fetch_page_reels(
                    page_token, fb_page_id, limit=reels_limit
                )

            # Only call per-reel /video_insights for reels where nested insights were unavailable
            missing_insights = [r for r in remote_reels if not getattr(r, "insights_loaded", False)]
            if missing_insights:
                sem = asyncio.Semaphore(REEL_INSIGHTS_CONCURRENCY)

                async def _enrich(idx: int, r_item: Any) -> None:
                    async with sem:
                        if idx > 0 and not skip_delays:
                            await asyncio.sleep(random.uniform(d_min, d_max))
                        try:
                            if use_combined:
                                ins = await analytics_client.fetch_reel_insights(
                                    page_token, r_item.fb_reel_id, sync_mode=mode
                                )
                            else:
                                ins = await analytics_client.fetch_reel_insights(
                                    page_token, r_item.fb_reel_id
                                )
                            r_item.views = max(r_item.views, ins["views"])
                            r_item.plays = max(r_item.plays, ins["plays"])
                            r_item.replays = max(r_item.replays, ins["replays"])
                            r_item.reach = max(r_item.reach, ins["reach"])
                            r_item.avg_watch_time_ms = max(
                                r_item.avg_watch_time_ms, ins["avg_watch_time_ms"]
                            )
                            r_item.shares = max(r_item.shares, ins["shares"])
                            r_item.likes = max(r_item.likes, ins["likes"])
                            r_item.comments = max(r_item.comments, ins["comments"])
                        except MetaGraphError as ins_exc:
                            if is_sync_abort_error(ins_exc):
                                raise

                await asyncio.gather(*[_enrich(i, r) for i, r in enumerate(missing_insights)])

            return True, stats, remote_reels, None, False
        except MetaGraphError as exc:
            last_exc = exc
            if is_page_suspended_or_inaccessible_error(exc):
                # Page itself is suspended/inaccessible -> do NOT burn backup tokens or abort other pages!
                code_str = str(exc.code) if exc.code is not None else ""
                sub_str = str(exc.subcode) if exc.subcode is not None else ""
                tid_str = str(tok_id) if tok_id is not None else ""
                return (
                    False,
                    None,
                    [],
                    f"PAGE_SUSPENDED::{tid_str}::{code_str}::{sub_str}::{exc.format_short()}",
                    False,
                )
            if is_page_impersonation_denied_error(exc):
                # Token lost role on this single Page -> try next backup token without aborting token globally
                continue
            if is_sync_abort_error(exc):
                saw_abort_error = True
                if tok_id is not None and aborted_token_ids is not None:
                    aborted_token_ids.add(tok_id)
                # Try next backup token for this Page if available; only abort if none left
                continue
            continue

    if not tried_any:
        return False, None, [], "Tất cả Token quản lý Page này đang bị tạm dừng do giới hạn tốc độ Meta.", True
    err_text = last_exc.format_short() if isinstance(last_exc, MetaGraphError) else str(last_exc)
    return False, None, [], err_text, saw_abort_error


def _persist_page_sync_success(
    db: Session,
    page: FbPage,
    stats: Any,
    remote_reels: list[Any],
    now: datetime,
    *,
    sync_mode: str = "full",
) -> None:
    mode = _normalize_sync_mode(sync_mode)
    is_full = mode == "full"

    state = _get_or_create_page_state(db, page.id)
    page.name = stats.name
    if stats.category is not None or is_full:
        page.category = stats.category
    if stats.avatar_url is not None or is_full:
        page.avatar_url = stats.avatar_url
    page.followers_count = stats.followers_count
    page.fan_count = stats.fan_count

    existing_reels = {
        r.fb_reel_id: r
        for r in db.execute(select(FbReel).where(FbReel.page_id == page.id)).scalars().all()
    }

    cutoff_24h = now - timedelta(hours=24)

    for item in remote_reels:
        reel = existing_reels.get(item.fb_reel_id)
        prev_views = reel.views if reel is not None else None
        if reel is None:
            reel = FbReel(page_id=page.id, fb_reel_id=item.fb_reel_id)
            db.add(reel)
            db.flush()

        reel.description = item.description
        reel.permalink_url = item.permalink_url
        if item.thumbnail_url is not None or is_full:
            reel.thumbnail_url = item.thumbnail_url
        if item.length_seconds is not None or is_full:
            reel.length_seconds = item.length_seconds
        reel.published_at = item.published_at
        reel.views = item.views
        reel.plays = item.plays
        if is_full:
            reel.replays = item.replays
            reel.reach = item.reach
            reel.avg_watch_time_ms = item.avg_watch_time_ms
        reel.likes = item.likes
        reel.comments = item.comments
        reel.shares = item.shares

        total_eng = item.likes + item.comments + item.shares
        denom = max(reel.reach, item.views)
        reel.engagement_rate = (total_eng / denom * 100.0) if denom > 0 else 0.0
        reel.views_delta_last = max(0, item.views - prev_views) if prev_views is not None else 0
        reel.last_synced_at = now

        if is_full:
            oldest_24h = (
                db.execute(
                    select(FbReelSnapshot)
                    .where(
                        FbReelSnapshot.reel_id == reel.id,
                        FbReelSnapshot.captured_at >= cutoff_24h,
                    )
                    .order_by(FbReelSnapshot.captured_at.asc())
                    .limit(1)
                )
                .scalars()
                .first()
            )
            if oldest_24h is not None:
                reel.views_delta_24h = max(0, item.views - oldest_24h.views)
            else:
                reel.views_delta_24h = reel.views_delta_last

            db.add(
                FbReelSnapshot(
                    reel_id=reel.id,
                    captured_at=now,
                    views=reel.views,
                    plays=reel.plays,
                    reach=reel.reach,
                    likes=reel.likes,
                    comments=reel.comments,
                    shares=reel.shares,
                    avg_watch_time_ms=reel.avg_watch_time_ms,
                )
            )

    all_page_reels = (
        db.execute(select(FbReel).where(FbReel.page_id == page.id)).scalars().all()
    )
    if is_full:
        viral_count = _recompute_viral_flags(list(all_page_reels))
        state.views_delta_24h = sum(r.views_delta_24h for r in all_page_reels)
        state.viral_reels_count = viral_count

    state.reels_count = len(all_page_reels)
    state.total_reel_views = sum(r.views for r in all_page_reels)
    state.total_reel_engagements = sum(r.likes + r.comments + r.shares for r in all_page_reels)
    state.last_synced_at = now
    state.last_error = None

    if is_full:
        db.add(
            FbPageSnapshot(
                page_id=page.id,
                captured_at=now,
                followers_count=page.followers_count,
                fan_count=page.fan_count,
                reels_count=state.reels_count,
                total_reel_views=state.total_reel_views,
                total_reel_engagements=state.total_reel_engagements,
            )
        )
    db.commit()


async def sync_single_page(
    db: Session,
    page: FbPage,
    analytics_client: MetaAnalyticsClient,
    reels_limit: int,
) -> tuple[bool, str | None]:
    candidates = _pick_candidate_page_tokens(page)
    page_tokens = [tok for _link, tok in candidates]
    ok, stats, remote_reels, err, _fatal = await _fetch_remote_page_bundle(
        page.fb_page_id, page_tokens, analytics_client, reels_limit
    )
    if ok and stats is not None:
        _persist_page_sync_success(db, page, stats, remote_reels, _utcnow())
        return True, None
    if err == "SKIPPED_NO_ACTIVE_TOKEN":
        return False, "SKIPPED_NO_ACTIVE_TOKEN"
    state = _get_or_create_page_state(db, page.id)
    state.last_error = err
    db.commit()
    return False, err


def _serialize_sync_job(job: AnalyticsSyncJob) -> SyncJobOut:
    return SyncJobOut(
        id=job.id,
        trigger_type=job.trigger_type,
        scope_label=job.scope_label,
        sync_mode=_normalize_sync_mode(getattr(job, "sync_mode", None)),
        status=job.status,
        total_pages=job.total_pages,
        processed_pages=job.processed_pages,
        succeeded_pages=job.succeeded_pages,
        failed_pages=job.failed_pages,
        skipped_pages=job.skipped_pages,
        current_page_name=job.current_page_name,
        error_summary=job.error_summary,
        started_at=_ensure_utc(job.started_at),
        finished_at=_ensure_utc(job.finished_at),
        created_at=_ensure_utc(job.created_at) or _utcnow(),
    )


async def run_sync_job_by_id(
    job_id: int,
    target_page_ids: list[int],
    analytics_client: MetaAnalyticsClient,
    session_factory=SessionLocal,
    *,
    skip_delays: bool = False,
) -> None:
    try:
        with session_factory() as db:
            job = db.execute(select(AnalyticsSyncJob).where(AnalyticsSyncJob.id == job_id)).scalar_one_or_none()
            if job is None:
                return
            settings = get_or_create_settings(db)
            reels_limit = settings.reels_limit_per_page
            sync_mode = _normalize_sync_mode(
                getattr(job, "sync_mode", None) or getattr(settings, "default_sync_mode", None)
            )
            per_token_conc = _clamp_per_token_concurrency(
                getattr(settings, "sync_per_token_concurrency", 2)
            )
            job.sync_mode = sync_mode
            job.status = "running"
            job.started_at = _utcnow()
            job.total_pages = len(target_page_ids)
            db.commit()

            # Snapshot page metadata + candidate tokens upfront so workers never hold DB open across network I/O
            pages = (
                db.execute(
                    select(FbPage)
                    .options(
                        selectinload(FbPage.token_links)
                        .selectinload(FbTokenPage.token)
                        .selectinload(FbToken.group)
                    )
                    .where(FbPage.id.in_(target_page_ids))
                )
                .scalars()
                .all()
            )
            page_map = {p.id: p for p in pages}

            # Balance pages evenly across active tokens (Round-Robin primary token selection)
            token_assigned_counts: dict[int, int] = {}
            work_specs: list[tuple[int, str | None, str | None, bool, int | None, list[tuple[int, str]]]] = []
            all_distinct_token_ids: set[int] = set()
            for pid in target_page_ids:
                p = page_map.get(pid)
                if p is None:
                    work_specs.append((pid, None, None, False, None, []))
                    continue
                cand_pairs = [
                    (lnk.token.id, tok)
                    for lnk, tok in _pick_candidate_page_tokens(p)
                    if lnk.token is not None and tok
                ]
                if not cand_pairs:
                    work_specs.append((pid, p.fb_page_id, p.name, not bool(p.avatar_url), None, []))
                    continue
                for tid, _ in cand_pairs:
                    all_distinct_token_ids.add(tid)
                # Put the least-assigned token first so multi-token pages distribute load across pools
                cand_pairs.sort(key=lambda pair: (token_assigned_counts.get(pair[0], 0), pair[0]))
                primary_tid = cand_pairs[0][0]
                token_assigned_counts[primary_tid] = token_assigned_counts.get(primary_tid, 0) + 1
                work_specs.append(
                    (pid, p.fb_page_id, p.name, not bool(p.avatar_url), primary_tid, cand_pairs)
                )

        # Independent semaphore per token (2-3 concurrent per token, capped globally at 16)
        global_cap = min(
            SYNC_MAX_GLOBAL_CONCURRENCY,
            max(SYNC_PAGE_CONCURRENCY, len(all_distinct_token_ids) * per_token_conc),
        )
        global_sem = asyncio.Semaphore(global_cap)
        token_sems: dict[int, asyncio.Semaphore] = {
            tid: asyncio.Semaphore(per_token_conc) for tid in all_distinct_token_ids
        }
        token_worker_counters: dict[int, int] = {}
        d_min = FAST_SYNC_REQUEST_DELAY_MIN if sync_mode == "fast" else SYNC_REQUEST_DELAY_MIN
        d_max = FAST_SYNC_REQUEST_DELAY_MAX if sync_mode == "fast" else SYNC_REQUEST_DELAY_MAX

        db_write_lock = asyncio.Lock()
        abort_event = asyncio.Event()
        aborted_token_ids: set[int] = set()
        abort_reasons: list[str] = []
        errors: list[str] = []

        from app.modules.autopost.models import AutoPostSettings
        from app.modules.facebook import service as facebook_service

        with session_factory() as db:
            ap_set = db.get(AutoPostSettings, 1)
            auto_delete_suspended = (
                bool(getattr(ap_set, "auto_delete_suspended_pages", True))
                if ap_set is not None
                else True
            )

        async def _sync_one_worker(
            pid: int,
            fb_page_id: str | None,
            page_name: str | None,
            need_avatar: bool,
            primary_tid: int | None,
            page_tokens: list[tuple[int, str]],
        ) -> None:
            tok_sem = token_sems.get(primary_tid) if primary_tid is not None else None

            async def _execute_body() -> None:
                if abort_event.is_set():
                    async with db_write_lock:
                        with session_factory() as db:
                            job_row = db.execute(
                                select(AnalyticsSyncJob).where(AnalyticsSyncJob.id == job_id)
                            ).scalar_one_or_none()
                            if job_row is None or job_row.status != "running":
                                return
                            job_row.processed_pages += 1
                            job_row.skipped_pages += 1
                            db.commit()
                    return

                if primary_tid is not None:
                    seen_for_tok = token_worker_counters.get(primary_tid, 0)
                    token_worker_counters[primary_tid] = seen_for_tok + 1
                    if seen_for_tok > 0 and not skip_delays:
                        await asyncio.sleep(random.uniform(d_min, d_max))
                        if abort_event.is_set():
                            async with db_write_lock:
                                with session_factory() as db:
                                    job_row = db.execute(
                                        select(AnalyticsSyncJob).where(AnalyticsSyncJob.id == job_id)
                                    ).scalar_one_or_none()
                                    if job_row is None or job_row.status != "running":
                                        return
                                    job_row.processed_pages += 1
                                    job_row.skipped_pages += 1
                                    db.commit()
                            return

                if fb_page_id is None:
                    async with db_write_lock:
                        with session_factory() as db:
                            job_row = db.execute(
                                select(AnalyticsSyncJob).where(AnalyticsSyncJob.id == job_id)
                            ).scalar_one_or_none()
                            if job_row is None or job_row.status != "running":
                                return
                            job_row.processed_pages += 1
                            job_row.skipped_pages += 1
                            db.commit()
                    return

                async with db_write_lock:
                    with session_factory() as db:
                        job_row = db.execute(
                            select(AnalyticsSyncJob).where(AnalyticsSyncJob.id == job_id)
                        ).scalar_one_or_none()
                        if job_row is None or job_row.status != "running":
                            return
                        job_row.current_page_name = page_name
                        db.commit()

                ok, stats, remote_reels, err, fatal_abort = await _fetch_remote_page_bundle(
                    fb_page_id,
                    page_tokens,
                    analytics_client,
                    reels_limit,
                    sync_mode=sync_mode,
                    include_avatar=need_avatar,
                    aborted_token_ids=aborted_token_ids,
                    skip_delays=skip_delays,
                )

                if fatal_abort:
                    if err:
                        abort_reasons.append(f"{page_name or pid}: {err}")
                    # Only trip global abort if EVERY token in this job is now aborted (or single-token pool)
                    if not all_distinct_token_ids or all_distinct_token_ids.issubset(aborted_token_ids):
                        abort_event.set()

                async with db_write_lock:
                    with session_factory() as db:
                        job_row = db.execute(
                            select(AnalyticsSyncJob).where(AnalyticsSyncJob.id == job_id)
                        ).scalar_one_or_none()
                        if job_row is None or job_row.status != "running":
                            return
                        page_row = db.execute(
                            select(FbPage).where(FbPage.id == pid)
                        ).scalar_one_or_none()
                        suspended_handled = False
                        if page_row is not None:
                            if ok and stats is not None:
                                _persist_page_sync_success(
                                    db, page_row, stats, remote_reels, _utcnow(), sync_mode=sync_mode
                                )
                            elif isinstance(err, str) and err.startswith("PAGE_SUSPENDED::"):
                                parts = err.split("::", 4)
                                s_tid = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else None
                                s_code = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else None
                                s_sub = int(parts[3]) if len(parts) > 3 and parts[3].isdigit() else None
                                clean_err = parts[4] if len(parts) > 4 else err
                                tok_row = db.get(FbToken, s_tid) if s_tid is not None else None
                                s_tname = tok_row.name if tok_row is not None else None
                                if auto_delete_suspended:
                                    facebook_service.purge_suspended_page_locally(
                                        db,
                                        page_row.id,
                                        reason=f"Page bị đình chỉ / không truy cập được khi đồng bộ Analytics: {clean_err}",
                                        source="analytics_sync",
                                        token_id=s_tid,
                                        token_name=s_tname,
                                        error_code=s_code,
                                        error_subcode=s_sub,
                                        error_message=clean_err,
                                    )
                                    suspended_handled = True
                                    err = f"Đã tự xóa Page bị đình chỉ ({clean_err})"
                                else:
                                    st = _get_or_create_page_state(db, page_row.id)
                                    st.last_error = clean_err
                                    apply_post_error_lock(
                                        db, page_row.id, f"Page bị đình chỉ / không truy cập được: {clean_err}"
                                    )
                                    facebook_service.record_token_error_log(
                                        db,
                                        event_type="page_suspended_locked",
                                        source="analytics_sync",
                                        token_id=s_tid,
                                        token_name=s_tname,
                                        fb_page_id=page_row.fb_page_id,
                                        page_name=page_row.name,
                                        error_code=s_code,
                                        error_subcode=s_sub,
                                        error_message=clean_err,
                                        action_taken="Giữ Token sống & khóa riêng Page bị đình chỉ khi đồng bộ (tắt tự xóa).",
                                    )
                                    err = clean_err
                            elif err != "SKIPPED_NO_ACTIVE_TOKEN":
                                st = _get_or_create_page_state(db, page_row.id)
                                st.last_error = err

                        job_row.processed_pages += 1
                        job_row.current_page_name = page_name
                        if ok:
                            job_row.succeeded_pages += 1
                        elif err == "SKIPPED_NO_ACTIVE_TOKEN" or suspended_handled:
                            job_row.skipped_pages += 1
                            if suspended_handled and err:
                                errors.append(f"{page_name or pid}: {err}")
                        else:
                            job_row.failed_pages += 1
                            if err:
                                errors.append(f"{page_name or pid}: {err}")
                        db.commit()

            async with global_sem:
                if tok_sem is not None:
                    async with tok_sem:
                        await _execute_body()
                else:
                    await _execute_body()

        await asyncio.gather(
            *[
                _sync_one_worker(pid, fb_id, pname, need_av, prim_tid, toks)
                for pid, fb_id, pname, need_av, prim_tid, toks in work_specs
            ]
        )

        with session_factory() as db:
            job = db.execute(select(AnalyticsSyncJob).where(AnalyticsSyncJob.id == job_id)).scalar_one_or_none()
            if job is None or job.status != "running":
                return
            job.current_page_name = None
            job.finished_at = _utcnow()
            if abort_event.is_set():
                reason_text = abort_reasons[0] if abort_reasons else "Lỗi giới hạn tốc độ / xác thực từ Meta"
                job.status = "failed" if job.succeeded_pages == 0 else "completed"
                job.error_summary = (
                    f"Đã dừng đồng bộ khẩn cấp để bảo vệ BM ({reason_text}). "
                    f"Bỏ qua {job.skipped_pages} Page còn lại."
                )
            else:
                job.status = "completed"
                if errors:
                    job.error_summary = " | ".join(errors[:5])
            if job.trigger_type == "auto":
                settings = get_or_create_settings(db)
                settings.last_auto_sync_at = job.finished_at
            db.commit()
    except asyncio.CancelledError:
        with session_factory() as db:
            job = db.execute(select(AnalyticsSyncJob).where(AnalyticsSyncJob.id == job_id)).scalar_one_or_none()
            if job is not None and job.status in ("pending", "running"):
                job.status = "failed"
                job.current_page_name = None
                job.finished_at = _utcnow()
                job.error_summary = "Đã hủy đồng bộ."
                db.commit()
        raise
    except Exception as exc:
        with session_factory() as db:
            job = db.execute(select(AnalyticsSyncJob).where(AnalyticsSyncJob.id == job_id)).scalar_one_or_none()
            if job is not None and job.status in ("pending", "running"):
                job.status = "failed"
                job.current_page_name = None
                job.finished_at = _utcnow()
                job.error_summary = f"Lỗi đồng bộ bất ngờ: {exc}"
                db.commit()
    finally:
        aclose = getattr(analytics_client, "aclose", None)
        if callable(aclose):
            try:
                await aclose()
            except Exception:
                pass


def create_sync_job(
    db: Session,
    *,
    trigger_type: str = "manual",
    page_ids: list[int] | None = None,
    page_group_id: int | None = None,
    sync_mode: str | None = None,
) -> tuple[AnalyticsSyncJob, list[int]]:
    settings = get_or_create_settings(db)
    resolved_mode = _normalize_sync_mode(
        sync_mode if sync_mode is not None else getattr(settings, "default_sync_mode", "fast")
    )
    scope_label = "Tất cả Fanpage"
    if page_ids:
        pages = db.execute(select(FbPage.id).where(FbPage.id.in_(page_ids))).scalars().all()
        target_ids = list(pages)
        scope_label = f"{len(target_ids)} Fanpage đã chọn"
    elif page_group_id is not None:
        group = db.execute(select(FbPageGroup).where(FbPageGroup.id == page_group_id)).scalar_one_or_none()
        if group is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy Nhóm Page.")
        target_ids = list(
            db.execute(
                select(FbPageState.page_id).where(FbPageState.page_group_id == page_group_id)
            )
            .scalars()
            .all()
        )
        scope_label = f"Nhóm: {group.name}"
    else:
        target_ids = list(db.execute(select(FbPage.id).order_by(FbPage.id.asc())).scalars().all())

    job = AnalyticsSyncJob(
        trigger_type=trigger_type,
        scope_label=scope_label,
        sync_mode=resolved_mode,
        status="pending",
        total_pages=len(target_ids),
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return job, target_ids


def get_sync_job(db: Session, job_id: int) -> SyncJobOut:
    job = db.execute(select(AnalyticsSyncJob).where(AnalyticsSyncJob.id == job_id)).scalar_one_or_none()
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy tiến trình đồng bộ.")
    return _serialize_sync_job(job)


def get_latest_sync_job(db: Session) -> SyncJobOut | None:
    recover_orphaned_sync_jobs(db, force_all=False)
    job = (
        db.execute(select(AnalyticsSyncJob).order_by(desc(AnalyticsSyncJob.id)).limit(1))
        .scalars()
        .first()
    )
    return _serialize_sync_job(job) if job else None


def get_settings_out(db: Session, next_run_at: datetime | None = None) -> AnalyticsSettingsOut:
    s = get_or_create_settings(db)
    return AnalyticsSettingsOut(
        auto_sync_enabled=s.auto_sync_enabled,
        sync_interval_minutes=s.sync_interval_minutes,
        reels_limit_per_page=s.reels_limit_per_page,
        default_sync_mode=_normalize_sync_mode(getattr(s, "default_sync_mode", "fast")),  # type: ignore[arg-type]
        sync_per_token_concurrency=_clamp_per_token_concurrency(
            getattr(s, "sync_per_token_concurrency", 2)
        ),
        last_auto_sync_at=_ensure_utc(s.last_auto_sync_at),
        next_auto_sync_at=_ensure_utc(next_run_at),
    )


def update_settings(
    db: Session, payload: AnalyticsSettingsUpdate
) -> AnalyticsSettings:
    s = get_or_create_settings(db)
    if payload.auto_sync_enabled is not None:
        s.auto_sync_enabled = payload.auto_sync_enabled
    if payload.sync_interval_minutes is not None:
        s.sync_interval_minutes = payload.sync_interval_minutes
    if payload.reels_limit_per_page is not None:
        s.reels_limit_per_page = payload.reels_limit_per_page
    if payload.default_sync_mode is not None:
        s.default_sync_mode = _normalize_sync_mode(payload.default_sync_mode)
    if payload.sync_per_token_concurrency is not None:
        s.sync_per_token_concurrency = _clamp_per_token_concurrency(payload.sync_per_token_concurrency)
    db.commit()
    db.refresh(s)
    return s


async def trigger_auto_sync_tick() -> None:
    with SessionLocal() as db:
        recover_orphaned_sync_jobs(db, force_all=False)
        running = (
            db.execute(
                select(AnalyticsSyncJob.id).where(AnalyticsSyncJob.status == "running").limit(1)
            )
            .scalars()
            .first()
        )
        if running is not None:
            return
        job, target_ids = create_sync_job(db, trigger_type="auto")
        job_id = job.id
    if target_ids:
        cur_task = asyncio.current_task()
        if cur_task is not None:
            register_sync_task(job_id, cur_task)
        await run_sync_job_by_id(job_id, target_ids, get_analytics_client())
    else:
        with SessionLocal() as db:
            job_row = db.execute(select(AnalyticsSyncJob).where(AnalyticsSyncJob.id == job_id)).scalar_one_or_none()
            if job_row:
                job_row.status = "completed"
                job_row.finished_at = _utcnow()
                db.commit()

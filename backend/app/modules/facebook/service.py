import asyncio
from collections import Counter, defaultdict
from datetime import datetime, timezone
import json
import random
from typing import Any
from fastapi import HTTPException, status
from sqlalchemy import delete, desc, func, select
from sqlalchemy.orm import Session, selectinload, sessionmaker

from app.core.database import SessionLocal
from app.core.meta_rate_guard import AUTH_FATAL_ERROR_CODES, is_circuit_breaker_error, meta_rate_guard
from app.core.security import decrypt_secret, encrypt_secret, hash_secret, mask_secret
from app.modules.analytics.models import (
    FbPageSnapshot,
    FbPageState,
    FbReel,
    FbReelSnapshot,
)
from app.modules.facebook.graph_client import MetaGraphClient, MetaGraphError
from app.modules.facebook.models import (
    FbBmPage,
    FbBmSystemUser,
    FbPage,
    FbPageRenameJob,
    FbToken,
    FbTokenGroup,
    FbTokenPage,
    FbTokenPageExclusion,
)
from app.modules.facebook.schemas import (
    GroupSyncResponse,
    InsightMetricSample,
    InsightsCheckResult,
    PageMasterOut,
    PageRenameItemResultOut,
    PageRenameJobCreateRequest,
    PageRenameJobOut,
    PagesOverviewResponse,
    PageTokenAssignmentOut,
    PageTokenPriorityUpdateRequest,
    PostCheckResult,
    TokenBatchVerifyRequest,
    TokenBatchVerifyResponse,
    TokenCreate,
    TokenGroupCreate,
    TokenGroupOut,
    TokenGroupUpdate,
    TokenLockRequest,
    TokenOut,
    TokenPageLinkOut,
    TokenPromotePrimaryResponse,
    TokenSyncResponse,
    TokenUnlockRequest,
    TokenUnlockResponse,
    TokenUpdate,
    TokenVerifyRequest,
    TokenVerifyResponse,
)

RECOMMENDED_SCOPES = [
    "pages_show_list",
    "pages_read_engagement",
    "pages_manage_posts",
    "read_insights",
]


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _priority_role_label(priority: int) -> str:
    return "Chính" if priority <= 1 else f"Dự phòng #{priority}"


def _normalize_page_token_priorities(db: Session, page_ids: list[int]) -> None:
    """Ensure every affected page has contiguous 1..N priorities ordered by (priority ASC, id ASC)."""
    unique_pids = list(dict.fromkeys(page_ids))
    if not unique_pids:
        return
    links = (
        db.execute(
            select(FbTokenPage)
            .where(FbTokenPage.page_id.in_(unique_pids))
            .order_by(FbTokenPage.page_id.asc(), FbTokenPage.priority.asc(), FbTokenPage.id.asc())
        )
        .scalars()
        .all()
    )
    counters: dict[int, int] = {}
    for lnk in links:
        next_prio = counters.get(lnk.page_id, 0) + 1
        counters[lnk.page_id] = next_prio
        if lnk.priority != next_prio:
            lnk.priority = next_prio
    db.flush()


def _loads_str_list(raw: str | None) -> list[str]:
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        return [str(item) for item in parsed] if isinstance(parsed, list) else []
    except json.JSONDecodeError:
        return []


def _loads_insights_sample(raw: str | None) -> list[InsightMetricSample]:
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        if not isinstance(parsed, list):
            return []
        return [InsightMetricSample(**item) for item in parsed if isinstance(item, dict)]
    except (json.JSONDecodeError, ValueError):
        return []


def _lock_token(token: FbToken, reason: str, source: str = "meta_error") -> None:
    now = _utcnow()
    token.is_locked = True
    token.status = "locked"
    token.locked_at = now
    token.lock_reason = reason
    token.lock_source = source
    token.last_error = reason


def _unlock_token(token: FbToken) -> None:
    token.is_locked = False
    token.status = "active"
    token.locked_at = None
    token.lock_reason = None
    token.lock_source = None


def _load_token_full(db: Session, token_id: int) -> FbToken:
    stmt = (
        select(FbToken)
        .options(
            selectinload(FbToken.group),
            selectinload(FbToken.page_links).selectinload(FbTokenPage.page),
        )
        .where(FbToken.id == token_id)
    )
    token = db.execute(stmt).scalar_one_or_none()
    if token is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy Token.")
    return token


def _serialize_token(token: FbToken) -> TokenOut:
    scopes = _loads_str_list(token.granted_scopes_json)
    missing = [s for s in RECOMMENDED_SCOPES if s not in scopes] if scopes else []
    links = token.page_links or []
    enabled_count = sum(1 for link in links if link.is_enabled)

    return TokenOut(
        id=token.id,
        group_id=token.group_id,
        group_name=token.group.name if token.group else None,
        group_color=token.group.color if token.group else None,
        name=token.name,
        app_label=token.app_label,
        masked_token=token.masked_token,
        fb_user_id=token.fb_user_id,
        fb_user_name=token.fb_user_name,
        granted_scopes=scopes,
        missing_recommended_scopes=missing,
        status=token.status,
        is_locked=token.is_locked,
        locked_at=token.locked_at,
        lock_reason=token.lock_reason,
        lock_source=token.lock_source,
        last_error=token.last_error,
        last_synced_at=token.last_synced_at,
        page_count=len(links),
        enabled_page_count=enabled_count,
        post_check_status=token.post_check_status,
        post_check_page_id=token.post_check_page_id,
        post_check_message=token.post_check_message,
        post_checked_at=token.post_checked_at,
        insights_check_status=token.insights_check_status,
        insights_check_page_id=token.insights_check_page_id,
        insights_check_message=token.insights_check_message,
        insights_sample=_loads_insights_sample(token.insights_sample_json),
        insights_checked_at=token.insights_checked_at,
        created_at=token.created_at,
        updated_at=token.updated_at,
    )


def _serialize_group(group: FbTokenGroup) -> TokenGroupOut:
    tokens = group.tokens or []
    page_counter: Counter[str] = Counter()
    total_links = 0
    for token in tokens:
        for link in token.page_links or []:
            total_links += 1
            if link.page:
                page_counter[link.page.fb_page_id] += 1

    duplicates = sorted(pid for pid, count in page_counter.items() if count > 1)
    return TokenGroupOut(
        id=group.id,
        name=group.name,
        description=group.description,
        color=group.color,
        sort_order=group.sort_order,
        token_count=len(tokens),
        locked_token_count=sum(1 for t in tokens if t.is_locked),
        total_page_links=total_links,
        unique_page_count=len(page_counter),
        duplicate_page_ids_in_group=duplicates,
        created_at=group.created_at,
        updated_at=group.updated_at,
    )


# --- Token Groups ---


def list_groups(db: Session) -> list[TokenGroupOut]:
    stmt = (
        select(FbTokenGroup)
        .options(
            selectinload(FbTokenGroup.tokens)
            .selectinload(FbToken.page_links)
            .selectinload(FbTokenPage.page)
        )
        .order_by(FbTokenGroup.sort_order.asc(), FbTokenGroup.id.asc())
    )
    groups = db.execute(stmt).scalars().all()
    return [_serialize_group(g) for g in groups]


def create_group(db: Session, payload: TokenGroupCreate) -> TokenGroupOut:
    name = payload.name.strip()
    existing = db.execute(select(FbTokenGroup).where(FbTokenGroup.name == name)).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Nhóm '{name}' đã tồn tại.",
        )
    group = FbTokenGroup(
        name=name,
        description=payload.description.strip() if payload.description else None,
        color=payload.color.strip() or "#6366f1",
        sort_order=payload.sort_order,
    )
    db.add(group)
    db.commit()
    db.refresh(group)
    return _serialize_group(group)


def update_group(db: Session, group_id: int, payload: TokenGroupUpdate) -> TokenGroupOut:
    stmt = (
        select(FbTokenGroup)
        .options(
            selectinload(FbTokenGroup.tokens)
            .selectinload(FbToken.page_links)
            .selectinload(FbTokenPage.page)
        )
        .where(FbTokenGroup.id == group_id)
    )
    group = db.execute(stmt).scalar_one_or_none()
    if group is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy nhóm.")

    if payload.name is not None:
        cleaned = payload.name.strip()
        conflict = db.execute(
            select(FbTokenGroup).where(FbTokenGroup.name == cleaned, FbTokenGroup.id != group_id)
        ).scalar_one_or_none()
        if conflict is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Nhóm '{cleaned}' đã tồn tại.",
            )
        group.name = cleaned
    if payload.description is not None:
        group.description = payload.description.strip() or None
    if payload.color is not None:
        group.color = payload.color.strip() or "#6366f1"
    if payload.sort_order is not None:
        group.sort_order = payload.sort_order

    db.commit()
    db.refresh(group)
    return _serialize_group(group)


def delete_group(db: Session, group_id: int) -> None:
    group = db.execute(select(FbTokenGroup).where(FbTokenGroup.id == group_id)).scalar_one_or_none()
    if group is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy nhóm.")
    tokens = db.execute(select(FbToken).where(FbToken.group_id == group_id)).scalars().all()
    for token in tokens:
        token.group_id = None
    db.delete(group)
    db.commit()


def _purge_orphan_pages(db: Session, candidate_page_ids: list[int] | None = None) -> int:
    """Remove any FbPage (and its Analytics rows) that is no longer linked to any Token."""
    if candidate_page_ids is not None:
        unique_candidates = list(dict.fromkeys(candidate_page_ids))
        if not unique_candidates:
            return 0
        still_linked = set(
            db.execute(
                select(FbTokenPage.page_id)
                .where(FbTokenPage.page_id.in_(unique_candidates))
                .distinct()
            )
            .scalars()
            .all()
        )
        orphan_ids = [pid for pid in unique_candidates if pid not in still_linked]
    else:
        linked_subq = select(FbTokenPage.page_id).distinct()
        orphan_ids = list(
            db.execute(select(FbPage.id).where(FbPage.id.not_in(linked_subq))).scalars().all()
        )

    if not orphan_ids:
        return 0

    reel_ids = list(
        db.execute(select(FbReel.id).where(FbReel.page_id.in_(orphan_ids))).scalars().all()
    )
    if reel_ids:
        db.execute(delete(FbReelSnapshot).where(FbReelSnapshot.reel_id.in_(reel_ids)))
        db.execute(delete(FbReel).where(FbReel.id.in_(reel_ids)))
    db.execute(delete(FbPageSnapshot).where(FbPageSnapshot.page_id.in_(orphan_ids)))
    db.execute(delete(FbPageState).where(FbPageState.page_id.in_(orphan_ids)))
    db.execute(delete(FbPage).where(FbPage.id.in_(orphan_ids)))
    db.flush()
    return len(orphan_ids)


def detach_page_link_locally(
    db: Session,
    token_id: int,
    page_id: int,
    *,
    record_exclusion: bool,
    purge_orphan: bool = True,
    reason: str | None = None,
    fb_system_user_id: str | None = None,
    sync_bm_cache: bool = False,
) -> dict[str, Any]:
    """Detach a single (token, page) link in local DB, update exclusions/priorities/BM cache, and optionally purge orphan Page."""
    link = db.execute(
        select(FbTokenPage)
        .options(selectinload(FbTokenPage.page), selectinload(FbTokenPage.token))
        .where(FbTokenPage.token_id == token_id, FbTokenPage.page_id == page_id)
    ).scalar_one_or_none()
    if link is None:
        return {"removed": False, "page_purged": False, "fb_page_id": None}

    fb_page_id = link.page.fb_page_id if link.page else None
    page_name = link.page.name if link.page else None
    su_id = fb_system_user_id or (link.token.fb_user_id if link.token else None)
    now = _utcnow()

    db.delete(link)
    db.flush()

    if fb_page_id:
        existing_exc = db.execute(
            select(FbTokenPageExclusion).where(
                FbTokenPageExclusion.token_id == token_id,
                FbTokenPageExclusion.fb_page_id == fb_page_id,
            )
        ).scalar_one_or_none()
        if record_exclusion:
            if existing_exc is None:
                db.add(
                    FbTokenPageExclusion(
                        token_id=token_id,
                        fb_page_id=fb_page_id,
                        page_name=page_name,
                        reason=(reason or "").strip() or None,
                        excluded_at=now,
                    )
                )
            else:
                existing_exc.page_name = page_name
                existing_exc.reason = (reason or "").strip() or existing_exc.reason
                existing_exc.excluded_at = now
        elif existing_exc is not None:
            db.delete(existing_exc)

        if sync_bm_cache and su_id:
            # Keep local BM Admin Center cache consistent without triggering another Meta scan
            bm_sus = (
                db.execute(
                    select(FbBmSystemUser).where(FbBmSystemUser.fb_system_user_id == su_id)
                )
                .scalars()
                .all()
            )
            for bsu in bm_sus:
                cur_pids = _loads_str_list(bsu.assigned_page_ids_json)
                if fb_page_id in cur_pids:
                    bsu.assigned_page_ids_json = json.dumps([p for p in cur_pids if p != fb_page_id])

            bm_pages = (
                db.execute(select(FbBmPage).where(FbBmPage.fb_page_id == fb_page_id))
                .scalars()
                .all()
            )
            for bp in bm_pages:
                try:
                    raw_au = json.loads(bp.assigned_users_json or "[]")
                except json.JSONDecodeError:
                    raw_au = []
                if isinstance(raw_au, list):
                    filtered_au = [
                        item
                        for item in raw_au
                        if not (isinstance(item, dict) and str(item.get("user_id") or "") == su_id)
                    ]
                    if len(filtered_au) != len(raw_au):
                        bp.assigned_users_json = json.dumps(filtered_au, ensure_ascii=False)

    db.flush()
    purged_count = _purge_orphan_pages(db, [page_id]) if purge_orphan else 0
    if purged_count == 0:
        _normalize_page_token_priorities(db, [page_id])
    return {
        "removed": True,
        "page_purged": purged_count > 0,
        "fb_page_id": fb_page_id,
    }


def remove_bm_page_from_local_cache(db: Session, bm_conn_id: int | None, fb_page_id: str) -> bool:
    """Remove a Page from local BM Admin Center cache (FbBmPage & FbBmSystemUser) after BM removal."""
    pid = (fb_page_id or "").strip()
    if not pid:
        return False

    page_stmt = select(FbBmPage).where(FbBmPage.fb_page_id == pid)
    su_stmt = select(FbBmSystemUser)
    if bm_conn_id is not None:
        page_stmt = page_stmt.where(FbBmPage.bm_id == bm_conn_id)
        su_stmt = su_stmt.where(FbBmSystemUser.bm_id == bm_conn_id)

    removed_any = False
    for bp in db.execute(page_stmt).scalars().all():
        db.delete(bp)
        removed_any = True

    for bsu in db.execute(su_stmt).scalars().all():
        cur_pids = _loads_str_list(bsu.assigned_page_ids_json)
        if pid in cur_pids:
            bsu.assigned_page_ids_json = json.dumps([p for p in cur_pids if p != pid])

    db.flush()
    return removed_any


def add_bm_page_assignment_to_local_cache(
    db: Session,
    bm_conn_id: int | None,
    fb_page_id: str,
    su_id: str,
    tasks: list[str],
) -> None:
    """Update local BM Admin Center cache immediately after POST /{page_id}/assigned_users succeeds."""
    pid = (fb_page_id or "").strip()
    uid = (su_id or "").strip()
    if not pid or not uid:
        return

    su_stmt = select(FbBmSystemUser).where(FbBmSystemUser.fb_system_user_id == uid)
    page_stmt = select(FbBmPage).where(FbBmPage.fb_page_id == pid)
    if bm_conn_id is not None:
        su_stmt = su_stmt.where(FbBmSystemUser.bm_id == bm_conn_id)
        page_stmt = page_stmt.where(FbBmPage.bm_id == bm_conn_id)

    for bsu in db.execute(su_stmt).scalars().all():
        cur_pids = _loads_str_list(bsu.assigned_page_ids_json)
        if pid not in cur_pids:
            cur_pids.append(pid)
            bsu.assigned_page_ids_json = json.dumps(cur_pids)

    clean_tasks = [str(t).strip().upper() for t in tasks if str(t).strip()]
    for bp in db.execute(page_stmt).scalars().all():
        try:
            raw_au = json.loads(bp.assigned_users_json or "[]")
        except json.JSONDecodeError:
            raw_au = []
        if not isinstance(raw_au, list):
            raw_au = []
        updated = False
        for item in raw_au:
            if isinstance(item, dict) and str(item.get("user_id") or "") == uid:
                item["tasks"] = clean_tasks
                updated = True
                break
        if not updated:
            raw_au.append({"user_id": uid, "tasks": clean_tasks})
        bp.assigned_users_json = json.dumps(raw_au, ensure_ascii=False)
    db.flush()


def clear_token_page_exclusion(db: Session, token_id: int, fb_page_id: str) -> bool:
    """Remove local sync exclusion for (token_id, fb_page_id) when user explicitly re-assigns a Page."""
    pid = (fb_page_id or "").strip()
    if not pid:
        return False
    existing = db.execute(
        select(FbTokenPageExclusion).where(
            FbTokenPageExclusion.token_id == token_id,
            FbTokenPageExclusion.fb_page_id == pid,
        )
    ).scalar_one_or_none()
    if existing is None:
        return False
    db.delete(existing)
    db.flush()
    return True


# --- Tokens & Page Sync ---


async def _apply_page_sync(
    db: Session,
    token: FbToken,
    raw_token: str,
    graph_client: MetaGraphClient,
) -> tuple[int, int, int, str | None]:
    user = await graph_client.fetch_system_user(raw_token)
    scopes = await graph_client.fetch_permissions(raw_token)
    remote_pages = await graph_client.fetch_managed_pages(raw_token)

    now = _utcnow()
    token.fb_user_id = user.id
    token.fb_user_name = user.name
    token.granted_scopes_json = json.dumps(scopes)
    token.last_synced_at = now
    token.last_error = None
    if not token.is_locked:
        token.status = "active"

    existing_links = {
        link.page.fb_page_id: link
        for link in db.execute(
            select(FbTokenPage)
            .options(selectinload(FbTokenPage.page))
            .where(FbTokenPage.token_id == token.id)
        )
        .scalars()
        .all()
        if link.page is not None
    }

    excluded_fb_page_ids = set(
        db.execute(
            select(FbTokenPageExclusion.fb_page_id).where(FbTokenPageExclusion.token_id == token.id)
        )
        .scalars()
        .all()
    )

    seen_fb_page_ids: set[str] = set()
    added_count = 0

    for rp in remote_pages:
        if rp.fb_page_id in excluded_fb_page_ids:
            continue
        seen_fb_page_ids.add(rp.fb_page_id)
        page = db.execute(
            select(FbPage).where(FbPage.fb_page_id == rp.fb_page_id)
        ).scalar_one_or_none()
        if page is None:
            page = FbPage(
                fb_page_id=rp.fb_page_id,
                name=rp.name,
                category=rp.category,
                avatar_url=rp.avatar_url,
                followers_count=rp.followers_count,
                fan_count=rp.fan_count,
            )
            db.add(page)
            db.flush()
        else:
            page.name = rp.name
            page.category = rp.category
            page.avatar_url = rp.avatar_url
            page.followers_count = rp.followers_count
            page.fan_count = rp.fan_count

        encrypted_page_token = encrypt_secret(rp.access_token or raw_token)
        existing_link = existing_links.get(rp.fb_page_id)
        if existing_link is None:
            max_prio = db.execute(
                select(func.max(FbTokenPage.priority)).where(FbTokenPage.page_id == page.id)
            ).scalar()
            next_priority = int(max_prio or 0) + 1
            link = FbTokenPage(
                token_id=token.id,
                page_id=page.id,
                encrypted_page_access_token=encrypted_page_token,
                tasks_json=json.dumps(rp.tasks),
                is_enabled=True,
                priority=next_priority,
                last_synced_at=now,
            )
            db.add(link)
            added_count += 1
        else:
            existing_link.encrypted_page_access_token = encrypted_page_token
            existing_link.tasks_json = json.dumps(rp.tasks)
            existing_link.last_synced_at = now

    removed_count = 0
    removed_page_ids: list[int] = []
    for fb_page_id, stale_link in existing_links.items():
        if fb_page_id not in seen_fb_page_ids:
            removed_page_ids.append(stale_link.page_id)
            db.delete(stale_link)
            removed_count += 1

    if removed_page_ids:
        db.flush()
        _purge_orphan_pages(db, removed_page_ids)
        _normalize_page_token_priorities(db, removed_page_ids)

    warning = None
    if len(remote_pages) == 0:
        warning = (
            "Token hợp lệ nhưng không trả về Fanpage nào. Hãy kiểm tra trong Meta BM -> "
            "Người dùng hệ thống -> Chỉ định tài sản -> Trang đã gán Fanpage cho System User này chưa."
        )

    return len(remote_pages), added_count, removed_count, warning


def list_tokens(
    db: Session,
    *,
    group_id: int | None = None,
    ungrouped_only: bool = False,
    locked_filter: str | None = None,
    search: str | None = None,
) -> list[TokenOut]:
    stmt = (
        select(FbToken)
        .options(
            selectinload(FbToken.group),
            selectinload(FbToken.page_links).selectinload(FbTokenPage.page),
        )
        .order_by(FbToken.id.desc())
    )
    if ungrouped_only:
        stmt = stmt.where(FbToken.group_id.is_(None))
    elif group_id is not None:
        stmt = stmt.where(FbToken.group_id == group_id)

    if locked_filter == "locked":
        stmt = stmt.where(FbToken.is_locked.is_(True))
    elif locked_filter == "active":
        stmt = stmt.where(FbToken.is_locked.is_(False))

    tokens = db.execute(stmt).scalars().all()
    if search:
        q = search.strip().lower()
        tokens = [
            t
            for t in tokens
            if q in t.name.lower()
            or (t.app_label and q in t.app_label.lower())
            or (t.fb_user_name and q in t.fb_user_name.lower())
            or q in t.masked_token.lower()
        ]
    return [_serialize_token(t) for t in tokens]


async def create_token_and_sync(
    db: Session,
    payload: TokenCreate,
    graph_client: MetaGraphClient,
) -> TokenSyncResponse:
    raw_token = payload.access_token.strip()
    token_digest = hash_secret(raw_token)

    duplicate = db.execute(
        select(FbToken).where(FbToken.token_hash == token_digest)
    ).scalar_one_or_none()
    if duplicate is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Token này đã tồn tại trong hệ thống với tên '{duplicate.name}'.",
        )

    if payload.group_id is not None:
        group = db.execute(
            select(FbTokenGroup).where(FbTokenGroup.id == payload.group_id)
        ).scalar_one_or_none()
        if group is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Nhóm Token được chọn không tồn tại.",
            )

    # Validate token with Meta before persisting
    try:
        user = await graph_client.fetch_system_user(raw_token)
    except MetaGraphError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Không thể xác thực System User Token: {exc.format_short()}",
        ) from exc

    token = FbToken(
        name=payload.name.strip(),
        group_id=payload.group_id,
        app_label=payload.app_label.strip() if payload.app_label else None,
        token_hash=token_digest,
        encrypted_token=encrypt_secret(raw_token),
        masked_token=mask_secret(raw_token),
        fb_user_id=user.id,
        fb_user_name=user.name,
        status="active",
        is_locked=False,
    )
    db.add(token)
    db.flush()

    try:
        synced, added, removed, warning = await _apply_page_sync(db, token, raw_token, graph_client)
        db.commit()
    except MetaGraphError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Xác thực thành công nhưng lỗi khi quét danh sách Page: {exc.format_short()}",
        ) from exc

    loaded = _load_token_full(db, token.id)
    return TokenSyncResponse(
        success=True,
        token=_serialize_token(loaded),
        synced_page_count=synced,
        added_page_count=added,
        removed_page_count=removed,
        locked_now=False,
        warning=warning,
    )


def update_token(db: Session, token_id: int, payload: TokenUpdate) -> TokenOut:
    token = _load_token_full(db, token_id)
    if payload.name is not None:
        token.name = payload.name.strip()
    if payload.app_label is not None:
        token.app_label = payload.app_label.strip() or None
    if payload.clear_group:
        token.group_id = None
    elif payload.group_id is not None:
        group = db.execute(
            select(FbTokenGroup).where(FbTokenGroup.id == payload.group_id)
        ).scalar_one_or_none()
        if group is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Nhóm Token đích không tồn tại.",
            )
        token.group_id = payload.group_id

    db.commit()
    return _serialize_token(_load_token_full(db, token_id))


def delete_token(db: Session, token_id: int) -> None:
    token = _load_token_full(db, token_id)
    page_ids = [link.page_id for link in token.page_links]
    db.delete(token)
    db.flush()

    # Clean up orphan pages (and their analytics data) no longer managed by any remaining token
    _purge_orphan_pages(db, page_ids)
    _normalize_page_token_priorities(db, page_ids)
    db.commit()


async def sync_token(
    db: Session,
    token_id: int,
    graph_client: MetaGraphClient,
    *,
    allow_locked: bool = False,
) -> TokenSyncResponse:
    token = _load_token_full(db, token_id)
    if token.is_locked and not allow_locked:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Token đang bị khóa. Hãy mở khóa trước khi quét lại danh sách Page.",
        )

    raw_token = decrypt_secret(token.encrypted_token)
    try:
        synced, added, removed, warning = await _apply_page_sync(db, token, raw_token, graph_client)
        db.commit()
        loaded = _load_token_full(db, token_id)
        return TokenSyncResponse(
            success=True,
            token=_serialize_token(loaded),
            synced_page_count=synced,
            added_page_count=added,
            removed_page_count=removed,
            locked_now=False,
            warning=warning,
        )
    except MetaGraphError as exc:
        reason = f"Lỗi khi quét Page: {exc.format_short()}"
        _lock_token(token, reason)
        db.commit()
        loaded = _load_token_full(db, token_id)
        return TokenSyncResponse(
            success=False,
            token=_serialize_token(loaded),
            locked_now=True,
            error=reason,
        )


async def sync_group_tokens(
    db: Session,
    group_id: int,
    graph_client: MetaGraphClient,
) -> GroupSyncResponse:
    group = db.execute(
        select(FbTokenGroup)
        .options(selectinload(FbTokenGroup.tokens))
        .where(FbTokenGroup.id == group_id)
    ).scalar_one_or_none()
    if group is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy nhóm.")

    results: list[TokenSyncResponse] = []
    synced_count = 0
    failed_count = 0
    skipped_locked_count = 0

    for token in group.tokens:
        if token.is_locked:
            skipped_locked_count += 1
            continue
        res = await sync_token(db, token.id, graph_client)
        results.append(res)
        if res.success:
            synced_count += 1
        else:
            failed_count += 1

    return GroupSyncResponse(
        group_id=group.id,
        group_name=group.name,
        total_tokens=len(group.tokens),
        synced_count=synced_count,
        failed_count=failed_count,
        skipped_locked_count=skipped_locked_count,
        results=results,
    )


# --- Lock / Unlock & Capability Verification ---


def lock_token_manual(db: Session, token_id: int, payload: TokenLockRequest) -> TokenOut:
    token = _load_token_full(db, token_id)
    reason = (payload.reason or "").strip() or "Người dùng khóa thủ công."
    _lock_token(token, reason, source="user_manual")
    db.commit()
    return _serialize_token(_load_token_full(db, token_id))


async def unlock_token(
    db: Session,
    token_id: int,
    payload: TokenUnlockRequest,
    graph_client: MetaGraphClient,
) -> TokenUnlockResponse:
    token = _load_token_full(db, token_id)
    _unlock_token(token)
    db.commit()

    verify_res: TokenVerifyResponse | None = None
    if payload.verify_after_unlock:
        verify_req = TokenVerifyRequest(
            fb_page_id=payload.fb_page_id,
            test_post=payload.test_post,
            post_mode=payload.post_mode,
            auto_delete_post=payload.auto_delete_post,
            test_insights=payload.test_insights,
            auto_lock_on_error=payload.auto_lock_on_error,
        )
        verify_res = await verify_token(db, token_id, verify_req, graph_client)

    return TokenUnlockResponse(
        token=_serialize_token(_load_token_full(db, token_id)),
        verify_result=verify_res,
    )


def _select_target_page_link(token: FbToken, fb_page_id: str | None) -> FbTokenPage | None:
    links = token.page_links or []
    if not links:
        return None
    if fb_page_id:
        for link in links:
            if link.page and link.page.fb_page_id == fb_page_id:
                return link
        return None
    for link in links:
        if link.is_enabled and link.page is not None:
            return link
    return links[0]


async def verify_token(
    db: Session,
    token_id: int,
    payload: TokenVerifyRequest,
    graph_client: MetaGraphClient,
) -> TokenVerifyResponse:
    if not payload.test_post and not payload.test_insights:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cần chọn ít nhất 1 chế độ kiểm tra (Đăng bài thật hoặc Lấy dữ liệu thống kê).",
        )

    token = _load_token_full(db, token_id)
    if token.is_locked:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Token đang bị khóa. Hãy bấm Mở khóa trước khi kiểm tra lại.",
        )

    target_link = _select_target_page_link(token, payload.fb_page_id)
    now = _utcnow()

    if target_link is None or target_link.page is None:
        err_msg = (
            f"Không tìm thấy Fanpage '{payload.fb_page_id}' thuộc Token này."
            if payload.fb_page_id
            else "Token chưa quản lý Fanpage nào để thực hiện kiểm tra."
        )
        post_result = (
            PostCheckResult(status="failed", message=err_msg, checked_at=now)
            if payload.test_post
            else None
        )
        insights_result = (
            InsightsCheckResult(status="failed", message=err_msg, checked_at=now)
            if payload.test_insights
            else None
        )
        if payload.test_post:
            token.post_check_status = "failed"
            token.post_check_message = err_msg
            token.post_checked_at = now
        if payload.test_insights:
            token.insights_check_status = "failed"
            token.insights_check_message = err_msg
            token.insights_checked_at = now

        locked_now = False
        if payload.auto_lock_on_error:
            _lock_token(token, err_msg)
            locked_now = True
        db.commit()
        loaded = _load_token_full(db, token_id)
        return TokenVerifyResponse(
            token_id=loaded.id,
            token_name=loaded.name,
            success=False,
            locked_now=locked_now,
            post_check=post_result,
            insights_check=insights_result,
            token=_serialize_token(loaded),
        )

    page = target_link.page
    page_token = decrypt_secret(target_link.encrypted_page_access_token)
    failure_reasons: list[str] = []

    post_result: PostCheckResult | None = None
    if payload.test_post:
        checked_at = _utcnow()
        published_flag = payload.post_mode == "public"
        test_message = (
            f"[AutoReel Studio] Kiểm tra khả năng đăng bài tự động "
            f"({checked_at.strftime('%Y-%m-%d %H:%M:%S UTC')})"
        )
        try:
            post_id = await graph_client.publish_test_post(
                page_token,
                page.fb_page_id,
                test_message,
                published=published_flag,
            )
            deleted = False
            cleanup_note = ""
            if payload.auto_delete_post:
                try:
                    deleted = await graph_client.delete_post(page_token, post_id)
                    cleanup_note = " và đã tự động xóa sạch" if deleted else " (chưa xác nhận xóa)"
                except MetaGraphError as del_exc:
                    cleanup_note = f" (cảnh báo không tự xóa được: {del_exc.format_short()})"

            mode_label = "công khai" if published_flag else "bài ẩn"
            msg = f"Đăng bài thật ({mode_label}) thành công lên '{page.name}' (post_id: {post_id}){cleanup_note}."
            token.post_check_status = "passed"
            token.post_check_page_id = page.fb_page_id
            token.post_check_message = msg
            token.post_checked_at = checked_at
            post_result = PostCheckResult(
                status="passed",
                fb_page_id=page.fb_page_id,
                page_name=page.name,
                post_id=post_id,
                published=published_flag,
                deleted=deleted,
                message=msg,
                checked_at=checked_at,
            )
        except MetaGraphError as exc:
            err = f"Lỗi đăng bài lên '{page.name}': {exc.format_short()}"
            failure_reasons.append(err)
            token.post_check_status = "failed"
            token.post_check_page_id = page.fb_page_id
            token.post_check_message = err
            token.post_checked_at = checked_at
            post_result = PostCheckResult(
                status="failed",
                fb_page_id=page.fb_page_id,
                page_name=page.name,
                published=published_flag,
                deleted=False,
                message=err,
                error_code=exc.code,
                checked_at=checked_at,
            )

    insights_result: InsightsCheckResult | None = None
    if payload.test_insights:
        checked_at = _utcnow()
        try:
            probe = await graph_client.probe_page_insights(page_token, page.fb_page_id)
            samples = [InsightMetricSample(**item) for item in probe.sample_metrics]
            preview_text = ", ".join(f"{s.name}={s.value}" for s in samples[:3])
            msg = f"Đọc dữ liệu thống kê Page '{page.name}' thành công ({preview_text})."
            token.insights_check_status = "passed"
            token.insights_check_page_id = page.fb_page_id
            token.insights_check_message = msg
            token.insights_sample_json = json.dumps([s.model_dump() for s in samples])
            token.insights_checked_at = checked_at
            insights_result = InsightsCheckResult(
                status="passed",
                fb_page_id=page.fb_page_id,
                page_name=page.name,
                metrics_tested=probe.metrics_tested,
                sample_metrics=samples,
                message=msg,
                checked_at=checked_at,
            )
        except MetaGraphError as exc:
            err = f"Lỗi đọc thống kê Page '{page.name}': {exc.format_short()}"
            failure_reasons.append(err)
            token.insights_check_status = "failed"
            token.insights_check_page_id = page.fb_page_id
            token.insights_check_message = err
            token.insights_sample_json = None
            token.insights_checked_at = checked_at
            insights_result = InsightsCheckResult(
                status="failed",
                fb_page_id=page.fb_page_id,
                page_name=page.name,
                metrics_tested=[],
                sample_metrics=[],
                message=err,
                error_code=exc.code,
                checked_at=checked_at,
            )

    # Method A locking rule: lock only when a selected/executed check fails
    locked_now = False
    overall_success = len(failure_reasons) == 0
    if not overall_success:
        combined_reason = " | ".join(failure_reasons)
        token.last_error = combined_reason
        if payload.auto_lock_on_error:
            _lock_token(token, combined_reason)
            locked_now = True
    else:
        token.last_error = None
        token.status = "active"

    db.commit()
    loaded = _load_token_full(db, token_id)
    return TokenVerifyResponse(
        token_id=loaded.id,
        token_name=loaded.name,
        success=overall_success,
        locked_now=locked_now,
        post_check=post_result,
        insights_check=insights_result,
        token=_serialize_token(loaded),
    )


async def verify_tokens_batch(
    db: Session,
    payload: TokenBatchVerifyRequest,
    graph_client: MetaGraphClient,
) -> TokenBatchVerifyResponse:
    if not payload.test_post and not payload.test_insights:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cần chọn ít nhất 1 chế độ kiểm tra (Đăng bài thật hoặc Lấy dữ liệu thống kê).",
        )

    stmt = (
        select(FbToken)
        .options(
            selectinload(FbToken.group),
            selectinload(FbToken.page_links).selectinload(FbTokenPage.page),
        )
        .order_by(FbToken.id.asc())
    )
    if payload.token_ids:
        stmt = stmt.where(FbToken.id.in_(payload.token_ids))
    elif payload.group_id is not None:
        stmt = stmt.where(FbToken.group_id == payload.group_id)

    tokens = db.execute(stmt).scalars().all()
    results: list[TokenVerifyResponse] = []
    checked_count = 0
    passed_count = 0
    failed_count = 0
    locked_count = 0
    skipped_locked_count = 0

    single_req = TokenVerifyRequest(
        test_post=payload.test_post,
        post_mode=payload.post_mode,
        auto_delete_post=payload.auto_delete_post,
        test_insights=payload.test_insights,
        auto_lock_on_error=payload.auto_lock_on_error,
    )

    for token in tokens:
        if token.is_locked:
            if not payload.include_locked:
                skipped_locked_count += 1
                results.append(
                    TokenVerifyResponse(
                        token_id=token.id,
                        token_name=token.name,
                        success=False,
                        skipped=True,
                        skip_reason="Token đang bị khóa (đã tự động bỏ qua).",
                        locked_now=False,
                        token=_serialize_token(token),
                    )
                )
                continue
            _unlock_token(token)
            db.commit()

        checked_count += 1
        res = await verify_token(db, token.id, single_req, graph_client)
        results.append(res)
        if res.success:
            passed_count += 1
        else:
            failed_count += 1
            if res.locked_now:
                locked_count += 1

    return TokenBatchVerifyResponse(
        total_requested=len(tokens),
        checked_count=checked_count,
        passed_count=passed_count,
        failed_count=failed_count,
        locked_count=locked_count,
        skipped_locked_count=skipped_locked_count,
        results=results,
    )


# --- Token Pages & Master Pages Coverage ---


def list_token_pages(db: Session, token_id: int) -> list[TokenPageLinkOut]:
    token = _load_token_full(db, token_id)

    duplicate_fb_ids: set[str] = set()
    if token.group_id is not None:
        group_tokens = (
            db.execute(
                select(FbToken)
                .options(selectinload(FbToken.page_links).selectinload(FbTokenPage.page))
                .where(FbToken.group_id == token.group_id)
            )
            .scalars()
            .all()
        )
        counts: Counter[str] = Counter()
        for gt in group_tokens:
            for link in gt.page_links:
                if link.page:
                    counts[link.page.fb_page_id] += 1
        duplicate_fb_ids = {pid for pid, c in counts.items() if c > 1}

    items: list[TokenPageLinkOut] = []
    for link in sorted(
        token.page_links,
        key=lambda l: (l.page.name.lower() if l.page else ""),
    ):
        if link.page is None:
            continue
        items.append(
            TokenPageLinkOut(
                link_id=link.id,
                page_id=link.page.id,
                fb_page_id=link.page.fb_page_id,
                name=link.page.name,
                category=link.page.category,
                avatar_url=link.page.avatar_url,
                followers_count=link.page.followers_count,
                fan_count=link.page.fan_count,
                tasks=_loads_str_list(link.tasks_json),
                is_enabled=link.is_enabled,
                priority=int(link.priority or 1),
                role_label=_priority_role_label(int(link.priority or 1)),
                duplicate_in_group=link.page.fb_page_id in duplicate_fb_ids,
                last_synced_at=link.last_synced_at,
            )
        )
    return items


def toggle_token_page(db: Session, token_id: int, page_id: int, is_enabled: bool) -> TokenPageLinkOut:
    link = db.execute(
        select(FbTokenPage)
        .options(selectinload(FbTokenPage.page))
        .where(FbTokenPage.token_id == token_id, FbTokenPage.page_id == page_id)
    ).scalar_one_or_none()
    if link is None or link.page is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy liên kết Page thuộc Token này.",
        )
    link.is_enabled = is_enabled
    db.commit()
    db.refresh(link)

    all_pages = list_token_pages(db, token_id)
    for item in all_pages:
        if item.page_id == page_id:
            return item
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Page không tồn tại.")


def list_pages_overview(
    db: Session,
    *,
    expected_tokens: int = 1,
    group_id: int | None = None,
    coverage: str = "all",
    search: str | None = None,
) -> PagesOverviewResponse:
    if _purge_orphan_pages(db) > 0:
        db.commit()

    expected = max(1, expected_tokens)
    all_groups = (
        db.execute(select(FbTokenGroup).order_by(FbTokenGroup.sort_order.asc(), FbTokenGroup.id.asc()))
        .scalars()
        .all()
    )
    all_group_names = [g.name for g in all_groups]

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

    all_master: list[PageMasterOut] = []
    for page in pages:
        assignments: list[PageTokenAssignmentOut] = []
        group_counts: dict[str, int] = defaultdict(int)
        present_group_names: set[str] = set()
        enabled_count = 0
        active_count = 0
        locked_count = 0

        sorted_links = sorted(
            page.token_links,
            key=lambda lnk: (int(lnk.priority or 1), lnk.id),
        )
        for link in sorted_links:
            tok = link.token
            if tok is None:
                continue
            g_name = tok.group.name if tok.group else None
            if g_name:
                group_counts[g_name] += 1
                present_group_names.add(g_name)
            if link.is_enabled:
                enabled_count += 1
                if not tok.is_locked:
                    active_count += 1
            if tok.is_locked:
                locked_count += 1

            prio = int(link.priority or 1)
            assignments.append(
                PageTokenAssignmentOut(
                    token_id=tok.id,
                    token_name=tok.name,
                    group_id=tok.group_id,
                    group_name=g_name,
                    group_color=tok.group.color if tok.group else None,
                    app_label=tok.app_label,
                    is_enabled=link.is_enabled,
                    priority=prio,
                    role_label=_priority_role_label(prio),
                    is_locked=tok.is_locked,
                    locked_at=tok.locked_at,
                    post_check_status=tok.post_check_status,
                    insights_check_status=tok.insights_check_status,
                    tasks=_loads_str_list(link.tasks_json),
                )
            )

        duplicate_groups = sorted(name for name, c in group_counts.items() if c > 1)
        missing_groups = [name for name in all_group_names if name not in present_group_names]
        token_count = len(assignments)

        if duplicate_groups or token_count > expected:
            cov_status = "excess_or_duplicate"
        elif token_count == expected:
            cov_status = "complete"
        else:
            cov_status = "missing"

        all_master.append(
            PageMasterOut(
                id=page.id,
                fb_page_id=page.fb_page_id,
                name=page.name,
                category=page.category,
                avatar_url=page.avatar_url,
                avatar_auto_set_at=page.avatar_auto_set_at,
                followers_count=page.followers_count,
                fan_count=page.fan_count,
                token_count=token_count,
                enabled_token_count=enabled_count,
                active_token_count=active_count,
                locked_token_count=locked_count,
                expected_token_count=expected,
                coverage_status=cov_status,
                duplicate_group_names=duplicate_groups,
                missing_group_names=missing_groups,
                assignments=assignments,
            )
        )

    complete_count = sum(1 for p in all_master if p.coverage_status == "complete")
    missing_count = sum(1 for p in all_master if p.coverage_status == "missing")
    excess_count = sum(1 for p in all_master if p.coverage_status == "excess_or_duplicate")
    with_locked_count = sum(1 for p in all_master if p.locked_token_count > 0)

    filtered = all_master
    if group_id is not None:
        filtered = [p for p in filtered if any(a.group_id == group_id for a in p.assignments)]
    if coverage == "complete":
        filtered = [p for p in filtered if p.coverage_status == "complete"]
    elif coverage == "missing":
        filtered = [p for p in filtered if p.coverage_status == "missing"]
    elif coverage == "excess_or_duplicate":
        filtered = [p for p in filtered if p.coverage_status == "excess_or_duplicate"]
    elif coverage == "has_locked":
        filtered = [p for p in filtered if p.locked_token_count > 0]

    if search:
        q = search.strip().lower()
        filtered = [
            p
            for p in filtered
            if q in p.name.lower()
            or q in p.fb_page_id.lower()
            or (p.category and q in p.category.lower())
        ]

    return PagesOverviewResponse(
        expected_token_count=expected,
        total_pages=len(all_master),
        complete_count=complete_count,
        missing_count=missing_count,
        excess_or_duplicate_count=excess_count,
        pages_with_locked_tokens=with_locked_count,
        pages=filtered,
    )


def update_page_token_priorities(
    db: Session,
    page_id: int,
    payload: PageTokenPriorityUpdateRequest,
) -> PageMasterOut:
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

    links_by_token = {lnk.token_id: lnk for lnk in (page.token_links or [])}
    ordered_links: list[FbTokenPage] = []
    seen_tids: set[int] = set()
    for tid in payload.token_ids_in_order:
        if tid in links_by_token and tid not in seen_tids:
            ordered_links.append(links_by_token[tid])
            seen_tids.add(tid)

    # Append any remaining linked tokens preserving existing priority order
    remaining = sorted(
        [lnk for tid, lnk in links_by_token.items() if tid not in seen_tids],
        key=lambda lnk: (int(lnk.priority or 1), lnk.id),
    )
    ordered_links.extend(remaining)

    for idx, lnk in enumerate(ordered_links, start=1):
        lnk.priority = idx
    db.commit()

    overview = list_pages_overview(db, expected_tokens=1)
    for item in overview.pages:
        if item.id == page_id:
            return item
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy Fanpage.")


def promote_token_as_primary(db: Session, token_id: int) -> TokenPromotePrimaryResponse:
    token = _load_token_full(db, token_id)
    page_ids = [lnk.page_id for lnk in (token.page_links or [])]
    if not page_ids:
        return TokenPromotePrimaryResponse(
            token_id=token.id,
            token_name=token.name,
            updated_pages_count=0,
            message=f"Token '{token.name}' chưa quản lý Fanpage nào.",
        )

    all_links = (
        db.execute(
            select(FbTokenPage)
            .where(FbTokenPage.page_id.in_(page_ids))
            .order_by(FbTokenPage.page_id.asc(), FbTokenPage.priority.asc(), FbTokenPage.id.asc())
        )
        .scalars()
        .all()
    )
    by_page: dict[int, list[FbTokenPage]] = defaultdict(list)
    for lnk in all_links:
        by_page[lnk.page_id].append(lnk)

    updated_pages = 0
    for pid, plinks in by_page.items():
        target = next((l for l in plinks if l.token_id == token_id), None)
        if target is None:
            continue
        others = [l for l in plinks if l.token_id != token_id]
        ordered = [target, *others]
        changed = False
        for idx, lnk in enumerate(ordered, start=1):
            if lnk.priority != idx:
                lnk.priority = idx
                changed = True
        if changed:
            updated_pages += 1

    db.commit()
    return TokenPromotePrimaryResponse(
        token_id=token.id,
        token_name=token.name,
        updated_pages_count=updated_pages,
        message=f"Đã đặt '{token.name}' làm Token Chính (#1) cho {len(by_page)} Fanpage ({updated_pages} Page thay đổi thứ tự).",
    )


# --- Bulk Page Rename Background Jobs ---

_rename_tasks_by_id: dict[int, asyncio.Task[Any]] = {}
_rename_cancel_events: dict[int, asyncio.Event] = {}


def _format_rename_meta_error(exc: MetaGraphError) -> str:
    low = (exc.message or "").lower()
    if exc.code == 100 and ("name" in low or "parameter" in low or "not supported" in low):
        return (
            f"Meta Graph API không cho phép đổi tên trực tiếp trên Page này ({exc.format_short()}). "
            "Hãy bấm nút 'Mở cài đặt Page' để đổi tên trực tiếp trên giao diện Facebook."
        )
    if exc.code == 3 or "capability" in low:
        return (
            f"App Meta chưa có quyền đổi tên Fanpage qua API ({exc.format_short()}). "
            "Hãy dùng nút 'Mở cài đặt Page' để đổi tên nhanh."
        )
    if "60 days" in low or "7 days" in low or "limits on this page" in low:
        return f"Page đang trong thời gian hạn chế đổi tên của Facebook ({exc.format_short()})."
    return exc.format_short()


def _serialize_rename_job(job: FbPageRenameJob) -> PageRenameJobOut:
    raw_results: list[dict[str, Any]] = []
    try:
        parsed = json.loads(job.results_json or "[]")
        if isinstance(parsed, list):
            raw_results = [r for r in parsed if isinstance(r, dict)]
    except ValueError:
        raw_results = []

    items = [
        PageRenameItemResultOut(
            page_id=int(r.get("page_id") or 0),
            fb_page_id=str(r.get("fb_page_id") or ""),
            old_name=str(r.get("old_name") or ""),
            new_name=str(r.get("new_name") or ""),
            status=str(r.get("status") or "pending"),  # type: ignore[arg-type]
            token_used=r.get("token_used"),
            error_code=r.get("error_code"),
            error_message=r.get("error_message"),
        )
        for r in raw_results
    ]
    return PageRenameJobOut(
        id=job.id,
        status=job.status,  # type: ignore[arg-type]
        template_prefix=job.template_prefix,
        start_number=job.start_number,
        step=job.step,
        delay_min_seconds=job.delay_min_seconds,
        delay_max_seconds=job.delay_max_seconds,
        total_pages=job.total_pages,
        processed_pages=job.processed_pages,
        succeeded_pages=job.succeeded_pages,
        failed_pages=job.failed_pages,
        skipped_pages=job.skipped_pages,
        current_page_name=job.current_page_name,
        error_summary=job.error_summary,
        results=items,
        started_at=job.started_at,
        finished_at=job.finished_at,
        created_at=job.created_at,
        updated_at=job.updated_at,
    )


def _recover_orphaned_rename_jobs(db: Session) -> None:
    stuck = (
        db.execute(select(FbPageRenameJob).where(FbPageRenameJob.status.in_(("pending", "running"))))
        .scalars()
        .all()
    )
    changed = False
    now = _utcnow()
    for job in stuck:
        t = _rename_tasks_by_id.get(job.id)
        if t is not None and not t.done():
            continue
        job.status = "cancelled"
        job.current_page_name = None
        job.finished_at = now
        job.updated_at = now
        changed = True
    if changed:
        db.commit()


def get_page_rename_job(db: Session, job_id: int) -> PageRenameJobOut:
    _recover_orphaned_rename_jobs(db)
    job = db.get(FbPageRenameJob, job_id)
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy tiến trình đổi tên Fanpage.",
        )
    return _serialize_rename_job(job)


def get_latest_page_rename_job(db: Session) -> PageRenameJobOut | None:
    _recover_orphaned_rename_jobs(db)
    job = (
        db.execute(select(FbPageRenameJob).order_by(desc(FbPageRenameJob.id)).limit(1))
        .scalars()
        .first()
    )
    return _serialize_rename_job(job) if job is not None else None


def cancel_page_rename_job(db: Session, job_id: int) -> PageRenameJobOut:
    job = db.get(FbPageRenameJob, job_id)
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy tiến trình đổi tên Fanpage.",
        )
    ev = _rename_cancel_events.get(job_id)
    if ev is not None:
        ev.set()
    if job.status in ("pending", "running"):
        now = _utcnow()
        job.status = "cancelled"
        job.current_page_name = None
        job.finished_at = now
        job.updated_at = now
        db.commit()
        db.refresh(job)
    return _serialize_rename_job(job)


async def _sleep_rename_interruptible(job_id: int, seconds: float) -> bool:
    if seconds <= 0:
        return True
    ev = _rename_cancel_events.get(job_id)
    if ev is None:
        await asyncio.sleep(seconds)
        return True
    try:
        await asyncio.wait_for(ev.wait(), timeout=seconds)
        return False  # cancelled
    except asyncio.TimeoutError:
        return True


async def _run_page_rename_job(
    job_id: int,
    graph_client: MetaGraphClient,
    *,
    session_factory: sessionmaker | None = None,
    skip_delays: bool = False,
) -> None:
    factory = session_factory or SessionLocal
    cancel_ev = _rename_cancel_events.setdefault(job_id, asyncio.Event())

    try:
        with factory() as db:
            job = db.get(FbPageRenameJob, job_id)
            if job is None or job.status == "cancelled" or cancel_ev.is_set():
                return
            job.status = "running"
            job.started_at = _utcnow()
            job.updated_at = _utcnow()
            delay_min = max(0, int(job.delay_min_seconds))
            delay_max = max(delay_min, int(job.delay_max_seconds))
            results: list[dict[str, Any]] = json.loads(job.results_json or "[]")
            db.commit()

        locked_token_ids: set[int] = set()
        halted_error: str | None = None

        for idx, entry in enumerate(results):
            if cancel_ev.is_set():
                entry["status"] = "skipped"
                entry["error_message"] = "Đã hủy bởi người dùng."
                continue

            if halted_error is not None:
                entry["status"] = "skipped"
                entry["error_message"] = halted_error
                continue

            if idx > 0 and not skip_delays and delay_max > 0:
                wait_s = random.uniform(delay_min, delay_max)
                if not await _sleep_rename_interruptible(job_id, wait_s):
                    entry["status"] = "skipped"
                    entry["error_message"] = "Đã hủy bởi người dùng."
                    continue

            page_id = int(entry["page_id"])
            new_name = str(entry["new_name"]).strip()
            old_name = str(entry["old_name"])

            entry["status"] = "running"
            with factory() as db:
                job = db.get(FbPageRenameJob, job_id)
                if job is None or job.status == "cancelled":
                    return
                job.current_page_name = f"{old_name} → {new_name}"
                job.results_json = json.dumps(results, ensure_ascii=False)
                job.updated_at = _utcnow()
                db.commit()

                page = db.execute(
                    select(FbPage)
                    .options(
                        selectinload(FbPage.token_links).selectinload(FbTokenPage.token)
                    )
                    .where(FbPage.id == page_id)
                ).scalar_one_or_none()

                if page is None:
                    entry["status"] = "skipped"
                    entry["error_message"] = "Fanpage không còn tồn tại trong hệ thống."
                    continue

                if page.name.strip() == new_name:
                    entry["status"] = "skipped"
                    entry["error_message"] = "Tên mới trùng với tên hiện tại của Page."
                    continue

                sorted_links = sorted(
                    [
                        lnk
                        for lnk in (page.token_links or [])
                        if lnk.is_enabled
                        and lnk.token is not None
                        and not lnk.token.is_locked
                        and lnk.token.id not in locked_token_ids
                    ],
                    key=lambda lnk: (int(lnk.priority or 1), lnk.id),
                )
                candidates = [
                    {
                        "token_id": lnk.token.id,
                        "token_name": lnk.token.name,
                        "page_token": decrypt_secret(lnk.encrypted_page_access_token),
                    }
                    for lnk in sorted_links
                    if lnk.token is not None
                ]
                fb_page_id = page.fb_page_id

            if not candidates:
                entry["status"] = "failed"
                entry["error_message"] = "Fanpage không có Token đang hoạt động (không bị khóa) để đổi tên."
                continue

            renamed_ok = False
            for cand_idx, cand in enumerate(candidates):
                cand_tid = int(cand["token_id"])
                cand_tname = str(cand["token_name"])
                cand_ptoken = str(cand["page_token"])

                if cand_tid in locked_token_ids:
                    continue

                cd = meta_rate_guard.get_cooldown(cand_ptoken)
                if cd is not None:
                    locked_token_ids.add(cand_tid)
                    if cand_idx + 1 < len(candidates):
                        continue
                    entry["status"] = "failed"
                    entry["error_code"] = 613
                    entry["error_message"] = f"Token '{cand_tname}' đang tạm nghỉ bảo vệ tốc độ Meta ({cd.reason})."
                    halted_error = f"Dừng tiến trình để bảo vệ Token khỏi giới hạn Meta ({cd.reason})."
                    break

                try:
                    await graph_client.rename_page(cand_ptoken, fb_page_id, new_name)
                    renamed_ok = True
                    entry["status"] = "succeeded"
                    entry["token_used"] = cand_tname
                    entry["error_code"] = None
                    entry["error_message"] = None
                    with factory() as db:
                        p_row = db.get(FbPage, page_id)
                        if p_row is not None:
                            p_row.name = new_name
                            p_row.updated_at = _utcnow()
                        bm_rows = (
                            db.execute(select(FbBmPage).where(FbBmPage.fb_page_id == fb_page_id))
                            .scalars()
                            .all()
                        )
                        for bm_p in bm_rows:
                            bm_p.name = new_name
                            bm_p.updated_at = _utcnow()
                        db.commit()
                    break
                except MetaGraphError as exc:
                    entry["token_used"] = cand_tname
                    entry["error_code"] = exc.code
                    entry["error_message"] = _format_rename_meta_error(exc)

                    # Only lock token & failover on fatal auth (#190/#102) or Circuit Breaker (#368/#4/#17/#32/#613)
                    is_fatal_token_err = (
                        exc.code in AUTH_FATAL_ERROR_CODES or is_circuit_breaker_error(exc)
                    )
                    if is_fatal_token_err:
                        locked_token_ids.add(cand_tid)
                        with factory() as db:
                            tok = db.get(FbToken, cand_tid)
                            if tok is not None:
                                _lock_token(tok, f"Lỗi đổi tên Page: {exc.format_short()}", source="page_rename")
                                db.commit()
                        if cand_idx + 1 < len(candidates):
                            continue
                        if is_circuit_breaker_error(exc):
                            halted_error = f"Dừng khẩn cấp do Circuit Breaker từ Meta ({exc.format_short()})."
                    # For Page-level/Meta-unsupported errors (#100/#200/#3/60-day limit): do NOT lock token!
                    entry["status"] = "failed"
                    break
                except Exception as exc:
                    entry["token_used"] = cand_tname
                    entry["status"] = "failed"
                    entry["error_message"] = str(exc)
                    break

            if not renamed_ok and entry["status"] == "running":
                entry["status"] = "failed"

            with factory() as db:
                job = db.get(FbPageRenameJob, job_id)
                if job is not None:
                    job.processed_pages = sum(1 for r in results if r["status"] in ("succeeded", "failed", "skipped"))
                    job.succeeded_pages = sum(1 for r in results if r["status"] == "succeeded")
                    job.failed_pages = sum(1 for r in results if r["status"] == "failed")
                    job.skipped_pages = sum(1 for r in results if r["status"] == "skipped")
                    job.results_json = json.dumps(results, ensure_ascii=False)
                    job.updated_at = _utcnow()
                    db.commit()

        # Finalize job
        with factory() as db:
            job = db.get(FbPageRenameJob, job_id)
            if job is not None:
                for r in results:
                    if r["status"] in ("pending", "running"):
                        r["status"] = "skipped"
                        r["error_message"] = r.get("error_message") or "Đã dừng tiến trình."
                job.processed_pages = sum(1 for r in results if r["status"] in ("succeeded", "failed", "skipped"))
                job.succeeded_pages = sum(1 for r in results if r["status"] == "succeeded")
                job.failed_pages = sum(1 for r in results if r["status"] == "failed")
                job.skipped_pages = sum(1 for r in results if r["status"] == "skipped")
                job.results_json = json.dumps(results, ensure_ascii=False)
                job.current_page_name = None
                job.error_summary = halted_error
                if cancel_ev.is_set() or job.status == "cancelled":
                    job.status = "cancelled"
                elif job.failed_pages == 0 and job.succeeded_pages > 0:
                    job.status = "completed"
                elif job.succeeded_pages > 0:
                    job.status = "partial"
                elif job.failed_pages > 0:
                    job.status = "failed"
                else:
                    job.status = "completed"
                job.finished_at = _utcnow()
                job.updated_at = _utcnow()
                db.commit()
    finally:
        _rename_cancel_events.pop(job_id, None)


async def start_page_rename_job(
    db: Session,
    payload: PageRenameJobCreateRequest,
    graph_client: MetaGraphClient,
    *,
    inline: bool = False,
) -> PageRenameJobOut:
    page_ids = list(dict.fromkeys(it.page_id for it in payload.items))
    pages = (
        db.execute(select(FbPage).where(FbPage.id.in_(page_ids)))
        .scalars()
        .all()
    )
    pages_by_id = {p.id: p for p in pages}

    initial_results: list[dict[str, Any]] = []
    seen_pids: set[int] = set()
    for item in payload.items:
        if item.page_id in seen_pids:
            continue
        p = pages_by_id.get(item.page_id)
        if p is None:
            continue
        seen_pids.add(item.page_id)
        cleaned_name = item.new_name.strip()
        if len(cleaned_name) < 2:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Tên mới cho Fanpage '{p.name}' phải có ít nhất 2 ký tự.",
            )
        initial_results.append(
            {
                "page_id": p.id,
                "fb_page_id": p.fb_page_id,
                "old_name": p.name,
                "new_name": cleaned_name,
                "status": "pending",
                "token_used": None,
                "error_code": None,
                "error_message": None,
            }
        )

    if not initial_results:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Không tìm thấy Fanpage hợp lệ nào trong danh sách đổi tên.",
        )

    delay_min = max(0, int(payload.delay_min_seconds))
    delay_max = max(delay_min, int(payload.delay_max_seconds))

    job = FbPageRenameJob(
        status="pending",
        template_prefix=(payload.template_prefix or "").strip() or None,
        start_number=payload.start_number,
        step=max(1, int(payload.step or 1)),
        delay_min_seconds=delay_min,
        delay_max_seconds=delay_max,
        total_pages=len(initial_results),
        processed_pages=0,
        succeeded_pages=0,
        failed_pages=0,
        skipped_pages=0,
        results_json=json.dumps(initial_results, ensure_ascii=False),
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    job_id = job.id

    if inline:
        inline_factory = sessionmaker(bind=db.get_bind(), autoflush=False, autocommit=False)
        await _run_page_rename_job(
            job_id, graph_client, session_factory=inline_factory, skip_delays=True
        )
        db.expire_all()
        return get_page_rename_job(db, job_id)

    _rename_cancel_events[job_id] = asyncio.Event()
    bg_factory = sessionmaker(bind=db.get_bind(), autoflush=False, autocommit=False)
    task = asyncio.create_task(
        _run_page_rename_job(job_id, graph_client, session_factory=bg_factory, skip_delays=False)
    )
    _rename_tasks_by_id[job_id] = task

    def _cleanup(t: asyncio.Task[Any]) -> None:
        if _rename_tasks_by_id.get(job_id) is t:
            _rename_tasks_by_id.pop(job_id, None)

    task.add_done_callback(_cleanup)
    return _serialize_rename_job(job)

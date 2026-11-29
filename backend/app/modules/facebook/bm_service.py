import asyncio
from datetime import datetime, timezone
import json
import random
import re
from typing import Any
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import decrypt_secret, encrypt_secret, hash_secret, mask_secret
from app.modules.facebook.bm_client import (
    DEFAULT_APP_TASKS,
    DEFAULT_PAGE_TASKS,
    MetaBmClient,
    is_action_block_error,
)
from app.modules.facebook.graph_client import MetaGraphError
from app.modules.facebook.models import FbBmApp, FbBmConnection, FbBmPage, FbBmSystemUser
from app.modules.facebook.schemas import (
    BmAppAssignedUserOut,
    BmAppCreateRequest,
    BmAppOut,
    BmAppSecretSaveRequest,
    BmAppUserActionRequest,
    BmConnectionCreate,
    BmConnectionOut,
    BmConnectionUpdate,
    BmGenTokenRequest,
    BmGenTokenResponse,
    BmPageAssignedUserOut,
    BmPageExcludeRequest,
    BmPageMutationItemResult,
    BmPageOut,
    BmPagesBatchResultOut,
    BmPagesBulkAssignRequest,
    BmPagesBulkExcludeRequest,
    BmPagesBulkRemoveRequest,
    BmSyncResponse,
    BmSystemUserAppAssetOut,
    BmSystemUserCreateRequest,
    BmSystemUserOut,
    BmSystemUserPageAssetOut,
)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _loads_json(raw: str | None, fallback: Any) -> Any:
    if not raw:
        return fallback
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        return fallback


def _get_bm_or_404(db: Session, bm_id: int) -> FbBmConnection:
    conn = db.get(FbBmConnection, bm_id)
    if conn is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy kết nối Business Manager.",
        )
    return conn


def _serialize_connection(db: Session, conn: FbBmConnection) -> BmConnectionOut:
    scopes = [str(s) for s in _loads_json(conn.granted_scopes_json, [])]
    sys_users = (
        db.execute(select(FbBmSystemUser).where(FbBmSystemUser.bm_id == conn.id))
        .scalars()
        .all()
    )
    apps = db.execute(select(FbBmApp).where(FbBmApp.bm_id == conn.id)).scalars().all()
    pages = db.execute(select(FbBmPage).where(FbBmPage.bm_id == conn.id)).scalars().all()

    excluded_c = 0
    unassigned_c = 0
    for p in pages:
        if p.is_excluded:
            excluded_c += 1
        elif len(_loads_json(p.assigned_users_json, [])) == 0:
            unassigned_c += 1

    return BmConnectionOut(
        id=conn.id,
        name=conn.name,
        business_id=conn.business_id,
        business_name=conn.business_name,
        admin_fb_user_id=conn.admin_fb_user_id,
        admin_fb_user_name=conn.admin_fb_user_name,
        admin_role=conn.admin_role,
        primary_app_id=conn.primary_app_id,
        primary_app_name=conn.primary_app_name,
        masked_token=conn.masked_token,
        granted_scopes=scopes,
        status=conn.status,
        is_locked=bool(conn.is_locked),
        lock_reason=conn.lock_reason,
        last_error=conn.last_error,
        last_synced_at=conn.last_synced_at,
        total_system_users=len(sys_users),
        total_apps=len(apps),
        total_pages=len(pages),
        unassigned_pages_count=unassigned_c,
        excluded_pages_count=excluded_c,
        created_at=conn.created_at,
        updated_at=conn.updated_at,
    )


def _extract_business_id(raw_value: str | None) -> str | None:
    raw = (raw_value or "").strip()
    if not raw:
        return None
    # Support pasting a full Meta Business Suite / Business Settings URL containing ?business_id=...
    match = re.search(r"[?&#]business_id=(\d+)", raw, flags=re.IGNORECASE)
    if match:
        return match.group(1)
    if raw.isdigit():
        return raw
    return raw


async def _validate_admin_token_and_resolve_bm(
    raw_token: str,
    bm_client: MetaBmClient,
    *,
    requested_business_id: str | None = None,
) -> dict[str, Any]:
    try:
        uid, uname = await bm_client.fetch_me(raw_token)
        scopes = await bm_client.fetch_permissions(raw_token)
    except MetaGraphError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Không xác thực được Admin System User Token: {exc.format_short()}",
        ) from exc

    if scopes and "business_management" not in scopes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Token thiếu quyền 'business_management'. Vui lòng tạo lại Token có quyền quản lý Business Manager.",
        )

    bid = _extract_business_id(requested_business_id)
    if bid and bid == uid:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"ID '{bid}' bạn nhập là ID của Người dùng hệ thống ('{uname}'), KHÔNG phải Business ID của BM. "
                "Vui lòng mở Cài đặt doanh nghiệp (Business Settings) trên Meta và copy dãy số sau '?business_id=...' "
                "trên thanh địa chỉ trình duyệt (hoặc dán nguyên link URL đó vào ô Business ID)."
            ),
        )

    bname = ""
    if bid:
        try:
            bid, bname = await bm_client.fetch_business_detail(raw_token, bid)
        except MetaGraphError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Không truy cập được Business ID '{bid}': {exc.format_short()}",
            ) from exc
    else:
        try:
            businesses = [
                (b_id, b_name)
                for b_id, b_name in await bm_client.fetch_businesses(raw_token)
                if b_id != uid
            ]
        except MetaGraphError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Không tự dò được BM từ token: {exc.format_short()}. "
                    "Vui lòng nhập Business ID lấy từ '?business_id=...' trên URL Business Settings."
                ),
            ) from exc
        if not businesses:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    "Meta không trả về Business ID qua /me/businesses cho System User Token này. "
                    "Vui lòng mở Business Settings trên Meta, copy dãy số sau '?business_id=...' trên URL (hoặc dán nguyên URL vào ô Business ID)."
                ),
            )
        bid, bname = businesses[0]

    # Verify ADMIN role inside BM
    try:
        sys_users = await bm_client.fetch_system_users(raw_token, bid)
    except MetaGraphError as exc:
        if "system_users" in exc.message or exc.code == 100:
            if bname.strip().lower() == uname.strip().lower():
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        f"ID '{bid}' chính là ID của System User '{uname}', KHÔNG phải ID Business Manager (BM). "
                        "Hãy mở Cài đặt doanh nghiệp -> Thông tin doanh nghiệp (Business Info) để lấy 'ID Business Manager', "
                        "hoặc copy dãy số sau '?business_id=...' trên thanh địa chỉ URL trình duyệt."
                    ),
                ) from exc
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"ID '{bid}' ('{bname}') không phải là ID Business Manager hợp lệ "
                    "(Meta từ chối trường system_users — rất có thể đây là ID System User, App hoặc Fanpage). "
                    "Vui lòng kiểm tra lại và lấy đúng dãy số sau '?business_id=...' trên URL Business Settings."
                ),
            ) from exc
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Không truy cập được danh sách Người dùng hệ thống của BM '{bname}': {exc.format_short()}",
        ) from exc

    matched_su = next((su for su in sys_users if su.fb_system_user_id == uid), None)
    if matched_su is None:
        # /me returns the app-scoped System User ID (e.g. 122098...), whereas /{business_id}/system_users
        # may return the business-scoped System User ID (e.g. 615970...). Fall back to unique exact name match.
        name_matches = [
            su for su in sys_users if su.name.strip().lower() == uname.strip().lower()
        ]
        if len(name_matches) == 1:
            matched_su = name_matches[0]
            uid = matched_su.fb_system_user_id

    if matched_su is None or matched_su.role.upper() != "ADMIN":
        detected_role = matched_su.role if matched_su else "UNKNOWN"
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Token của '{uname}' chỉ có vai trò '{detected_role}' trong BM '{bname}'. "
                "Tab này bắt buộc dùng System User vai trò ADMIN."
            ),
        )

    app_info = await bm_client.fetch_token_app_info(raw_token)
    return {
        "uid": uid,
        "uname": uname,
        "scopes": scopes,
        "business_id": bid,
        "business_name": bname,
        "role": matched_su.role.upper(),
        "primary_app": app_info,
        "system_users": sys_users,
    }


async def _run_full_bm_sync(
    db: Session,
    conn: FbBmConnection,
    raw_token: str,
    bm_client: MetaBmClient,
    *,
    prefetched_system_users: list[Any] | None = None,
) -> BmSyncResponse:
    now = _utcnow()
    bid = conn.business_id

    sys_users = (
        prefetched_system_users
        if prefetched_system_users is not None
        else await bm_client.fetch_system_users(raw_token, bid)
    )
    remote_apps = await bm_client.fetch_bm_apps(raw_token, bid)
    # Also ensure the primary_app is present in apps list if Meta omitted it from owned/client
    if conn.primary_app_id and not any(a.fb_app_id == conn.primary_app_id for a in remote_apps):
        app_detail = await bm_client.fetch_token_app_info(raw_token)
        if app_detail is not None:
            remote_apps.append(app_detail)

    remote_pages = await bm_client.fetch_bm_pages(raw_token, bid)

    # Fetch assigned_pages per System User (O(S) instead of O(P)) -> build Page <-> SU matrix!
    su_pages_map: dict[str, list[str]] = {}
    page_users_map: dict[str, list[dict[str, Any]]] = {}
    for su in sys_users:
        su_id = su.fb_system_user_id
        assigned = await bm_client.fetch_system_user_assigned_pages(raw_token, su_id, bid)
        su_pids: list[str] = []
        for pid, tasks in assigned:
            su_pids.append(pid)
            page_users_map.setdefault(pid, []).append({"user_id": su_id, "tasks": tasks})
        su_pages_map[su_id] = su_pids

    # Fetch assigned_users per App -> build App <-> SU matrix!
    su_apps_map: dict[str, list[str]] = {}
    existing_apps = {
        a.fb_app_id: a
        for a in db.execute(select(FbBmApp).where(FbBmApp.bm_id == conn.id)).scalars().all()
    }
    # Keep manually added apps as well so we don't drop them unless deleted
    seen_app_ids: set[str] = set()
    for app_item in remote_apps:
        seen_app_ids.add(app_item.fb_app_id)
        assigned_app_users = await bm_client.fetch_app_assigned_users(
            raw_token, app_item.fb_app_id, bid
        )
        for au in assigned_app_users:
            su_apps_map.setdefault(au["user_id"], []).append(app_item.fb_app_id)

        row = existing_apps.get(app_item.fb_app_id)
        if row is None:
            row = FbBmApp(
                bm_id=conn.id,
                fb_app_id=app_item.fb_app_id,
                name=app_item.name,
                ownership_type=app_item.ownership_type,
                link=app_item.link,
                icon_url=app_item.icon_url,
                assigned_users_json=json.dumps(assigned_app_users, ensure_ascii=False),
                last_synced_at=now,
            )
            db.add(row)
        else:
            row.name = app_item.name
            row.ownership_type = app_item.ownership_type
            row.link = app_item.link
            row.icon_url = app_item.icon_url
            row.assigned_users_json = json.dumps(assigned_app_users, ensure_ascii=False)
            row.last_synced_at = now

    for app_id, row in existing_apps.items():
        if app_id not in seen_app_ids and row.ownership_type == "manual":
            assigned_app_users = await bm_client.fetch_app_assigned_users(raw_token, app_id, bid)
            for au in assigned_app_users:
                su_apps_map.setdefault(au["user_id"], []).append(app_id)
            row.assigned_users_json = json.dumps(assigned_app_users, ensure_ascii=False)
            row.last_synced_at = now
        elif app_id not in seen_app_ids:
            db.delete(row)

    # Upsert System Users
    existing_sus = {
        su.fb_system_user_id: su
        for su in db.execute(select(FbBmSystemUser).where(FbBmSystemUser.bm_id == conn.id))
        .scalars()
        .all()
    }
    seen_su_ids: set[str] = set()
    for su in sys_users:
        seen_su_ids.add(su.fb_system_user_id)
        row = existing_sus.get(su.fb_system_user_id)
        p_ids = su_pages_map.get(su.fb_system_user_id, [])
        a_ids = su_apps_map.get(su.fb_system_user_id, [])
        if row is None:
            row = FbBmSystemUser(
                bm_id=conn.id,
                fb_system_user_id=su.fb_system_user_id,
                name=su.name,
                role=su.role,
                meta_created_time=su.created_time,
                assigned_page_ids_json=json.dumps(p_ids),
                assigned_app_ids_json=json.dumps(a_ids),
                last_synced_at=now,
            )
            db.add(row)
        else:
            row.name = su.name
            row.role = su.role
            row.meta_created_time = su.created_time
            row.assigned_page_ids_json = json.dumps(p_ids)
            row.assigned_app_ids_json = json.dumps(a_ids)
            row.last_synced_at = now

    for su_id, row in existing_sus.items():
        if su_id not in seen_su_ids:
            db.delete(row)

    # Upsert BM Pages (STRICTLY preserve local is_excluded / excluded_at / excluded_reason!)
    existing_pages = {
        p.fb_page_id: p
        for p in db.execute(select(FbBmPage).where(FbBmPage.bm_id == conn.id)).scalars().all()
    }
    seen_page_ids: set[str] = set()
    for rp in remote_pages:
        seen_page_ids.add(rp.fb_page_id)
        assigned_users = page_users_map.get(rp.fb_page_id, [])
        row = existing_pages.get(rp.fb_page_id)
        if row is None:
            row = FbBmPage(
                bm_id=conn.id,
                fb_page_id=rp.fb_page_id,
                name=rp.name,
                category=rp.category,
                avatar_url=rp.avatar_url,
                followers_count=rp.followers_count,
                fan_count=rp.fan_count,
                ownership_type=rp.ownership_type,
                assigned_users_json=json.dumps(assigned_users, ensure_ascii=False),
                last_synced_at=now,
            )
            db.add(row)
        else:
            row.name = rp.name
            row.category = rp.category
            row.avatar_url = rp.avatar_url
            row.followers_count = rp.followers_count
            row.fan_count = rp.fan_count
            row.ownership_type = rp.ownership_type
            row.assigned_users_json = json.dumps(assigned_users, ensure_ascii=False)
            row.last_synced_at = now

    for pid, row in existing_pages.items():
        if pid not in seen_page_ids:
            db.delete(row)

    conn.last_synced_at = now
    conn.last_error = None
    conn.is_locked = False
    conn.status = "active"
    conn.lock_reason = None
    db.commit()

    out = _serialize_connection(db, conn)
    return BmSyncResponse(
        connection=out,
        system_users_count=out.total_system_users,
        apps_count=out.total_apps,
        pages_count=out.total_pages,
        unassigned_pages_count=out.unassigned_pages_count,
        excluded_pages_count=out.excluded_pages_count,
        message=(
            f"Đã quét BM '{conn.business_name}': {out.total_system_users} System User, "
            f"{out.total_apps} App, {out.total_pages} Page ({out.unassigned_pages_count} chưa chỉ định)."
        ),
    )


# --- Connections CRUD & Sync ---


def list_bm_connections(db: Session) -> list[BmConnectionOut]:
    rows = db.execute(select(FbBmConnection).order_by(FbBmConnection.id.desc())).scalars().all()
    return [_serialize_connection(db, c) for c in rows]


async def create_bm_connection(
    db: Session, payload: BmConnectionCreate, bm_client: MetaBmClient
) -> BmSyncResponse:
    raw_token = payload.access_token.strip()
    info = await _validate_admin_token_and_resolve_bm(
        raw_token, bm_client, requested_business_id=payload.business_id
    )

    existing = db.execute(
        select(FbBmConnection).where(FbBmConnection.business_id == info["business_id"])
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"BM '{info['business_name']}' ({info['business_id']}) đã được kết nối dưới tên '{existing.name}'.",
        )

    primary_app = info["primary_app"]
    conn = FbBmConnection(
        name=(payload.name or "").strip() or info["business_name"],
        business_id=info["business_id"],
        business_name=info["business_name"],
        admin_fb_user_id=info["uid"],
        admin_fb_user_name=info["uname"],
        admin_role=info["role"],
        primary_app_id=primary_app.fb_app_id if primary_app else None,
        primary_app_name=primary_app.name if primary_app else None,
        token_hash=hash_secret(raw_token),
        encrypted_token=encrypt_secret(raw_token),
        masked_token=mask_secret(raw_token),
        granted_scopes_json=json.dumps(info["scopes"]),
        status="active",
        is_locked=False,
    )
    db.add(conn)
    db.commit()
    db.refresh(conn)

    try:
        return await _run_full_bm_sync(
            db, conn, raw_token, bm_client, prefetched_system_users=info["system_users"]
        )
    except MetaGraphError as exc:
        conn.last_error = exc.format_short()
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Kết nối BM thành công nhưng lỗi khi quét tài sản: {exc.format_short()}",
        ) from exc


async def update_bm_connection(
    db: Session, bm_id: int, payload: BmConnectionUpdate, bm_client: MetaBmClient
) -> BmConnectionOut:
    conn = _get_bm_or_404(db, bm_id)
    if payload.name is not None:
        conn.name = payload.name.strip()
    if payload.access_token is not None:
        raw_token = payload.access_token.strip()
        info = await _validate_admin_token_and_resolve_bm(
            raw_token, bm_client, requested_business_id=conn.business_id
        )
        conn.admin_fb_user_id = info["uid"]
        conn.admin_fb_user_name = info["uname"]
        conn.admin_role = info["role"]
        conn.primary_app_id = info["primary_app"].fb_app_id if info["primary_app"] else conn.primary_app_id
        conn.primary_app_name = info["primary_app"].name if info["primary_app"] else conn.primary_app_name
        conn.token_hash = hash_secret(raw_token)
        conn.encrypted_token = encrypt_secret(raw_token)
        conn.masked_token = mask_secret(raw_token)
        conn.granted_scopes_json = json.dumps(info["scopes"])
        conn.is_locked = False
        conn.status = "active"
        conn.lock_reason = None
        conn.last_error = None
    db.commit()
    db.refresh(conn)
    return _serialize_connection(db, conn)


def delete_bm_connection(db: Session, bm_id: int) -> None:
    conn = _get_bm_or_404(db, bm_id)
    db.delete(conn)
    db.commit()


async def sync_bm_connection(
    db: Session, bm_id: int, bm_client: MetaBmClient
) -> BmSyncResponse:
    conn = _get_bm_or_404(db, bm_id)
    raw_token = decrypt_secret(conn.encrypted_token)
    try:
        return await _run_full_bm_sync(db, conn, raw_token, bm_client)
    except MetaGraphError as exc:
        err = exc.format_short()
        conn.last_error = err
        if exc.is_auth_error:
            conn.is_locked = True
            conn.status = "locked"
            conn.lock_reason = err
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Lỗi khi quét lại BM: {err}",
        ) from exc


# --- System Users + Assets + Gen Token ---


def list_bm_system_users(db: Session, bm_id: int) -> list[BmSystemUserOut]:
    _get_bm_or_404(db, bm_id)
    sus = (
        db.execute(
            select(FbBmSystemUser)
            .where(FbBmSystemUser.bm_id == bm_id)
            .order_by(FbBmSystemUser.role.asc(), FbBmSystemUser.name.asc())
        )
        .scalars()
        .all()
    )
    pages_by_pid = {
        p.fb_page_id: p
        for p in db.execute(select(FbBmPage).where(FbBmPage.bm_id == bm_id)).scalars().all()
    }
    apps_by_aid = {
        a.fb_app_id: a
        for a in db.execute(select(FbBmApp).where(FbBmApp.bm_id == bm_id)).scalars().all()
    }

    # Build quick lookup from page_users & app_users for accurate tasks per SU
    page_tasks_for: dict[tuple[str, str], list[str]] = {}
    for p in pages_by_pid.values():
        for au in _loads_json(p.assigned_users_json, []):
            if isinstance(au, dict) and au.get("user_id"):
                page_tasks_for[(str(au["user_id"]), p.fb_page_id)] = [
                    str(t) for t in (au.get("tasks") or [])
                ]

    app_tasks_for: dict[tuple[str, str], list[str]] = {}
    for a in apps_by_aid.values():
        for au in _loads_json(a.assigned_users_json, []):
            if isinstance(au, dict) and au.get("user_id"):
                app_tasks_for[(str(au["user_id"]), a.fb_app_id)] = [
                    str(t) for t in (au.get("tasks") or [])
                ]

    result: list[BmSystemUserOut] = []
    for su in sus:
        pids = [str(pid) for pid in _loads_json(su.assigned_page_ids_json, [])]
        aids = [str(aid) for aid in _loads_json(su.assigned_app_ids_json, [])]

        page_assets: list[BmSystemUserPageAssetOut] = []
        for pid in pids:
            p_row = pages_by_pid.get(pid)
            page_assets.append(
                BmSystemUserPageAssetOut(
                    fb_page_id=pid,
                    name=p_row.name if p_row else f"Page {pid}",
                    followers_count=p_row.followers_count if p_row else 0,
                    ownership_type=p_row.ownership_type if p_row else "owned",
                    tasks=page_tasks_for.get((su.fb_system_user_id, pid), []),
                    is_excluded=bool(p_row.is_excluded) if p_row else False,
                )
            )
        page_assets.sort(key=lambda x: (-x.followers_count, x.name.lower()))

        app_assets: list[BmSystemUserAppAssetOut] = []
        for aid in aids:
            a_row = apps_by_aid.get(aid)
            app_assets.append(
                BmSystemUserAppAssetOut(
                    fb_app_id=aid,
                    name=a_row.name if a_row else f"App {aid}",
                    ownership_type=a_row.ownership_type if a_row else "owned",
                    tasks=app_tasks_for.get((su.fb_system_user_id, aid), []),
                )
            )

        result.append(
            BmSystemUserOut(
                id=su.id,
                bm_id=su.bm_id,
                fb_system_user_id=su.fb_system_user_id,
                name=su.name,
                role=su.role,
                meta_created_time=su.meta_created_time,
                pages_count=len(page_assets),
                apps_count=len(app_assets),
                pages=page_assets,
                apps=app_assets,
                last_synced_at=su.last_synced_at,
            )
        )
    return result


async def create_bm_system_user(
    db: Session,
    bm_id: int,
    payload: BmSystemUserCreateRequest,
    bm_client: MetaBmClient,
) -> BmSystemUserOut:
    conn = _get_bm_or_404(db, bm_id)
    raw_token = decrypt_secret(conn.encrypted_token)
    try:
        created = await bm_client.create_system_user(
            raw_token, conn.business_id, payload.name.strip(), payload.role
        )
    except MetaGraphError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Không tạo được Người dùng hệ thống trên BM: {exc.format_short()}",
        ) from exc

    row = FbBmSystemUser(
        bm_id=conn.id,
        fb_system_user_id=created.fb_system_user_id,
        name=created.name,
        role=created.role,
        meta_created_time=created.created_time,
        assigned_page_ids_json="[]",
        assigned_app_ids_json="[]",
        last_synced_at=_utcnow(),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return BmSystemUserOut(
        id=row.id,
        bm_id=row.bm_id,
        fb_system_user_id=row.fb_system_user_id,
        name=row.name,
        role=row.role,
        meta_created_time=row.meta_created_time,
        pages_count=0,
        apps_count=0,
        pages=[],
        apps=[],
        last_synced_at=row.last_synced_at,
    )


async def generate_bm_system_user_token(
    db: Session,
    bm_id: int,
    fb_system_user_id: str,
    payload: BmGenTokenRequest,
    bm_client: MetaBmClient,
) -> BmGenTokenResponse:
    conn = _get_bm_or_404(db, bm_id)
    su = db.execute(
        select(FbBmSystemUser).where(
            FbBmSystemUser.bm_id == bm_id,
            FbBmSystemUser.fb_system_user_id == fb_system_user_id,
        )
    ).scalar_one_or_none()
    if su is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy System User trong BM.")

    app_row = db.execute(
        select(FbBmApp).where(
            FbBmApp.bm_id == bm_id,
            FbBmApp.fb_app_id == payload.fb_app_id.strip(),
        )
    ).scalar_one_or_none()
    if app_row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy App này trong BM.")

    app_secret = (payload.app_secret_override or "").strip()
    if not app_secret:
        if not app_row.encrypted_app_secret:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"App '{app_row.name}' chưa lưu App Secret. Hãy vào mục 'App của BM' để nhập & kiểm chứng App Secret trước.",
            )
        app_secret = decrypt_secret(app_row.encrypted_app_secret)

    scopes = [s.strip() for s in payload.scopes if s.strip()]
    if not scopes:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Hãy chọn ít nhất 1 quyền (scope) để tạo Token.")

    raw_admin_token = decrypt_secret(conn.encrypted_token)

    # Guard against Meta #100 Invalid appsecret_proof when the selected App differs or secret mismatches
    if conn.primary_app_id and conn.primary_app_id != app_row.fb_app_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"BM Admin Token hiện tại thuộc về App ID {conn.primary_app_id}, "
                f"không khớp App ID {app_row.fb_app_id} đã chọn để Gen Token (sẽ gây lỗi Meta #100 appsecret_proof)."
            ),
        )

    try:
        new_token = await bm_client.generate_system_user_token(
            raw_admin_token,
            su.fb_system_user_id,
            app_row.fb_app_id,
            app_secret,
            scopes,
            expiring_token=payload.expiring_token,
        )
    except MetaGraphError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Gen Token thất bại cho '{su.name}': {exc.format_short()}",
        ) from exc

    return BmGenTokenResponse(
        fb_system_user_id=su.fb_system_user_id,
        system_user_name=su.name,
        fb_app_id=app_row.fb_app_id,
        app_name=app_row.name,
        scopes=scopes,
        access_token=new_token,
        masked_token=mask_secret(new_token),
    )


# --- Apps Management ---


def _serialize_app(conn: FbBmConnection, row: FbBmApp) -> BmAppOut:
    raw_users = _loads_json(row.assigned_users_json, [])
    users = [
        BmAppAssignedUserOut(
            user_id=str(u.get("user_id") or ""),
            name=str(u.get("name") or ""),
            tasks=[str(t) for t in (u.get("tasks") or [])],
        )
        for u in raw_users
        if isinstance(u, dict) and u.get("user_id")
    ]
    return BmAppOut(
        id=row.id,
        bm_id=row.bm_id,
        fb_app_id=row.fb_app_id,
        name=row.name,
        ownership_type=row.ownership_type,
        link=row.link,
        icon_url=row.icon_url,
        is_primary_admin_app=bool(conn.primary_app_id and conn.primary_app_id == row.fb_app_id),
        has_app_secret=bool(row.encrypted_app_secret),
        masked_app_secret=row.masked_app_secret,
        app_secret_verified=bool(row.app_secret_verified),
        assigned_users=users,
        last_synced_at=row.last_synced_at,
    )


def list_bm_apps(db: Session, bm_id: int) -> list[BmAppOut]:
    conn = _get_bm_or_404(db, bm_id)
    rows = (
        db.execute(select(FbBmApp).where(FbBmApp.bm_id == bm_id).order_by(FbBmApp.name.asc()))
        .scalars()
        .all()
    )
    items = [_serialize_app(conn, r) for r in rows]
    items.sort(key=lambda a: (0 if a.is_primary_admin_app else 1, a.name.lower()))
    return items


async def add_manual_bm_app(
    db: Session, bm_id: int, payload: BmAppCreateRequest, bm_client: MetaBmClient
) -> BmAppOut:
    conn = _get_bm_or_404(db, bm_id)
    aid = payload.fb_app_id.strip()
    existing = db.execute(
        select(FbBmApp).where(FbBmApp.bm_id == bm_id, FbBmApp.fb_app_id == aid)
    ).scalar_one_or_none()
    if existing is not None:
        return _serialize_app(conn, existing)

    raw_token = decrypt_secret(conn.encrypted_token)
    try:
        detail = await bm_client.fetch_app_detail(raw_token, aid)
        assigned = await bm_client.fetch_app_assigned_users(raw_token, aid, conn.business_id)
    except MetaGraphError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Không truy xuất được thông tin App ID '{aid}': {exc.format_short()}",
        ) from exc

    row = FbBmApp(
        bm_id=conn.id,
        fb_app_id=detail.fb_app_id,
        name=detail.name,
        ownership_type="manual",
        link=detail.link,
        icon_url=detail.icon_url,
        assigned_users_json=json.dumps(assigned, ensure_ascii=False),
        last_synced_at=_utcnow(),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _serialize_app(conn, row)


async def save_bm_app_secret(
    db: Session,
    bm_id: int,
    fb_app_id: str,
    payload: BmAppSecretSaveRequest,
    bm_client: MetaBmClient,
) -> BmAppOut:
    conn = _get_bm_or_404(db, bm_id)
    row = db.execute(
        select(FbBmApp).where(FbBmApp.bm_id == bm_id, FbBmApp.fb_app_id == fb_app_id.strip())
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy App trong BM.")

    secret = payload.app_secret.strip()
    verified = False
    if payload.verify_with_meta:
        raw_token = decrypt_secret(conn.encrypted_token)
        if conn.primary_app_id and conn.primary_app_id != row.fb_app_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Admin Token hiện thuộc App ID {conn.primary_app_id}, nên chỉ xác thực được App Secret "
                    f"cho App {conn.primary_app_id}. Để Gen Token bằng App {row.fb_app_id}, hãy dùng Admin Token của chính App đó."
                ),
            )
        try:
            ok = await bm_client.verify_app_secret_for_token(raw_token, row.fb_app_id, secret)
        except MetaGraphError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"App Secret không hợp lệ với App '{row.name}' ({row.fb_app_id}): {exc.format_short()}",
            ) from exc
        if not ok:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"App Secret không khớp với App ID {row.fb_app_id}.",
            )
        verified = True

    row.encrypted_app_secret = encrypt_secret(secret)
    row.masked_app_secret = mask_secret(secret)
    row.app_secret_verified = verified
    db.commit()
    db.refresh(row)
    return _serialize_app(conn, row)


async def assign_system_user_to_app(
    db: Session,
    bm_id: int,
    fb_app_id: str,
    payload: BmAppUserActionRequest,
    bm_client: MetaBmClient,
) -> BmAppOut:
    conn = _get_bm_or_404(db, bm_id)
    app_row = db.execute(
        select(FbBmApp).where(FbBmApp.bm_id == bm_id, FbBmApp.fb_app_id == fb_app_id.strip())
    ).scalar_one_or_none()
    su = db.execute(
        select(FbBmSystemUser).where(
            FbBmSystemUser.bm_id == bm_id,
            FbBmSystemUser.fb_system_user_id == payload.fb_system_user_id.strip(),
        )
    ).scalar_one_or_none()
    if app_row is None or su is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy App hoặc System User trong BM.")

    raw_token = decrypt_secret(conn.encrypted_token)
    tasks = payload.tasks or DEFAULT_APP_TASKS
    try:
        await bm_client.assign_user_to_app(
            raw_token, app_row.fb_app_id, su.fb_system_user_id, conn.business_id, tasks
        )
    except MetaGraphError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Không gán được System User '{su.name}' vào App '{app_row.name}': {exc.format_short()}",
        ) from exc

    # Update local cache mirrors
    app_users = [
        u
        for u in _loads_json(app_row.assigned_users_json, [])
        if isinstance(u, dict) and u.get("user_id") != su.fb_system_user_id
    ]
    app_users.append({"user_id": su.fb_system_user_id, "name": su.name, "tasks": tasks})
    app_row.assigned_users_json = json.dumps(app_users, ensure_ascii=False)

    su_apps = [str(x) for x in _loads_json(su.assigned_app_ids_json, [])]
    if app_row.fb_app_id not in su_apps:
        su_apps.append(app_row.fb_app_id)
        su.assigned_app_ids_json = json.dumps(su_apps)

    db.commit()
    db.refresh(app_row)
    return _serialize_app(conn, app_row)


async def remove_system_user_from_app(
    db: Session,
    bm_id: int,
    fb_app_id: str,
    fb_system_user_id: str,
    bm_client: MetaBmClient,
) -> BmAppOut:
    conn = _get_bm_or_404(db, bm_id)
    app_row = db.execute(
        select(FbBmApp).where(FbBmApp.bm_id == bm_id, FbBmApp.fb_app_id == fb_app_id.strip())
    ).scalar_one_or_none()
    su = db.execute(
        select(FbBmSystemUser).where(
            FbBmSystemUser.bm_id == bm_id,
            FbBmSystemUser.fb_system_user_id == fb_system_user_id.strip(),
        )
    ).scalar_one_or_none()
    if app_row is None or su is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy App hoặc System User trong BM.")

    raw_token = decrypt_secret(conn.encrypted_token)
    try:
        await bm_client.remove_user_from_app(
            raw_token, app_row.fb_app_id, su.fb_system_user_id, conn.business_id
        )
    except MetaGraphError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Không gỡ được System User '{su.name}' khỏi App '{app_row.name}': {exc.format_short()}",
        ) from exc

    app_users = [
        u
        for u in _loads_json(app_row.assigned_users_json, [])
        if isinstance(u, dict) and u.get("user_id") != su.fb_system_user_id
    ]
    app_row.assigned_users_json = json.dumps(app_users, ensure_ascii=False)

    su_apps = [str(x) for x in _loads_json(su.assigned_app_ids_json, []) if x != app_row.fb_app_id]
    su.assigned_app_ids_json = json.dumps(su_apps)

    db.commit()
    db.refresh(app_row)
    return _serialize_app(conn, app_row)


# --- Pages Pool, Local Exclude ("Loại"), and #368-Safe Assign / Remove ---


def _serialize_bm_page(
    row: FbBmPage, su_by_id: dict[str, FbBmSystemUser]
) -> BmPageOut:
    raw_au = _loads_json(row.assigned_users_json, [])
    assigned: list[BmPageAssignedUserOut] = []
    for item in raw_au:
        if not isinstance(item, dict) or not item.get("user_id"):
            continue
        uid = str(item["user_id"])
        su = su_by_id.get(uid)
        assigned.append(
            BmPageAssignedUserOut(
                fb_system_user_id=uid,
                name=su.name if su else f"SU {uid}",
                role=su.role if su else "EMPLOYEE",
                tasks=[str(t) for t in (item.get("tasks") or [])],
            )
        )
    return BmPageOut(
        id=row.id,
        bm_id=row.bm_id,
        fb_page_id=row.fb_page_id,
        name=row.name,
        category=row.category,
        avatar_url=row.avatar_url,
        followers_count=row.followers_count,
        fan_count=row.fan_count,
        ownership_type=row.ownership_type,
        assigned_users=assigned,
        assigned_count=len(assigned),
        is_unassigned=len(assigned) == 0,
        is_excluded=bool(row.is_excluded),
        excluded_at=row.excluded_at,
        excluded_reason=row.excluded_reason,
        last_synced_at=row.last_synced_at,
    )


def list_bm_pages(
    db: Session,
    bm_id: int,
    *,
    assignment_filter: str = "unassigned",
    search: str | None = None,
    sort_by: str = "followers_desc",
) -> list[BmPageOut]:
    _get_bm_or_404(db, bm_id)
    su_by_id = {
        su.fb_system_user_id: su
        for su in db.execute(select(FbBmSystemUser).where(FbBmSystemUser.bm_id == bm_id))
        .scalars()
        .all()
    }
    rows = db.execute(select(FbBmPage).where(FbBmPage.bm_id == bm_id)).scalars().all()
    items = [_serialize_bm_page(r, su_by_id) for r in rows]

    if assignment_filter == "unassigned":
        items = [p for p in items if p.is_unassigned and not p.is_excluded]
    elif assignment_filter == "assigned":
        items = [p for p in items if not p.is_unassigned and not p.is_excluded]
    elif assignment_filter == "excluded":
        items = [p for p in items if p.is_excluded]
    elif assignment_filter == "active_all":
        items = [p for p in items if not p.is_excluded]

    if search:
        q = search.strip().lower()
        items = [
            p
            for p in items
            if q in p.name.lower()
            or q in p.fb_page_id.lower()
            or (p.category and q in p.category.lower())
        ]

    if sort_by == "followers_asc":
        items.sort(key=lambda p: (p.followers_count, p.name.lower()))
    elif sort_by == "name_asc":
        items.sort(key=lambda p: p.name.lower())
    else:
        items.sort(key=lambda p: (-p.followers_count, p.name.lower()))
    return items


def set_bm_page_excluded(
    db: Session, bm_id: int, fb_page_id: str, payload: BmPageExcludeRequest
) -> BmPageOut:
    _get_bm_or_404(db, bm_id)
    row = db.execute(
        select(FbBmPage).where(FbBmPage.bm_id == bm_id, FbBmPage.fb_page_id == fb_page_id.strip())
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy Page trong BM.")

    now = _utcnow()
    row.is_excluded = bool(payload.exclude)
    row.excluded_at = now if payload.exclude else None
    row.excluded_reason = (payload.reason or "").strip() or None if payload.exclude else None
    db.commit()
    db.refresh(row)

    su_by_id = {
        su.fb_system_user_id: su
        for su in db.execute(select(FbBmSystemUser).where(FbBmSystemUser.bm_id == bm_id))
        .scalars()
        .all()
    }
    return _serialize_bm_page(row, su_by_id)


def bulk_set_bm_pages_excluded(
    db: Session, bm_id: int, payload: BmPagesBulkExcludeRequest
) -> dict[str, int]:
    _get_bm_or_404(db, bm_id)
    unique_pids = list(dict.fromkeys(p.strip() for p in payload.fb_page_ids if p.strip()))
    rows = (
        db.execute(
            select(FbBmPage).where(FbBmPage.bm_id == bm_id, FbBmPage.fb_page_id.in_(unique_pids))
        )
        .scalars()
        .all()
    )
    now = _utcnow()
    for row in rows:
        row.is_excluded = bool(payload.exclude)
        row.excluded_at = now if payload.exclude else None
        row.excluded_reason = (payload.reason or "").strip() or None if payload.exclude else None
    db.commit()
    return {"updated_count": len(rows)}


def _update_local_page_su_cache(
    db: Session,
    bm_id: int,
    fb_page_id: str,
    su_id: str,
    *,
    action: str,
    tasks: list[str] | None = None,
) -> None:
    page_row = db.execute(
        select(FbBmPage).where(FbBmPage.bm_id == bm_id, FbBmPage.fb_page_id == fb_page_id)
    ).scalar_one_or_none()
    su_row = db.execute(
        select(FbBmSystemUser).where(
            FbBmSystemUser.bm_id == bm_id, FbBmSystemUser.fb_system_user_id == su_id
        )
    ).scalar_one_or_none()

    if page_row is not None:
        cur_au = [
            item
            for item in _loads_json(page_row.assigned_users_json, [])
            if isinstance(item, dict) and str(item.get("user_id") or "") != su_id
        ]
        if action == "assign":
            cur_au.append({"user_id": su_id, "tasks": tasks or DEFAULT_PAGE_TASKS})
        page_row.assigned_users_json = json.dumps(cur_au, ensure_ascii=False)

    if su_row is not None:
        cur_pids = [str(pid) for pid in _loads_json(su_row.assigned_page_ids_json, [])]
        if action == "assign" and fb_page_id not in cur_pids:
            cur_pids.append(fb_page_id)
        elif action == "remove":
            cur_pids = [pid for pid in cur_pids if pid != fb_page_id]
        su_row.assigned_page_ids_json = json.dumps(cur_pids)


async def _run_throttled_page_user_batch(
    db: Session,
    bm_id: int,
    *,
    action: str,
    fb_system_user_id: str,
    fb_page_ids: list[str],
    tasks: list[str],
    delay_seconds: float,
    bm_client: MetaBmClient,
) -> BmPagesBatchResultOut:
    conn = _get_bm_or_404(db, bm_id)
    su = db.execute(
        select(FbBmSystemUser).where(
            FbBmSystemUser.bm_id == bm_id,
            FbBmSystemUser.fb_system_user_id == fb_system_user_id.strip(),
        )
    ).scalar_one_or_none()
    if su is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy Người dùng hệ thống trong BM.",
        )

    unique_pids = list(dict.fromkeys(p.strip() for p in fb_page_ids if p.strip()))
    pages_by_pid = {
        p.fb_page_id: p
        for p in db.execute(
            select(FbBmPage).where(FbBmPage.bm_id == bm_id, FbBmPage.fb_page_id.in_(unique_pids))
        )
        .scalars()
        .all()
    }
    page_names = {
        pid: (pages_by_pid[pid].name if pid in pages_by_pid else f"Page {pid}")
        for pid in unique_pids
    }

    raw_token = decrypt_secret(conn.encrypted_token)
    business_id = conn.business_id
    su_id = su.fb_system_user_id
    su_name = su.name
    # Release any active SQLite read snapshot before async HTTP loop
    db.commit()

    results: list[BmPageMutationItemResult] = []
    succeeded = 0
    failed = 0
    stopped = 0
    stopped_due_to_block = False
    stop_reason: str | None = None

    for idx, pid in enumerate(unique_pids):
        if stopped_due_to_block:
            stopped += 1
            results.append(
                BmPageMutationItemResult(
                    fb_page_id=pid,
                    page_name=page_names[pid],
                    status="stopped",
                    message="Đã tạm dừng để tránh bị Meta chặn (#368).",
                )
            )
            continue

        if idx > 0 and delay_seconds > 0:
            jitter = min(0.5, delay_seconds * 0.2)
            await asyncio.sleep(delay_seconds + random.uniform(0.0, jitter))

        try:
            if action == "assign":
                await bm_client.assign_user_to_page(
                    raw_token, pid, su_id, business_id, tasks or DEFAULT_PAGE_TASKS
                )
            else:
                await bm_client.remove_user_from_page(raw_token, pid, su_id, business_id)

            _update_local_page_su_cache(
                db, bm_id, pid, su_id, action=action, tasks=tasks
            )
            db.commit()
            succeeded += 1
            results.append(
                BmPageMutationItemResult(
                    fb_page_id=pid,
                    page_name=page_names[pid],
                    status="succeeded",
                    message="Gán Page thành công." if action == "assign" else "Gỡ Page thành công.",
                )
            )
        except MetaGraphError as exc:
            err_msg = exc.format_short()
            failed += 1
            results.append(
                BmPageMutationItemResult(
                    fb_page_id=pid,
                    page_name=page_names[pid],
                    status="failed",
                    message=err_msg,
                )
            )
            if is_action_block_error(exc):
                stopped_due_to_block = True
                stop_reason = (
                    f"Phát hiện giới hạn tốc độ / khóa tạm thời từ Meta ({err_msg}). "
                    "Hệ thống đã dừng ngay các Page còn lại để bảo vệ BM Admin."
                )

    return BmPagesBatchResultOut(
        action=action,  # type: ignore[arg-type]
        fb_system_user_id=su_id,
        system_user_name=su_name,
        total_requested=len(unique_pids),
        succeeded_count=succeeded,
        failed_count=failed,
        stopped_count=stopped,
        stopped_due_to_block=stopped_due_to_block,
        stop_reason=stop_reason,
        results=results,
    )


async def bulk_assign_pages_to_system_user(
    db: Session,
    bm_id: int,
    payload: BmPagesBulkAssignRequest,
    bm_client: MetaBmClient,
) -> BmPagesBatchResultOut:
    return await _run_throttled_page_user_batch(
        db,
        bm_id,
        action="assign",
        fb_system_user_id=payload.fb_system_user_id,
        fb_page_ids=payload.fb_page_ids,
        tasks=payload.tasks or DEFAULT_PAGE_TASKS,
        delay_seconds=payload.delay_seconds,
        bm_client=bm_client,
    )


async def bulk_remove_pages_from_system_user(
    db: Session,
    bm_id: int,
    payload: BmPagesBulkRemoveRequest,
    bm_client: MetaBmClient,
) -> BmPagesBatchResultOut:
    return await _run_throttled_page_user_batch(
        db,
        bm_id,
        action="remove",
        fb_system_user_id=payload.fb_system_user_id,
        fb_page_ids=payload.fb_page_ids,
        tasks=[],
        delay_seconds=payload.delay_seconds,
        bm_client=bm_client,
    )

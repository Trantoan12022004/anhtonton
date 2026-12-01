from datetime import datetime, timezone
import json
import re
from typing import Any
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import decrypt_secret, encrypt_secret, hash_secret, mask_secret
from app.modules.facebook.bm_client import MetaBmClient
from app.modules.facebook.graph_client import MetaGraphError
from app.modules.facebook.models import FbBmConnection, FbBmPage, FbBmSystemUser
from app.modules.facebook.schemas import (
    BmConnectionCreate,
    BmConnectionOut,
    BmConnectionUpdate,
    BmPageAssignedUserOut,
    BmPageExcludeRequest,
    BmPageOut,
    BmPagesBulkExcludeRequest,
    BmSyncResponse,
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
        masked_token=conn.masked_token,
        granted_scopes=scopes,
        status=conn.status,
        is_locked=bool(conn.is_locked),
        lock_reason=conn.lock_reason,
        last_error=conn.last_error,
        last_synced_at=conn.last_synced_at,
        total_system_users=len(sys_users),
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

    return {
        "uid": uid,
        "uname": uname,
        "scopes": scopes,
        "business_id": bid,
        "business_name": bname,
        "role": matched_su.role.upper(),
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
    """Read-only sync of BM System Users, BM Pages, and each System User's owned/assigned Pages."""
    now = _utcnow()
    bid = conn.business_id

    sys_users = (
        prefetched_system_users
        if prefetched_system_users is not None
        else await bm_client.fetch_system_users(raw_token, bid)
    )
    remote_pages = await bm_client.fetch_bm_pages(raw_token, bid)

    # Fetch assigned_pages per System User (read-only) -> build Page <-> SU ownership map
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
        if row is None:
            row = FbBmSystemUser(
                bm_id=conn.id,
                fb_system_user_id=su.fb_system_user_id,
                name=su.name,
                role=su.role,
                meta_created_time=su.created_time,
                assigned_page_ids_json=json.dumps(p_ids),
                assigned_app_ids_json="[]",
                last_synced_at=now,
            )
            db.add(row)
        else:
            row.name = su.name
            row.role = su.role
            row.meta_created_time = su.created_time
            row.assigned_page_ids_json = json.dumps(p_ids)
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
        pages_count=out.total_pages,
        unassigned_pages_count=out.unassigned_pages_count,
        excluded_pages_count=out.excluded_pages_count,
        message=(
            f"Đã quét BM '{conn.business_name}' (chỉ đọc): {out.total_system_users} Người dùng hệ thống, "
            f"{out.total_pages} Page ({out.unassigned_pages_count} chưa chỉ định)."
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

    conn = FbBmConnection(
        name=(payload.name or "").strip() or info["business_name"],
        business_id=info["business_id"],
        business_name=info["business_name"],
        admin_fb_user_id=info["uid"],
        admin_fb_user_name=info["uname"],
        admin_role=info["role"],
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


# --- System Users (Read-Only) ---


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

    page_tasks_for: dict[tuple[str, str], list[str]] = {}
    for p in pages_by_pid.values():
        for au in _loads_json(p.assigned_users_json, []):
            if isinstance(au, dict) and au.get("user_id"):
                page_tasks_for[(str(au["user_id"]), p.fb_page_id)] = [
                    str(t) for t in (au.get("tasks") or [])
                ]

    result: list[BmSystemUserOut] = []
    for su in sus:
        pids = [str(pid) for pid in _loads_json(su.assigned_page_ids_json, [])]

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

        result.append(
            BmSystemUserOut(
                id=su.id,
                bm_id=su.bm_id,
                fb_system_user_id=su.fb_system_user_id,
                name=su.name,
                role=su.role,
                meta_created_time=su.meta_created_time,
                pages_count=len(page_assets),
                pages=page_assets,
                last_synced_at=su.last_synced_at,
            )
        )
    return result


# --- Pages Pool & Local-Only Exclude ("Loại") ---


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

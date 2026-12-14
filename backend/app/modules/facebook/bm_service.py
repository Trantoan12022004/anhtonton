import asyncio
from datetime import datetime, timezone
import json
import re
from typing import Any
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.security import decrypt_secret, encrypt_secret, hash_secret, mask_secret
from app.modules.facebook import assign_service
from app.modules.facebook.bm_client import MetaBmClient
from app.modules.facebook.graph_client import MetaGraphClient, MetaGraphError
from app.modules.facebook.models import (
    FbBmApp,
    FbBmConnection,
    FbBmPage,
    FbBmSystemUser,
    FbToken,
    FbTokenGroup,
)
from app.modules.facebook.schemas import (
    BmAppOut,
    BmAppSecretSaveRequest,
    BmAutoProvisionTokenRequest,
    BmAutoProvisionTokenResponse,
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
    PageAssignExecuteRequest,
    PageAssignJobOut,
)
from app.modules.facebook.service import _apply_page_sync, _load_token_full, _serialize_token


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
        is_human_admin=(conn.admin_role or "").upper() == "HUMAN_ADMIN",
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
    permitted_roles_for_bid: list[str] = []
    if bid:
        try:
            bid, bname = await bm_client.fetch_business_detail(raw_token, bid)
        except MetaGraphError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Không truy cập được Business ID '{bid}': {exc.format_short()}",
            ) from exc
        if hasattr(bm_client, "fetch_businesses_with_roles"):
            try:
                all_biz = await bm_client.fetch_businesses_with_roles(raw_token)
                matched_biz = next((b for b in all_biz if b.get("id") == bid), None)
                if matched_biz:
                    permitted_roles_for_bid = list(matched_biz.get("permitted_roles") or [])
            except MetaGraphError:
                pass
    else:
        try:
            if hasattr(bm_client, "fetch_businesses_with_roles"):
                raw_biz_list = await bm_client.fetch_businesses_with_roles(raw_token)
                businesses_ext = [b for b in raw_biz_list if b.get("id") and b.get("id") != uid]
            else:
                businesses_ext = [
                    {"id": b_id, "name": b_name, "permitted_roles": []}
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
        if not businesses_ext:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    "Meta không trả về Business ID qua /me/businesses cho Token này. "
                    "Vui lòng mở Business Settings trên Meta, copy dãy số sau '?business_id=...' trên URL (hoặc dán nguyên URL vào ô Business ID)."
                ),
            )
        # Prefer a BM where the user explicitly holds ADMIN role if multiple BMs exist
        preferred = next(
            (b for b in businesses_ext if "ADMIN" in (b.get("permitted_roles") or [])),
            businesses_ext[0],
        )
        bid = str(preferred["id"])
        bname = str(preferred["name"])
        permitted_roles_for_bid = list(preferred.get("permitted_roles") or [])

    # Verify ADMIN role inside BM (supports both Admin System User AND Human BM Admin User Access Token)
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

    resolved_role: str | None = None
    if matched_su is not None:
        if matched_su.role.upper() == "ADMIN":
            resolved_role = "ADMIN"
        else:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Token của '{uname}' chỉ có vai trò '{matched_su.role}' trong BM '{bname}'. "
                    "Tab Quản trị BM yêu cầu quyền ADMIN (dùng User Access Token của nick Facebook Quản trị viên BM hoặc Admin System User Token)."
                ),
            )
    else:
        # Way 2: Verify Human BM Admin User Access Token via GET /{business_id}/business_users
        biz_users = None
        if hasattr(bm_client, "fetch_business_users"):
            try:
                biz_users = await bm_client.fetch_business_users(raw_token, bid)
            except MetaGraphError:
                biz_users = None

        if biz_users is not None:
            matched_bu = next((bu for bu in biz_users if bu.fb_user_id == uid), None)
            if matched_bu is None:
                bu_name_matches = [
                    bu for bu in biz_users if bu.name.strip().lower() == uname.strip().lower()
                ]
                if len(bu_name_matches) == 1:
                    matched_bu = bu_name_matches[0]

            if matched_bu is not None:
                if matched_bu.role.upper() == "ADMIN":
                    resolved_role = "HUMAN_ADMIN"
                else:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=(
                            f"Tài khoản Facebook '{uname}' chỉ có vai trò '{matched_bu.role}' trong BM '{bname}'. "
                            "Tab Quản trị BM yêu cầu tài khoản Quản trị viên BM (ADMIN)."
                        ),
                    )
            elif "ADMIN" in permitted_roles_for_bid or (
                "business_management" in scopes and len(biz_users) > 0
            ):
                # Meta sometimes returns app-scoped ID from /me and business-scoped ID in /business_users;
                # successful read of both /system_users and /business_users with business_management confirms BM Admin.
                resolved_role = "HUMAN_ADMIN"
        elif "ADMIN" in permitted_roles_for_bid:
            resolved_role = "HUMAN_ADMIN"

    if resolved_role is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Không xác nhận được quyền Quản trị viên BM (ADMIN) cho '{uname}' trong BM '{bname}'. "
                "Hãy dùng User Access Token của nick Facebook Quản trị viên BM (có quyền business_management) "
                "hoặc Admin System User Token."
            ),
        )

    return {
        "uid": uid,
        "uname": uname,
        "scopes": scopes,
        "business_id": bid,
        "business_name": bname,
        "role": resolved_role,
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

    # Best-effort sync of BM Apps (strictly preserve saved app_secret fields!)
    if hasattr(bm_client, "fetch_business_apps"):
        try:
            remote_apps = await bm_client.fetch_business_apps(raw_token, bid)
        except MetaGraphError:
            remote_apps = []
        if remote_apps:
            existing_apps = {
                a.fb_app_id: a
                for a in db.execute(select(FbBmApp).where(FbBmApp.bm_id == conn.id)).scalars().all()
            }
            for ra in remote_apps:
                arow = existing_apps.get(ra.fb_app_id)
                if arow is None:
                    db.add(
                        FbBmApp(
                            bm_id=conn.id,
                            fb_app_id=ra.fb_app_id,
                            name=ra.name,
                            ownership_type=ra.ownership_type,
                            link=ra.link,
                            icon_url=ra.icon_url,
                            assigned_users_json="[]",
                            last_synced_at=now,
                        )
                    )
                else:
                    arow.name = ra.name
                    arow.ownership_type = ra.ownership_type
                    arow.link = ra.link
                    arow.icon_url = ra.icon_url
                    arow.last_synced_at = now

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


def _upsert_bm_app_secret_row(
    db: Session,
    bm_id: int,
    fb_app_id: str,
    raw_secret: str,
    *,
    app_name: str | None = None,
    verified: bool = False,
) -> FbBmApp:
    clean_app_id = fb_app_id.strip()
    clean_secret = raw_secret.strip()
    row = db.execute(
        select(FbBmApp).where(FbBmApp.bm_id == bm_id, FbBmApp.fb_app_id == clean_app_id)
    ).scalar_one_or_none()
    now = _utcnow()
    if row is None:
        row = FbBmApp(
            bm_id=bm_id,
            fb_app_id=clean_app_id,
            name=(app_name or "").strip() or f"Meta App {clean_app_id}",
            ownership_type="owned",
            encrypted_app_secret=encrypt_secret(clean_secret),
            masked_app_secret=mask_secret(clean_secret),
            app_secret_verified=verified,
            assigned_users_json="[]",
            last_synced_at=now,
        )
        db.add(row)
    else:
        if app_name and app_name.strip():
            row.name = app_name.strip()
        row.encrypted_app_secret = encrypt_secret(clean_secret)
        row.masked_app_secret = mask_secret(clean_secret)
        row.app_secret_verified = verified
    return row


async def create_bm_connection(
    db: Session, payload: BmConnectionCreate, bm_client: MetaBmClient
) -> BmSyncResponse:
    raw_token = payload.access_token.strip()
    exchanged_days_note = ""
    exchange_app_id = (payload.fb_app_id or "").strip()
    exchange_secret = (payload.app_secret or "").strip()

    if payload.exchange_long_lived:
        if not exchange_app_id or not exchange_secret:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Để tự động đổi sang Token 60 ngày, cần nhập đủ App ID và App Secret của Meta App đã tạo User Token này.",
            )
        try:
            raw_token, expires_in = await bm_client.exchange_long_lived_user_token(
                raw_token, exchange_app_id, exchange_secret
            )
            if expires_in and expires_in > 86400:
                days = max(1, round(expires_in / 86400))
                exchanged_days_note = f" (Đã gia hạn lên ~{days} ngày)."
            else:
                exchanged_days_note = " (Đã gia hạn thành Long-Lived Token)."
        except MetaGraphError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Không đổi được sang Token 60 ngày (kiểm tra lại App ID & App Secret): {exc.format_short()}",
            ) from exc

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

    if payload.exchange_long_lived and exchange_app_id and exchange_secret:
        _upsert_bm_app_secret_row(
            db, conn.id, exchange_app_id, exchange_secret, verified=True
        )
        db.commit()

    try:
        res = await _run_full_bm_sync(
            db, conn, raw_token, bm_client, prefetched_system_users=info["system_users"]
        )
        if exchanged_days_note:
            res.message = f"{res.message}{exchanged_days_note}"
        return res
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
        exchange_app_id = (payload.fb_app_id or "").strip()
        exchange_secret = (payload.app_secret or "").strip()

        if payload.exchange_long_lived:
            if not exchange_app_id:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Để đổi sang Token 60 ngày, cần chọn hoặc nhập App ID.",
                )
            if not exchange_secret:
                saved_app = db.execute(
                    select(FbBmApp).where(
                        FbBmApp.bm_id == conn.id,
                        FbBmApp.fb_app_id == exchange_app_id,
                    )
                ).scalar_one_or_none()
                if saved_app is not None and saved_app.encrypted_app_secret:
                    exchange_secret = decrypt_secret(saved_app.encrypted_app_secret).strip()
            if not exchange_secret:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Chưa có App Secret cho App này. Vui lòng nhập App Secret để gia hạn lên 60 ngày.",
                )
            try:
                raw_token, _expires_in = await bm_client.exchange_long_lived_user_token(
                    raw_token, exchange_app_id, exchange_secret
                )
            except MetaGraphError as exc:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Không đổi được sang Token 60 ngày (kiểm tra lại App ID & App Secret): {exc.format_short()}",
                ) from exc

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
        if payload.exchange_long_lived and exchange_app_id and exchange_secret:
            _upsert_bm_app_secret_row(
                db, conn.id, exchange_app_id, exchange_secret, verified=True
            )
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


# --- BM Apps & 1-Click Auto-Provision System User Token (Way 2: EMPLOYEE default) ---


def _serialize_bm_app(row: FbBmApp) -> BmAppOut:
    return BmAppOut(
        id=row.id,
        bm_id=row.bm_id,
        fb_app_id=row.fb_app_id,
        name=row.name,
        ownership_type=row.ownership_type,
        link=row.link,
        icon_url=row.icon_url,
        has_app_secret=bool(row.encrypted_app_secret),
        masked_app_secret=row.masked_app_secret,
        app_secret_verified=bool(row.app_secret_verified),
        last_synced_at=row.last_synced_at,
    )


def list_bm_apps(db: Session, bm_id: int) -> list[BmAppOut]:
    _get_bm_or_404(db, bm_id)
    rows = (
        db.execute(select(FbBmApp).where(FbBmApp.bm_id == bm_id).order_by(FbBmApp.name.asc()))
        .scalars()
        .all()
    )
    return [_serialize_bm_app(r) for r in rows]


def save_bm_app_secret(
    db: Session,
    bm_id: int,
    fb_app_id: str,
    payload: BmAppSecretSaveRequest,
) -> BmAppOut:
    _get_bm_or_404(db, bm_id)
    clean_app_id = fb_app_id.strip()
    clean_secret = payload.app_secret.strip()
    if not clean_app_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="App ID không được để trống.",
        )

    row = _upsert_bm_app_secret_row(
        db, bm_id, clean_app_id, clean_secret, app_name=payload.app_name, verified=False
    )
    db.commit()
    db.refresh(row)
    return _serialize_bm_app(row)


async def auto_provision_system_user_token(
    db: Session,
    bm_id: int,
    payload: BmAutoProvisionTokenRequest,
    bm_client: MetaBmClient,
    graph_client: MetaGraphClient,
    *,
    inline: bool = False,
    background_tasks: set[asyncio.Task[Any]] | None = None,
) -> BmAutoProvisionTokenResponse:
    conn = _get_bm_or_404(db, bm_id)
    if conn.is_locked:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Token Quản trị viên BM '{conn.name}' hiện đang bị khóa "
                f"({conn.lock_reason or 'cần cập nhật token mới'}). Hãy bấm 'Cập nhật Token BM' trước."
            ),
        )

    if payload.group_id is not None:
        grp = db.get(FbTokenGroup, payload.group_id)
        if grp is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Không tìm thấy Nhóm Token đích.",
            )

    clean_app_id = payload.fb_app_id.strip()
    app_row = db.execute(
        select(FbBmApp).where(FbBmApp.bm_id == conn.id, FbBmApp.fb_app_id == clean_app_id)
    ).scalar_one_or_none()

    raw_secret = (payload.app_secret or "").strip()
    if not raw_secret:
        if app_row is not None and app_row.encrypted_app_secret:
            raw_secret = decrypt_secret(app_row.encrypted_app_secret).strip()
        else:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Chưa có App Secret cho Meta App {clean_app_id}. "
                    "Hãy nhập App Secret lần đầu (ứng dụng sẽ lưu cục bộ để tái sử dụng cho các lần sau)."
                ),
            )

    clean_scopes = list(dict.fromkeys(s.strip() for s in (payload.scopes or []) if s and s.strip()))
    if not clean_scopes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cần chọn ít nhất 1 quyền (scope) cho Token mới.",
        )

    admin_token = decrypt_secret(conn.encrypted_token)
    warnings: list[str] = []
    now = _utcnow()

    # Step 1: Create new System User (EMPLOYEE by default) or select existing
    su_created = False
    if payload.system_user_mode == "create":
        su_name = (payload.new_system_user_name or "").strip()
        if not su_name:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Vui lòng nhập tên Người dùng hệ thống mới.",
            )
        try:
            created_su = await bm_client.create_system_user(
                admin_token,
                conn.business_id,
                su_name,
                role=payload.new_system_user_role,
            )
        except MetaGraphError as exc:
            err_short = exc.format_short()
            low_msg = err_short.lower()
            if payload.new_system_user_role == "ADMIN" and (
                "7 day" in low_msg or "7 ngày" in low_msg or "admin system user" in low_msg
            ):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        f"Meta từ chối tạo System User vai trò ADMIN ({err_short}). "
                        "Hãy chuyển Vai trò BM sang 'EMPLOYEE (Nhân viên)' — vẫn nhận đủ Full quyền Page, "
                        "sinh Token vĩnh viễn và không bị giới hạn 7 ngày!"
                    ),
                ) from exc
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Meta từ chối tạo Người dùng hệ thống mới: {err_short}",
            ) from exc

        su_id = created_su.fb_system_user_id
        su_name = created_su.name
        su_role = created_su.role
        su_created = True

        existing_su = db.execute(
            select(FbBmSystemUser).where(
                FbBmSystemUser.bm_id == conn.id,
                FbBmSystemUser.fb_system_user_id == su_id,
            )
        ).scalar_one_or_none()
        if existing_su is None:
            db.add(
                FbBmSystemUser(
                    bm_id=conn.id,
                    fb_system_user_id=su_id,
                    name=su_name,
                    role=su_role,
                    assigned_page_ids_json="[]",
                    assigned_app_ids_json=json.dumps([clean_app_id]),
                    last_synced_at=now,
                )
            )
        else:
            existing_su.name = su_name
            existing_su.role = su_role
            existing_su.last_synced_at = now
        db.commit()
    else:
        su_id = (payload.existing_system_user_id or "").strip()
        if not su_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Vui lòng chọn 1 Người dùng hệ thống có sẵn trong BM.",
            )
        existing_su = db.execute(
            select(FbBmSystemUser).where(
                FbBmSystemUser.bm_id == conn.id,
                FbBmSystemUser.fb_system_user_id == su_id,
            )
        ).scalar_one_or_none()
        su_name = existing_su.name if existing_su is not None else f"System User {su_id}"

    # Step 2: Best-effort assign Meta App to System User
    try:
        await bm_client.assign_app_to_system_user(
            admin_token,
            clean_app_id,
            su_id,
            business_id=conn.business_id,
        )
    except MetaGraphError as exc:
        warnings.append(
            f"Gán App vào System User trả về cảnh báo (bỏ qua nếu đã gán sẵn): {exc.format_short()}"
        )

    # Step 3: Generate permanent System User Access Token via POST /{su_id}/access_tokens + appsecret_proof
    try:
        generated_raw_token = await bm_client.generate_system_user_token(
            admin_token,
            su_id,
            clean_app_id,
            raw_secret,
            clean_scopes,
        )
    except MetaGraphError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Meta từ chối sinh Access Token cho System User '{su_name}': {exc.format_short()}. "
                "Kiểm tra lại App ID, App Secret, đảm bảo App đã thuộc BM — hoặc bấm 'Mở Business Settings' để tạo Token EMPLOYEE thủ công rồi gán Page bằng Batch Nhanh."
            ),
        ) from exc

    # Persist verified App Secret if requested
    if payload.save_app_secret:
        app_row = _upsert_bm_app_secret_row(
            db, conn.id, clean_app_id, raw_secret, app_name=payload.app_name, verified=True
        )
    elif app_row is not None:
        app_row.app_secret_verified = True

    # Step 4: Save generated permanent System User Token into fb_tokens
    tok_hash = hash_secret(generated_raw_token)
    tok_display_name = (payload.token_name or "").strip() or su_name
    app_label = app_row.name if app_row is not None else f"App {clean_app_id}"

    tok_row = db.execute(select(FbToken).where(FbToken.token_hash == tok_hash)).scalar_one_or_none()
    if tok_row is None:
        tok_row = FbToken(
            group_id=payload.group_id,
            name=tok_display_name,
            app_label=app_label,
            token_hash=tok_hash,
            encrypted_token=encrypt_secret(generated_raw_token),
            masked_token=mask_secret(generated_raw_token),
            fb_user_id=su_id,
            fb_user_name=su_name,
            granted_scopes_json=json.dumps(clean_scopes),
            status="active",
            is_locked=False,
        )
        db.add(tok_row)
    else:
        tok_row.name = tok_display_name
        tok_row.group_id = payload.group_id
        tok_row.app_label = app_label
        tok_row.encrypted_token = encrypt_secret(generated_raw_token)
        tok_row.masked_token = mask_secret(generated_raw_token)
        tok_row.fb_user_id = su_id
        tok_row.fb_user_name = su_name
        tok_row.granted_scopes_json = json.dumps(clean_scopes)
        tok_row.status = "active"
        tok_row.is_locked = False
        tok_row.lock_reason = None
        tok_row.last_error = None

    db.commit()
    db.refresh(tok_row)

    # Step 5: Optionally queue Batch Page Assign job
    assign_job_out: PageAssignJobOut | None = None
    queued_pages_count = 0

    target_page_ids: list[str] = []
    if payload.assign_pages_mode == "explicit":
        target_page_ids = list(
            dict.fromkeys(pid.strip() for pid in (payload.fb_page_ids or []) if pid and pid.strip())
        )[: assign_service.ASSIGN_MAX_PAIRS_PER_JOB]
    elif payload.assign_pages_mode == "unassigned_n":
        bm_pages = (
            db.execute(
                select(FbBmPage)
                .where(FbBmPage.bm_id == conn.id, FbBmPage.is_excluded.is_(False))
                .order_by(FbBmPage.followers_count.desc(), FbBmPage.name.asc())
            )
            .scalars()
            .all()
        )
        unassigned_pids = [
            bp.fb_page_id
            for bp in bm_pages
            if len(_loads_json(bp.assigned_users_json, [])) == 0
        ]
        limit = (
            min(payload.assign_page_count, assign_service.ASSIGN_MAX_PAIRS_PER_JOB)
            if payload.assign_page_count > 0
            else assign_service.ASSIGN_MAX_PAIRS_PER_JOB
        )
        target_page_ids = unassigned_pids[:limit]
        if not target_page_ids:
            warnings.append(
                "Đã tạo và lưu Token thành công, nhưng BM hiện không còn Page chưa chỉ định nào để tự gán."
            )

    if target_page_ids:
        exec_req = PageAssignExecuteRequest(
            fb_page_ids=target_page_ids,
            token_ids=[tok_row.id],
            tasks=payload.tasks,
            pace_preset=payload.pace_preset,
            distribution_mode="all_to_all",
            max_pages_per_token=max(len(target_page_ids), 1),
            auto_sync_tokens=payload.auto_sync_tokens,
        )
        try:
            job, target_pairs, sanitized_tasks = assign_service.create_assign_job(db, exec_req)
            job_id = job.id
            queued_pages_count = len(target_page_ids)

            if inline:
                inline_factory = sessionmaker(bind=db.get_bind(), autoflush=False, autocommit=False)
                await assign_service.run_assign_job_by_id(
                    job_id,
                    target_pairs,
                    sanitized_tasks,
                    bm_client,
                    graph_client,
                    pace_preset=payload.pace_preset,
                    auto_sync_tokens=payload.auto_sync_tokens,
                    session_factory=inline_factory,
                    skip_delays=True,
                )
                db.expire_all()
                assign_job_out = assign_service.get_assign_job(db, job_id)
            else:
                task = asyncio.create_task(
                    assign_service.run_assign_job_by_id(
                        job_id,
                        target_pairs,
                        sanitized_tasks,
                        bm_client,
                        graph_client,
                        pace_preset=payload.pace_preset,
                        auto_sync_tokens=payload.auto_sync_tokens,
                    )
                )
                assign_service.register_assign_task(job_id, task)
                if background_tasks is not None:
                    background_tasks.add(task)
                    task.add_done_callback(background_tasks.discard)
                assign_job_out = assign_service.get_assign_job(db, job_id)
        except HTTPException as exc:
            warnings.append(
                f"Đã tạo và lưu Token thành công nhưng chưa khởi chạy gán Page tự động: {exc.detail}"
            )
    elif payload.auto_sync_tokens:
        try:
            await _apply_page_sync(db, tok_row, generated_raw_token, graph_client)
            db.commit()
        except MetaGraphError as exc:
            db.rollback()
            warnings.append(f"Đã lưu Token nhưng đồng bộ Page lần đầu gặp cảnh báo: {exc.format_short()}")

    full_tok = _load_token_full(db, tok_row.id)
    token_out = _serialize_token(full_tok)
    action_label = "tạo mới System User và sinh" if su_created else "sinh"
    msg = f"Đã {action_label} Token '{token_out.name}' thành công."
    if queued_pages_count > 0:
        msg += f" Đang tự động gán {queued_pages_count} Page ({payload.pace_preset})."

    return BmAutoProvisionTokenResponse(
        token=token_out,
        system_user_id=su_id,
        system_user_name=su_name,
        system_user_created=su_created,
        fb_app_id=clean_app_id,
        masked_generated_token=token_out.masked_token,
        assign_job=assign_job_out,
        assigned_pages_queued=queued_pages_count,
        warnings=warnings,
        message=msg,
    )

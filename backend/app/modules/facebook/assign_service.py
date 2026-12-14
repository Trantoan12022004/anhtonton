import asyncio
from datetime import datetime, timezone
import json
import random
from typing import Any
from fastapi import HTTPException, status
from sqlalchemy import desc, select
from sqlalchemy.orm import Session, selectinload

from app.core.database import SessionLocal
from app.core.meta_rate_guard import (
    WRITE_USAGE_SLOWDOWN_THRESHOLD_PCT,
    is_sync_abort_error,
)
from app.core.security import decrypt_secret
from app.modules.facebook.bm_client import MetaBmClient
from app.modules.facebook.graph_client import MetaGraphClient, MetaGraphError
from app.modules.facebook.models import (
    FbBmConnection,
    FbBmPage,
    FbBmSystemUser,
    FbPage,
    FbPageAssignJob,
    FbToken,
    FbTokenPage,
)
from app.modules.facebook.schemas import (
    AssignableCatalogResponse,
    AssignablePageOut,
    AssignableTokenOut,
    PageAssignExecuteRequest,
    PageAssignItemResultOut,
    PageAssignJobOut,
    PageAssignPreviewPairOut,
    PageAssignPreviewRequest,
    PageAssignPreviewResponse,
)
from app.modules.facebook.service import (
    _apply_page_sync,
    add_bm_page_assignment_to_local_cache,
    clear_token_page_exclusion,
)

ASSIGN_MAX_PAIRS_PER_JOB = 500
ASSIGN_PACE_DELAYS: dict[str, tuple[float, float]] = {
    "safe": (4.0, 8.0),
    "ultra_safe": (8.0, 15.0),
}
ASSIGN_GRAPH_BATCH_CHUNK_SIZE = 20
ASSIGN_GRAPH_BATCH_DELAY_RANGE: tuple[float, float] = (6.0, 12.0)
ASSIGN_BATCH_SIZE = 10
ASSIGN_BATCH_REST_RANGE: tuple[float, float] = (25.0, 45.0)
ALLOWED_PAGE_TASKS = frozenset({"MANAGE", "CREATE_CONTENT", "MODERATE", "ADVERTISE", "ANALYZE", "MESSAGING"})

_assign_tasks: dict[int, asyncio.Task[Any]] = {}
_assign_cancel_events: dict[int, asyncio.Event] = {}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _loads_json_list(raw: str | None) -> list[Any]:
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, list) else []
    except (json.JSONDecodeError, ValueError):
        return []


def _sanitize_tasks(tasks: list[str] | None) -> list[str]:
    cleaned: list[str] = []
    for raw in tasks or []:
        t = str(raw).strip().upper()
        if t in ALLOWED_PAGE_TASKS and t not in cleaned:
            cleaned.append(t)
    if not cleaned:
        return ["MANAGE", "CREATE_CONTENT", "MODERATE", "ADVERTISE", "ANALYZE"]
    return cleaned


def _estimate_duration_seconds(pair_count: int, pace_preset: str) -> int:
    if pair_count <= 0:
        return 0
    if pace_preset == "batch_fast":
        chunks = (pair_count + ASSIGN_GRAPH_BATCH_CHUNK_SIZE - 1) // ASSIGN_GRAPH_BATCH_CHUNK_SIZE
        avg_chunk_delay = sum(ASSIGN_GRAPH_BATCH_DELAY_RANGE) / 2.0
        return int(round(chunks * 2.5 + max(0, chunks - 1) * avg_chunk_delay))
    low, high = ASSIGN_PACE_DELAYS.get(pace_preset, ASSIGN_PACE_DELAYS["safe"])
    avg_delay = (low + high) / 2.0
    avg_batch_rest = sum(ASSIGN_BATCH_REST_RANGE) / 2.0
    batch_rests = max(0, (pair_count - 1) // ASSIGN_BATCH_SIZE)
    return int(round(pair_count * 1.0 + max(0, pair_count - 1) * avg_delay + batch_rests * avg_batch_rest))


def _build_bm_maps(
    db: Session,
) -> tuple[
    dict[int, FbBmConnection],
    dict[str, FbBmConnection],
    dict[str, tuple[FbBmConnection, FbBmPage]],
    dict[int, list[FbBmSystemUser]],
]:
    conns = (
        db.execute(
            select(FbBmConnection)
            .where(FbBmConnection.is_locked.is_(False))
            .order_by(FbBmConnection.id.desc())
        )
        .scalars()
        .all()
    )
    conn_by_id = {c.id: c for c in conns}
    if not conn_by_id:
        return {}, {}, {}, {}

    bm_by_su_id: dict[str, FbBmConnection] = {}
    bm_sus_by_bm_id: dict[int, list[FbBmSystemUser]] = {}
    for bsu in (
        db.execute(select(FbBmSystemUser).where(FbBmSystemUser.bm_id.in_(list(conn_by_id.keys()))))
        .scalars()
        .all()
    ):
        conn = conn_by_id.get(bsu.bm_id)
        if conn is None:
            continue
        bm_sus_by_bm_id.setdefault(conn.id, []).append(bsu)
        if bsu.fb_system_user_id and bsu.fb_system_user_id not in bm_by_su_id:
            bm_by_su_id[bsu.fb_system_user_id] = conn

    bm_page_by_pid: dict[str, tuple[FbBmConnection, FbBmPage]] = {}
    for bp in (
        db.execute(select(FbBmPage).where(FbBmPage.bm_id.in_(list(conn_by_id.keys()))))
        .scalars()
        .all()
    ):
        conn = conn_by_id.get(bp.bm_id)
        if conn is not None and bp.fb_page_id and bp.fb_page_id not in bm_page_by_pid:
            bm_page_by_pid[bp.fb_page_id] = (conn, bp)

    return conn_by_id, bm_by_su_id, bm_page_by_pid, bm_sus_by_bm_id


def _resolve_target_su_id_for_bm(
    token: FbToken,
    bm_conn_id: int | None,
    bm_sus_by_bm_id: dict[int, list[FbBmSystemUser]],
    token_linked_pids: set[str] | None = None,
) -> str | None:
    """Resolve the exact System User ID scoped to the BM Admin Token's Meta App.

    If the BM Admin Token (e.g. Human Admin via Graph Explorer App A) and the target
    System User Token (created under App B) belong to different Meta Apps, token.fb_user_id
    is App-B-scoped and Meta rejects POST /{page_id}/assigned_users with #100
    'Param user is not a valid app-scoped ID'.

    We map to the BM's own App-A-scoped FbBmSystemUser.fb_system_user_id by:
      1. Exact ID match
      2. Unique case-insensitive name match against token.fb_user_name
      3. Unique case-insensitive name match against token.name
      4. Unique highest assigned-page overlap with token_linked_pids
      5. Fallback to token.fb_user_id
    """
    raw_su_id = (token.fb_user_id or "").strip()
    if bm_conn_id is None:
        return raw_su_id or None

    bm_sus = bm_sus_by_bm_id.get(bm_conn_id) or []
    if not bm_sus:
        return raw_su_id or None

    # 1. Exact ID match inside this BM's App scope
    if raw_su_id and any(bsu.fb_system_user_id == raw_su_id for bsu in bm_sus):
        return raw_su_id

    # 2. Unique case-insensitive match by token.fb_user_name (exact Meta System User name from /me)
    fb_name = (token.fb_user_name or "").strip().lower()
    if fb_name:
        matches = [bsu for bsu in bm_sus if (bsu.name or "").strip().lower() == fb_name]
        if len(matches) == 1 and matches[0].fb_system_user_id:
            return matches[0].fb_system_user_id

    # 3. Unique case-insensitive match by token.name (local label)
    tok_name = (token.name or "").strip().lower()
    if tok_name:
        matches = [bsu for bsu in bm_sus if (bsu.name or "").strip().lower() == tok_name]
        if len(matches) == 1 and matches[0].fb_system_user_id:
            return matches[0].fb_system_user_id

    # 4. Unique highest overlap of already-assigned Page IDs
    if token_linked_pids:
        scored: list[tuple[int, FbBmSystemUser]] = []
        for bsu in bm_sus:
            if not bsu.fb_system_user_id:
                continue
            su_pids = {str(p) for p in _loads_json_list(bsu.assigned_page_ids_json) if p}
            overlap = len(su_pids & token_linked_pids)
            if overlap > 0:
                scored.append((overlap, bsu))
        if scored:
            scored.sort(key=lambda item: -item[0])
            if len(scored) == 1 or scored[0][0] > scored[1][0]:
                return scored[0][1].fb_system_user_id

    return raw_su_id or None


def _find_bm_for_token_by_name_or_pages(
    token: FbToken,
    conn_by_id: dict[int, FbBmConnection],
    bm_sus_by_bm_id: dict[int, list[FbBmSystemUser]],
    token_linked_pids: set[str] | None = None,
) -> tuple[FbBmConnection | None, str | None]:
    """Find matching active BM & App-scoped SU ID when token.fb_user_id is from another Meta App."""
    fb_name = (token.fb_user_name or "").strip().lower()
    tok_name = (token.name or "").strip().lower()
    for cid, conn in conn_by_id.items():
        bm_sus = bm_sus_by_bm_id.get(cid) or []
        if fb_name:
            matches = [bsu for bsu in bm_sus if (bsu.name or "").strip().lower() == fb_name]
            if len(matches) == 1 and matches[0].fb_system_user_id:
                return conn, matches[0].fb_system_user_id
        if tok_name:
            matches = [bsu for bsu in bm_sus if (bsu.name or "").strip().lower() == tok_name]
            if len(matches) == 1 and matches[0].fb_system_user_id:
                return conn, matches[0].fb_system_user_id
        if token_linked_pids:
            scored: list[tuple[int, FbBmSystemUser]] = []
            for bsu in bm_sus:
                if not bsu.fb_system_user_id:
                    continue
                su_pids = {str(p) for p in _loads_json_list(bsu.assigned_page_ids_json) if p}
                overlap = len(su_pids & token_linked_pids)
                if overlap > 0:
                    scored.append((overlap, bsu))
            if scored:
                scored.sort(key=lambda item: -item[0])
                if len(scored) == 1 or scored[0][0] > scored[1][0]:
                    return conn, scored[0][1].fb_system_user_id
    return None, None


def _resolve_assign_authority(
    token: FbToken,
    fb_page_id: str,
    bm_by_su_id: dict[str, FbBmConnection],
    bm_page_by_pid: dict[str, tuple[FbBmConnection, FbBmPage]],
    *,
    conn_by_id: dict[int, FbBmConnection] | None = None,
    bm_sus_by_bm_id: dict[int, list[FbBmSystemUser]] | None = None,
    token_linked_pids: set[str] | None = None,
) -> tuple[bool, str | None, int | None, str | None, bool, str | None]:
    """Resolve BM Admin credential + App-scoped target System User ID for POST /{fb_page_id}/assigned_users.
    Returns (can_remote, via_label, bm_conn_id, business_id, use_self_token, target_su_id).
    """
    su_id = (token.fb_user_id or "").strip()
    sus_map = bm_sus_by_bm_id or {}

    if fb_page_id in bm_page_by_pid:
        bm, _bp = bm_page_by_pid[fb_page_id]
        target_su = _resolve_target_su_id_for_bm(token, bm.id, sus_map, token_linked_pids)
        if target_su:
            return True, f"BM Admin: {bm.name}", bm.id, bm.business_id, False, target_su

    if su_id and su_id in bm_by_su_id:
        bm = bm_by_su_id[su_id]
        target_su = _resolve_target_su_id_for_bm(token, bm.id, sus_map, token_linked_pids)
        if target_su:
            return True, f"BM Admin: {bm.name}", bm.id, bm.business_id, False, target_su

    if conn_by_id and sus_map:
        bm_match, mapped_su_id = _find_bm_for_token_by_name_or_pages(
            token, conn_by_id, sus_map, token_linked_pids
        )
        if bm_match is not None and mapped_su_id:
            return True, f"BM Admin: {bm_match.name}", bm_match.id, bm_match.business_id, False, mapped_su_id

    if su_id:
        scopes = [str(s) for s in _loads_json_list(token.granted_scopes_json)]
        if not token.is_locked and "business_management" in scopes:
            return True, f"Chính Token ({token.name})", None, None, True, su_id

    return False, None, None, None, False, su_id or None


def list_assignable_catalog(
    db: Session,
    *,
    bm_id: int | None = None,
    search: str | None = None,
) -> AssignableCatalogResponse:
    conn_by_id, bm_by_su_id, bm_page_by_pid, bm_sus_by_bm_id = _build_bm_maps(db)

    tokens = (
        db.execute(
            select(FbToken)
            .options(selectinload(FbToken.group), selectinload(FbToken.page_links))
            .order_by(FbToken.is_locked.asc(), FbToken.name.asc())
        )
        .scalars()
        .all()
    )
    pages_db = (
        db.execute(select(FbPage).options(selectinload(FbPage.token_links))).scalars().all()
    )
    page_by_fb_id: dict[str, FbPage] = {p.fb_page_id: p for p in pages_db}

    # Merge FbBmPage + FbPage into a unified deduplicated list keyed by fb_page_id
    catalog_by_pid: dict[str, AssignablePageOut] = {}

    bm_pages_stmt = select(FbBmPage).order_by(FbBmPage.followers_count.desc(), FbBmPage.name.asc())
    if bm_id is not None:
        bm_pages_stmt = bm_pages_stmt.where(FbBmPage.bm_id == bm_id)

    for bp in db.execute(bm_pages_stmt).scalars().all():
        if not bp.fb_page_id or bp.fb_page_id in catalog_by_pid:
            continue
        conn = conn_by_id.get(bp.bm_id)
        local_page = page_by_fb_id.get(bp.fb_page_id)
        linked_tids = (
            sorted({lnk.token_id for lnk in (local_page.token_links or [])})
            if local_page is not None
            else []
        )
        assigned_sus = [
            str(item.get("user_id"))
            for item in _loads_json_list(bp.assigned_users_json)
            if isinstance(item, dict) and item.get("user_id")
        ]
        catalog_by_pid[bp.fb_page_id] = AssignablePageOut(
            fb_page_id=bp.fb_page_id,
            page_id=local_page.id if local_page is not None else None,
            name=local_page.name if local_page is not None else bp.name,
            avatar_url=(local_page.avatar_url if local_page and local_page.avatar_url else bp.avatar_url),
            followers_count=max(
                int(bp.followers_count or 0),
                int(local_page.followers_count or 0) if local_page else 0,
            ),
            bm_id=bp.bm_id,
            bm_name=conn.name if conn is not None else None,
            business_id=conn.business_id if conn is not None else None,
            ownership_type=bp.ownership_type,
            is_excluded=bool(bp.is_excluded),
            linked_token_ids=linked_tids,
            assigned_su_ids=sorted(set(assigned_sus)),
        )

    if bm_id is None:
        for p in pages_db:
            if p.fb_page_id in catalog_by_pid:
                continue
            linked_tids = sorted({lnk.token_id for lnk in (p.token_links or [])})
            # Check if any linked token maps to an active BM
            inferred_bm: FbBmConnection | None = None
            for lnk in p.token_links or []:
                tok = next((t for t in tokens if t.id == lnk.token_id), None)
                if tok and tok.fb_user_id and tok.fb_user_id in bm_by_su_id:
                    inferred_bm = bm_by_su_id[tok.fb_user_id]
                    break
            catalog_by_pid[p.fb_page_id] = AssignablePageOut(
                fb_page_id=p.fb_page_id,
                page_id=p.id,
                name=p.name,
                avatar_url=p.avatar_url,
                followers_count=int(p.followers_count or 0),
                bm_id=inferred_bm.id if inferred_bm else None,
                bm_name=inferred_bm.name if inferred_bm else None,
                business_id=inferred_bm.business_id if inferred_bm else None,
                ownership_type=None,
                is_excluded=False,
                linked_token_ids=linked_tids,
                assigned_su_ids=[],
            )

    q = (search or "").strip().lower()
    page_items = list(catalog_by_pid.values())
    if q:
        page_items = [
            it for it in page_items if q in it.name.lower() or q in it.fb_page_id.lower()
        ]
    page_items.sort(key=lambda it: (-it.followers_count, it.name.lower()))

    token_items: list[AssignableTokenOut] = []
    for tok in tokens:
        su_id = (tok.fb_user_id or "").strip()
        bm_conn = bm_by_su_id.get(su_id) if su_id else None
        if bm_conn is None and conn_by_id:
            bm_conn, _mapped_su = _find_bm_for_token_by_name_or_pages(
                tok, conn_by_id, bm_sus_by_bm_id
            )
        if bm_conn is None and conn_by_id:
            # Fallback to newest active BM Admin connection if user has only 1 BM or SU not synced yet
            bm_conn = next(iter(conn_by_id.values()))
        resolved_su = _resolve_target_su_id_for_bm(
            tok, bm_conn.id if bm_conn else None, bm_sus_by_bm_id
        )
        scopes = [str(s) for s in _loads_json_list(tok.granted_scopes_json)]
        can_remote = bool(
            resolved_su and (bm_conn is not None or (not tok.is_locked and "business_management" in scopes))
        )
        via = (
            f"BM Admin: {bm_conn.name}"
            if (resolved_su and bm_conn is not None)
            else (f"Chính Token ({tok.name})" if can_remote else None)
        )
        token_items.append(
            AssignableTokenOut(
                token_id=tok.id,
                token_name=tok.name,
                group_name=tok.group.name if tok.group else None,
                group_color=tok.group.color if tok.group else None,
                fb_user_id=resolved_su or tok.fb_user_id,
                is_locked=bool(tok.is_locked),
                page_count=len(tok.page_links or []),
                can_remote_assign=can_remote,
                remote_assign_via=via,
                bm_conn_id=bm_conn.id if bm_conn else None,
                business_id=bm_conn.business_id if bm_conn else None,
            )
        )

    return AssignableCatalogResponse(
        pages=page_items,
        tokens=token_items,
        has_active_bm_admin=bool(conn_by_id),
    )


def _build_pair_plan(
    clean_pids: list[str],
    tokens: list[FbToken],
    existing_pages: dict[str, FbPage],
    token_linked_pids: dict[int, set[str]],
    bm_by_su_id: dict[str, FbBmConnection],
    bm_page_by_pid: dict[str, tuple[FbBmConnection, FbBmPage]],
    *,
    conn_by_id: dict[int, FbBmConnection] | None = None,
    bm_sus_by_bm_id: dict[int, list[FbBmSystemUser]] | None = None,
    distribution_mode: str = "all_to_all",
    max_pages_per_token: int = 100,
) -> tuple[list[dict[str, Any]], int]:
    """Build target (page, token) assignment pairs.

    - all_to_all: assign every selected Page to every selected Token.
    - distribute_balanced: assign each unassigned Page to at most 1 Token that still has
      capacity below max_pages_per_token, balancing load evenly across Tokens.
    Returns (pair_specs, skipped_by_cap_count).
    """
    specs: list[dict[str, Any]] = []
    skipped_by_cap = 0

    def _page_name(pid: str) -> str:
        local_p = existing_pages.get(pid)
        bm_entry = bm_page_by_pid.get(pid)
        return (
            local_p.name
            if local_p is not None
            else (bm_entry[1].name if bm_entry is not None else f"Page {pid}")
        )

    if distribution_mode == "distribute_balanced":
        cap = max(1, int(max_pages_per_token))
        projected_counts: dict[int, int] = {
            tok.id: len(token_linked_pids.get(tok.id, set())) for tok in tokens
        }
        for pid in clean_pids:
            pname = _page_name(pid)
            already_tok = next(
                (t for t in tokens if pid in token_linked_pids.get(t.id, set())), None
            )
            if already_tok is not None:
                can_remote, via, bm_conn_id, business_id, use_self, target_su_id = _resolve_assign_authority(
                    already_tok,
                    pid,
                    bm_by_su_id,
                    bm_page_by_pid,
                    conn_by_id=conn_by_id,
                    bm_sus_by_bm_id=bm_sus_by_bm_id,
                    token_linked_pids=token_linked_pids.get(already_tok.id),
                )
                specs.append(
                    {
                        "fb_page_id": pid,
                        "page_name": pname,
                        "token_id": already_tok.id,
                        "token_name": already_tok.name,
                        "fb_user_id": target_su_id,
                        "already_assigned": True,
                        "can_remote": can_remote,
                        "remote_via": via,
                        "bm_conn_id": bm_conn_id,
                        "business_id": business_id,
                        "use_self_token": use_self,
                    }
                )
                continue

            candidates: list[
                tuple[int, int, int, FbToken, tuple[bool, str | None, int | None, str | None, bool, str | None]]
            ] = []
            for tok in tokens:
                cur_cnt = projected_counts.get(tok.id, 0)
                if cur_cnt >= cap:
                    continue
                auth = _resolve_assign_authority(
                    tok,
                    pid,
                    bm_by_su_id,
                    bm_page_by_pid,
                    conn_by_id=conn_by_id,
                    bm_sus_by_bm_id=bm_sus_by_bm_id,
                    token_linked_pids=token_linked_pids.get(tok.id),
                )
                can_remote = auth[0]
                candidates.append((0 if can_remote else 1, cur_cnt, tok.id, tok, auth))

            if not candidates:
                skipped_by_cap += 1
                continue

            candidates.sort(key=lambda item: (item[0], item[1], item[2]))
            _prio, _cnt, _tid, chosen_tok, auth = candidates[0]
            can_remote, via, bm_conn_id, business_id, use_self, target_su_id = auth
            projected_counts[chosen_tok.id] = projected_counts.get(chosen_tok.id, 0) + 1
            specs.append(
                {
                    "fb_page_id": pid,
                    "page_name": pname,
                    "token_id": chosen_tok.id,
                    "token_name": chosen_tok.name,
                    "fb_user_id": target_su_id,
                    "already_assigned": False,
                    "can_remote": can_remote,
                    "remote_via": via,
                    "bm_conn_id": bm_conn_id,
                    "business_id": business_id,
                    "use_self_token": use_self,
                }
            )
        return specs, skipped_by_cap

    for pid in clean_pids:
        pname = _page_name(pid)
        for tok in tokens:
            already = pid in token_linked_pids.get(tok.id, set())
            can_remote, via, bm_conn_id, business_id, use_self, target_su_id = _resolve_assign_authority(
                tok,
                pid,
                bm_by_su_id,
                bm_page_by_pid,
                conn_by_id=conn_by_id,
                bm_sus_by_bm_id=bm_sus_by_bm_id,
                token_linked_pids=token_linked_pids.get(tok.id),
            )
            specs.append(
                {
                    "fb_page_id": pid,
                    "page_name": pname,
                    "token_id": tok.id,
                    "token_name": tok.name,
                    "fb_user_id": target_su_id,
                    "already_assigned": already,
                    "can_remote": can_remote,
                    "remote_via": via,
                    "bm_conn_id": bm_conn_id,
                    "business_id": business_id,
                    "use_self_token": use_self,
                }
            )
    return specs, 0


def build_assign_preview(db: Session, payload: PageAssignPreviewRequest) -> PageAssignPreviewResponse:
    clean_pids = list(dict.fromkeys(pid.strip() for pid in payload.fb_page_ids if pid.strip()))
    clean_tids = list(dict.fromkeys(payload.token_ids))
    if not clean_pids or not clean_tids:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cần chọn ít nhất 1 Fanpage và 1 Token đích.",
        )

    conn_by_id, bm_by_su_id, bm_page_by_pid, bm_sus_by_bm_id = _build_bm_maps(db)

    tokens = (
        db.execute(
            select(FbToken)
            .options(selectinload(FbToken.page_links).selectinload(FbTokenPage.page))
            .where(FbToken.id.in_(clean_tids))
            .order_by(FbToken.name.asc())
        )
        .scalars()
        .all()
    )
    if not tokens:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy Token đích nào hợp lệ.",
        )

    existing_pages = {
        p.fb_page_id: p
        for p in db.execute(select(FbPage).where(FbPage.fb_page_id.in_(clean_pids))).scalars().all()
    }
    token_linked_pids: dict[int, set[str]] = {}
    for tok in tokens:
        token_linked_pids[tok.id] = {
            lnk.page.fb_page_id
            for lnk in (tok.page_links or [])
            if lnk.page is not None and lnk.page.fb_page_id
        }

    plan_specs, skipped_by_cap_count = _build_pair_plan(
        clean_pids,
        tokens,
        existing_pages,
        token_linked_pids,
        bm_by_su_id,
        bm_page_by_pid,
        conn_by_id=conn_by_id,
        bm_sus_by_bm_id=bm_sus_by_bm_id,
        distribution_mode=payload.distribution_mode,
        max_pages_per_token=payload.max_pages_per_token,
    )

    pairs: list[PageAssignPreviewPairOut] = []
    new_pairs_count = 0
    already_assigned_count = 0
    remote_supported_count = 0
    missing_bm_count = 0
    locked_token_names = [tok.name for tok in tokens if tok.is_locked]

    for sp in plan_specs:
        already = bool(sp["already_assigned"])
        can_remote = bool(sp["can_remote"])
        if already:
            already_assigned_count += 1
        else:
            new_pairs_count += 1
            if can_remote:
                remote_supported_count += 1
            else:
                missing_bm_count += 1
        pairs.append(
            PageAssignPreviewPairOut(
                fb_page_id=str(sp["fb_page_id"]),
                page_name=str(sp["page_name"]),
                token_id=int(sp["token_id"]),
                token_name=str(sp["token_name"]),
                fb_user_id=sp.get("fb_user_id"),
                already_assigned=already,
                can_remote_assign=can_remote,
                remote_assign_via=sp.get("remote_via"),
                business_id=sp.get("business_id"),
            )
        )

    exceeds = new_pairs_count > ASSIGN_MAX_PAIRS_PER_JOB
    warnings: list[str] = []
    if skipped_by_cap_count > 0:
        warnings.append(
            f"Có {skipped_by_cap_count} Page chưa được phân bổ vì các Token đích đã đạt mức tối đa "
            f"{payload.max_pages_per_token} Page/Token. Hãy chọn thêm Token hoặc tăng mức tối đa."
        )
    if locked_token_names:
        warnings.append(
            f"Lưu ý: Token {', '.join(locked_token_names)} hiện đang bị khóa. "
            "Meta vẫn có thể gán quyền cho System User này nhưng bước tự đồng bộ lại Page có thể không chạy được cho tới khi mở khóa."
        )
    if missing_bm_count > 0:
        warnings.append(
            f"Có {missing_bm_count}/{new_pairs_count} lượt gán mới chưa khớp được BM Admin Token "
            "(cần kết nối Token Quản trị viên BM ở tab Token → Quản trị BM)."
        )
    if exceeds:
        warnings.append(
            f"Số lượt gán mới ({new_pairs_count}) vượt giới hạn an toàn {ASSIGN_MAX_PAIRS_PER_JOB} lệnh/job. "
            "Hãy chia thành nhiều đợt nhỏ."
        )

    return PageAssignPreviewResponse(
        pairs=pairs,
        total_requested_pairs=len(pairs),
        new_pairs_count=new_pairs_count,
        already_assigned_count=already_assigned_count,
        remote_supported_count=remote_supported_count,
        missing_bm_count=missing_bm_count,
        skipped_by_cap_count=skipped_by_cap_count,
        distribution_mode=payload.distribution_mode,
        max_pages_per_token=payload.max_pages_per_token,
        max_pairs_per_job=ASSIGN_MAX_PAIRS_PER_JOB,
        exceeds_batch_limit=exceeds,
        estimated_seconds_batch_fast=_estimate_duration_seconds(remote_supported_count, "batch_fast"),
        estimated_seconds_safe=_estimate_duration_seconds(remote_supported_count, "safe"),
        estimated_seconds_ultra_safe=_estimate_duration_seconds(remote_supported_count, "ultra_safe"),
        warnings=warnings,
    )


def _serialize_assign_job(job: FbPageAssignJob) -> PageAssignJobOut:
    raw_results: list[PageAssignItemResultOut] = []
    for item in _loads_json_list(job.results_json):
        if isinstance(item, dict):
            raw_results.append(PageAssignItemResultOut(**item))
    tasks = [str(t) for t in _loads_json_list(job.tasks_json)]
    return PageAssignJobOut(
        id=job.id,
        pace_preset=job.pace_preset,
        tasks=tasks,
        status=job.status,
        total_items=job.total_items,
        processed_items=job.processed_items,
        succeeded_items=job.succeeded_items,
        failed_items=job.failed_items,
        skipped_items=job.skipped_items,
        current_page_name=job.current_page_name,
        current_token_name=job.current_token_name,
        results=raw_results,
        error_summary=job.error_summary,
        started_at=_ensure_utc(job.started_at),
        finished_at=_ensure_utc(job.finished_at),
        created_at=_ensure_utc(job.created_at) or _utcnow(),
    )


def recover_orphaned_assign_jobs(db: Session, *, force_all: bool = False) -> int:
    rows = (
        db.execute(select(FbPageAssignJob).where(FbPageAssignJob.status.in_(("pending", "running"))))
        .scalars()
        .all()
    )
    recovered = 0
    now = _utcnow()
    for job in rows:
        task = _assign_tasks.get(job.id)
        if not force_all and task is not None and not task.done():
            continue
        job.status = "failed"
        job.current_page_name = None
        job.current_token_name = None
        job.finished_at = now
        job.error_summary = job.error_summary or "Tiến trình gán Page bị gián đoạn khi khởi động lại ứng dụng."
        recovered += 1
    if recovered:
        db.commit()
    return recovered


def register_assign_task(job_id: int, task: asyncio.Task[Any]) -> None:
    _assign_tasks[job_id] = task
    task.add_done_callback(lambda _t: _assign_tasks.pop(job_id, None))


def create_assign_job(
    db: Session, payload: PageAssignExecuteRequest
) -> tuple[FbPageAssignJob, list[dict[str, Any]], list[str]]:
    recover_orphaned_assign_jobs(db, force_all=False)
    running = (
        db.execute(
            select(FbPageAssignJob.id).where(FbPageAssignJob.status.in_(("pending", "running"))).limit(1)
        )
        .scalars()
        .first()
    )
    if running is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Đang có 1 tiến trình thêm Page vào Token chạy nền. Vui lòng đợi xong hoặc bấm Dừng khẩn cấp trước.",
        )

    clean_pids = list(dict.fromkeys(pid.strip() for pid in payload.fb_page_ids if pid.strip()))
    clean_tids = list(dict.fromkeys(payload.token_ids))
    if not clean_pids or not clean_tids:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cần chọn ít nhất 1 Fanpage và 1 Token đích.",
        )

    tasks = _sanitize_tasks(payload.tasks)
    conn_by_id, bm_by_su_id, bm_page_by_pid, bm_sus_by_bm_id = _build_bm_maps(db)

    tokens = (
        db.execute(
            select(FbToken)
            .options(selectinload(FbToken.page_links).selectinload(FbTokenPage.page))
            .where(FbToken.id.in_(clean_tids))
            .order_by(FbToken.name.asc())
        )
        .scalars()
        .all()
    )
    if not tokens:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy Token đích nào hợp lệ.",
        )

    existing_pages = {
        p.fb_page_id: p
        for p in db.execute(select(FbPage).where(FbPage.fb_page_id.in_(clean_pids))).scalars().all()
    }
    token_linked_pids = {
        tok.id: {
            lnk.page.fb_page_id
            for lnk in (tok.page_links or [])
            if lnk.page is not None and lnk.page.fb_page_id
        }
        for tok in tokens
    }

    target_pairs, skipped_by_cap = _build_pair_plan(
        clean_pids,
        tokens,
        existing_pages,
        token_linked_pids,
        bm_by_su_id,
        bm_page_by_pid,
        conn_by_id=conn_by_id,
        bm_sus_by_bm_id=bm_sus_by_bm_id,
        distribution_mode=payload.distribution_mode,
        max_pages_per_token=payload.max_pages_per_token,
    )
    new_pairs_count = sum(1 for sp in target_pairs if not sp.get("already_assigned"))

    if new_pairs_count == 0:
        if skipped_by_cap > 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Các Token đích đã đạt mức tối đa {payload.max_pages_per_token} Page/Token nên không còn slot trống. "
                    "Hãy chọn thêm Token hoặc tăng giới hạn Page/Token."
                ),
            )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Tất cả các Page đã chọn đều đã được gắn sẵn vào các Token này.",
        )

    if new_pairs_count > ASSIGN_MAX_PAIRS_PER_JOB:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Giới hạn tối đa {ASSIGN_MAX_PAIRS_PER_JOB} lượt gán mới mỗi lần để tránh bị Meta đánh dấu spam "
                f"(bạn đang chọn {new_pairs_count} lượt mới). Hãy chia thành nhiều đợt nhỏ."
            ),
        )

    job = FbPageAssignJob(
        pace_preset=payload.pace_preset,
        tasks_json=json.dumps(tasks),
        status="pending",
        total_items=len(target_pairs),
        results_json="[]",
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return job, target_pairs, tasks


async def _sleep_cancellable(cancel_ev: asyncio.Event, seconds: float) -> bool:
    if seconds <= 0:
        return cancel_ev.is_set()
    try:
        await asyncio.wait_for(cancel_ev.wait(), timeout=seconds)
        return True
    except asyncio.TimeoutError:
        return cancel_ev.is_set()


def _format_assign_error(exc: MetaGraphError) -> str:
    msg_low = (exc.message or "").lower()
    if exc.code in {190, 463, 467}:
        return (
            f"Token Quản trị viên BM đã hết hạn hoặc bị thu hồi ({exc.format_short()}). "
            "Hãy vào tab Token → Quản trị BM bấm 'Cập nhật Token BM' để dán Token mới."
        )
    if exc.code == 100 and "app-scoped id" in msg_low:
        return (
            f"Lệch App-Scoped ID ({exc.format_short()}): Token BM Admin và Token System User đang thuộc 2 Meta App khác nhau. "
            "Hãy bấm 'Quét lại BM' ở tab Quản trị BM để app tự ánh xạ ID theo tên System User, hoặc lấy User Token ở đúng Meta App đã tạo Token đó."
        )
    if exc.code in {100, 200} and ("task" in msg_low or "manage" in msg_low or "permission" in msg_low):
        return (
            f"Meta từ chối quyền gán ({exc.format_short()}). "
            "Nếu đây là Page đối tác (Client), hãy thử chuyển sang bộ quyền 'Chỉ đăng bài & Thống kê'."
        )
    return exc.format_short()


async def run_assign_job_by_id(
    job_id: int,
    target_pairs: list[dict[str, Any]],
    tasks: list[str],
    bm_client: MetaBmClient,
    graph_client: MetaGraphClient,
    *,
    pace_preset: str = "safe",
    auto_sync_tokens: bool = True,
    session_factory=SessionLocal,
    skip_delays: bool = False,
) -> None:
    cancel_ev = asyncio.Event()
    _assign_cancel_events[job_id] = cancel_ev

    results: list[dict[str, Any]] = []
    circuit_breaker_tripped = False
    abort_reason: str | None = None
    adaptive_slowdown = False
    meta_calls_done = 0
    meta_success_count = 0
    succeeded_token_ids: set[int] = set()

    try:
        with session_factory() as db:
            job = db.get(FbPageAssignJob, job_id)
            if job is None:
                return
            job.status = "running"
            job.started_at = _utcnow()
            job.total_items = len(target_pairs)
            db.commit()

            bm_ids = {int(sp["bm_conn_id"]) for sp in target_pairs if sp.get("bm_conn_id") is not None}
            tok_ids = {int(sp["token_id"]) for sp in target_pairs if sp.get("use_self_token")}
            bm_raw_tokens: dict[int, str] = {}
            if bm_ids:
                for conn in db.execute(select(FbBmConnection).where(FbBmConnection.id.in_(bm_ids))).scalars().all():
                    bm_raw_tokens[conn.id] = decrypt_secret(conn.encrypted_token)
            self_raw_tokens: dict[int, str] = {}
            if tok_ids:
                for tok in db.execute(select(FbToken).where(FbToken.id.in_(tok_ids))).scalars().all():
                    self_raw_tokens[tok.id] = decrypt_secret(tok.encrypted_token)

        idx = 0
        total_specs = len(target_pairs)
        while idx < total_specs:
            spec = target_pairs[idx]
            fb_page_id = str(spec["fb_page_id"])
            page_name = str(spec["page_name"])
            token_id = int(spec["token_id"])
            token_name = str(spec["token_name"])
            fb_user_id = spec.get("fb_user_id")

            if spec.get("already_assigned"):
                results.append(
                    {
                        "fb_page_id": fb_page_id,
                        "page_name": page_name,
                        "token_id": token_id,
                        "token_name": token_name,
                        "status": "skipped",
                        "remote_assigned": False,
                        "error_code": None,
                        "via": None,
                        "message": "Đã gắn sẵn vào Token này (tự bỏ qua).",
                    }
                )
                with session_factory() as db:
                    job_row = db.get(FbPageAssignJob, job_id)
                    if job_row is not None:
                        job_row.processed_items += 1
                        job_row.skipped_items += 1
                        job_row.results_json = json.dumps(results, ensure_ascii=False)
                        db.commit()
                idx += 1
                continue

            if cancel_ev.is_set():
                results.append(
                    {
                        "fb_page_id": fb_page_id,
                        "page_name": page_name,
                        "token_id": token_id,
                        "token_name": token_name,
                        "status": "skipped",
                        "remote_assigned": False,
                        "error_code": None,
                        "via": None,
                        "message": "Đã dừng theo yêu cầu người dùng.",
                    }
                )
                with session_factory() as db:
                    job_row = db.get(FbPageAssignJob, job_id)
                    if job_row is not None:
                        job_row.processed_items += 1
                        job_row.skipped_items += 1
                        job_row.results_json = json.dumps(results, ensure_ascii=False)
                        db.commit()
                idx += 1
                continue

            if circuit_breaker_tripped:
                results.append(
                    {
                        "fb_page_id": fb_page_id,
                        "page_name": page_name,
                        "token_id": token_id,
                        "token_name": token_name,
                        "status": "skipped",
                        "remote_assigned": False,
                        "error_code": None,
                        "via": None,
                        "message": f"Bỏ qua để bảo vệ BM ({abort_reason or 'Circuit Breaker'}).",
                    }
                )
                with session_factory() as db:
                    job_row = db.get(FbPageAssignJob, job_id)
                    if job_row is not None:
                        job_row.processed_items += 1
                        job_row.skipped_items += 1
                        job_row.results_json = json.dumps(results, ensure_ascii=False)
                        db.commit()
                idx += 1
                continue

            if not spec.get("can_remote") or not fb_user_id:
                results.append(
                    {
                        "fb_page_id": fb_page_id,
                        "page_name": page_name,
                        "token_id": token_id,
                        "token_name": token_name,
                        "status": "failed",
                        "remote_assigned": False,
                        "error_code": None,
                        "via": None,
                        "message": (
                            "Chưa có BM Admin Token hợp lệ để gán Page cho System User này. "
                            "Hãy kết nối Quản trị viên BM (Human Admin hoặc Admin SU) ở tab Token → Quản trị BM."
                        ),
                    }
                )
                with session_factory() as db:
                    job_row = db.get(FbPageAssignJob, job_id)
                    if job_row is not None:
                        job_row.processed_items += 1
                        job_row.failed_items += 1
                        job_row.results_json = json.dumps(results, ensure_ascii=False)
                        db.commit()
                idx += 1
                continue

            admin_raw = (
                bm_raw_tokens.get(int(spec["bm_conn_id"]))
                if spec.get("bm_conn_id") is not None
                else self_raw_tokens.get(token_id)
            )
            if not admin_raw:
                results.append(
                    {
                        "fb_page_id": fb_page_id,
                        "page_name": page_name,
                        "token_id": token_id,
                        "token_name": token_name,
                        "status": "failed",
                        "remote_assigned": False,
                        "error_code": None,
                        "via": spec.get("remote_via"),
                        "message": "Không tìm thấy BM Admin Token hợp lệ để thực thi lệnh gán.",
                    }
                )
                with session_factory() as db:
                    job_row = db.get(FbPageAssignJob, job_id)
                    if job_row is not None:
                        job_row.processed_items += 1
                        job_row.failed_items += 1
                        job_row.results_json = json.dumps(results, ensure_ascii=False)
                        db.commit()
                idx += 1
                continue

            # Official Meta Graph Batch API path (20 sub-requests per HTTP call)
            if pace_preset == "batch_fast":
                chunk_specs: list[dict[str, Any]] = [spec]
                scan = idx + 1
                while scan < total_specs and len(chunk_specs) < ASSIGN_GRAPH_BATCH_CHUNK_SIZE:
                    nxt = target_pairs[scan]
                    if nxt.get("already_assigned") or not nxt.get("can_remote") or not nxt.get("fb_user_id"):
                        break
                    nxt_admin = (
                        bm_raw_tokens.get(int(nxt["bm_conn_id"]))
                        if nxt.get("bm_conn_id") is not None
                        else self_raw_tokens.get(int(nxt["token_id"]))
                    )
                    if nxt_admin != admin_raw:
                        break
                    chunk_specs.append(nxt)
                    scan += 1

                if meta_calls_done > 0 and not skip_delays:
                    low, high = ASSIGN_GRAPH_BATCH_DELAY_RANGE
                    delay = random.uniform(low, high)
                    if adaptive_slowdown:
                        delay *= 2.0
                    if await _sleep_cancellable(cancel_ev, delay):
                        continue

                with session_factory() as db:
                    job_row = db.get(FbPageAssignJob, job_id)
                    if job_row is None or job_row.status != "running":
                        return
                    job_row.current_page_name = (
                        f"Lô {len(chunk_specs)} Page ({page_name})"
                        if len(chunk_specs) > 1
                        else page_name
                    )
                    job_row.current_token_name = token_name
                    db.commit()

                batch_items = [
                    {
                        "fb_page_id": str(sp["fb_page_id"]),
                        "system_user_id": str(sp["fb_user_id"]),
                        "business_id": sp.get("business_id"),
                    }
                    for sp in chunk_specs
                ]
                meta_calls_done += 1
                try:
                    batch_results, peak_snap, cooldown_reason = await bm_client.assign_page_users_batch(
                        admin_raw,
                        batch_items,
                        tasks=tasks,
                    )
                    if peak_snap.max_pct >= WRITE_USAGE_SLOWDOWN_THRESHOLD_PCT:
                        adaptive_slowdown = True

                    with session_factory() as db:
                        chunk_succ = 0
                        chunk_fail = 0
                        for sp, bres in zip(chunk_specs, batch_results):
                            sp_pid = str(sp["fb_page_id"])
                            sp_pname = str(sp["page_name"])
                            sp_tid = int(sp["token_id"])
                            sp_tname = str(sp["token_name"])
                            sp_uid = str(sp["fb_user_id"])
                            if bres.success:
                                clear_token_page_exclusion(db, sp_tid, sp_pid)
                                add_bm_page_assignment_to_local_cache(
                                    db,
                                    sp.get("bm_conn_id"),
                                    sp_pid,
                                    sp_uid,
                                    tasks,
                                )
                                chunk_succ += 1
                                meta_success_count += 1
                                succeeded_token_ids.add(sp_tid)
                                results.append(
                                    {
                                        "fb_page_id": sp_pid,
                                        "page_name": sp_pname,
                                        "token_id": sp_tid,
                                        "token_name": sp_tname,
                                        "status": "succeeded",
                                        "remote_assigned": True,
                                        "error_code": None,
                                        "via": sp.get("remote_via"),
                                        "message": "Đã gán Page vào System User qua Meta Graph Batch API thành công.",
                                    }
                                )
                            else:
                                chunk_fail += 1
                                err_msg = bres.error_message or "Meta Batch API từ chối yêu cầu gán Page."
                                if bres.error_code in {190, 463, 467}:
                                    err_msg = (
                                        f"Token Quản trị viên BM đã hết hạn ({err_msg}). "
                                        "Hãy bấm 'Cập nhật Token BM' ở tab Quản trị BM."
                                    )
                                elif bres.error_code == 100 and "app-scoped id" in err_msg.lower():
                                    err_msg = (
                                        f"Lệch App-Scoped ID ({err_msg}): Token BM Admin và Token System User thuộc 2 Meta App khác nhau. "
                                        "Hãy bấm 'Quét lại BM' ở tab Quản trị BM để tự ánh xạ theo tên System User, hoặc lấy User Token ở đúng Meta App đã tạo Token đó."
                                    )
                                elif bres.error_code in {100, 200} and (
                                    "task" in err_msg.lower()
                                    or "manage" in err_msg.lower()
                                    or "permission" in err_msg.lower()
                                ):
                                    err_msg = (
                                        f"Meta từ chối quyền gán ({err_msg}). "
                                        "Nếu đây là Page đối tác (Client), hãy thử bộ quyền 'Chỉ đăng bài & Thống kê'."
                                    )
                                results.append(
                                    {
                                        "fb_page_id": sp_pid,
                                        "page_name": sp_pname,
                                        "token_id": sp_tid,
                                        "token_name": sp_tname,
                                        "status": "failed",
                                        "remote_assigned": False,
                                        "error_code": bres.error_code,
                                        "via": sp.get("remote_via"),
                                        "message": err_msg,
                                    }
                                )
                                if bres.is_abort_error and not circuit_breaker_tripped:
                                    circuit_breaker_tripped = True
                                    abort_reason = err_msg
                        job_row = db.get(FbPageAssignJob, job_id)
                        if job_row is not None:
                            job_row.processed_items += len(chunk_specs)
                            job_row.succeeded_items += chunk_succ
                            job_row.failed_items += chunk_fail
                            job_row.results_json = json.dumps(results, ensure_ascii=False)
                        db.commit()

                    if cooldown_reason and not circuit_breaker_tripped:
                        circuit_breaker_tripped = True
                        abort_reason = cooldown_reason
                except MetaGraphError as exc:
                    err_txt = _format_assign_error(exc)
                    for sp in chunk_specs:
                        results.append(
                            {
                                "fb_page_id": str(sp["fb_page_id"]),
                                "page_name": str(sp["page_name"]),
                                "token_id": int(sp["token_id"]),
                                "token_name": str(sp["token_name"]),
                                "status": "failed",
                                "remote_assigned": False,
                                "error_code": exc.code,
                                "via": sp.get("remote_via"),
                                "message": err_txt,
                            }
                        )
                    if is_sync_abort_error(exc):
                        circuit_breaker_tripped = True
                        abort_reason = err_txt
                    with session_factory() as db:
                        job_row = db.get(FbPageAssignJob, job_id)
                        if job_row is not None:
                            job_row.processed_items += len(chunk_specs)
                            job_row.failed_items += len(chunk_specs)
                            job_row.results_json = json.dumps(results, ensure_ascii=False)
                            db.commit()

                idx += len(chunk_specs)
                continue

            # Sequential safe / ultra_safe path
            with session_factory() as db:
                job_row = db.get(FbPageAssignJob, job_id)
                if job_row is None or job_row.status != "running":
                    return
                job_row.current_page_name = page_name
                job_row.current_token_name = token_name
                db.commit()

            if meta_calls_done > 0 and not skip_delays:
                low, high = ASSIGN_PACE_DELAYS.get(pace_preset, ASSIGN_PACE_DELAYS["safe"])
                delay = random.uniform(low, high)
                if adaptive_slowdown:
                    delay *= 2.0
                if meta_success_count > 0 and meta_success_count % ASSIGN_BATCH_SIZE == 0:
                    delay += random.uniform(*ASSIGN_BATCH_REST_RANGE)
                if await _sleep_cancellable(cancel_ev, delay):
                    results.append(
                        {
                            "fb_page_id": fb_page_id,
                            "page_name": page_name,
                            "token_id": token_id,
                            "token_name": token_name,
                            "status": "skipped",
                            "remote_assigned": False,
                            "error_code": None,
                            "via": None,
                            "message": "Đã dừng theo yêu cầu người dùng.",
                        }
                    )
                    with session_factory() as db:
                        job_row = db.get(FbPageAssignJob, job_id)
                        if job_row is not None:
                            job_row.processed_items += 1
                            job_row.skipped_items += 1
                            job_row.results_json = json.dumps(results, ensure_ascii=False)
                            db.commit()
                    idx += 1
                    continue

            meta_calls_done += 1
            try:
                _ok, usage_snap = await bm_client.assign_page_user(
                    admin_raw,
                    fb_page_id,
                    str(fb_user_id),
                    business_id=spec.get("business_id"),
                    tasks=tasks,
                )
                if usage_snap.max_pct >= WRITE_USAGE_SLOWDOWN_THRESHOLD_PCT:
                    adaptive_slowdown = True

                with session_factory() as db:
                    clear_token_page_exclusion(db, token_id, fb_page_id)
                    add_bm_page_assignment_to_local_cache(
                        db,
                        spec.get("bm_conn_id"),
                        fb_page_id,
                        str(fb_user_id),
                        tasks,
                    )
                    meta_success_count += 1
                    succeeded_token_ids.add(token_id)
                    results.append(
                        {
                            "fb_page_id": fb_page_id,
                            "page_name": page_name,
                            "token_id": token_id,
                            "token_name": token_name,
                            "status": "succeeded",
                            "remote_assigned": True,
                            "error_code": None,
                            "via": spec.get("remote_via"),
                            "message": "Đã gán Page vào System User trên Meta BM thành công.",
                        }
                    )
                    job_row = db.get(FbPageAssignJob, job_id)
                    if job_row is not None:
                        job_row.processed_items += 1
                        job_row.succeeded_items += 1
                        job_row.results_json = json.dumps(results, ensure_ascii=False)
                    db.commit()
            except MetaGraphError as exc:
                err_txt = _format_assign_error(exc)
                results.append(
                    {
                        "fb_page_id": fb_page_id,
                        "page_name": page_name,
                        "token_id": token_id,
                        "token_name": token_name,
                        "status": "failed",
                        "remote_assigned": False,
                        "error_code": exc.code,
                        "via": spec.get("remote_via"),
                        "message": err_txt,
                    }
                )
                if is_sync_abort_error(exc):
                    circuit_breaker_tripped = True
                    abort_reason = err_txt
                with session_factory() as db:
                    job_row = db.get(FbPageAssignJob, job_id)
                    if job_row is not None:
                        job_row.processed_items += 1
                        job_row.failed_items += 1
                        job_row.results_json = json.dumps(results, ensure_ascii=False)
                        db.commit()
            idx += 1

        # Post-step: automatically refresh /me/accounts once per affected unlocked Token to fetch page_access_token
        sync_warnings: list[str] = []
        if auto_sync_tokens and succeeded_token_ids and not circuit_breaker_tripped and not cancel_ev.is_set():
            if not skip_delays:
                await _sleep_cancellable(cancel_ev, 2.0)
            for tid in sorted(succeeded_token_ids):
                if cancel_ev.is_set():
                    break
                with session_factory() as db:
                    tok = (
                        db.execute(
                            select(FbToken)
                            .options(selectinload(FbToken.page_links))
                            .where(FbToken.id == tid)
                        )
                        .scalar_one_or_none()
                    )
                    if tok is None or tok.is_locked:
                        continue
                    job_row = db.get(FbPageAssignJob, job_id)
                    if job_row is not None:
                        job_row.current_page_name = "Đang đồng bộ danh sách Page mới..."
                        job_row.current_token_name = tok.name
                        db.commit()
                    raw_tok = decrypt_secret(tok.encrypted_token)
                    try:
                        await _apply_page_sync(db, tok, raw_tok, graph_client)
                        db.commit()
                    except MetaGraphError as exc:
                        db.rollback()
                        sync_warnings.append(
                            f"Đã gán trên BM nhưng quét lại Token '{tok.name}' gặp lỗi ({exc.format_short()}). Hãy bấm 'Quét lại Page' sau vài giây."
                        )

        # Finalize job
        with session_factory() as db:
            job = db.get(FbPageAssignJob, job_id)
            if job is None:
                return
            job.current_page_name = None
            job.current_token_name = None
            job.finished_at = _utcnow()
            job.results_json = json.dumps(results, ensure_ascii=False)
            if cancel_ev.is_set():
                job.status = "cancelled"
                job.error_summary = (
                    f"Người dùng đã dừng tiến trình (đã gán {job.succeeded_items}/{job.total_items}, "
                    f"bỏ qua {job.skipped_items})."
                )
            elif circuit_breaker_tripped:
                job.status = "failed" if job.succeeded_items == 0 else "completed"
                job.error_summary = (
                    f"Đã kích hoạt Circuit Breaker dừng khẩn cấp để bảo vệ BM ({abort_reason}). "
                    f"Bỏ qua {job.skipped_items} lượt còn lại."
                )
            else:
                failed_msgs = [r["message"] for r in results if r["status"] == "failed"] + sync_warnings
                job.status = "failed" if (job.succeeded_items == 0 and job.failed_items > 0) else "completed"
                if failed_msgs:
                    job.error_summary = " | ".join(failed_msgs[:4])
            db.commit()
    except asyncio.CancelledError:
        with session_factory() as db:
            job = db.get(FbPageAssignJob, job_id)
            if job is not None and job.status in ("pending", "running"):
                job.status = "cancelled"
                job.current_page_name = None
                job.current_token_name = None
                job.finished_at = _utcnow()
                job.error_summary = "Tiến trình gán Page đã bị hủy."
                db.commit()
        raise
    except Exception as exc:
        with session_factory() as db:
            job = db.get(FbPageAssignJob, job_id)
            if job is not None and job.status in ("pending", "running"):
                job.status = "failed"
                job.current_page_name = None
                job.current_token_name = None
                job.finished_at = _utcnow()
                job.error_summary = f"Lỗi bất ngờ khi thêm Page vào Token: {exc}"
                db.commit()
    finally:
        _assign_cancel_events.pop(job_id, None)


def get_assign_job(db: Session, job_id: int) -> PageAssignJobOut:
    job = db.get(FbPageAssignJob, job_id)
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy tiến trình thêm Page vào Token.",
        )
    return _serialize_assign_job(job)


def get_latest_assign_job(db: Session) -> PageAssignJobOut | None:
    recover_orphaned_assign_jobs(db, force_all=False)
    job = (
        db.execute(select(FbPageAssignJob).order_by(desc(FbPageAssignJob.id)).limit(1))
        .scalars()
        .first()
    )
    return _serialize_assign_job(job) if job is not None else None


def cancel_assign_job(db: Session, job_id: int) -> PageAssignJobOut:
    job = db.get(FbPageAssignJob, job_id)
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy tiến trình thêm Page vào Token.",
        )
    if job.status not in ("pending", "running"):
        return _serialize_assign_job(job)

    ev = _assign_cancel_events.get(job_id)
    if ev is not None:
        ev.set()
    else:
        job.status = "cancelled"
        job.current_page_name = None
        job.current_token_name = None
        job.finished_at = _utcnow()
        job.error_summary = "Tiến trình gán Page đã bị hủy."
        db.commit()
        db.refresh(job)
    return _serialize_assign_job(job)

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

ASSIGN_MAX_PAIRS_PER_JOB = 50
ASSIGN_PACE_DELAYS: dict[str, tuple[float, float]] = {
    "safe": (4.0, 8.0),
    "ultra_safe": (8.0, 15.0),
}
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
    low, high = ASSIGN_PACE_DELAYS.get(pace_preset, ASSIGN_PACE_DELAYS["safe"])
    avg_delay = (low + high) / 2.0
    avg_batch_rest = sum(ASSIGN_BATCH_REST_RANGE) / 2.0
    batch_rests = max(0, (pair_count - 1) // ASSIGN_BATCH_SIZE)
    return int(round(pair_count * 1.0 + max(0, pair_count - 1) * avg_delay + batch_rests * avg_batch_rest))


def _build_bm_maps(
    db: Session,
) -> tuple[dict[int, FbBmConnection], dict[str, FbBmConnection], dict[str, tuple[FbBmConnection, FbBmPage]]]:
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
        return {}, {}, {}

    bm_by_su_id: dict[str, FbBmConnection] = {}
    for bsu in (
        db.execute(select(FbBmSystemUser).where(FbBmSystemUser.bm_id.in_(list(conn_by_id.keys()))))
        .scalars()
        .all()
    ):
        conn = conn_by_id.get(bsu.bm_id)
        if conn is not None and bsu.fb_system_user_id and bsu.fb_system_user_id not in bm_by_su_id:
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

    return conn_by_id, bm_by_su_id, bm_page_by_pid


def _resolve_assign_authority(
    token: FbToken,
    fb_page_id: str,
    bm_by_su_id: dict[str, FbBmConnection],
    bm_page_by_pid: dict[str, tuple[FbBmConnection, FbBmPage]],
) -> tuple[bool, str | None, int | None, str | None, bool]:
    """Resolve BM Admin credential for POST /{fb_page_id}/assigned_users.
    Returns (can_remote, via_label, bm_conn_id, business_id, use_self_token).
    """
    su_id = (token.fb_user_id or "").strip()
    if not su_id:
        return False, None, None, None, False

    if fb_page_id in bm_page_by_pid:
        bm, _bp = bm_page_by_pid[fb_page_id]
        return True, f"BM Admin: {bm.name}", bm.id, bm.business_id, False

    if su_id in bm_by_su_id:
        bm = bm_by_su_id[su_id]
        return True, f"BM Admin: {bm.name}", bm.id, bm.business_id, False

    scopes = [str(s) for s in _loads_json_list(token.granted_scopes_json)]
    if not token.is_locked and "business_management" in scopes:
        return True, f"Chính Token ({token.name})", None, None, True

    return False, None, None, None, False


def list_assignable_catalog(
    db: Session,
    *,
    bm_id: int | None = None,
    search: str | None = None,
) -> AssignableCatalogResponse:
    conn_by_id, bm_by_su_id, bm_page_by_pid = _build_bm_maps(db)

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
            # Fallback to newest active BM Admin connection if user has only 1 BM or SU not synced yet
            bm_conn = next(iter(conn_by_id.values()))
        scopes = [str(s) for s in _loads_json_list(tok.granted_scopes_json)]
        can_remote = bool(su_id and (bm_conn is not None or (not tok.is_locked and "business_management" in scopes)))
        via = (
            f"BM Admin: {bm_conn.name}"
            if (su_id and bm_conn is not None)
            else (f"Chính Token ({tok.name})" if can_remote else None)
        )
        token_items.append(
            AssignableTokenOut(
                token_id=tok.id,
                token_name=tok.name,
                group_name=tok.group.name if tok.group else None,
                group_color=tok.group.color if tok.group else None,
                fb_user_id=tok.fb_user_id,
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


def build_assign_preview(db: Session, payload: PageAssignPreviewRequest) -> PageAssignPreviewResponse:
    clean_pids = list(dict.fromkeys(pid.strip() for pid in payload.fb_page_ids if pid.strip()))
    clean_tids = list(dict.fromkeys(payload.token_ids))
    if not clean_pids or not clean_tids:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cần chọn ít nhất 1 Fanpage và 1 Token đích.",
        )

    _conn_by_id, bm_by_su_id, bm_page_by_pid = _build_bm_maps(db)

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

    pairs: list[PageAssignPreviewPairOut] = []
    new_pairs_count = 0
    already_assigned_count = 0
    remote_supported_count = 0
    missing_bm_count = 0
    locked_token_names: list[str] = []

    for tok in tokens:
        if tok.is_locked:
            locked_token_names.append(tok.name)

    for pid in clean_pids:
        local_p = existing_pages.get(pid)
        bm_entry = bm_page_by_pid.get(pid)
        page_name = (
            local_p.name
            if local_p is not None
            else (bm_entry[1].name if bm_entry is not None else f"Page {pid}")
        )
        for tok in tokens:
            already = pid in token_linked_pids.get(tok.id, set())
            can_remote, via, _bm_id, biz_id, _self = _resolve_assign_authority(
                tok, pid, bm_by_su_id, bm_page_by_pid
            )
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
                    fb_page_id=pid,
                    page_name=page_name,
                    token_id=tok.id,
                    token_name=tok.name,
                    fb_user_id=tok.fb_user_id,
                    already_assigned=already,
                    can_remote_assign=can_remote,
                    remote_assign_via=via,
                    business_id=biz_id,
                )
            )

    exceeds = new_pairs_count > ASSIGN_MAX_PAIRS_PER_JOB
    warnings: list[str] = []
    if locked_token_names:
        warnings.append(
            f"Lưu ý: Token {', '.join(locked_token_names)} hiện đang bị khóa. "
            "Meta vẫn có thể gán quyền cho System User này nhưng bước tự đồng bộ lại Page có thể không chạy được cho tới khi mở khóa."
        )
    if missing_bm_count > 0:
        warnings.append(
            f"Có {missing_bm_count}/{new_pairs_count} lượt gán mới chưa khớp được BM Admin Token "
            "(cần kết nối Admin Token đang hoạt động ở tab Token → Quản trị BM)."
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
        max_pairs_per_job=ASSIGN_MAX_PAIRS_PER_JOB,
        exceeds_batch_limit=exceeds,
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
    _conn_by_id, bm_by_su_id, bm_page_by_pid = _build_bm_maps(db)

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

    target_pairs: list[dict[str, Any]] = []
    new_pairs_count = 0

    for pid in clean_pids:
        local_p = existing_pages.get(pid)
        bm_entry = bm_page_by_pid.get(pid)
        page_name = (
            local_p.name
            if local_p is not None
            else (bm_entry[1].name if bm_entry is not None else f"Page {pid}")
        )
        for tok in tokens:
            already = pid in token_linked_pids.get(tok.id, set())
            can_remote, via, bm_conn_id, business_id, use_self = _resolve_assign_authority(
                tok, pid, bm_by_su_id, bm_page_by_pid
            )
            if not already:
                new_pairs_count += 1
            target_pairs.append(
                {
                    "fb_page_id": pid,
                    "page_name": page_name,
                    "token_id": tok.id,
                    "token_name": tok.name,
                    "fb_user_id": tok.fb_user_id,
                    "already_assigned": already,
                    "can_remote": can_remote,
                    "remote_via": via,
                    "bm_conn_id": bm_conn_id,
                    "business_id": business_id,
                    "use_self_token": use_self,
                }
            )

    if new_pairs_count == 0:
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

        for spec in target_pairs:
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
                continue

            with session_factory() as db:
                job_row = db.get(FbPageAssignJob, job_id)
                if job_row is None or job_row.status != "running":
                    return
                job_row.current_page_name = page_name
                job_row.current_token_name = token_name
                db.commit()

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
                            "Hãy kết nối Admin Token đang hoạt động ở tab Token → Quản trị BM."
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
                continue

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
                    abort_reason = exc.format_short()
                with session_factory() as db:
                    job_row = db.get(FbPageAssignJob, job_id)
                    if job_row is not None:
                        job_row.processed_items += 1
                        job_row.failed_items += 1
                        job_row.results_json = json.dumps(results, ensure_ascii=False)
                        db.commit()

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

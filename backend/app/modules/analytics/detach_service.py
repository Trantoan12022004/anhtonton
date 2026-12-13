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
from app.modules.analytics.schemas import (
    PageDetachExecuteRequest,
    PageDetachItemResultOut,
    PageDetachJobOut,
    PageDetachPreviewPageOut,
    PageDetachPreviewResponse,
    PageDetachPreviewTokenOut,
    PageLinkedTokenOut,
)
from app.modules.autopost.models import AutoPostCampaign, AutoPostItem
from app.modules.facebook.bm_client import MetaBmClient
from app.modules.facebook.graph_client import MetaGraphError
from app.modules.facebook.models import (
    FbBmConnection,
    FbBmPage,
    FbBmSystemUser,
    FbPage,
    FbPageDetachJob,
    FbToken,
    FbTokenPage,
)
from app.modules.facebook.service import (
    detach_page_link_locally,
    remove_bm_page_from_local_cache,
)

DETACH_MAX_PAIRS_PER_JOB = 50
DETACH_PACE_DELAYS: dict[str, tuple[float, float]] = {
    "safe": (4.0, 8.0),
    "ultra_safe": (8.0, 15.0),
}
DETACH_BATCH_SIZE = 10
DETACH_BATCH_REST_RANGE: tuple[float, float] = (25.0, 45.0)

_detach_tasks: dict[int, asyncio.Task[Any]] = {}
_detach_cancel_events: dict[int, asyncio.Event] = {}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _loads_str_list(raw: str | None) -> list[str]:
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        return [str(x) for x in parsed] if isinstance(parsed, list) else []
    except (json.JSONDecodeError, ValueError):
        return []


def build_bm_resolution_maps(
    db: Session,
) -> tuple[dict[str, FbBmConnection], dict[str, FbBmConnection]]:
    """Load active BM Admin connections indexed by System User ID and BM Page ID (O(1) lookup, zero N+1)."""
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
        return {}, {}

    bm_by_su_id: dict[str, FbBmConnection] = {}
    for bsu in (
        db.execute(
            select(FbBmSystemUser).where(FbBmSystemUser.bm_id.in_(list(conn_by_id.keys())))
        )
        .scalars()
        .all()
    ):
        conn = conn_by_id.get(bsu.bm_id)
        if conn is not None and bsu.fb_system_user_id and bsu.fb_system_user_id not in bm_by_su_id:
            bm_by_su_id[bsu.fb_system_user_id] = conn

    bm_by_page_id: dict[str, FbBmConnection] = {}
    for bp in (
        db.execute(select(FbBmPage).where(FbBmPage.bm_id.in_(list(conn_by_id.keys()))))
        .scalars()
        .all()
    ):
        conn = conn_by_id.get(bp.bm_id)
        if conn is not None and bp.fb_page_id and bp.fb_page_id not in bm_by_page_id:
            bm_by_page_id[bp.fb_page_id] = conn

    return bm_by_su_id, bm_by_page_id


def build_bm_page_ownership_map(db: Session) -> dict[str, str]:
    """Return fb_page_id -> ownership_type ('owned' | 'client') for active BM Admin connections."""
    active_bm_ids = (
        db.execute(
            select(FbBmConnection.id)
            .where(FbBmConnection.is_locked.is_(False))
            .order_by(FbBmConnection.id.desc())
        )
        .scalars()
        .all()
    )
    if not active_bm_ids:
        return {}
    ownership_by_pid: dict[str, str] = {}
    for bp in (
        db.execute(select(FbBmPage).where(FbBmPage.bm_id.in_(list(active_bm_ids)))).scalars().all()
    ):
        if bp.fb_page_id and bp.fb_page_id not in ownership_by_pid:
            ownership_by_pid[bp.fb_page_id] = (bp.ownership_type or "owned").lower()
    return ownership_by_pid


def _resolve_bm_for_page(
    page: FbPage,
    bm_by_su_id: dict[str, FbBmConnection],
    bm_by_page_id: dict[str, FbBmConnection],
) -> FbBmConnection | None:
    if page.fb_page_id in bm_by_page_id:
        return bm_by_page_id[page.fb_page_id]
    for lnk in sorted(
        [l for l in (page.token_links or []) if l.token is not None],
        key=lambda l: (int(l.priority or 1), l.id),
    ):
        su_id = (lnk.token.fb_user_id or "").strip()
        if su_id and su_id in bm_by_su_id:
            return bm_by_su_id[su_id]
    return None


def _format_bm_remove_error(exc: MetaGraphError) -> str:
    msg_low = (exc.message or "").lower()
    if exc.code == 42001 or "instagram" in msg_low:
        return (
            "Meta chặn gỡ khỏi BM (#42001): Page đang liên kết Instagram Business. "
            "Hãy ngắt kết nối Instagram rồi thử lại hoặc bấm 'Mở Business Settings'."
        )
    if exc.code == 3996 or "does not belong" in msg_low:
        return "Page này không còn thuộc Business Manager trên Meta (#3996)."
    if exc.code == 415 or "two-factor" in msg_low or "2fa" in msg_low:
        return (
            "Meta yêu cầu xác thực 2FA (#415) để gỡ Page khỏi BM. "
            "Hãy bấm 'Mở Business Settings' để gỡ trực tiếp."
        )
    if "primary" in msg_low:
        return (
            "Meta chặn gỡ: Page này đang là Primary Page (Page chính) của BM. "
            "Hãy đổi Primary Page trong Business Settings trước khi gỡ."
        )
    if exc.code in {100, 200, 3}:
        return (
            f"Meta hạn chế gỡ Page dạng Owned qua API ({exc.format_short()}). "
            "Hãy bấm 'Mở Business Settings' để Admin người thật gỡ tay."
        )
    return f"Lỗi gỡ Page khỏi BM: {exc.format_short()}"


def resolve_remote_unassign_authority(
    token: FbToken,
    fb_page_id: str,
    bm_by_su_id: dict[str, FbBmConnection],
    bm_by_page_id: dict[str, FbBmConnection],
) -> tuple[bool, str | None, int | None, str | None, bool]:
    """Resolve the safest credential for DELETE /{page_id}/assigned_users.
    Returns (can_remote, via_label, bm_conn_id, business_id, use_self_token).
    """
    su_id = (token.fb_user_id or "").strip()
    if not su_id:
        return False, None, None, None, False

    if su_id in bm_by_su_id:
        bm = bm_by_su_id[su_id]
        return True, f"BM Admin: {bm.name}", bm.id, bm.business_id, False

    if fb_page_id in bm_by_page_id:
        bm = bm_by_page_id[fb_page_id]
        return True, f"BM Admin: {bm.name}", bm.id, bm.business_id, False

    scopes = _loads_str_list(token.granted_scopes_json)
    if not token.is_locked and "business_management" in scopes:
        return True, f"Chính Token ({token.name})", None, None, True

    return False, None, None, None, False


def build_linked_tokens_for_page(
    page: FbPage,
    bm_by_su_id: dict[str, FbBmConnection],
    bm_by_page_id: dict[str, FbBmConnection],
) -> list[PageLinkedTokenOut]:
    ordered_links = sorted(
        [lnk for lnk in (page.token_links or []) if lnk.token is not None],
        key=lambda lnk: (int(lnk.priority or 1), lnk.id),
    )
    out: list[PageLinkedTokenOut] = []
    for lnk in ordered_links:
        tok = lnk.token
        can_remote, via_label, _bm_id, _biz_id, _self = resolve_remote_unassign_authority(
            tok, page.fb_page_id, bm_by_su_id, bm_by_page_id
        )
        out.append(
            PageLinkedTokenOut(
                token_id=tok.id,
                token_name=tok.name,
                group_name=tok.group.name if tok.group else None,
                group_color=tok.group.color if tok.group else None,
                priority=int(lnk.priority or 1),
                is_enabled=bool(lnk.is_enabled),
                is_locked=bool(tok.is_locked),
                fb_user_id=tok.fb_user_id,
                can_remote_unassign=can_remote,
                remote_unassign_via=via_label,
            )
        )
    return out


def _estimate_duration_seconds(pair_count: int, pace_preset: str) -> int:
    if pair_count <= 0:
        return 0
    low, high = DETACH_PACE_DELAYS.get(pace_preset, DETACH_PACE_DELAYS["safe"])
    avg_delay = (low + high) / 2.0
    avg_batch_rest = sum(DETACH_BATCH_REST_RANGE) / 2.0
    batch_rests = max(0, (pair_count - 1) // DETACH_BATCH_SIZE)
    # ~1s per API roundtrip + inter-request jitter + micro-batch rests
    return int(round(pair_count * 1.0 + max(0, pair_count - 1) * avg_delay + batch_rests * avg_batch_rest))


def build_detach_preview(db: Session, page_ids: list[int]) -> PageDetachPreviewResponse:
    unique_ids = list(dict.fromkeys(page_ids))
    pages = (
        db.execute(
            select(FbPage)
            .options(
                selectinload(FbPage.token_links)
                .selectinload(FbTokenPage.token)
                .selectinload(FbToken.group)
            )
            .where(FbPage.id.in_(unique_ids))
            .order_by(FbPage.name.asc())
        )
        .scalars()
        .all()
    )
    if not pages:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy Fanpage nào trong danh sách đã chọn.",
        )

    bm_by_su_id, bm_by_page_id = build_bm_resolution_maps(db)
    bm_ownership_map = build_bm_page_ownership_map(db)

    active_autopost_page_ids = set(
        db.execute(
            select(AutoPostItem.page_id)
            .join(AutoPostCampaign, AutoPostCampaign.id == AutoPostItem.campaign_id)
            .where(
                AutoPostItem.page_id.in_([p.id for p in pages]),
                AutoPostCampaign.status.in_(("running", "queued", "scheduled")),
                AutoPostItem.status.in_(("pending", "uploading")),
            )
            .distinct()
        )
        .scalars()
        .all()
    )

    preview_pages: list[PageDetachPreviewPageOut] = []
    token_agg: dict[int, dict[str, Any]] = {}
    total_pairs = 0
    remote_supported_pairs = 0
    bm_removable_pages_count = 0
    bm_owned_pages_count = 0

    for p in pages:
        linked = build_linked_tokens_for_page(p, bm_by_su_id, bm_by_page_id)
        bm_conn = _resolve_bm_for_page(p, bm_by_su_id, bm_by_page_id)
        ownership = bm_ownership_map.get(p.fb_page_id)
        can_remove_bm = bm_conn is not None
        if can_remove_bm:
            bm_removable_pages_count += 1
            if ownership == "owned":
                bm_owned_pages_count += 1
        preview_pages.append(
            PageDetachPreviewPageOut(
                page_id=p.id,
                fb_page_id=p.fb_page_id,
                page_name=p.name,
                avatar_url=p.avatar_url,
                has_active_autopost=(p.id in active_autopost_page_ids),
                bm_conn_id=bm_conn.id if bm_conn is not None else None,
                business_id=bm_conn.business_id if bm_conn is not None else None,
                bm_name=bm_conn.name if bm_conn is not None else None,
                bm_ownership_type=ownership,
                can_remove_from_bm=can_remove_bm,
                linked_tokens=linked,
            )
        )
        for lt in linked:
            total_pairs += 1
            if lt.can_remote_unassign:
                remote_supported_pairs += 1
            bucket = token_agg.get(lt.token_id)
            if bucket is None:
                bucket = {
                    "token_id": lt.token_id,
                    "token_name": lt.token_name,
                    "group_name": lt.group_name,
                    "group_color": lt.group_color,
                    "is_locked": lt.is_locked,
                    "fb_user_id": lt.fb_user_id,
                    "page_count_in_selection": 0,
                    "remote_supported_count": 0,
                    "remote_unassign_via": lt.remote_unassign_via,
                }
                token_agg[lt.token_id] = bucket
            bucket["page_count_in_selection"] += 1
            if lt.can_remote_unassign:
                bucket["remote_supported_count"] += 1
                if not bucket["remote_unassign_via"] and lt.remote_unassign_via:
                    bucket["remote_unassign_via"] = lt.remote_unassign_via

    preview_tokens = [
        PageDetachPreviewTokenOut(**v)
        for v in sorted(
            token_agg.values(),
            key=lambda x: (-x["page_count_in_selection"], x["token_name"].lower()),
        )
    ]

    local_only_pairs = total_pairs - remote_supported_pairs
    exceeds = total_pairs > DETACH_MAX_PAIRS_PER_JOB
    warnings: list[str] = []
    if active_autopost_page_ids:
        warnings.append(
            f"Có {len(active_autopost_page_ids)} Fanpage đang nằm trong chiến dịch Đăng bài tự động đang chạy/chờ. "
            "Hãy cân nhắc tạm dừng chiến dịch trước khi gỡ."
        )
    if local_only_pairs > 0:
        warnings.append(
            f"Có {local_only_pairs}/{total_pairs} liên kết (Page–Token) chưa khớp được BM Admin Token "
            "(cần kết nối Admin Token ở tab Token → Quản trị BM để gỡ thật trên Meta, hoặc chọn chế độ Chỉ gỡ trên App)."
        )
    if exceeds:
        warnings.append(
            f"Tổng số lượt gỡ ({total_pairs}) vượt giới hạn an toàn {DETACH_MAX_PAIRS_PER_JOB} lượt/job cho chế độ gỡ thật trên Meta. "
            "Hãy chia nhỏ số Page hoặc lọc bớt Token cần gỡ."
        )

    return PageDetachPreviewResponse(
        pages=preview_pages,
        tokens=preview_tokens,
        total_pairs=total_pairs,
        remote_supported_pairs=remote_supported_pairs,
        local_only_pairs=local_only_pairs,
        bm_removable_pages_count=bm_removable_pages_count,
        bm_owned_pages_count=bm_owned_pages_count,
        max_pairs_per_job=DETACH_MAX_PAIRS_PER_JOB,
        exceeds_batch_limit=exceeds,
        estimated_seconds_safe=_estimate_duration_seconds(remote_supported_pairs, "safe"),
        estimated_seconds_ultra_safe=_estimate_duration_seconds(remote_supported_pairs, "ultra_safe"),
        warnings=warnings,
    )


def _serialize_detach_job(job: FbPageDetachJob) -> PageDetachJobOut:
    raw_results: list[PageDetachItemResultOut] = []
    try:
        parsed = json.loads(job.results_json or "[]")
        if isinstance(parsed, list):
            for item in parsed:
                if isinstance(item, dict):
                    raw_results.append(PageDetachItemResultOut(**item))
    except (json.JSONDecodeError, ValueError):
        pass
    return PageDetachJobOut(
        id=job.id,
        mode=job.mode,
        remove_from_bm=bool(getattr(job, "remove_from_bm", False)),
        pace_preset=job.pace_preset,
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


def recover_orphaned_detach_jobs(db: Session, *, force_all: bool = False) -> int:
    rows = (
        db.execute(
            select(FbPageDetachJob).where(FbPageDetachJob.status.in_(("pending", "running")))
        )
        .scalars()
        .all()
    )
    recovered = 0
    now = _utcnow()
    for job in rows:
        task = _detach_tasks.get(job.id)
        if not force_all and task is not None and not task.done():
            continue
        job.status = "failed"
        job.current_page_name = None
        job.current_token_name = None
        job.finished_at = now
        job.error_summary = job.error_summary or "Tiến trình gỡ Page bị gián đoạn khi khởi động lại ứng dụng."
        recovered += 1
    if recovered:
        db.commit()
    return recovered


def register_detach_task(job_id: int, task: asyncio.Task[Any]) -> None:
    _detach_tasks[job_id] = task
    task.add_done_callback(lambda _t: _detach_tasks.pop(job_id, None))


def create_detach_job(
    db: Session, payload: PageDetachExecuteRequest
) -> tuple[FbPageDetachJob, list[dict[str, Any]]]:
    recover_orphaned_detach_jobs(db, force_all=False)
    running = (
        db.execute(
            select(FbPageDetachJob.id).where(FbPageDetachJob.status.in_(("pending", "running"))).limit(1)
        )
        .scalars()
        .first()
    )
    if running is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Đang có 1 tiến trình gỡ Page khỏi Token chạy nền. Vui lòng đợi xong hoặc bấm Dừng khẩn cấp trước.",
        )

    if payload.remove_from_bm and payload.mode != "meta_and_local":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Tùy chọn 'Gỡ luôn Page khỏi BM' chỉ dùng được ở chế độ Gỡ thật trên Meta BM + App.",
        )

    unique_page_ids = list(dict.fromkeys(payload.page_ids))
    # When removing from BM, always detach ALL linked tokens of each selected Page first
    filter_token_ids = (
        None if payload.remove_from_bm else (set(payload.token_ids) if payload.token_ids else None)
    )

    pages = (
        db.execute(
            select(FbPage)
            .options(
                selectinload(FbPage.token_links)
                .selectinload(FbTokenPage.token)
            )
            .where(FbPage.id.in_(unique_page_ids))
            .order_by(FbPage.name.asc())
        )
        .scalars()
        .all()
    )
    if not pages:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy Fanpage nào để gỡ.",
        )

    bm_by_su_id, bm_by_page_id = build_bm_resolution_maps(db)
    target_pairs: list[dict[str, Any]] = []

    for p in pages:
        ordered_links = sorted(
            [lnk for lnk in (p.token_links or []) if lnk.token is not None],
            key=lambda lnk: (int(lnk.priority or 1), lnk.id),
        )
        for lnk in ordered_links:
            tok = lnk.token
            if filter_token_ids is not None and tok.id not in filter_token_ids:
                continue
            can_remote, via_label, bm_conn_id, business_id, use_self_token = (
                resolve_remote_unassign_authority(tok, p.fb_page_id, bm_by_su_id, bm_by_page_id)
            )
            target_pairs.append(
                {
                    "action_type": "token_unassign",
                    "page_id": p.id,
                    "fb_page_id": p.fb_page_id,
                    "page_name": p.name,
                    "token_id": tok.id,
                    "token_name": tok.name,
                    "fb_user_id": tok.fb_user_id,
                    "can_remote": can_remote,
                    "remote_via": via_label,
                    "bm_conn_id": bm_conn_id,
                    "business_id": business_id,
                    "use_self_token": use_self_token,
                }
            )

        if payload.remove_from_bm:
            bm_conn = _resolve_bm_for_page(p, bm_by_su_id, bm_by_page_id)
            target_pairs.append(
                {
                    "action_type": "bm_remove",
                    "page_id": p.id,
                    "fb_page_id": p.fb_page_id,
                    "page_name": p.name,
                    "token_id": None,
                    "token_name": f"BM: {bm_conn.name}" if bm_conn is not None else "Business Manager",
                    "fb_user_id": None,
                    "can_remote": bm_conn is not None,
                    "remote_via": f"BM Admin: {bm_conn.name}" if bm_conn is not None else None,
                    "bm_conn_id": bm_conn.id if bm_conn is not None else None,
                    "business_id": bm_conn.business_id if bm_conn is not None else None,
                    "use_self_token": False,
                }
            )

    if not target_pairs:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Không có liên kết (Page–Token) nào khớp với lựa chọn cần gỡ.",
        )

    if payload.mode == "meta_and_local" and len(target_pairs) > DETACH_MAX_PAIRS_PER_JOB:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Chế độ gỡ thật trên Meta giới hạn tối đa {DETACH_MAX_PAIRS_PER_JOB} lệnh mỗi lần "
                f"để tránh bị Meta đánh dấu spam (bạn đang chọn {len(target_pairs)} lệnh). Hãy chia thành nhiều đợt nhỏ."
            ),
        )

    job = FbPageDetachJob(
        mode=payload.mode,
        remove_from_bm=bool(payload.remove_from_bm),
        pace_preset=payload.pace_preset,
        status="pending",
        total_items=len(target_pairs),
        results_json="[]",
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return job, target_pairs


async def _sleep_cancellable(cancel_ev: asyncio.Event, seconds: float) -> bool:
    """Sleep up to `seconds`, returning True immediately if cancel_ev was set."""
    if seconds <= 0:
        return cancel_ev.is_set()
    try:
        await asyncio.wait_for(cancel_ev.wait(), timeout=seconds)
        return True
    except asyncio.TimeoutError:
        return cancel_ev.is_set()


async def run_detach_job_by_id(
    job_id: int,
    target_pairs: list[dict[str, Any]],
    bm_client: MetaBmClient,
    *,
    mode: str = "meta_and_local",
    pace_preset: str = "safe",
    purge_orphan_pages: bool = True,
    reason: str | None = None,
    session_factory=SessionLocal,
    skip_delays: bool = False,
) -> None:
    cancel_ev = asyncio.Event()
    _detach_cancel_events[job_id] = cancel_ev

    results: list[dict[str, Any]] = []
    circuit_breaker_tripped = False
    abort_reason: str | None = None
    adaptive_slowdown = False
    meta_calls_done = 0
    meta_success_count = 0

    try:
        with session_factory() as db:
            job = db.get(FbPageDetachJob, job_id)
            if job is None:
                return
            job.status = "running"
            job.started_at = _utcnow()
            job.total_items = len(target_pairs)
            db.commit()

            # Pre-load encrypted admin/self tokens once so worker never queries secrets repeatedly
            bm_ids = {int(sp["bm_conn_id"]) for sp in target_pairs if sp.get("bm_conn_id") is not None}
            tok_ids = {
                int(sp["token_id"])
                for sp in target_pairs
                if sp.get("use_self_token") and sp.get("token_id") is not None
            }
            bm_raw_tokens: dict[int, str] = {}
            if bm_ids:
                for conn in db.execute(select(FbBmConnection).where(FbBmConnection.id.in_(bm_ids))).scalars().all():
                    bm_raw_tokens[conn.id] = decrypt_secret(conn.encrypted_token)
            self_raw_tokens: dict[int, str] = {}
            if tok_ids:
                for tok in db.execute(select(FbToken).where(FbToken.id.in_(tok_ids))).scalars().all():
                    self_raw_tokens[tok.id] = decrypt_secret(tok.encrypted_token)

        for spec in target_pairs:
            action_type = str(spec.get("action_type") or "token_unassign")
            page_id = int(spec["page_id"])
            fb_page_id = str(spec["fb_page_id"])
            page_name = str(spec["page_name"])
            token_id = int(spec["token_id"]) if spec.get("token_id") is not None else None
            token_name = str(spec["token_name"])
            fb_user_id = spec.get("fb_user_id")
            business_id = spec.get("business_id")

            # Check user cancel
            if cancel_ev.is_set():
                results.append(
                    {
                        "action_type": action_type,
                        "page_id": page_id,
                        "fb_page_id": fb_page_id,
                        "page_name": page_name,
                        "token_id": token_id,
                        "token_name": token_name,
                        "business_id": business_id,
                        "status": "skipped",
                        "remote_removed": False,
                        "bm_removed": False,
                        "page_purged": False,
                        "error_code": None,
                        "via": None,
                        "message": "Đã dừng theo yêu cầu người dùng.",
                    }
                )
                with session_factory() as db:
                    job_row = db.get(FbPageDetachJob, job_id)
                    if job_row is not None:
                        job_row.processed_items += 1
                        job_row.skipped_items += 1
                        job_row.results_json = json.dumps(results, ensure_ascii=False)
                        db.commit()
                continue

            # Check circuit breaker
            if circuit_breaker_tripped:
                results.append(
                    {
                        "action_type": action_type,
                        "page_id": page_id,
                        "fb_page_id": fb_page_id,
                        "page_name": page_name,
                        "token_id": token_id,
                        "token_name": token_name,
                        "business_id": business_id,
                        "status": "skipped",
                        "remote_removed": False,
                        "bm_removed": False,
                        "page_purged": False,
                        "error_code": None,
                        "via": None,
                        "message": f"Bỏ qua để bảo vệ BM ({abort_reason or 'Circuit Breaker'}).",
                    }
                )
                with session_factory() as db:
                    job_row = db.get(FbPageDetachJob, job_id)
                    if job_row is not None:
                        job_row.processed_items += 1
                        job_row.skipped_items += 1
                        job_row.results_json = json.dumps(results, ensure_ascii=False)
                        db.commit()
                continue

            # Mark current item
            with session_factory() as db:
                job_row = db.get(FbPageDetachJob, job_id)
                if job_row is None or job_row.status != "running":
                    return
                job_row.current_page_name = page_name
                job_row.current_token_name = (
                    f"Gỡ khỏi {token_name}" if action_type == "bm_remove" else token_name
                )
                db.commit()

            # Mode 1: Local-only (0 Meta calls!)
            if mode == "local_only" and action_type == "token_unassign" and token_id is not None:
                with session_factory() as db:
                    res_local = detach_page_link_locally(
                        db,
                        token_id,
                        page_id,
                        record_exclusion=True,
                        purge_orphan=purge_orphan_pages,
                        reason=reason,
                        fb_system_user_id=fb_user_id,
                        sync_bm_cache=False,
                    )
                    job_row = db.get(FbPageDetachJob, job_id)
                    item_rec = {
                        "action_type": "token_unassign",
                        "page_id": page_id,
                        "fb_page_id": fb_page_id,
                        "page_name": page_name,
                        "token_id": token_id,
                        "token_name": token_name,
                        "business_id": business_id,
                        "status": "succeeded",
                        "remote_removed": False,
                        "bm_removed": False,
                        "page_purged": bool(res_local.get("page_purged")),
                        "error_code": None,
                        "via": "Cục bộ (chặn đồng bộ lại)",
                        "message": "Đã gỡ trên App và thêm vào danh sách chặn sync kéo lại.",
                    }
                    results.append(item_rec)
                    if job_row is not None:
                        job_row.processed_items += 1
                        job_row.succeeded_items += 1
                        job_row.results_json = json.dumps(results, ensure_ascii=False)
                    db.commit()
                continue

            # Mode 2B: Remove Page straight from Meta Business Manager (DELETE /{business_id}/pages)
            if action_type == "bm_remove":
                if not spec.get("can_remote") or not business_id or spec.get("bm_conn_id") is None:
                    results.append(
                        {
                            "action_type": "bm_remove",
                            "page_id": page_id,
                            "fb_page_id": fb_page_id,
                            "page_name": page_name,
                            "token_id": None,
                            "token_name": token_name,
                            "business_id": business_id,
                            "status": "failed",
                            "remote_removed": False,
                            "bm_removed": False,
                            "page_purged": False,
                            "error_code": None,
                            "via": None,
                            "message": (
                                "Chưa khớp được BM Admin Token cho Page này. "
                                "Hãy kết nối Admin Token ở tab Token → Quản trị BM rồi quét lại BM."
                            ),
                        }
                    )
                    with session_factory() as db:
                        job_row = db.get(FbPageDetachJob, job_id)
                        if job_row is not None:
                            job_row.processed_items += 1
                            job_row.failed_items += 1
                            job_row.results_json = json.dumps(results, ensure_ascii=False)
                            db.commit()
                    continue

                if meta_calls_done > 0 and not skip_delays:
                    low, high = DETACH_PACE_DELAYS.get(pace_preset, DETACH_PACE_DELAYS["safe"])
                    delay = random.uniform(low, high)
                    if adaptive_slowdown:
                        delay *= 2.0
                    if meta_success_count > 0 and meta_success_count % DETACH_BATCH_SIZE == 0:
                        delay += random.uniform(*DETACH_BATCH_REST_RANGE)
                    if await _sleep_cancellable(cancel_ev, delay):
                        results.append(
                            {
                                "action_type": "bm_remove",
                                "page_id": page_id,
                                "fb_page_id": fb_page_id,
                                "page_name": page_name,
                                "token_id": None,
                                "token_name": token_name,
                                "business_id": business_id,
                                "status": "skipped",
                                "remote_removed": False,
                                "bm_removed": False,
                                "page_purged": False,
                                "error_code": None,
                                "via": None,
                                "message": "Đã dừng theo yêu cầu người dùng.",
                            }
                        )
                        with session_factory() as db:
                            job_row = db.get(FbPageDetachJob, job_id)
                            if job_row is not None:
                                job_row.processed_items += 1
                                job_row.skipped_items += 1
                                job_row.results_json = json.dumps(results, ensure_ascii=False)
                                db.commit()
                        continue

                admin_raw = bm_raw_tokens.get(int(spec["bm_conn_id"]))
                if not admin_raw:
                    results.append(
                        {
                            "action_type": "bm_remove",
                            "page_id": page_id,
                            "fb_page_id": fb_page_id,
                            "page_name": page_name,
                            "token_id": None,
                            "token_name": token_name,
                            "business_id": business_id,
                            "status": "failed",
                            "remote_removed": False,
                            "bm_removed": False,
                            "page_purged": False,
                            "error_code": None,
                            "via": spec.get("remote_via"),
                            "message": "Không tìm thấy BM Admin Token hợp lệ để gỡ Page khỏi BM.",
                        }
                    )
                    with session_factory() as db:
                        job_row = db.get(FbPageDetachJob, job_id)
                        if job_row is not None:
                            job_row.processed_items += 1
                            job_row.failed_items += 1
                            job_row.results_json = json.dumps(results, ensure_ascii=False)
                            db.commit()
                    continue

                meta_calls_done += 1
                try:
                    _ok, usage_snap = await bm_client.remove_page_from_business(
                        admin_raw,
                        str(business_id),
                        fb_page_id,
                    )
                    if usage_snap.max_pct >= WRITE_USAGE_SLOWDOWN_THRESHOLD_PCT:
                        adaptive_slowdown = True

                    with session_factory() as db:
                        remove_bm_page_from_local_cache(db, int(spec["bm_conn_id"]), fb_page_id)
                        meta_success_count += 1
                        results.append(
                            {
                                "action_type": "bm_remove",
                                "page_id": page_id,
                                "fb_page_id": fb_page_id,
                                "page_name": page_name,
                                "token_id": None,
                                "token_name": token_name,
                                "business_id": str(business_id),
                                "status": "succeeded",
                                "remote_removed": True,
                                "bm_removed": True,
                                "page_purged": False,
                                "error_code": None,
                                "via": spec.get("remote_via"),
                                "message": f"Đã gỡ thẳng Page khỏi Business Manager ({business_id}) & dọn cache BM.",
                            }
                        )
                        job_row = db.get(FbPageDetachJob, job_id)
                        if job_row is not None:
                            job_row.processed_items += 1
                            job_row.succeeded_items += 1
                            job_row.results_json = json.dumps(results, ensure_ascii=False)
                        db.commit()
                except MetaGraphError as exc:
                    err_txt = _format_bm_remove_error(exc)
                    results.append(
                        {
                            "action_type": "bm_remove",
                            "page_id": page_id,
                            "fb_page_id": fb_page_id,
                            "page_name": page_name,
                            "token_id": None,
                            "token_name": token_name,
                            "business_id": str(business_id),
                            "status": "failed",
                            "remote_removed": False,
                            "bm_removed": False,
                            "page_purged": False,
                            "error_code": exc.code,
                            "via": spec.get("remote_via"),
                            "message": err_txt,
                        }
                    )
                    if is_sync_abort_error(exc):
                        circuit_breaker_tripped = True
                        abort_reason = exc.format_short()
                    with session_factory() as db:
                        job_row = db.get(FbPageDetachJob, job_id)
                        if job_row is not None:
                            job_row.processed_items += 1
                            job_row.failed_items += 1
                            job_row.results_json = json.dumps(results, ensure_ascii=False)
                            db.commit()
                continue

            # Mode 2A: Meta BM Token Unassign + Local (strict sequential with anti-spam pacing)
            if not spec.get("can_remote") or not fb_user_id or token_id is None:
                results.append(
                    {
                        "action_type": "token_unassign",
                        "page_id": page_id,
                        "fb_page_id": fb_page_id,
                        "page_name": page_name,
                        "token_id": token_id,
                        "token_name": token_name,
                        "business_id": business_id,
                        "status": "failed",
                        "remote_removed": False,
                        "bm_removed": False,
                        "page_purged": False,
                        "error_code": None,
                        "via": None,
                        "message": (
                            "Chưa có BM Admin Token cho System User này. "
                            "Hãy kết nối Admin Token ở tab Token → Quản trị BM hoặc chọn chế độ Chỉ gỡ trên App."
                        ),
                    }
                )
                with session_factory() as db:
                    job_row = db.get(FbPageDetachJob, job_id)
                    if job_row is not None:
                        job_row.processed_items += 1
                        job_row.failed_items += 1
                        job_row.results_json = json.dumps(results, ensure_ascii=False)
                        db.commit()
                continue

            # Anti-spam jitter delay & micro-batch rest before subsequent Meta DELETE calls
            if meta_calls_done > 0 and not skip_delays:
                low, high = DETACH_PACE_DELAYS.get(pace_preset, DETACH_PACE_DELAYS["safe"])
                delay = random.uniform(low, high)
                if adaptive_slowdown:
                    delay *= 2.0
                if meta_success_count > 0 and meta_success_count % DETACH_BATCH_SIZE == 0:
                    delay += random.uniform(*DETACH_BATCH_REST_RANGE)
                if await _sleep_cancellable(cancel_ev, delay):
                    results.append(
                        {
                            "action_type": "token_unassign",
                            "page_id": page_id,
                            "fb_page_id": fb_page_id,
                            "page_name": page_name,
                            "token_id": token_id,
                            "token_name": token_name,
                            "business_id": business_id,
                            "status": "skipped",
                            "remote_removed": False,
                            "bm_removed": False,
                            "page_purged": False,
                            "error_code": None,
                            "via": None,
                            "message": "Đã dừng theo yêu cầu người dùng.",
                        }
                    )
                    with session_factory() as db:
                        job_row = db.get(FbPageDetachJob, job_id)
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
                        "action_type": "token_unassign",
                        "page_id": page_id,
                        "fb_page_id": fb_page_id,
                        "page_name": page_name,
                        "token_id": token_id,
                        "token_name": token_name,
                        "business_id": business_id,
                        "status": "failed",
                        "remote_removed": False,
                        "bm_removed": False,
                        "page_purged": False,
                        "error_code": None,
                        "via": spec.get("remote_via"),
                        "message": "Không tìm thấy BM Admin Token hợp lệ để thực thi lệnh gỡ.",
                    }
                )
                with session_factory() as db:
                    job_row = db.get(FbPageDetachJob, job_id)
                    if job_row is not None:
                        job_row.processed_items += 1
                        job_row.failed_items += 1
                        job_row.results_json = json.dumps(results, ensure_ascii=False)
                        db.commit()
                continue

            meta_calls_done += 1
            try:
                _ok, usage_snap = await bm_client.remove_page_assigned_user(
                    admin_raw,
                    fb_page_id,
                    str(fb_user_id),
                    business_id=spec.get("business_id"),
                )
                if usage_snap.max_pct >= WRITE_USAGE_SLOWDOWN_THRESHOLD_PCT:
                    adaptive_slowdown = True

                with session_factory() as db:
                    res_local = detach_page_link_locally(
                        db,
                        token_id,
                        page_id,
                        record_exclusion=False,
                        purge_orphan=purge_orphan_pages,
                        reason=reason,
                        fb_system_user_id=str(fb_user_id),
                        sync_bm_cache=True,
                    )
                    meta_success_count += 1
                    results.append(
                        {
                            "action_type": "token_unassign",
                            "page_id": page_id,
                            "fb_page_id": fb_page_id,
                            "page_name": page_name,
                            "token_id": token_id,
                            "token_name": token_name,
                            "business_id": business_id,
                            "status": "succeeded",
                            "remote_removed": True,
                            "bm_removed": False,
                            "page_purged": bool(res_local.get("page_purged")),
                            "error_code": None,
                            "via": spec.get("remote_via"),
                            "message": "Đã gỡ Page khỏi System User trên Meta BM & dọn liên kết trên App.",
                        }
                    )
                    job_row = db.get(FbPageDetachJob, job_id)
                    if job_row is not None:
                        job_row.processed_items += 1
                        job_row.succeeded_items += 1
                        job_row.results_json = json.dumps(results, ensure_ascii=False)
                    db.commit()
            except MetaGraphError as exc:
                err_txt = exc.format_short()
                results.append(
                    {
                        "action_type": "token_unassign",
                        "page_id": page_id,
                        "fb_page_id": fb_page_id,
                        "page_name": page_name,
                        "token_id": token_id,
                        "token_name": token_name,
                        "business_id": business_id,
                        "status": "failed",
                        "remote_removed": False,
                        "bm_removed": False,
                        "page_purged": False,
                        "error_code": exc.code,
                        "via": spec.get("remote_via"),
                        "message": err_txt,
                    }
                )
                if is_sync_abort_error(exc):
                    circuit_breaker_tripped = True
                    abort_reason = err_txt
                with session_factory() as db:
                    job_row = db.get(FbPageDetachJob, job_id)
                    if job_row is not None:
                        job_row.processed_items += 1
                        job_row.failed_items += 1
                        job_row.results_json = json.dumps(results, ensure_ascii=False)
                        db.commit()

        # Finalize job
        with session_factory() as db:
            job = db.get(FbPageDetachJob, job_id)
            if job is None:
                return
            job.current_page_name = None
            job.current_token_name = None
            job.finished_at = _utcnow()
            job.results_json = json.dumps(results, ensure_ascii=False)
            if cancel_ev.is_set():
                job.status = "cancelled"
                job.error_summary = (
                    f"Người dùng đã dừng tiến trình (đã gỡ {job.succeeded_items}/{job.total_items}, "
                    f"bỏ qua {job.skipped_items})."
                )
            elif circuit_breaker_tripped:
                job.status = "failed" if job.succeeded_items == 0 else "completed"
                job.error_summary = (
                    f"Đã kích hoạt Circuit Breaker dừng khẩn cấp để bảo vệ BM ({abort_reason}). "
                    f"Bỏ qua {job.skipped_items} lượt còn lại."
                )
            else:
                failed_msgs = [r["message"] for r in results if r["status"] == "failed"]
                job.status = "failed" if (job.succeeded_items == 0 and job.failed_items > 0) else "completed"
                if failed_msgs:
                    job.error_summary = " | ".join(failed_msgs[:4])
            db.commit()
    except asyncio.CancelledError:
        with session_factory() as db:
            job = db.get(FbPageDetachJob, job_id)
            if job is not None and job.status in ("pending", "running"):
                job.status = "cancelled"
                job.current_page_name = None
                job.current_token_name = None
                job.finished_at = _utcnow()
                job.error_summary = "Tiến trình gỡ Page đã bị hủy."
                db.commit()
        raise
    except Exception as exc:
        with session_factory() as db:
            job = db.get(FbPageDetachJob, job_id)
            if job is not None and job.status in ("pending", "running"):
                job.status = "failed"
                job.current_page_name = None
                job.current_token_name = None
                job.finished_at = _utcnow()
                job.error_summary = f"Lỗi bất ngờ khi gỡ Page khỏi Token: {exc}"
                db.commit()
    finally:
        _detach_cancel_events.pop(job_id, None)


def get_detach_job(db: Session, job_id: int) -> PageDetachJobOut:
    job = db.get(FbPageDetachJob, job_id)
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy tiến trình gỡ Page khỏi Token.",
        )
    return _serialize_detach_job(job)


def get_latest_detach_job(db: Session) -> PageDetachJobOut | None:
    recover_orphaned_detach_jobs(db, force_all=False)
    job = (
        db.execute(select(FbPageDetachJob).order_by(desc(FbPageDetachJob.id)).limit(1))
        .scalars()
        .first()
    )
    return _serialize_detach_job(job) if job is not None else None


def cancel_detach_job(db: Session, job_id: int) -> PageDetachJobOut:
    job = db.get(FbPageDetachJob, job_id)
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy tiến trình gỡ Page khỏi Token.",
        )
    if job.status not in ("pending", "running"):
        return _serialize_detach_job(job)

    ev = _detach_cancel_events.get(job_id)
    if ev is not None:
        ev.set()
    else:
        job.status = "cancelled"
        job.current_page_name = None
        job.current_token_name = None
        job.finished_at = _utcnow()
        job.error_summary = "Tiến trình gỡ Page đã bị hủy."
        db.commit()
        db.refresh(job)
    return _serialize_detach_job(job)

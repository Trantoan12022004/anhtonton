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
    is_circuit_breaker_error,
    is_page_suspended_or_inaccessible_error,
    meta_rate_guard,
)
from app.core.security import decrypt_secret
from app.modules.analytics.models import FbPageRefreshJob, FbPageState, FbReel
from app.modules.analytics.post_delete_service import (
    _is_not_found_error,
    recalculate_page_state_kpis,
)
from app.modules.analytics.schemas import (
    PageRefreshExecuteRequest,
    PageRefreshItemResultOut,
    PageRefreshJobOut,
    PageRefreshPreviewPageOut,
    PageRefreshPreviewResponse,
)
from app.modules.analytics.service import _get_or_create_page_state
from app.modules.autopost.models import AutoPostCampaign, AutoPostItem, AutoPostSettings
from app.modules.content import service as content_service
from app.modules.content.models import ContentItem
from app.modules.facebook import service as facebook_service
from app.modules.facebook.graph_client import MetaGraphClient, MetaGraphError
from app.modules.facebook.models import FbPage, FbToken, FbTokenPage

REFRESH_PACE_DELAYS: dict[str, tuple[float, float]] = {
    "safe": (2.5, 5.0),
    "ultra_safe": (5.0, 9.0),
}
REFRESH_BATCH_SIZE: dict[str, int] = {
    "safe": 15,
    "ultra_safe": 10,
}
REFRESH_BATCH_REST_RANGE: dict[str, tuple[float, float]] = {
    "safe": (20.0, 35.0),
    "ultra_safe": (30.0, 50.0),
}
REFRESH_ORPHAN_GRACE_SECONDS = 15
ACTIVE_AUTOPOST_CAMPAIGN_STATUSES = ("scheduled", "queued", "running", "paused")
ACTIVE_AUTOPOST_ITEM_STATUSES = ("pending", "uploading")

_refresh_tasks: dict[int, asyncio.Task[Any]] = {}
_refresh_cancel_events: dict[int, asyncio.Event] = {}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _dedupe_ids(raw_ids: list[int]) -> list[int]:
    seen: set[int] = set()
    ordered: list[int] = []
    for i in raw_ids:
        if i not in seen:
            seen.add(i)
            ordered.append(i)
    return ordered


def _estimate_seconds(total_reels: int, pace: str) -> int:
    if total_reels <= 0:
        return 0
    d_min, d_max = REFRESH_PACE_DELAYS.get(pace, REFRESH_PACE_DELAYS["safe"])
    avg_delay = (d_min + d_max) / 2.0 + 0.8
    batch_sz = REFRESH_BATCH_SIZE.get(pace, 15)
    r_min, r_max = REFRESH_BATCH_REST_RANGE.get(pace, (20.0, 35.0))
    avg_rest = (r_min + r_max) / 2.0
    rest_count = max(0, (total_reels - 1) // batch_sz)
    return int(round(total_reels * avg_delay + rest_count * avg_rest))


def _load_active_autopost_page_ids(db: Session, page_ids: list[int]) -> set[int]:
    if not page_ids:
        return set()
    rows = (
        db.execute(
            select(AutoPostItem.page_id)
            .join(AutoPostCampaign, AutoPostItem.campaign_id == AutoPostCampaign.id)
            .where(
                AutoPostItem.page_id.in_(page_ids),
                AutoPostCampaign.status.in_(ACTIVE_AUTOPOST_CAMPAIGN_STATUSES),
                AutoPostItem.status.in_(ACTIVE_AUTOPOST_ITEM_STATUSES),
            )
            .distinct()
        )
        .scalars()
        .all()
    )
    return {int(pid) for pid in rows}


def _load_active_claimed_content_ids(db: Session) -> set[int]:
    rows = (
        db.execute(
            select(AutoPostItem.content_item_id)
            .join(AutoPostCampaign, AutoPostItem.campaign_id == AutoPostCampaign.id)
            .where(
                AutoPostItem.content_item_id.is_not(None),
                AutoPostCampaign.status.in_(ACTIVE_AUTOPOST_CAMPAIGN_STATUSES),
                AutoPostItem.status.in_(ACTIVE_AUTOPOST_ITEM_STATUSES),
            )
            .distinct()
        )
        .scalars()
        .all()
    )
    return {int(cid) for cid in rows if cid is not None}


def _collect_page_refresh_targets(
    db: Session, page_id: int
) -> list[dict[str, Any]]:
    """Collect all Reels to delete for a Page from both FbReel and published AutoPostItem rows."""
    reels = (
        db.execute(
            select(FbReel)
            .where(FbReel.page_id == page_id)
            .order_by(FbReel.published_at.asc(), FbReel.id.asc())
        )
        .scalars()
        .all()
    )
    published_items = (
        db.execute(
            select(AutoPostItem)
            .where(
                AutoPostItem.page_id == page_id,
                AutoPostItem.status == "published",
            )
            .order_by(AutoPostItem.id.asc())
        )
        .scalars()
        .all()
    )

    items_by_fb_reel_id: dict[str, list[AutoPostItem]] = {}
    for it in published_items:
        if it.fb_reel_id:
            items_by_fb_reel_id.setdefault(it.fb_reel_id, []).append(it)

    targets: list[dict[str, Any]] = []
    seen_fb_ids: set[str] = set()

    for r in reels:
        linked = items_by_fb_reel_id.get(r.fb_reel_id, [])
        obj_ids = [r.fb_reel_id]
        for it in linked:
            if it.fb_post_id and it.fb_post_id not in obj_ids:
                obj_ids.append(it.fb_post_id)
        seen_fb_ids.add(r.fb_reel_id)
        targets.append(
            {
                "reel_row_id": r.id,
                "fb_reel_id": r.fb_reel_id,
                "object_ids": obj_ids,
                "autopost_item_ids": [it.id for it in linked],
                "preferred_token_id": next((it.token_id for it in linked if it.token_id is not None), None),
            }
        )

    # Include freshly published AutoPostItems not yet synced into FbReel
    for it in published_items:
        primary_oid = (it.fb_reel_id or it.fb_post_id or "").strip()
        if not primary_oid or primary_oid in seen_fb_ids:
            continue
        seen_fb_ids.add(primary_oid)
        obj_ids = [oid for oid in (it.fb_reel_id, it.fb_post_id) if oid and oid.strip()]
        targets.append(
            {
                "reel_row_id": None,
                "fb_reel_id": it.fb_reel_id or primary_oid,
                "object_ids": obj_ids,
                "autopost_item_ids": [it.id],
                "preferred_token_id": it.token_id,
            }
        )

    return targets


def _extract_active_page_tokens(page: FbPage) -> list[dict[str, Any]]:
    links = [
        lnk
        for lnk in (page.token_links or [])
        if lnk.is_enabled and lnk.token is not None and not lnk.token.is_locked
    ]
    links.sort(key=lambda lnk: (int(lnk.priority or 1), lnk.token_id))
    out: list[dict[str, Any]] = []
    for lnk in links:
        raw = (decrypt_secret(lnk.encrypted_page_access_token) or "").strip()
        if raw and lnk.token is not None:
            out.append(
                {
                    "token_id": lnk.token.id,
                    "token_name": lnk.token.name,
                    "priority": int(lnk.priority or 1),
                    "page_token": raw,
                }
            )
    return out


def _serialize_refresh_job(job: FbPageRefreshJob) -> PageRefreshJobOut:
    raw_results: list[PageRefreshItemResultOut] = []
    try:
        parsed = json.loads(job.results_json or "[]")
        if isinstance(parsed, list):
            for entry in parsed:
                if isinstance(entry, dict):
                    raw_results.append(PageRefreshItemResultOut(**entry))
    except (ValueError, TypeError):
        raw_results = []

    return PageRefreshJobOut(
        id=job.id,
        status=job.status,
        pace_preset=job.pace_preset,
        reset_avatar_flag=bool(job.reset_avatar_flag),
        release_content_ownership=bool(job.release_content_ownership),
        clear_cooldown_lock=bool(job.clear_cooldown_lock),
        remove_local_if_missing_on_fb=bool(job.remove_local_if_missing_on_fb),
        total_pages=job.total_pages,
        processed_pages=job.processed_pages,
        succeeded_pages=job.succeeded_pages,
        failed_pages=job.failed_pages,
        skipped_pages=job.skipped_pages,
        total_reels=job.total_reels,
        deleted_reels=job.deleted_reels,
        failed_reels=job.failed_reels,
        skipped_reels=job.skipped_reels,
        current_page_name=job.current_page_name,
        current_token_name=job.current_token_name,
        results=raw_results,
        error_summary=job.error_summary,
        started_at=_ensure_utc(job.started_at),
        finished_at=_ensure_utc(job.finished_at),
        created_at=_ensure_utc(job.created_at) or _utcnow(),
    )


def register_refresh_task(job_id: int, task: asyncio.Task[Any]) -> None:
    _refresh_tasks[job_id] = task
    _refresh_cancel_events.setdefault(job_id, asyncio.Event())

    def _cleanup(_t: asyncio.Task[Any]) -> None:
        if _refresh_tasks.get(job_id) is _t:
            _refresh_tasks.pop(job_id, None)
        _refresh_cancel_events.pop(job_id, None)

    task.add_done_callback(_cleanup)


def recover_orphaned_refresh_jobs(db: Session, *, force_all: bool = False) -> int:
    rows = (
        db.execute(
            select(FbPageRefreshJob).where(FbPageRefreshJob.status.in_(("pending", "running")))
        )
        .scalars()
        .all()
    )
    if not rows:
        return 0
    now = _utcnow()
    recovered = 0
    for job in rows:
        task = _refresh_tasks.get(job.id)
        if not force_all and task is not None and not task.done():
            continue
        if not force_all:
            ref_dt = _ensure_utc(job.started_at) or _ensure_utc(job.created_at) or now
            if (now - ref_dt).total_seconds() < REFRESH_ORPHAN_GRACE_SECONDS:
                continue
        job.status = "failed"
        job.current_page_name = None
        job.current_token_name = None
        job.finished_at = now
        job.error_summary = "Tiến trình làm mới Page bị gián đoạn (Backend khởi động lại)."
        recovered += 1
    if recovered:
        db.commit()
    return recovered


def build_refresh_preview(db: Session, page_ids: list[int]) -> PageRefreshPreviewResponse:
    ordered_ids = _dedupe_ids(page_ids)
    pages = (
        db.execute(
            select(FbPage)
            .options(selectinload(FbPage.token_links).selectinload(FbTokenPage.token))
            .where(FbPage.id.in_(ordered_ids))
        )
        .scalars()
        .all()
    )
    page_by_id = {p.id: p for p in pages}
    states = (
        db.execute(select(FbPageState).where(FbPageState.page_id.in_(ordered_ids)))
        .scalars()
        .all()
    )
    state_by_page = {s.page_id: s for s in states}
    active_autopost_ids = _load_active_autopost_page_ids(db, ordered_ids)

    preview_pages: list[PageRefreshPreviewPageOut] = []
    eligible_count = 0
    skipped_count = 0
    total_reels = 0
    warnings: list[str] = []

    active_conflict_count = 0
    no_token_count = 0

    for pid in ordered_ids:
        page = page_by_id.get(pid)
        if page is None:
            continue
        st = state_by_page.get(pid)
        active_toks = _extract_active_page_tokens(page)
        targets = _collect_page_refresh_targets(db, pid)
        has_active_ap = pid in active_autopost_ids

        eligible = True
        skip_reason: str | None = None
        if has_active_ap:
            eligible = False
            skip_reason = "Page đang nằm trong chiến dịch Auto Post đang chạy/chờ."
            active_conflict_count += 1
        elif len(targets) > 0 and not active_toks:
            eligible = False
            skip_reason = "Page có Reels nhưng chưa có Token hoạt động nào để xóa trên Facebook."
            no_token_count += 1

        if eligible:
            eligible_count += 1
            total_reels += len(targets)
        else:
            skipped_count += 1

        preview_pages.append(
            PageRefreshPreviewPageOut(
                page_id=page.id,
                fb_page_id=page.fb_page_id,
                page_name=page.name,
                avatar_url=page.avatar_url,
                reels_count=len(targets),
                total_reel_views=int(st.total_reel_views if st else 0),
                active_token_count=len(active_toks),
                token_names=[t["token_name"] for t in active_toks],
                has_active_autopost=has_active_ap,
                eligible=eligible,
                skip_reason=skip_reason,
            )
        )

    if active_conflict_count > 0:
        warnings.append(
            f"{active_conflict_count} Page đang trong chiến dịch Auto Post sẽ tự động bị bỏ qua để tránh xung đột."
        )
    if no_token_count > 0:
        warnings.append(
            f"{no_token_count} Page chưa có Token sống nên không thể gửi lệnh xóa Reels lên Facebook."
        )
    if total_reels >= 60:
        warnings.append(
            f"Bạn đang xóa {total_reels} Reels hàng loạt — hệ thống tự giãn cách theo nhịp, nghỉ giữa batch và xoay vòng Token để bảo vệ BM."
        )

    return PageRefreshPreviewResponse(
        pages=preview_pages,
        total_pages=len(preview_pages),
        eligible_pages=eligible_count,
        skipped_pages=skipped_count,
        total_reels_to_delete=total_reels,
        estimated_seconds_safe=_estimate_seconds(total_reels, "safe"),
        estimated_seconds_ultra_safe=_estimate_seconds(total_reels, "ultra_safe"),
        warnings=warnings,
    )


def create_refresh_job(
    db: Session, payload: PageRefreshExecuteRequest
) -> tuple[FbPageRefreshJob, list[int]]:
    recover_orphaned_refresh_jobs(db, force_all=False)
    running = (
        db.execute(
            select(FbPageRefreshJob.id)
            .where(FbPageRefreshJob.status.in_(("pending", "running")))
            .limit(1)
        )
        .scalars()
        .first()
    )
    if running is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Đang có tiến trình Làm mới Page chạy nền. Vui lòng đợi hoàn tất hoặc hủy trước khi tạo đợt mới.",
        )

    ordered_ids = _dedupe_ids(payload.page_ids)
    preview = build_refresh_preview(db, ordered_ids)
    if preview.total_pages == 0:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy Fanpage hợp lệ nào để làm mới.",
        )

    job = FbPageRefreshJob(
        status="pending",
        pace_preset=payload.pace_preset,
        reset_avatar_flag=bool(payload.reset_avatar_flag),
        release_content_ownership=bool(payload.release_content_ownership),
        clear_cooldown_lock=bool(payload.clear_cooldown_lock),
        remove_local_if_missing_on_fb=bool(payload.remove_local_if_missing_on_fb),
        total_pages=preview.total_pages,
        total_reels=preview.total_reels_to_delete,
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return job, ordered_ids


def get_refresh_job(db: Session, job_id: int) -> PageRefreshJobOut:
    job = db.get(FbPageRefreshJob, job_id)
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy tiến trình Làm mới Page.",
        )
    return _serialize_refresh_job(job)


def get_latest_refresh_job(db: Session) -> PageRefreshJobOut | None:
    recover_orphaned_refresh_jobs(db, force_all=False)
    job = (
        db.execute(select(FbPageRefreshJob).order_by(desc(FbPageRefreshJob.id)).limit(1))
        .scalars()
        .first()
    )
    return _serialize_refresh_job(job) if job else None


def cancel_refresh_job(db: Session, job_id: int) -> PageRefreshJobOut:
    job = db.get(FbPageRefreshJob, job_id)
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy tiến trình Làm mới Page.",
        )
    ev = _refresh_cancel_events.get(job_id)
    if ev is not None:
        ev.set()
    if job.status in ("pending", "running"):
        job.status = "cancelled"
        job.current_page_name = None
        job.current_token_name = None
        job.finished_at = _utcnow()
        job.error_summary = (
            f"Đã hủy tiến trình theo yêu cầu người dùng "
            f"(đã xử lý {job.processed_pages}/{job.total_pages} Page, xóa {job.deleted_reels}/{job.total_reels} Reels)."
        )
        db.commit()
        db.refresh(job)
    return _serialize_refresh_job(job)


async def _sleep_interruptible(seconds: float, cancel_ev: asyncio.Event) -> bool:
    """Sleep up to `seconds`, returning False immediately if `cancel_ev` is triggered."""
    if seconds <= 0:
        return not cancel_ev.is_set()
    try:
        await asyncio.wait_for(cancel_ev.wait(), timeout=seconds)
        return False
    except asyncio.TimeoutError:
        return not cancel_ev.is_set()


async def run_refresh_job_by_id(
    job_id: int,
    target_page_ids: list[int],
    graph_client: MetaGraphClient,
    *,
    session_factory=SessionLocal,
    skip_delays: bool = False,
) -> None:
    cancel_ev = _refresh_cancel_events.setdefault(job_id, asyncio.Event())

    try:
        with session_factory() as db:
            job = db.get(FbPageRefreshJob, job_id)
            if job is None or job.status == "cancelled":
                return
            pace_preset = job.pace_preset if job.pace_preset in REFRESH_PACE_DELAYS else "safe"
            reset_avatar_flag = bool(job.reset_avatar_flag)
            release_content_ownership = bool(job.release_content_ownership)
            clear_cooldown_lock = bool(job.clear_cooldown_lock)
            remove_local_if_missing = bool(job.remove_local_if_missing_on_fb)

            job.status = "running"
            job.started_at = _utcnow()
            db.commit()

            pages = (
                db.execute(
                    select(FbPage)
                    .options(selectinload(FbPage.token_links).selectinload(FbTokenPage.token))
                    .where(FbPage.id.in_(target_page_ids))
                )
                .scalars()
                .all()
            )
            page_by_id = {p.id: p for p in pages}
            active_autopost_ids = _load_active_autopost_page_ids(db, target_page_ids)

            work_specs: list[dict[str, Any]] = []
            for pid in target_page_ids:
                page = page_by_id.get(pid)
                if page is None:
                    continue
                targets = _collect_page_refresh_targets(db, pid)
                work_specs.append(
                    {
                        "page_id": page.id,
                        "fb_page_id": page.fb_page_id,
                        "page_name": page.name,
                        "has_active_autopost": pid in active_autopost_ids,
                        "tokens": _extract_active_page_tokens(page),
                        "targets": targets,
                    }
                )

            job.total_pages = len(work_specs)
            job.total_reels = sum(
                len(spec["targets"])
                for spec in work_specs
                if not spec["has_active_autopost"] and (len(spec["targets"]) == 0 or bool(spec["tokens"]))
            )
            db.commit()

        d_min, d_max = REFRESH_PACE_DELAYS[pace_preset]
        batch_sz = REFRESH_BATCH_SIZE[pace_preset]
        rest_min, rest_max = REFRESH_BATCH_REST_RANGE[pace_preset]

        token_delete_counts: dict[int, int] = {}
        rate_limited_token_ids: set[int] = set()
        results_list: list[dict[str, Any]] = []
        remote_calls_made = 0
        aborted_by_rate_limit = False
        abort_reason: str | None = None

        for spec in work_specs:
            if cancel_ev.is_set():
                break

            page_id: int = spec["page_id"]
            fb_page_id: str = spec["fb_page_id"]
            page_name: str = spec["page_name"]
            targets: list[dict[str, Any]] = spec["targets"]
            page_tokens: list[dict[str, Any]] = spec["tokens"]

            with session_factory() as db:
                j = db.get(FbPageRefreshJob, job_id)
                if j is None or j.status == "cancelled":
                    return
                j.current_page_name = page_name
                db.commit()

            if aborted_by_rate_limit:
                res_entry = PageRefreshItemResultOut(
                    page_id=page_id,
                    fb_page_id=fb_page_id,
                    page_name=page_name,
                    status="skipped",
                    reels_total=len(targets),
                    message="Đã dừng sớm do Meta giới hạn tần suất (Rate Limit / Action Block).",
                ).model_dump()
                results_list.append(res_entry)
                with session_factory() as db:
                    j = db.get(FbPageRefreshJob, job_id)
                    if j is not None:
                        j.processed_pages += 1
                        j.skipped_pages += 1
                        j.skipped_reels += len(targets)
                        j.results_json = json.dumps(results_list, ensure_ascii=False)
                        db.commit()
                continue

            if spec["has_active_autopost"]:
                res_entry = PageRefreshItemResultOut(
                    page_id=page_id,
                    fb_page_id=fb_page_id,
                    page_name=page_name,
                    status="skipped",
                    reels_total=len(targets),
                    message="Bỏ qua vì Page đang nằm trong chiến dịch Auto Post đang hoạt động.",
                ).model_dump()
                results_list.append(res_entry)
                with session_factory() as db:
                    j = db.get(FbPageRefreshJob, job_id)
                    if j is not None:
                        j.processed_pages += 1
                        j.skipped_pages += 1
                        j.results_json = json.dumps(results_list, ensure_ascii=False)
                        db.commit()
                continue

            if targets and not page_tokens:
                res_entry = PageRefreshItemResultOut(
                    page_id=page_id,
                    fb_page_id=fb_page_id,
                    page_name=page_name,
                    status="failed",
                    reels_total=len(targets),
                    reels_failed=len(targets),
                    message="Page không có Token hoạt động nào đang bật để xóa Reels trên Facebook.",
                ).model_dump()
                results_list.append(res_entry)
                with session_factory() as db:
                    j = db.get(FbPageRefreshJob, job_id)
                    if j is not None:
                        j.processed_pages += 1
                        j.failed_pages += 1
                        j.failed_reels += len(targets)
                        j.results_json = json.dumps(results_list, ensure_ascii=False)
                        db.commit()
                continue

            deleted_reel_row_ids: list[int] = []
            deleted_autopost_item_ids: list[int] = []
            page_deleted_count = 0
            page_failed_count = 0
            page_tokens_used: list[str] = []
            last_page_err: str | None = None

            for t_item in targets:
                if cancel_ev.is_set() or aborted_by_rate_limit:
                    break

                # Order tokens by least-used (Round-Robin across tokens managing this Page)
                usable_tokens = [
                    tk
                    for tk in page_tokens
                    if tk["token_id"] not in rate_limited_token_ids
                    and meta_rate_guard.get_cooldown(tk["page_token"]) is None
                ]
                usable_tokens.sort(
                    key=lambda tk: (
                        token_delete_counts.get(tk["token_id"], 0),
                        tk["priority"],
                        tk["token_id"],
                    )
                )
                if not usable_tokens:
                    aborted_by_rate_limit = True
                    abort_reason = (
                        f"Không còn Token khả dụng (tất cả đều đang cooldown/rate-limit) tại Page '{page_name}'."
                    )
                    page_failed_count += 1
                    last_page_err = abort_reason
                    break

                if remote_calls_made > 0 and not skip_delays:
                    if batch_sz > 0 and remote_calls_made % batch_sz == 0:
                        if not await _sleep_interruptible(random.uniform(rest_min, rest_max), cancel_ev):
                            break
                    else:
                        if not await _sleep_interruptible(random.uniform(d_min, d_max), cancel_ev):
                            break
                remote_calls_made += 1

                item_deleted = False
                saw_not_found = False
                saw_non_not_found = False
                last_exc: MetaGraphError | None = None
                used_tok_name: str | None = None

                for tk in usable_tokens:
                    if cancel_ev.is_set():
                        break
                    tid = int(tk["token_id"])
                    tname = str(tk["token_name"])
                    ptok = str(tk["page_token"])
                    with session_factory() as db:
                        j = db.get(FbPageRefreshJob, job_id)
                        if j is not None and j.status == "running":
                            j.current_token_name = tname
                            db.commit()

                    token_tripped = False
                    page_suspended_exc: MetaGraphError | None = None
                    for oid in t_item["object_ids"]:
                        try:
                            ok = await graph_client.delete_post(ptok, oid)
                            if ok:
                                item_deleted = True
                                used_tok_name = tname
                                token_delete_counts[tid] = token_delete_counts.get(tid, 0) + 1
                                break
                            last_exc = MetaGraphError(f"Meta trả về success=false khi xóa {oid}.")
                            saw_non_not_found = True
                        except MetaGraphError as exc:
                            last_exc = exc
                            if is_page_suspended_or_inaccessible_error(exc):
                                page_suspended_exc = exc
                                break
                            if is_circuit_breaker_error(exc):
                                rate_limited_token_ids.add(tid)
                                token_tripped = True
                                break
                            if _is_not_found_error(exc):
                                saw_not_found = True
                            else:
                                saw_non_not_found = True
                            continue

                    if item_deleted:
                        break
                    if page_suspended_exc is not None:
                        with session_factory() as db:
                            ap_set = db.get(AutoPostSettings, 1)
                            auto_del = (
                                bool(getattr(ap_set, "auto_delete_suspended_pages", True))
                                if ap_set is not None
                                else True
                            )
                            if auto_del:
                                facebook_service.purge_suspended_page_locally(
                                    db,
                                    page_id,
                                    reason=f"Page bị đình chỉ / không truy cập được khi Làm mới Page: {page_suspended_exc.format_short()}",
                                    source="page_refresh",
                                    token_id=tid,
                                    token_name=tname,
                                    error_code=page_suspended_exc.code,
                                    error_subcode=page_suspended_exc.subcode,
                                    error_message=page_suspended_exc.format_short(),
                                )
                                db.commit()
                        break
                    if token_tripped:
                        continue

                if cancel_ev.is_set():
                    break

                if item_deleted or (saw_not_found and not saw_non_not_found and remove_local_if_missing):
                    page_deleted_count += 1
                    if t_item["reel_row_id"] is not None:
                        deleted_reel_row_ids.append(int(t_item["reel_row_id"]))
                    deleted_autopost_item_ids.extend(t_item["autopost_item_ids"])
                    if used_tok_name and used_tok_name not in page_tokens_used:
                        page_tokens_used.append(used_tok_name)
                else:
                    page_failed_count += 1
                    last_page_err = last_exc.format_short() if last_exc else "Không thể xóa bài viết."
                    # If all tokens on this page are now rate-limited -> abort job to protect BM
                    if all(tk["token_id"] in rate_limited_token_ids for tk in page_tokens):
                        aborted_by_rate_limit = True
                        abort_reason = f"Meta giới hạn tần suất tại Page '{page_name}': {last_page_err}"

                with session_factory() as db:
                    j = db.get(FbPageRefreshJob, job_id)
                    if j is not None and j.status == "running":
                        if item_deleted or (
                            saw_not_found and not saw_non_not_found and remove_local_if_missing
                        ):
                            j.deleted_reels += 1
                        else:
                            j.failed_reels += 1
                        db.commit()

            if cancel_ev.is_set():
                break

            # Persist local DB cleanup & state resets for this Page
            cooldown_cleared = False
            avatar_reset = False
            content_released_count = 0

            with session_factory() as db:
                page_still_exists = db.get(FbPage, page_id) is not None
                if page_still_exists and deleted_reel_row_ids:
                    reel_rows = (
                        db.execute(select(FbReel).where(FbReel.id.in_(deleted_reel_row_ids)))
                        .scalars()
                        .all()
                    )
                    for rr in reel_rows:
                        db.delete(rr)

                if deleted_autopost_item_ids:
                    ap_rows = (
                        db.execute(
                            select(AutoPostItem).where(AutoPostItem.id.in_(deleted_autopost_item_ids))
                        )
                        .scalars()
                        .all()
                    )
                    for ap in ap_rows:
                        if ap.status == "published":
                            ap.status = "deleted"
                            ap.updated_at = _utcnow()

                db.flush()
                if page_still_exists:
                    recalculate_page_state_kpis(db, page_id)

                all_page_reels_cleared = page_failed_count == 0
                if page_still_exists and all_page_reels_cleared:
                    st = _get_or_create_page_state(db, page_id)
                    if clear_cooldown_lock and st.lock_type in ("post_cooldown", "post_error"):
                        st.lock_type = "none"
                        st.locked_at = None
                        st.locked_until = None
                        st.lock_reason = None
                        cooldown_cleared = True

                    if reset_avatar_flag:
                        p_row = db.get(FbPage, page_id)
                        if p_row is not None and p_row.avatar_auto_set_at is not None:
                            p_row.avatar_auto_set_at = None
                            p_row.updated_at = _utcnow()
                            avatar_reset = True

                    if release_content_ownership:
                        claimed_cids = _load_active_claimed_content_ids(db)
                        owned_cis = (
                            db.execute(
                                select(ContentItem).where(ContentItem.owner_page_id == page_id)
                            )
                            .scalars()
                            .all()
                        )
                        source_ids_to_sync: set[int] = set()
                        for ci in owned_cis:
                            if ci.id in claimed_cids:
                                continue
                            ci.owner_page_id = None
                            if ci.status == "used":
                                ci.status = "ready"
                            ci.updated_at = _utcnow()
                            content_released_count += 1
                            if ci.source_id is not None:
                                source_ids_to_sync.add(ci.source_id)
                        for sid in source_ids_to_sync:
                            content_service.sync_source_status(db, sid)

                if page_failed_count == 0:
                    p_status: str = "succeeded"
                    msg_parts = [
                        f"Đã xóa {page_deleted_count}/{len(targets)} Reels"
                        if targets
                        else "Page đã trống sẵn (0 Reels)"
                    ]
                    if cooldown_cleared:
                        msg_parts.append("đã mở cooldown")
                    if avatar_reset:
                        msg_parts.append("đã reset Avatar bài đầu")
                    if content_released_count > 0:
                        msg_parts.append(f"đã giải phóng {content_released_count} video")
                    p_msg = " · ".join(msg_parts) + "."
                elif page_deleted_count > 0:
                    p_status = "partial"
                    p_msg = (
                        f"Xóa được {page_deleted_count}/{len(targets)} Reels, "
                        f"còn {page_failed_count} lỗi ({last_page_err or 'lỗi Meta'})."
                    )
                else:
                    p_status = "failed"
                    p_msg = last_page_err or "Không thể xóa Reels trên Fanpage này."

                res_entry = PageRefreshItemResultOut(
                    page_id=page_id,
                    fb_page_id=fb_page_id,
                    page_name=page_name,
                    status=p_status,  # type: ignore[arg-type]
                    reels_total=len(targets),
                    reels_deleted=page_deleted_count,
                    reels_failed=page_failed_count,
                    cooldown_cleared=cooldown_cleared,
                    avatar_reset=avatar_reset,
                    content_released_count=content_released_count,
                    tokens_used=page_tokens_used,
                    message=p_msg,
                ).model_dump()
                results_list.append(res_entry)

                j = db.get(FbPageRefreshJob, job_id)
                if j is not None:
                    j.processed_pages += 1
                    if p_status == "succeeded":
                        j.succeeded_pages += 1
                    else:
                        j.failed_pages += 1
                    j.results_json = json.dumps(results_list, ensure_ascii=False)
                db.commit()

        # Finalize job
        with session_factory() as db:
            j = db.get(FbPageRefreshJob, job_id)
            if j is None:
                return
            j.current_page_name = None
            j.current_token_name = None
            j.finished_at = _utcnow()
            j.results_json = json.dumps(results_list, ensure_ascii=False)
            if cancel_ev.is_set() or j.status == "cancelled":
                j.status = "cancelled"
                if not j.error_summary:
                    j.error_summary = (
                        f"Đã hủy tiến trình (hoàn tất {j.succeeded_pages}/{j.total_pages} Page, "
                        f"đã xóa {j.deleted_reels} Reels)."
                    )
            elif aborted_by_rate_limit:
                j.status = "partial" if (j.succeeded_pages > 0 or j.deleted_reels > 0) else "failed"
                j.error_summary = (
                    f"Đã dừng sớm để bảo vệ BM ({abort_reason or 'Meta giới hạn tần suất'}). "
                    f"Đã xóa {j.deleted_reels}/{j.total_reels} Reels."
                )
            elif j.failed_pages > 0:
                j.status = "partial" if j.succeeded_pages > 0 else "failed"
                j.error_summary = (
                    f"Hoàn tất {j.succeeded_pages}/{j.total_pages} Page, {j.failed_pages} lỗi, {j.skipped_pages} bỏ qua."
                )
            else:
                j.status = "completed"
                j.error_summary = None
            db.commit()
    except asyncio.CancelledError:
        with session_factory() as db:
            j = db.get(FbPageRefreshJob, job_id)
            if j is not None and j.status in ("pending", "running"):
                j.status = "cancelled"
                j.current_page_name = None
                j.current_token_name = None
                j.finished_at = _utcnow()
                j.error_summary = "Tiến trình làm mới Page đã bị hủy."
                db.commit()
        raise
    except Exception as exc:
        with session_factory() as db:
            j = db.get(FbPageRefreshJob, job_id)
            if j is not None and j.status in ("pending", "running"):
                j.status = "failed"
                j.current_page_name = None
                j.current_token_name = None
                j.finished_at = _utcnow()
                j.error_summary = f"Lỗi bất ngờ khi làm mới Page: {exc}"
                db.commit()
    finally:
        aclose = getattr(graph_client, "aclose", None)
        if callable(aclose):
            try:
                await aclose()
            except Exception:
                pass

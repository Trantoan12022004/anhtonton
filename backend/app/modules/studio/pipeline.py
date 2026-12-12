import asyncio
from datetime import datetime, timezone
import os
from pathlib import Path
import subprocess
import threading
from typing import Any
from urllib.parse import quote
import uuid
from fastapi import HTTPException, status
from sqlalchemy import desc, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.modules.content import service as content_service
from app.modules.content.schemas import ContentItemCreate
from app.modules.media.video_utils import (
    generate_dated_random_video_stem,
    probe_video_metadata,
)
from app.modules.studio import service as studio_service
from app.modules.studio.ai_queue import acquire_heavy_ai_slot
from app.modules.studio.job_guard import (
    STUDIO_JOB_START_LOCK,
    ensure_no_other_studio_job_running,
)
from app.modules.studio.lut_utils import slugify_filter
from app.modules.studio.models import StudioBatchItem, StudioBatchJob, StudioPreset
from app.modules.studio.render_engine import RenderCancelledError, render_video_with_preset
from app.modules.studio.schemas import (
    BatchRenderCreateRequest,
    BatchRenderItemOut,
    BatchRenderJobOut,
)
from app.modules.studio.subtitle_engine import WordTiming, transcribe_video_to_words
from app.modules.studio.upscale_engine import terminate_subprocess_safely

_batch_tasks: set[asyncio.Task[Any]] = set()
_batch_tasks_by_id: dict[int, asyncio.Task[Any]] = {}
_batch_cancel_events: dict[int, threading.Event] = {}
_batch_active_procs: dict[int, set[subprocess.Popen[Any]]] = {}
_batch_procs_lock = threading.Lock()
# Live volatile progress for active items: item_id -> (progress_percent, progress_message)
_live_item_progress: dict[int, tuple[float, str]] = {}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _serialize_batch_item(row: StudioBatchItem) -> BatchRenderItemOut:
    progress_pct = row.progress_percent
    progress_msg = row.progress_message or ""
    if row.status == "running" and row.id in _live_item_progress:
        progress_pct, progress_msg = _live_item_progress[row.id]
    elif row.status == "completed":
        progress_pct = 100.0

    output_filename: str | None = None
    duration_seconds: float | None = None
    width: int | None = None
    height: int | None = None
    size_bytes = 0
    thumbnail_url: str | None = None
    stream_url: str | None = None

    if row.output_video_path:
        p = Path(row.output_video_path)
        output_filename = p.name
        if p.is_file():
            try:
                st = p.stat()
                size_bytes = st.st_size
                meta = probe_video_metadata(p, get_settings().ffprobe_path)
                duration_seconds = meta.duration_seconds
                width = meta.width
                height = meta.height
                encoded = quote(str(p.resolve()), safe="")
                ver = f"{st.st_mtime_ns}_{st.st_size}"
                thumbnail_url = f"/api/v1/media/videos/thumbnail?path={encoded}&v={ver}"
                stream_url = f"/api/v1/media/videos/stream?path={encoded}&v={ver}"
            except OSError:
                pass

    return BatchRenderItemOut(
        id=row.id,
        job_id=row.job_id,
        source_video_path=row.source_video_path,
        source_video_name=row.source_video_name,
        preset_id=row.preset_id,
        preset_name=row.preset_name,
        status=row.status,  # type: ignore[arg-type]
        progress_percent=round(max(0.0, min(100.0, float(progress_pct))), 1),
        progress_message=progress_msg,
        output_video_path=row.output_video_path,
        output_filename=output_filename,
        content_item_id=row.content_item_id,
        encoder_used=row.encoder_used,
        error_message=row.error_message,
        duration_seconds=duration_seconds,
        width=width,
        height=height,
        size_bytes=size_bytes,
        thumbnail_url=thumbnail_url,
        stream_url=stream_url,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _serialize_batch_job(db: Session, job: StudioBatchJob) -> BatchRenderJobOut:
    items = (
        db.execute(
            select(StudioBatchItem)
            .where(StudioBatchItem.job_id == job.id)
            .order_by(StudioBatchItem.id.asc())
        )
        .scalars()
        .all()
    )
    serialized_items = [_serialize_batch_item(it) for it in items]
    if serialized_items:
        total_pct = sum(
            100.0 if it.status in ("completed", "failed") else it.progress_percent
            for it in serialized_items
        )
        overall = round(total_pct / len(serialized_items), 1)
    else:
        overall = 100.0 if job.status in ("completed", "partial", "failed", "cancelled") else 0.0

    return BatchRenderJobOut(
        id=job.id,
        batch_slug=job.batch_slug,
        status=job.status,  # type: ignore[arg-type]
        total_items=job.total_items,
        completed_items=job.completed_items,
        failed_items=job.failed_items,
        overall_progress_percent=overall,
        output_dir=job.output_dir,
        max_concurrency=job.max_concurrency,
        project_id=job.project_id,
        started_at=job.started_at,
        finished_at=job.finished_at,
        created_at=job.created_at,
        updated_at=job.updated_at,
        items=serialized_items,
    )


def recover_orphaned_batch_jobs(db: Session, *, force_all: bool = False) -> int:
    """Recover queued/running batch jobs whose worker task no longer exists (e.g., after app restart)."""
    stuck_jobs = (
        db.execute(
            select(StudioBatchJob).where(StudioBatchJob.status.in_(("queued", "running")))
        )
        .scalars()
        .all()
    )
    recovered = 0
    now = _utcnow()
    for job in stuck_jobs:
        task = _batch_tasks_by_id.get(job.id)
        if not force_all and task is not None and not task.done():
            continue
        items = (
            db.execute(select(StudioBatchItem).where(StudioBatchItem.job_id == job.id))
            .scalars()
            .all()
        )
        for it in items:
            if it.status in ("pending", "running"):
                it.status = "cancelled"
                it.progress_message = "Tiến trình bị gián đoạn trước đó (đã dừng)."
                it.updated_at = now
        job.status = "cancelled"
        job.finished_at = now
        job.updated_at = now
        recovered += 1
    if recovered:
        db.commit()
    return recovered


def list_batch_jobs(db: Session, *, limit: int = 20) -> list[BatchRenderJobOut]:
    recover_orphaned_batch_jobs(db, force_all=False)
    jobs = (
        db.execute(
            select(StudioBatchJob)
            .order_by(desc(StudioBatchJob.created_at), desc(StudioBatchJob.id))
            .limit(max(1, min(limit, 100)))
        )
        .scalars()
        .all()
    )
    return [_serialize_batch_job(db, j) for j in jobs]


def get_batch_job(db: Session, job_id: int) -> BatchRenderJobOut:
    recover_orphaned_batch_jobs(db, force_all=False)
    job = db.get(StudioBatchJob, job_id)
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy tiến trình render hàng loạt.",
        )
    return _serialize_batch_job(db, job)


def cancel_batch_render_job(db: Session, job_id: int) -> BatchRenderJobOut:
    """Immediately signal cancellation, terminate live FFmpeg/AI subprocesses, and mark job cancelled."""
    job = db.get(StudioBatchJob, job_id)
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy tiến trình render hàng loạt.",
        )

    if job.status not in ("queued", "running"):
        return _serialize_batch_job(db, job)

    cancel_ev = _batch_cancel_events.get(job_id)
    if cancel_ev is not None:
        cancel_ev.set()

    # Kill any active FFmpeg / Real-ESRGAN child processes immediately to free CPU/GPU
    with _batch_procs_lock:
        procs = list(_batch_active_procs.get(job_id, set()))
    for proc in procs:
        terminate_subprocess_safely(proc)

    now = _utcnow()
    items = (
        db.execute(select(StudioBatchItem).where(StudioBatchItem.job_id == job_id))
        .scalars()
        .all()
    )
    for it in items:
        if it.status in ("pending", "running"):
            cur_pct = _live_item_progress.get(it.id, (it.progress_percent, ""))[0]
            it.status = "cancelled"
            it.progress_percent = cur_pct
            it.progress_message = "Đã hủy bởi người dùng."
            it.error_message = None
            it.updated_at = now
            _live_item_progress.pop(it.id, None)

    job.status = "cancelled"
    job.finished_at = now
    job.updated_at = now
    db.commit()
    db.refresh(job)
    return _serialize_batch_job(db, job)


def delete_batch_job(db: Session, job_id: int) -> None:
    recover_orphaned_batch_jobs(db, force_all=False)
    job = db.get(StudioBatchJob, job_id)
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy tiến trình render hàng loạt.",
        )
    if job.status in ("queued", "running"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Tiến trình đang chạy. Hãy bấm Hủy tiến trình trước khi xóa khỏi lịch sử.",
        )
    db.delete(job)
    db.commit()


def _unique_output_file_path(out_dir: Path, video_stem: str, preset_slug: str, reserved: set[str]) -> Path:
    safe_stem = slugify_filter(video_stem, 48) or "video"
    base_name = f"{safe_stem}__{preset_slug}"
    cand = (out_dir / f"{base_name}.mp4").resolve()
    idx = 2
    while str(cand).lower() in reserved or cand.exists():
        cand = (out_dir / f"{base_name}_{idx}.mp4").resolve()
        idx += 1
    reserved.add(str(cand).lower())
    return cand


async def _run_batch_job(
    job_id: int,
    session_factory: sessionmaker | None = None,
) -> None:
    factory = session_factory or SessionLocal
    cfg = get_settings()
    cancel_ev = _batch_cancel_events.setdefault(job_id, threading.Event())
    with _batch_procs_lock:
        _batch_active_procs.setdefault(job_id, set())

    try:
        with factory() as db:
            job = db.get(StudioBatchJob, job_id)
            if job is None or job.status == "cancelled" or cancel_ev.is_set():
                return
            job.status = "running"
            job.started_at = _utcnow()
            job.updated_at = _utcnow()
            db.commit()

            batch_slug = job.batch_slug
            out_dir = Path(job.output_dir)
            out_dir.mkdir(parents=True, exist_ok=True)
            max_conc = max(1, min(job.max_concurrency, 8))
            item_ids = (
                db.execute(
                    select(StudioBatchItem.id)
                    .where(StudioBatchItem.job_id == job_id)
                    .order_by(StudioBatchItem.id.asc())
                )
                .scalars()
                .all()
            )

        semaphore = asyncio.Semaphore(max_conc)
        reserved_paths: set[str] = set()
        reserved_lock = asyncio.Lock()

        # Reuse Whisper transcription when multiple presets share the same (source_video, model)
        subtitle_cache: dict[tuple[str, str], list[WordTiming]] = {}
        subtitle_locks: dict[tuple[str, str], asyncio.Lock] = {}

        def _mark_item_cancelled(iid: int, partial_out: Path | None = None) -> None:
            if partial_out is not None:
                try:
                    if partial_out.is_file():
                        partial_out.unlink(missing_ok=True)
                except OSError:
                    pass
            with factory() as db_c:
                db_item = db_c.get(StudioBatchItem, iid)
                if db_item is not None and db_item.status != "completed":
                    cur_pct = _live_item_progress.get(iid, (db_item.progress_percent, ""))[0]
                    db_item.status = "cancelled"
                    db_item.progress_percent = cur_pct
                    db_item.progress_message = "Đã hủy bởi người dùng."
                    db_item.error_message = None
                    db_item.updated_at = _utcnow()
                    db_c.commit()

        async def _process_item(item_id: int) -> None:
            out_path: Path | None = None
            if cancel_ev.is_set():
                _mark_item_cancelled(item_id)
                return

            async with semaphore:
                if cancel_ev.is_set():
                    _mark_item_cancelled(item_id)
                    return

                _live_item_progress[item_id] = (2.0, "Đang chuẩn bị cấu hình Preset...")
                try:
                    with factory() as db:
                        item = db.get(StudioBatchItem, item_id)
                        if item is None or item.status == "cancelled":
                            return
                        if cancel_ev.is_set():
                            item.status = "cancelled"
                            item.progress_message = "Đã hủy bởi người dùng."
                            item.error_message = None
                            item.updated_at = _utcnow()
                            db.commit()
                            return
                        item.status = "running"
                        item.progress_percent = 2.0
                        item.progress_message = "Đang chuẩn bị cấu hình Preset..."
                        item.updated_at = _utcnow()
                        db.commit()

                        src_path = Path(item.source_video_path)
                        if not src_path.is_file():
                            raise RuntimeError(f"Không tìm thấy video nguồn: {src_path}")

                        if item.preset_id is None:
                            raise RuntimeError("Thiếu preset_id cho mục render.")
                        preset = studio_service.get_preset_or_404(db, item.preset_id)
                        preset_name = preset.name
                        spec = studio_service.build_render_spec_from_preset(db, preset)
                        spec.x264_threads = max(2, min(4, (os.cpu_count() or 4) // max(1, max_conc)))

                    if cancel_ev.is_set():
                        raise RenderCancelledError("Tiến trình render đã bị hủy.")

                    async with reserved_lock:
                        out_stem = generate_dated_random_video_stem(
                            out_dir, ext=".mp4", reserved=reserved_paths
                        )
                        out_path = (out_dir / f"{out_stem}.mp4").resolve()

                    # Shared Whisper transcription cache per (source_video, model) at speed=1.0, scaled per preset speed
                    precomputed_words: list[WordTiming] | None = None
                    if spec.subtitle_enabled:
                        cache_key = (str(src_path.resolve()), spec.subtitle_model)
                        lock = subtitle_locks.setdefault(cache_key, asyncio.Lock())
                        async with lock:
                            if cancel_ev.is_set():
                                raise RenderCancelledError("Tiến trình render đã bị hủy.")
                            if cache_key not in subtitle_cache:
                                def _run_whisper_queued(
                                    vp=src_path,
                                    msize=spec.subtitle_model,
                                    iid=item_id,
                                ) -> list[WordTiming]:
                                    if cancel_ev.is_set():
                                        raise RenderCancelledError("Tiến trình render đã bị hủy.")
                                    with acquire_heavy_ai_slot(
                                        on_wait=lambda: _live_item_progress.__setitem__(
                                            iid,
                                            (8.0, "Đang chờ lượt tạo phụ đề AI (Whisper)..."),
                                        )
                                    ):
                                        if cancel_ev.is_set():
                                            raise RenderCancelledError("Tiến trình render đã bị hủy.")
                                        _live_item_progress[iid] = (
                                            10.0,
                                            f"Đang nhận diện phụ đề EN ({msize})...",
                                        )
                                        return transcribe_video_to_words(
                                            vp,
                                            model_size=msize,
                                            speed=1.0,
                                        )

                                subtitle_cache[cache_key] = await asyncio.to_thread(
                                    _run_whisper_queued
                                )
                            spd = max(0.25, float(spec.speed or 1.0))
                            precomputed_words = [
                                WordTiming(word=w.word, start=w.start / spd, end=w.end / spd)
                                for w in subtitle_cache[cache_key]
                            ]

                    if cancel_ev.is_set():
                        raise RenderCancelledError("Tiến trình render đã bị hủy.")

                    def _on_progress(pct: float, msg: str) -> None:
                        if not cancel_ev.is_set():
                            _live_item_progress[item_id] = (pct, msg)

                    current_proc_ref: list[subprocess.Popen[Any] | None] = [None]

                    def _on_proc_change(proc: subprocess.Popen[Any] | None) -> None:
                        with _batch_procs_lock:
                            bucket = _batch_active_procs.setdefault(job_id, set())
                            prev = current_proc_ref[0]
                            if prev is not None:
                                bucket.discard(prev)
                            current_proc_ref[0] = proc
                            if proc is not None:
                                if cancel_ev.is_set():
                                    terminate_subprocess_safely(proc)
                                else:
                                    bucket.add(proc)

                    render_res = await asyncio.to_thread(
                        render_video_with_preset,
                        ffmpeg_path=cfg.ffmpeg_path,
                        ffprobe_path=cfg.ffprobe_path,
                        input_video=src_path,
                        output_video=out_path,
                        spec=spec,
                        precomputed_words=precomputed_words,
                        on_progress=_on_progress,
                        cancel_event=cancel_ev,
                        on_process_change=_on_proc_change,
                    )

                    if cancel_ev.is_set():
                        raise RenderCancelledError("Tiến trình render đã bị hủy.")

                    # Save finished video as an independent row in Tab Content (empty caption & link per Option 1 spec)
                    with factory() as db_done:
                        db_job = db_done.get(StudioBatchJob, job_id)
                        if db_job is not None and db_job.status == "cancelled":
                            raise RenderCancelledError("Tiến trình render đã bị hủy.")

                        content_row = content_service.create_content_record(
                            db_done,
                            ContentItemCreate(
                                project_id=db_job.project_id if db_job is not None else None,
                                title=out_stem,
                                video_path=str(render_res.output_path.resolve()),
                                original_video_path=str(src_path.resolve()),
                                caption="",
                                first_chapter_url="",
                                preset_id=item.preset_id,
                                preset_name=preset_name,
                                batch_id=batch_slug,
                                origin_mode="option1_batch",
                                status="ready",
                            ),
                            commit=False,
                        )

                        db_item = db_done.get(StudioBatchItem, item_id)
                        if db_item is not None:
                            db_item.status = "completed"
                            db_item.progress_percent = 100.0
                            db_item.progress_message = "Hoàn thành & đã lưu vào Tab Content"
                            db_item.output_video_path = str(render_res.output_path.resolve())
                            db_item.content_item_id = content_row.id
                            db_item.encoder_used = render_res.encoder_used
                            db_item.error_message = None
                            db_item.updated_at = _utcnow()
                        if db_job is not None:
                            db_job.completed_items += 1
                            db_job.updated_at = _utcnow()
                        db_done.commit()

                except (RenderCancelledError, asyncio.CancelledError):
                    _mark_item_cancelled(item_id, partial_out=out_path)
                except Exception as exc:
                    if cancel_ev.is_set():
                        _mark_item_cancelled(item_id, partial_out=out_path)
                    else:
                        detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
                        with factory() as db_err:
                            db_item = db_err.get(StudioBatchItem, item_id)
                            db_job = db_err.get(StudioBatchJob, job_id)
                            if db_item is not None:
                                cur_pct = _live_item_progress.get(item_id, (db_item.progress_percent, ""))[0]
                                db_item.status = "failed"
                                db_item.progress_percent = cur_pct
                                db_item.progress_message = "Render thất bại"
                                db_item.error_message = str(detail)
                                db_item.updated_at = _utcnow()
                            if db_job is not None:
                                db_job.failed_items += 1
                                db_job.updated_at = _utcnow()
                            db_err.commit()
                finally:
                    _live_item_progress.pop(item_id, None)

        await asyncio.gather(*(_process_item(iid) for iid in item_ids))

        with factory() as db_fin:
            db_job = db_fin.get(StudioBatchJob, job_id)
            if db_job is not None:
                if cancel_ev.is_set() or db_job.status == "cancelled":
                    db_job.status = "cancelled"
                    leftovers = (
                        db_fin.execute(
                            select(StudioBatchItem).where(
                                StudioBatchItem.job_id == job_id,
                                StudioBatchItem.status.in_(("pending", "running")),
                            )
                        )
                        .scalars()
                        .all()
                    )
                    for it in leftovers:
                        it.status = "cancelled"
                        it.progress_message = "Đã hủy bởi người dùng."
                        it.updated_at = _utcnow()
                elif db_job.failed_items == 0:
                    db_job.status = "completed"
                elif db_job.completed_items > 0:
                    db_job.status = "partial"
                else:
                    db_job.status = "failed"
                db_job.finished_at = _utcnow()
                db_job.updated_at = _utcnow()
                db_fin.commit()
    finally:
        _batch_cancel_events.pop(job_id, None)
        with _batch_procs_lock:
            _batch_active_procs.pop(job_id, None)


async def start_batch_render_job(
    db: Session,
    payload: BatchRenderCreateRequest,
    *,
    inline: bool = False,
) -> BatchRenderJobOut:
    # Deduplicate while preserving order
    unique_videos: list[Path] = []
    seen_v: set[str] = set()
    for raw in payload.video_paths:
        cleaned = raw.strip()
        if not cleaned:
            continue
        p = Path(cleaned)
        if not p.is_absolute():
            p = (get_settings().resolved_media_dir / p).resolve()
        else:
            p = p.resolve()
        if not p.is_file():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Không tìm thấy file video nguồn: '{p}'.",
            )
        key = str(p).lower()
        if key not in seen_v:
            seen_v.add(key)
            unique_videos.append(p)

    if not unique_videos:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Vui lòng chọn ít nhất 1 video hợp lệ.",
        )

    unique_preset_ids = list(dict.fromkeys(payload.preset_ids))
    presets: list[StudioPreset] = []
    for pid in unique_preset_ids:
        presets.append(studio_service.get_preset_or_404(db, pid))

    # Run at the exact concurrency configured in Settings; heavy AI steps serialize internally to 1 slot
    studio_cfg = studio_service.ensure_studio_settings(db)
    configured_concurrency = max(1, min(int(studio_cfg.max_concurrent_video_jobs or 2), 8))
    requested_concurrency = (
        payload.max_concurrency
        if payload.max_concurrency is not None
        else configured_concurrency
    )
    effective_concurrency = max(1, min(int(requested_concurrency), 8))

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    batch_slug = f"batch-{stamp}-{uuid.uuid4().hex[:4]}"
    out_dir = (get_settings().resolved_studio_outputs_dir / batch_slug).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    with STUDIO_JOB_START_LOCK:
        ensure_no_other_studio_job_running(db)

        job = StudioBatchJob(
            batch_slug=batch_slug,
            status="queued",
            total_items=len(unique_videos) * len(presets),
            completed_items=0,
            failed_items=0,
            output_dir=str(out_dir),
            max_concurrency=effective_concurrency,
            project_id=payload.project_id,
        )
        db.add(job)
        db.flush()

        for vpath in unique_videos:
            for preset in presets:
                db.add(
                    StudioBatchItem(
                        job_id=job.id,
                        source_video_path=str(vpath),
                        source_video_name=vpath.name,
                        preset_id=preset.id,
                        preset_name=preset.name,
                        status="pending",
                        progress_percent=0.0,
                        progress_message="Đang chờ lượt render...",
                    )
                )

        db.commit()
        db.refresh(job)
        job_id = job.id

        if not inline:
            _batch_cancel_events[job_id] = threading.Event()
            bg_factory = sessionmaker(bind=db.get_bind(), autoflush=False, autocommit=False)
            task = asyncio.create_task(_run_batch_job(job_id, session_factory=bg_factory))
            _batch_tasks.add(task)
            _batch_tasks_by_id[job_id] = task

            def _cleanup_task(t: asyncio.Task[Any]) -> None:
                _batch_tasks.discard(t)
                if _batch_tasks_by_id.get(job_id) is t:
                    _batch_tasks_by_id.pop(job_id, None)

            task.add_done_callback(_cleanup_task)
            return _serialize_batch_job(db, job)

    inline_factory = sessionmaker(bind=db.get_bind(), autoflush=False, autocommit=False)
    await _run_batch_job(job_id, session_factory=inline_factory)
    db.expire_all()
    return get_batch_job(db, job_id)

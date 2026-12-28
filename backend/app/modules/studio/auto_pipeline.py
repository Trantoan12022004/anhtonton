import asyncio
from datetime import datetime, timezone
import inspect
import json
import os
from pathlib import Path
import re
import subprocess
import threading
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlparse
import uuid
import httpx
from fastapi import HTTPException, status
from sqlalchemy import desc, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.core.error_guidance import format_user_actionable_error, looks_like_story_article_url
from app.modules.content import service as content_service
from app.modules.content.exporter import (
    ExportContentRow,
    build_content_excel_workbook,
    export_content_bundle_to_directory,
    extract_clean_caption,
    status_to_vietnamese_label,
    write_content_excel_to_path,
)
from app.modules.content.models import ContentProject, ContentSource
from app.modules.content.schemas import (
    ContentBundleExportResponse,
    ContentItemCreate,
    ContentSourceCreate,
)
from app.modules.license.service import (
    enforce_auto_pipeline_entitlements,
    get_effective_entitlements,
    record_usage_delta,
    require_full_features_license,
    schedule_autoreels_usage_report,
)
from app.modules.media.downloader import (
    VideoDownloadCancelledError,
    VideoDownloadError,
    VideoDownloader,
    get_video_downloader,
)
from app.modules.media.video_utils import generate_dated_random_video_stem
from app.modules.stories import service as stories_service
from app.modules.stories.cms_client import CmsApiClient, get_cms_client
from app.modules.stories.models import ScrapedStory
from app.modules.stories.schemas import StoryScrapeAndPublishRequest, StoryScrapeRequest
from app.modules.stories.scraper import StoryHttpFetcher, get_story_fetcher
from app.modules.studio import service as studio_service
from app.modules.studio.ai_queue import acquire_heavy_ai_slot
from app.modules.studio.fb_comment_extractor import (
    clean_facebook_reels_title,
    extract_story_url_from_facebook_comments,
    extract_story_url_from_text,
    maybe_expand_short_url,
)
from app.modules.studio.job_guard import (
    STUDIO_JOB_START_LOCK,
    ensure_no_other_studio_job_running,
)
from app.modules.studio.models import StudioAutoItem, StudioAutoJob, StudioPreset
from app.modules.studio.render_engine import RenderCancelledError, render_video_with_preset
from app.modules.studio.schemas import (
    AutoPipelineBundleExportRequest,
    AutoPipelineCreateRequest,
    AutoPipelineItemOut,
    AutoPipelineJobOut,
    AutoPipelineJobResumeRequest,
    AutoPipelineResumeRequest,
    AutoRenderedOutputOut,
)
from app.modules.studio.subtitle_engine import WordTiming, transcribe_video_to_words
from app.modules.studio.upscale_engine import terminate_subprocess_safely

MAX_AUTO_CONCURRENCY = 8

_auto_tasks: set[asyncio.Task[Any]] = set()
_auto_tasks_by_id: dict[int, asyncio.Task[Any]] = {}
# Graceful pause flag: active items finish cleanly, pending items pause and save state
_auto_pause_requested: set[int] = set()
# Immediate cancel event: aborts active download / scrape / FFmpeg subprocesses immediately
_auto_cancel_events: dict[int, threading.Event] = {}
_auto_active_procs: dict[int, set[subprocess.Popen[Any]]] = {}
_auto_procs_lock = threading.Lock()
_auto_active_story_ids: dict[int, set[int]] = {}
_auto_stories_lock = threading.Lock()
_live_auto_progress: dict[int, tuple[float, str]] = {}

URL_RE = re.compile(
    r"(?i)\b(?:https?://[^\s<>'\"()\[\]]+|www\.[a-z0-9.-]+\.[a-z]{2,}(?:/[^\s<>'\"()\[\]]*)?)"
)

SOCIAL_IGNORE_HOSTS = {
    "facebook.com",
    "www.facebook.com",
    "m.facebook.com",
    "web.facebook.com",
    "fb.com",
    "www.fb.com",
    "fb.watch",
    "instagram.com",
    "www.instagram.com",
    "tiktok.com",
    "www.tiktok.com",
    "youtube.com",
    "www.youtube.com",
    "youtu.be",
}

SHORTENER_HOSTS = {
    "bit.ly",
    "tinyurl.com",
    "t.co",
    "rb.gy",
    "cutt.ly",
    "shorturl.at",
    "rebrand.ly",
    "is.gd",
    "ow.ly",
    "s.id",
    "goo.gl",
    "tiny.cc",
}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _clamp_concurrency(val: int | None, fallback: int = 2) -> int:
    return max(1, min(int(val or fallback), MAX_AUTO_CONCURRENCY))


def _clean_matched_url(raw: str) -> str:
    url = raw.strip().rstrip(".,;:!?…\"'”’)")
    if url.lower().startswith("www."):
        url = f"https://{url}"
    return url


def _unwrap_facebook_redirect(url: str) -> str:
    """Unwrap Facebook's outbound link shim: https://l.facebook.com/l.php?u=<encoded>."""
    try:
        parsed = urlparse(url)
        host = (parsed.netloc or "").lower()
        if host.endswith("facebook.com") and parsed.path.startswith("/l.php"):
            qs = parse_qs(parsed.query)
            target = (qs.get("u") or [None])[0]
            if target:
                decoded = unquote(target).strip()
                if decoded.startswith(("http://", "https://")):
                    return decoded
    except Exception:
        pass
    return url


async def _maybe_expand_short_url(url: str) -> str:
    try:
        host = (urlparse(url).netloc or "").lower().removeprefix("www.")
        if host not in SHORTENER_HOSTS:
            return url
        async with httpx.AsyncClient(follow_redirects=True, timeout=8.0) as client:
            resp = await client.head(url)
            final = str(resp.url)
            if final.startswith(("http://", "https://")):
                return final
    except Exception:
        pass
    return url


def extract_story_url_from_caption(caption: str | None) -> str | None:
    """Extract the most likely story URL from a Reels caption, ignoring social & CDN self-links."""
    return extract_story_url_from_text(caption)


def compose_final_caption(
    raw_caption: str | None,
    first_chapter_url: str | None,
    *,
    append_link: bool = True,
) -> str:
    """Strip URLs from original Reels caption and optionally append first_chapter_url on a clean new line."""
    cleaned_lines: list[str] = []
    if raw_caption:
        for line in raw_caption.splitlines():
            no_urls = URL_RE.sub("", line).strip()
            if not no_urls:
                if cleaned_lines and cleaned_lines[-1] != "":
                    cleaned_lines.append("")
                continue
            if re.fullmatch(r"[\s:;\-–—|👉👇🔗➡️]+", no_urls):
                continue
            cleaned_lines.append(no_urls)

    while cleaned_lines and cleaned_lines[0] == "":
        cleaned_lines.pop(0)
    while cleaned_lines and cleaned_lines[-1] == "":
        cleaned_lines.pop()

    base_text = "\n".join(cleaned_lines).strip()
    if not append_link:
        return base_text
    ch1 = (first_chapter_url or "").strip()
    if base_text and ch1:
        return f"{base_text}\n{ch1}"
    return ch1 or base_text


def _file_media_urls(raw_path: str | None) -> tuple[str | None, str | None, str | None]:
    if not raw_path:
        return None, None, None
    p = Path(raw_path)
    if not p.is_file():
        return p.name, None, None
    try:
        st = p.stat()
        encoded = quote(str(p.resolve()), safe="")
        ver = f"{st.st_mtime_ns}_{st.st_size}"
        return (
            p.name,
            f"/api/v1/media/videos/thumbnail?path={encoded}&v={ver}",
            f"/api/v1/media/videos/stream?path={encoded}&v={ver}",
        )
    except OSError:
        return p.name, None, None


def _parse_rendered_outputs(raw_json: str | None) -> list[dict[str, Any]]:
    try:
        data = json.loads(raw_json or "[]")
        if isinstance(data, list):
            return [entry for entry in data if isinstance(entry, dict)]
    except Exception:
        pass
    return []


def _serialize_auto_item(row: StudioAutoItem) -> AutoPipelineItemOut:
    pct = row.progress_percent
    msg = row.progress_message or ""
    if row.status in ("downloading", "scraping_story", "rendering") and row.id in _live_auto_progress:
        pct, msg = _live_auto_progress[row.id]
    elif row.status == "completed":
        pct = 100.0

    dl_name, dl_thumb, dl_stream = _file_media_urls(row.downloaded_video_path)

    rendered_list: list[AutoRenderedOutputOut] = []
    for entry in _parse_rendered_outputs(row.rendered_outputs_json):
        out_name, out_thumb, out_stream = _file_media_urls(entry.get("output_video_path"))
        rendered_list.append(
            AutoRenderedOutputOut(
                preset_id=entry.get("preset_id"),
                preset_name=str(entry.get("preset_name") or ""),
                status=entry.get("status") if entry.get("status") in ("completed", "failed") else "completed",
                output_video_path=entry.get("output_video_path"),
                output_filename=out_name,
                content_item_id=entry.get("content_item_id"),
                encoder_used=entry.get("encoder_used"),
                error_message=entry.get("error_message"),
                thumbnail_url=out_thumb,
                stream_url=out_stream,
            )
        )

    return AutoPipelineItemOut(
        id=row.id,
        job_id=row.job_id,
        index_number=row.index_number,
        reels_url=row.reels_url,
        status=row.status,  # type: ignore[arg-type]
        checkpoint_stage=getattr(row, "checkpoint_stage", "download") or "download",
        content_source_id=getattr(row, "content_source_id", None),
        progress_percent=round(max(0.0, min(100.0, float(pct))), 1),
        progress_message=msg,
        error_message=row.error_message,
        downloaded_video_path=row.downloaded_video_path,
        downloaded_filename=dl_name,
        downloaded_thumbnail_url=dl_thumb,
        downloaded_stream_url=dl_stream,
        reels_title=row.reels_title,
        reels_caption=row.reels_caption,
        extracted_story_url=row.extracted_story_url,
        story_url=row.story_url,
        scraped_story_id=row.scraped_story_id,
        story_title=row.story_title,
        first_chapter_url=row.first_chapter_url,
        total_chapters=row.total_chapters,
        cover_image_url=row.cover_image_url,
        final_caption=row.final_caption,
        rendered_outputs=rendered_list,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _serialize_auto_job(db: Session, job: StudioAutoJob) -> AutoPipelineJobOut:
    items = (
        db.execute(
            select(StudioAutoItem)
            .where(StudioAutoItem.job_id == job.id)
            .order_by(StudioAutoItem.index_number.asc(), StudioAutoItem.id.asc())
        )
        .scalars()
        .all()
    )
    serialized = [_serialize_auto_item(it) for it in items]

    preset_ids: list[int] = []
    try:
        raw_pids = json.loads(job.preset_ids_json or "[]")
        if isinstance(raw_pids, list):
            preset_ids = [int(x) for x in raw_pids if str(x).isdigit()]
    except Exception:
        pass

    preset_names: list[str] = []
    if preset_ids:
        rows = db.execute(select(StudioPreset).where(StudioPreset.id.in_(preset_ids))).scalars().all()
        by_id = {r.id: r.name for r in rows}
        preset_names = [by_id[pid] for pid in preset_ids if pid in by_id]

    project_name: str | None = None
    if getattr(job, "project_id", None) is not None:
        proj = db.get(ContentProject, job.project_id)
        if proj is not None:
            project_name = proj.name

    paused_cnt = sum(1 for it in serialized if it.status == "paused")
    cancelled_cnt = sum(1 for it in serialized if it.status == "cancelled")

    if serialized:
        total_pct = sum(
            100.0 if it.status in ("completed", "failed", "download_failed") else it.progress_percent
            for it in serialized
        )
        overall = round(total_pct / len(serialized), 1)
    else:
        overall = 100.0 if job.status in ("completed", "partial", "failed", "cancelled") else 0.0

    return AutoPipelineJobOut(
        id=job.id,
        batch_slug=job.batch_slug,
        status=job.status,  # type: ignore[arg-type]
        preset_ids=preset_ids,
        preset_names=preset_names,
        pause_before_scrape=bool(job.pause_before_scrape),
        append_link_to_caption=bool(getattr(job, "append_link_to_caption", True)),
        translate_to_en=job.translate_to_en,
        max_chapters=getattr(job, "max_chapters", None),
        project_id=getattr(job, "project_id", None),
        project_name=project_name,
        total_items=job.total_items,
        completed_items=job.completed_items,
        waiting_items=job.waiting_items,
        paused_items=paused_cnt,
        failed_items=job.failed_items,
        cancelled_items=cancelled_cnt,
        max_concurrency=_clamp_concurrency(getattr(job, "max_concurrency", 2)),
        overall_progress_percent=overall,
        output_dir=job.output_dir,
        excel_export_path=getattr(job, "excel_export_path", None),
        paused_at=getattr(job, "paused_at", None),
        started_at=job.started_at,
        finished_at=job.finished_at,
        created_at=job.created_at,
        updated_at=job.updated_at,
        items=serialized,
    )


def _build_export_rows_for_auto_job(db: Session, job: StudioAutoJob) -> list[ExportContentRow]:
    items = (
        db.execute(
            select(StudioAutoItem)
            .where(StudioAutoItem.job_id == job.id)
            .order_by(StudioAutoItem.index_number.asc(), StudioAutoItem.id.asc())
        )
        .scalars()
        .all()
    )
    proj_name = ""
    if getattr(job, "project_id", None) is not None:
        proj = db.get(ContentProject, job.project_id)
        if proj is not None:
            proj_name = proj.name

    preset_ids: list[int] = []
    try:
        preset_ids = [int(x) for x in json.loads(job.preset_ids_json or "[]") if str(x).isdigit()]
    except Exception:
        pass
    is_type2 = len(preset_ids) == 0

    append_link = bool(getattr(job, "append_link_to_caption", True))
    rows: list[ExportContentRow] = []
    seq = 1
    for it in items:
        if it.status != "completed":
            continue
        first_ch = (it.first_chapter_url or "").strip()
        full_cap = (it.final_caption or "").strip() or compose_final_caption(
            it.reels_caption, first_ch, append_link=append_link
        )
        clean_cap = extract_clean_caption(full_cap, first_ch)
        title = (it.story_title or it.reels_title or f"Reels #{it.index_number}").strip()

        if is_type2:
            rows.append(
                ExportContentRow(
                    index_number=seq,
                    video_path="",
                    video_filename="",
                    video_stem="",
                    title=title,
                    clean_caption=clean_cap,
                    first_chapter_url=first_ch,
                    full_caption=full_cap,
                    source_story_url=it.story_url or "",
                    source_reels_url=it.reels_url or "",
                    total_chapters=it.total_chapters,
                    preset_name="Chờ gắn video",
                    project_name=proj_name,
                    status_label="Chưa có video",
                )
            )
            seq += 1
        else:
            outputs = _parse_rendered_outputs(it.rendered_outputs_json)
            for out in outputs:
                if out.get("status") != "completed":
                    continue
                vp = (out.get("output_video_path") or "").strip()
                p = Path(vp) if vp else None
                rows.append(
                    ExportContentRow(
                        index_number=seq,
                        video_path=vp,
                        video_filename=p.name if p else "",
                        video_stem=p.stem if p else "",
                        title=title,
                        clean_caption=clean_cap,
                        first_chapter_url=first_ch,
                        full_caption=full_cap,
                        source_story_url=it.story_url or "",
                        source_reels_url=it.reels_url or "",
                        total_chapters=it.total_chapters,
                        preset_name=str(out.get("preset_name") or ""),
                        project_name=proj_name,
                        status_label=status_to_vietnamese_label("ready"),
                    )
                )
                seq += 1

    return rows


def _sync_auto_job_excel_export(db: Session, job: StudioAutoJob) -> Path | None:
    """Automatically generate/update export_<batch_slug>.xlsx inside job.output_dir."""
    rows = _build_export_rows_for_auto_job(db, job)
    if not rows:
        return None
    try:
        out_dir = Path(job.output_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        excel_file = out_dir / f"export_{job.batch_slug}.xlsx"
        saved = write_content_excel_to_path(rows, excel_file, sheet_title="Auto Pipeline")
        job.excel_export_path = str(saved)
        return saved
    except Exception:
        return None


def _refresh_job_status(db: Session, job_id: int, *, sync_excel: bool = False) -> None:
    job = db.get(StudioAutoJob, job_id)
    if job is None:
        return
    items = (
        db.execute(select(StudioAutoItem).where(StudioAutoItem.job_id == job_id))
        .scalars()
        .all()
    )
    completed = sum(1 for it in items if it.status == "completed")
    waiting = sum(
        1 for it in items if it.status in ("waiting_story_url", "waiting_chapter_url")
    )
    paused = sum(1 for it in items if it.status == "paused")
    failed = sum(1 for it in items if it.status in ("download_failed", "failed"))
    cancelled = sum(1 for it in items if it.status == "cancelled")
    active = sum(
        1 for it in items if it.status in ("pending", "downloading", "scraping_story", "rendering")
    )

    cancel_ev = _auto_cancel_events.get(job_id)
    is_cancelled = (cancel_ev is not None and cancel_ev.is_set()) or job.status == "cancelled"
    is_pause_requested = job_id in _auto_pause_requested

    job.completed_items = completed
    job.waiting_items = waiting
    job.failed_items = failed

    if is_cancelled and active == 0:
        job.status = "cancelled"
        job.finished_at = job.finished_at or _utcnow()
    elif active > 0:
        job.status = "pausing" if is_pause_requested else "running"
    elif paused > 0 or is_pause_requested:
        job.status = "paused"
        job.paused_at = job.paused_at or _utcnow()
    elif waiting > 0:
        job.status = "waiting_input"
    elif completed == len(items) and len(items) > 0:
        job.status = "completed"
        job.finished_at = _utcnow()
    elif cancelled > 0 and completed == 0 and failed == 0:
        job.status = "cancelled"
        job.finished_at = job.finished_at or _utcnow()
    elif completed > 0:
        job.status = "partial"
        job.finished_at = _utcnow()
    else:
        job.status = "failed"
        job.finished_at = _utcnow()

    if sync_excel and completed > 0 and job.status in ("completed", "partial", "paused", "waiting_input", "cancelled"):
        _sync_auto_job_excel_export(db, job)

    job.updated_at = _utcnow()
    db.commit()


def recover_orphaned_auto_jobs(db: Session, *, force_all: bool = False) -> int:
    """Recover running/queued/pausing Auto jobs whose worker task no longer exists (e.g., app restart).

    Transitions interrupted jobs to 'paused' so saved checkpoints can be resumed cleanly.
    """
    stuck_jobs = (
        db.execute(
            select(StudioAutoJob).where(
                StudioAutoJob.status.in_(("queued", "running", "pausing"))
            )
        )
        .scalars()
        .all()
    )
    recovered = 0
    now = _utcnow()
    for job in stuck_jobs:
        task = _auto_tasks_by_id.get(job.id)
        if not force_all and task is not None and not task.done():
            continue
        items = (
            db.execute(select(StudioAutoItem).where(StudioAutoItem.job_id == job.id))
            .scalars()
            .all()
        )
        for it in items:
            if it.status in ("pending", "downloading", "scraping_story", "rendering"):
                it.status = "paused"
                it.progress_message = (
                    "Đã tạm dừng do ứng dụng khởi động lại — bấm Tiếp tục để chạy nối từ bước đang dở."
                )
                it.updated_at = now
        job.status = "paused"
        job.paused_at = now
        job.updated_at = now
        if any(it.status == "completed" for it in items):
            _sync_auto_job_excel_export(db, job)
        recovered += 1
    if recovered:
        db.commit()
    return recovered


def list_auto_jobs(db: Session, *, limit: int = 20) -> list[AutoPipelineJobOut]:
    recover_orphaned_auto_jobs(db, force_all=False)
    jobs = (
        db.execute(
            select(StudioAutoJob)
            .order_by(desc(StudioAutoJob.created_at), desc(StudioAutoJob.id))
            .limit(max(1, min(limit, 100)))
        )
        .scalars()
        .all()
    )
    return [_serialize_auto_job(db, j) for j in jobs]


def get_auto_job(db: Session, job_id: int) -> AutoPipelineJobOut:
    recover_orphaned_auto_jobs(db, force_all=False)
    job = db.get(StudioAutoJob, job_id)
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy tiến trình Auto Pipeline.",
        )
    return _serialize_auto_job(db, job)


def delete_auto_job(db: Session, job_id: int) -> None:
    recover_orphaned_auto_jobs(db, force_all=False)
    job = db.get(StudioAutoJob, job_id)
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy tiến trình Auto Pipeline.",
        )
    if job.status in ("queued", "running", "pausing"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Tiến trình đang chạy. Hãy bấm Tạm dừng hoặc Hủy tiến trình trước khi xóa.",
        )
    db.delete(job)
    db.commit()


def pause_auto_pipeline_job(db: Session, job_id: int) -> AutoPipelineJobOut:
    """Request a graceful pause: finish in-flight items cleanly, pause pending items & persist state."""
    job = db.get(StudioAutoJob, job_id)
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy tiến trình Auto Pipeline.",
        )
    if job.status == "paused":
        return _serialize_auto_job(db, job)
    if job.status not in ("queued", "running", "pausing", "waiting_input"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Không thể tạm dừng tiến trình đang ở trạng thái '{job.status}'.",
        )

    _auto_pause_requested.add(job_id)
    now = _utcnow()
    items = (
        db.execute(select(StudioAutoItem).where(StudioAutoItem.job_id == job_id))
        .scalars()
        .all()
    )
    in_flight = [
        it for it in items if it.status in ("downloading", "scraping_story", "rendering")
    ]
    task = _auto_tasks_by_id.get(job_id)
    has_live_task = task is not None and not task.done()

    if in_flight and has_live_task:
        # Mark not-yet-started items as paused right away; in-flight items finish cleanly
        for it in items:
            if it.status == "pending":
                it.status = "paused"
                it.progress_message = "Đã tạm dừng — chờ bấm Tiếp tục."
                it.updated_at = now
        job.status = "pausing"
        job.updated_at = now
        db.commit()
    else:
        for it in items:
            if it.status in ("pending", "downloading", "scraping_story", "rendering"):
                it.status = "paused"
                it.progress_message = "Đã tạm dừng — chờ bấm Tiếp tục."
                it.updated_at = now
        job.status = "paused"
        job.paused_at = now
        job.updated_at = now
        _auto_pause_requested.discard(job_id)
        if any(it.status == "completed" for it in items):
            _sync_auto_job_excel_export(db, job)
        db.commit()

    db.refresh(job)
    return _serialize_auto_job(db, job)


def cancel_auto_pipeline_job(db: Session, job_id: int) -> AutoPipelineJobOut:
    """Immediately cancel an Auto Pipeline job, abort active subprocesses, keep completed items."""
    job = db.get(StudioAutoJob, job_id)
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy tiến trình Auto Pipeline.",
        )
    if job.status == "cancelled":
        return _serialize_auto_job(db, job)

    _auto_pause_requested.discard(job_id)
    cancel_ev = _auto_cancel_events.setdefault(job_id, threading.Event())
    cancel_ev.set()

    # Cancel active story scrapes
    with _auto_stories_lock:
        active_sids = list(_auto_active_story_ids.get(job_id, set()))
    for sid in active_sids:
        try:
            stories_service.cancel_scrape(sid)
        except Exception:
            pass

    # Terminate active FFmpeg / Real-ESRGAN subprocesses immediately
    with _auto_procs_lock:
        procs = list(_auto_active_procs.get(job_id, set()))
    for proc in procs:
        terminate_subprocess_safely(proc)

    now = _utcnow()
    items = (
        db.execute(select(StudioAutoItem).where(StudioAutoItem.job_id == job_id))
        .scalars()
        .all()
    )
    for it in items:
        if it.status not in ("completed", "failed", "download_failed", "cancelled"):
            cur_pct = _live_auto_progress.get(it.id, (it.progress_percent, ""))[0]
            it.status = "cancelled"
            it.progress_percent = cur_pct
            it.progress_message = "Đã hủy bởi người dùng."
            it.error_message = None
            it.updated_at = now
            _live_auto_progress.pop(it.id, None)

    job.status = "cancelled"
    job.finished_at = now
    job.updated_at = now
    if any(it.status == "completed" for it in items):
        _sync_auto_job_excel_export(db, job)
    db.commit()
    db.refresh(job)
    return _serialize_auto_job(db, job)


def export_auto_job_excel_bytes(db: Session, job_id: int) -> tuple[bytes, str]:
    job = db.get(StudioAutoJob, job_id)
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy tiến trình Auto Pipeline.",
        )
    rows = _build_export_rows_for_auto_job(db, job)
    if not rows:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Tiến trình này chưa có mục hoàn thành nào để xuất Excel.",
        )
    data = build_content_excel_workbook(rows, sheet_title="Auto Pipeline")
    filename = f"export_{job.batch_slug}.xlsx"
    return data, filename


def export_auto_job_bundle(
    db: Session, job_id: int, payload: AutoPipelineBundleExportRequest
) -> ContentBundleExportResponse:
    job = db.get(StudioAutoJob, job_id)
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy tiến trình Auto Pipeline.",
        )
    rows = _build_export_rows_for_auto_job(db, job)
    if not rows:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Tiến trình này chưa có mục hoàn thành nào để xuất trọn gói.",
        )
    target = Path(payload.target_dir.strip())
    excel_name = (payload.excel_filename or "").strip() or f"export_{job.batch_slug}.xlsx"
    try:
        res = export_content_bundle_to_directory(
            rows,
            target,
            prefix_sequence=payload.prefix_sequence,
            excel_filename=excel_name,
            sheet_title="Auto Pipeline",
        )
    except OSError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Không thể xuất trọn gói vào thư mục '{target}': {exc}",
        ) from exc

    return ContentBundleExportResponse(
        target_dir=res.target_dir,
        excel_path=res.excel_path,
        total_rows=res.total_rows,
        exported_videos_count=res.exported_videos_count,
        skipped_no_video_count=res.skipped_no_video_count,
        missing_files=res.missing_files,
        message=res.message,
    )


def _resolve_item_resume_stage(item: StudioAutoItem) -> str:
    """Determine exact checkpoint stage to resume from without repeating finished work."""
    has_video = bool(item.downloaded_video_path and Path(item.downloaded_video_path).is_file())
    if has_video and (item.first_chapter_url or "").strip():
        return "render"
    if has_video and (item.story_url or "").strip():
        return "scrape"
    if has_video and item.checkpoint_stage in ("scrape", "render"):
        return "scrape"
    return "download"


async def _call_downloader(
    downloader: VideoDownloader,
    *,
    url: str,
    output_dir: Path,
    stem_name: str,
    on_progress: Any,
    cancel_event: threading.Event | None,
):
    sig = inspect.signature(downloader.download_highest_quality)
    supports_cancel = "cancel_event" in sig.parameters or any(
        p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
    )
    if supports_cancel:
        return await downloader.download_highest_quality(
            url=url,
            output_dir=output_dir,
            stem_name=stem_name,
            on_progress=on_progress,
            cancel_event=cancel_event,
        )
    return await downloader.download_highest_quality(
        url=url,
        output_dir=output_dir,
        stem_name=stem_name,
        on_progress=on_progress,
    )


async def _run_item_from_stage(
    item_id: int,
    *,
    start_stage: str,
    downloader: VideoDownloader,
    fetcher: StoryHttpFetcher,
    cms_client: CmsApiClient,
    session_factory: sessionmaker,
    translate_to_en_override: bool | None = None,
    render_semaphore: asyncio.Semaphore | None = None,
    reserved_paths: set[str] | None = None,
    reserved_lock: asyncio.Lock | None = None,
    cancel_event: threading.Event | None = None,
) -> None:
    """Execute one Reels item through: download -> extract_link -> scrape -> render_presets -> save_content."""
    cfg = get_settings()
    local_reserved = reserved_paths if reserved_paths is not None else set()
    local_reserved_lock = reserved_lock if reserved_lock is not None else asyncio.Lock()

    def _is_cancelled() -> bool:
        return cancel_event is not None and cancel_event.is_set()

    def _mark_item_cancelled(partial_out: Path | None = None) -> None:
        if partial_out is not None:
            try:
                if partial_out.is_file():
                    partial_out.unlink(missing_ok=True)
            except OSError:
                pass
        with session_factory() as db_c:
            it_c = db_c.get(StudioAutoItem, item_id)
            if it_c is not None and it_c.status != "completed":
                cur_pct = _live_auto_progress.get(item_id, (it_c.progress_percent, ""))[0]
                it_c.status = "cancelled"
                it_c.progress_percent = cur_pct
                it_c.progress_message = "Đã hủy bởi người dùng."
                it_c.error_message = None
                it_c.updated_at = _utcnow()
                db_c.commit()
                _refresh_job_status(db_c, it_c.job_id)

    try:
        # Load job & item snapshot
        with session_factory() as db:
            item = db.get(StudioAutoItem, item_id)
            if item is None or item.status == "cancelled" or _is_cancelled():
                return
            job = db.get(StudioAutoJob, item.job_id)
            if job is None or job.status == "cancelled":
                return
            job_id = job.id
            batch_slug = job.batch_slug
            out_dir = Path(job.output_dir)
            job_max_conc = _clamp_concurrency(getattr(job, "max_concurrency", 2))
            pause_before_scrape = bool(job.pause_before_scrape)
            effective_translate_to_en = (
                translate_to_en_override
                if translate_to_en_override is not None
                else job.translate_to_en
            )
            effective_max_chapters = getattr(job, "max_chapters", None)
            job_project_id = getattr(job, "project_id", None)
            preset_ids = [int(x) for x in json.loads(job.preset_ids_json or "[]") if str(x).isdigit()]
            reels_url = item.reels_url

        effective_render_sem = (
            render_semaphore
            if render_semaphore is not None
            else asyncio.Semaphore(job_max_conc)
        )

        downloads_dir = (out_dir / "source_reels").resolve()
        downloads_dir.mkdir(parents=True, exist_ok=True)

        # ---- STAGE 1: Download Reels ----
        if start_stage == "download":
            if _is_cancelled():
                _mark_item_cancelled()
                return
            _live_auto_progress[item_id] = (5.0, "Đang tải video Reels chất lượng cao...")
            with session_factory() as db:
                it = db.get(StudioAutoItem, item_id)
                if it is None or it.status == "cancelled":
                    return
                it.status = "downloading"
                it.checkpoint_stage = "download"
                it.progress_percent = 5.0
                it.progress_message = "Đang tải video Reels chất lượng cao..."
                it.error_message = None
                it.updated_at = _utcnow()
                db.commit()
                _refresh_job_status(db, job_id)

            def _on_dl_progress(pct: float, _downloaded: int, _total: int) -> None:
                if not _is_cancelled():
                    mapped = 5.0 + (pct * 0.25)  # 5% -> 30%
                    _live_auto_progress[item_id] = (mapped, f"Đang tải video Reels ({int(pct)}%)...")

            try:
                async with local_reserved_lock:
                    dl_stem = generate_dated_random_video_stem(
                        downloads_dir, ext=".mp4", reserved=local_reserved
                    )
                dl_res = await _call_downloader(
                    downloader,
                    url=reels_url,
                    output_dir=downloads_dir,
                    stem_name=dl_stem,
                    on_progress=_on_dl_progress,
                    cancel_event=cancel_event,
                )
            except VideoDownloadCancelledError:
                _mark_item_cancelled()
                return
            except (VideoDownloadError, Exception) as exc:
                if _is_cancelled():
                    _mark_item_cancelled()
                    return
                with session_factory() as db:
                    it = db.get(StudioAutoItem, item_id)
                    if it is not None:
                        it.status = "download_failed"
                        it.progress_percent = 10.0
                        it.progress_message = "Tải video thất bại — đã dừng dòng này."
                        it.error_message = str(exc)
                        it.updated_at = _utcnow()
                        db.commit()
                    _refresh_job_status(db, job_id)
                return

            if _is_cancelled():
                _mark_item_cancelled()
                return

            raw_caption = dl_res.caption or dl_res.title or ""
            clean_reels_title = clean_facebook_reels_title(dl_res.title)
            extracted_url = extract_story_url_from_caption(raw_caption)
            extracted_from_comment = False
            if extracted_url:
                extracted_url = await maybe_expand_short_url(extracted_url)
            else:
                _live_auto_progress[item_id] = (
                    31.0,
                    "Không thấy link trong caption — đang quét bình luận (comment) Reels...",
                )
                comment_res = await extract_story_url_from_facebook_comments(
                    reels_url,
                    dl_comments=getattr(dl_res, "comments", None),
                )
                if comment_res.story_url:
                    extracted_url = comment_res.story_url
                    extracted_from_comment = True

            with session_factory() as db:
                it = db.get(StudioAutoItem, item_id)
                if it is None:
                    return
                it.downloaded_video_path = str(dl_res.saved_path.resolve())
                it.reels_title = clean_reels_title
                it.reels_caption = raw_caption
                it.extracted_story_url = extracted_url
                it.story_url = extracted_url
                it.checkpoint_stage = "scrape"
                it.progress_percent = 32.0
                it.updated_at = _utcnow()

                if not extracted_url:
                    it.status = "waiting_story_url"
                    it.progress_message = (
                        "Không tìm thấy link truyện trong caption hay bình luận — nhập link thủ công (hoặc đăng nhập Facebook rồi bấm Quét Comment)."
                    )
                    db.commit()
                    _refresh_job_status(db, job_id)
                    return

                if pause_before_scrape:
                    it.status = "waiting_story_url"
                    it.progress_message = (
                        "Đã tự bắt link truyện từ bình luận Reels — đang tạm dừng để bạn kiểm tra trước khi cào."
                        if extracted_from_comment
                        else "Đã trích xuất link truyện — đang tạm dừng để bạn kiểm tra trước khi cào."
                    )
                    db.commit()
                    _refresh_job_status(db, job_id)
                    return

                if extracted_from_comment:
                    it.progress_message = "Đã tự bắt link truyện từ bình luận Reels — chuẩn bị cào truyện..."
                db.commit()
            start_stage = "scrape"

        # ---- STAGE 2: Scrape & Publish Story ----
        if start_stage == "scrape":
            if _is_cancelled():
                _mark_item_cancelled()
                return
            with session_factory() as db:
                it = db.get(StudioAutoItem, item_id)
                if it is None or it.status == "cancelled":
                    return
                target_story_url = (it.story_url or "").strip()
                if not target_story_url:
                    it.status = "waiting_story_url"
                    it.progress_message = "Thiếu link truyện — vui lòng nhập link truyện."
                    it.updated_at = _utcnow()
                    db.commit()
                    _refresh_job_status(db, job_id)
                    return
                it.status = "scraping_story"
                it.checkpoint_stage = "scrape"
                it.progress_percent = 38.0
                it.progress_message = "Đang gọi API Cào & Đăng Truyện..."
                it.error_message = None
                it.updated_at = _utcnow()
                db.commit()
                _refresh_job_status(db, job_id)

            _live_auto_progress[item_id] = (40.0, "Đang cào truyện & đăng lên CMS...")

            story_id: int | None = None
            try:
                with session_factory() as db_cms:
                    stories_service.require_cms_token_configured(db_cms)
                    scrape_req = StoryScrapeRequest(
                        url=target_story_url,
                        translate_to_en=effective_translate_to_en,
                        max_chapters=effective_max_chapters,
                    )
                    story_row = stories_service.create_scrape_record(
                        db_cms,
                        scrape_req,
                        consume_quota=False,
                    )
                    story_id = story_row.id

                with _auto_stories_lock:
                    _auto_active_story_ids.setdefault(job_id, set()).add(story_id)

                if _is_cancelled():
                    stories_service.cancel_scrape(story_id)
                    _mark_item_cancelled()
                    return

                sp_payload = StoryScrapeAndPublishRequest(
                    url=target_story_url,
                    translate_to_en=effective_translate_to_en,
                    max_chapters=effective_max_chapters,
                )
                sp_res = await stories_service.run_scrape_and_publish_job_by_id(
                    story_id,
                    sp_payload,
                    fetcher,
                    cms_client,
                    session_factory=session_factory,
                    raise_on_error=True,
                    source_mode="auto",
                    auto_item_id=item_id,
                )

                if _is_cancelled():
                    _mark_item_cancelled()
                    return

                if not sp_res.first_chapter_url:
                    raise RuntimeError(
                        sp_res.error_message
                        or "Cào & đăng truyện xong nhưng không nhận được Link Chương 1."
                    )

                with session_factory() as db:
                    it = db.get(StudioAutoItem, item_id)
                    if it is None:
                        return
                    it.scraped_story_id = sp_res.story_id
                    it.story_title = sp_res.title
                    it.first_chapter_url = sp_res.first_chapter_url
                    it.total_chapters = sp_res.total_chapters
                    it.cover_image_url = sp_res.cover_image_url
                    it.checkpoint_stage = "render"
                    it.progress_percent = 55.0
                    it.progress_message = (
                        f"Đã cào xong {sp_res.total_chapters} chương — đang tạo Gói Nguồn & ghép Caption..."
                        if len(preset_ids) == 0
                        else f"Đã cào xong {sp_res.total_chapters} chương — chuẩn bị render Preset..."
                    )
                    it.error_message = None
                    it.updated_at = _utcnow()
                    db.commit()
            except asyncio.CancelledError:
                _mark_item_cancelled()
                return
            except Exception as exc:
                if _is_cancelled():
                    _mark_item_cancelled()
                    return
                detail_str = str(exc.detail if isinstance(exc, HTTPException) else exc).strip()
                with session_factory() as db:
                    it = db.get(StudioAutoItem, item_id)
                    scraped_story = (
                        db.get(ScrapedStory, story_id) if story_id is not None else None
                    )
                    if it is not None:
                        it.status = "waiting_chapter_url"
                        it.progress_percent = 45.0
                        if (
                            scraped_story is not None
                            and (scraped_story.total_chapters or 0) > 0
                        ):
                            it.scraped_story_id = scraped_story.id
                            it.story_title = scraped_story.title
                            it.total_chapters = scraped_story.total_chapters
                            it.cover_image_url = scraped_story.cover_image_url
                            it.progress_message = (
                                f"Đã cào được {scraped_story.total_chapters} chương nhưng đăng lên CMS gặp lỗi"
                                " — kiểm tra cấu hình CMS hoặc nhập tay Link Chương 1."
                            )
                            if "lỗi đăng cms" not in detail_str.lower():
                                detail_str = f"[Lỗi đăng CMS] {detail_str}"
                        elif story_id is None and any(
                            kw in detail_str.lower()
                            for kw in ("cms", "token", "ttc", "cài đặt cms")
                        ):
                            it.progress_message = (
                                "Cấu hình CMS chưa sẵn sàng — kiểm tra Cài đặt CMS hoặc nhập tay Link Chương 1."
                            )
                            if "lỗi đăng cms" not in detail_str.lower():
                                detail_str = f"[Lỗi đăng CMS] {detail_str}"
                        else:
                            it.progress_message = (
                                "Cào truyện gặp lỗi — sửa link truyện để cào lại hoặc nhập tay Link Chương 1."
                            )
                        it.error_message = detail_str
                        it.updated_at = _utcnow()
                        db.commit()
                    _refresh_job_status(db, job_id)
                return
            finally:
                if story_id is not None:
                    with _auto_stories_lock:
                        bucket = _auto_active_story_ids.get(job_id)
                        if bucket is not None:
                            bucket.discard(story_id)

            start_stage = "render"

        # ---- STAGE 3: Create/Reuse ContentSource + Optional Render M Presets (incremental checkpoint) ----
        if start_stage == "render":
            if _is_cancelled():
                _mark_item_cancelled()
                return
            with session_factory() as db:
                it = db.get(StudioAutoItem, item_id)
                if it is None or it.status == "cancelled":
                    return
                src_video = Path(it.downloaded_video_path or "")
                if not src_video.is_file():
                    raise RuntimeError("Không tìm thấy file video Reels đã tải để xử lý.")
                first_ch_url = (it.first_chapter_url or "").strip()
                job_for_cap = db.get(StudioAutoJob, job_id)
                append_link = (
                    bool(getattr(job_for_cap, "append_link_to_caption", True))
                    if job_for_cap is not None
                    else True
                )
                final_cap = compose_final_caption(
                    it.reels_caption, first_ch_url, append_link=append_link
                )
                story_title = it.story_title or it.reels_title or src_video.stem
                source_story_url = it.story_url
                total_chapters = it.total_chapters
                cover_image_url = it.cover_image_url
                story_cover_local: Path | None = None
                if it.scraped_story_id is not None:
                    story_row = db.get(ScrapedStory, it.scraped_story_id)
                    if story_row and story_row.cover_local_path:
                        cand_cov = Path(story_row.cover_local_path)
                        if cand_cov.is_file():
                            story_cover_local = cand_cov

                is_type2_caption_only = len(preset_ids) == 0

                # Reuse existing ContentSource on resume if already created
                existing_src = (
                    db.get(ContentSource, it.content_source_id)
                    if getattr(it, "content_source_id", None) is not None
                    else None
                )
                if existing_src is not None:
                    content_source_id = existing_src.id
                    existing_src.title = story_title[:255]
                    existing_src.caption = final_cap
                    existing_src.first_chapter_url = first_ch_url
                    existing_src.sample_video_path = str(src_video.resolve())
                    if source_story_url:
                        existing_src.source_story_url = source_story_url
                    if total_chapters is not None:
                        existing_src.total_chapters = total_chapters
                    if cover_image_url:
                        existing_src.cover_image_url = cover_image_url
                    if job_project_id is not None and existing_src.project_id is None:
                        existing_src.project_id = job_project_id
                else:
                    src_row = content_service.create_content_source_record(
                        db,
                        ContentSourceCreate(
                            project_id=job_project_id,
                            title=story_title[:255],
                            caption=final_cap,
                            first_chapter_url=first_ch_url,
                            source_reels_url=reels_url,
                            source_story_url=source_story_url,
                            total_chapters=total_chapters,
                            cover_image_url=cover_image_url,
                            sample_video_path=str(src_video.resolve()),
                            origin_mode="type2_caption_only" if is_type2_caption_only else "option2_auto",
                            status="waiting_video",
                        ),
                        commit=False,
                    )
                    content_source_id = src_row.id
                    it.content_source_id = content_source_id

                it.final_caption = final_cap
                it.checkpoint_stage = "render"
                it.error_message = None
                it.updated_at = _utcnow()

                if is_type2_caption_only:
                    it.status = "completed"
                    it.checkpoint_stage = "done"
                    it.progress_percent = 100.0
                    it.progress_message = (
                        "Hoàn thành Kiểu 2! Đã lưu Gói Nguồn (kèm Video mẫu đối chiếu) vào Tab Content — sẵn sàng gắn nhiều video."
                    )
                    db.commit()
                    _refresh_job_status(db, job_id, sync_excel=True)
                    return

                existing_outputs = _parse_rendered_outputs(it.rendered_outputs_json)
                it.status = "rendering"
                it.progress_percent = 58.0
                it.progress_message = f"Đang render {len(preset_ids)} Preset..."
                db.commit()
                _refresh_job_status(db, job_id)

            # Build map of already-completed presets so resume never duplicates finished renders
            completed_by_pid: dict[int, dict[str, Any]] = {}
            for entry in existing_outputs:
                pid_val = entry.get("preset_id")
                out_vp = entry.get("output_video_path")
                if (
                    entry.get("status") == "completed"
                    and pid_val is not None
                    and out_vp
                    and Path(str(out_vp)).is_file()
                ):
                    completed_by_pid[int(pid_val)] = entry

            subtitle_cache: dict[str, list[WordTiming]] = {}
            subtitle_locks: dict[str, asyncio.Lock] = {}
            outputs_lock = asyncio.Lock()
            results_by_pid: dict[int, dict[str, Any]] = dict(completed_by_pid)
            total_presets = max(1, len(preset_ids))
            preset_progress: dict[int, float] = {
                idx: (100.0 if pid in completed_by_pid else 0.0)
                for idx, pid in enumerate(preset_ids)
            }

            def _update_item_render_progress(msg: str) -> None:
                if not _is_cancelled():
                    avg_sub_pct = sum(preset_progress.values()) / total_presets
                    overall_pct = 58.0 + (avg_sub_pct / 100.0) * 40.0
                    _live_auto_progress[item_id] = (overall_pct, msg)

            async def _persist_incremental_outputs() -> None:
                async with outputs_lock:
                    ordered = [results_by_pid[pid] for pid in preset_ids if pid in results_by_pid]
                    with session_factory() as db_inc:
                        it_inc = db_inc.get(StudioAutoItem, item_id)
                        if it_inc is not None:
                            it_inc.rendered_outputs_json = json.dumps(ordered, ensure_ascii=False)
                            it_inc.updated_at = _utcnow()
                            db_inc.commit()

            async def _render_one_preset(p_idx: int, pid: int) -> dict[str, Any]:
                if pid in completed_by_pid:
                    return completed_by_pid[pid]
                if _is_cancelled():
                    raise RenderCancelledError("Tiến trình Auto đã bị hủy.")

                out_file: Path | None = None
                async with effective_render_sem:
                    if _is_cancelled():
                        raise RenderCancelledError("Tiến trình Auto đã bị hủy.")
                    preset_name = f"Preset #{pid}"
                    try:
                        with session_factory() as db_p:
                            preset = studio_service.get_preset_or_404(db_p, pid)
                            preset_name = preset.name
                            spec = studio_service.build_render_spec_from_preset(
                                db_p,
                                preset,
                                story_cover_path=story_cover_local,
                            )
                            spec.x264_threads = max(2, min(4, (os.cpu_count() or 4) // max(1, job_max_conc)))

                        precomputed_words: list[WordTiming] | None = None
                        if spec.subtitle_enabled:
                            sub_lock = subtitle_locks.setdefault(spec.subtitle_model, asyncio.Lock())
                            async with sub_lock:
                                if _is_cancelled():
                                    raise RenderCancelledError("Tiến trình Auto đã bị hủy.")
                                if spec.subtitle_model not in subtitle_cache:
                                    def _run_whisper_queued(
                                        vp=src_video,
                                        msize=spec.subtitle_model,
                                        pn=preset_name,
                                    ) -> list[WordTiming]:
                                        if _is_cancelled():
                                            raise RenderCancelledError("Tiến trình Auto đã bị hủy.")
                                        with acquire_heavy_ai_slot(
                                            on_wait=lambda: _update_item_render_progress(
                                                f"Preset '{pn}' ({p_idx + 1}/{total_presets}): Đang chờ lượt tạo phụ đề AI (Whisper)..."
                                            )
                                        ):
                                            if _is_cancelled():
                                                raise RenderCancelledError("Tiến trình Auto đã bị hủy.")
                                            preset_progress[p_idx] = 5.0
                                            _update_item_render_progress(
                                                f"Preset '{pn}' ({p_idx + 1}/{total_presets}): Đang tạo phụ đề EN ({msize})..."
                                            )
                                            return transcribe_video_to_words(
                                                vp,
                                                model_size=msize,
                                                speed=1.0,
                                            )

                                    subtitle_cache[spec.subtitle_model] = await asyncio.to_thread(
                                        _run_whisper_queued
                                    )
                            spd = max(0.25, float(spec.speed or 1.0))
                            precomputed_words = [
                                WordTiming(word=w.word, start=w.start / spd, end=w.end / spd)
                                for w in subtitle_cache[spec.subtitle_model]
                            ]

                        if _is_cancelled():
                            raise RenderCancelledError("Tiến trình Auto đã bị hủy.")

                        async with local_reserved_lock:
                            out_stem = generate_dated_random_video_stem(
                                out_dir, ext=".mp4", reserved=local_reserved
                            )
                            out_file = (out_dir / f"{out_stem}.mp4").resolve()

                        def _on_render_progress(
                            pct: float,
                            msg: str,
                            idx_key=p_idx,
                            pn=preset_name,
                        ) -> None:
                            preset_progress[idx_key] = pct
                            _update_item_render_progress(
                                f"Preset '{pn}' ({idx_key + 1}/{total_presets}): {msg}"
                            )

                        current_proc_ref: list[subprocess.Popen[Any] | None] = [None]

                        def _on_proc_change(proc: subprocess.Popen[Any] | None) -> None:
                            with _auto_procs_lock:
                                bucket = _auto_active_procs.setdefault(job_id, set())
                                prev = current_proc_ref[0]
                                if prev is not None:
                                    bucket.discard(prev)
                                current_proc_ref[0] = proc
                                if proc is not None:
                                    if _is_cancelled():
                                        terminate_subprocess_safely(proc)
                                    else:
                                        bucket.add(proc)

                        render_res = await asyncio.to_thread(
                            render_video_with_preset,
                            ffmpeg_path=cfg.ffmpeg_path,
                            ffprobe_path=cfg.ffprobe_path,
                            input_video=src_video,
                            output_video=out_file,
                            spec=spec,
                            precomputed_words=precomputed_words,
                            on_progress=_on_render_progress,
                            cancel_event=cancel_event,
                            on_process_change=_on_proc_change,
                        )

                        if _is_cancelled():
                            raise RenderCancelledError("Tiến trình Auto đã bị hủy.")

                        with session_factory() as db_save:
                            c_row = content_service.create_content_record(
                                db_save,
                                ContentItemCreate(
                                    project_id=job_project_id,
                                    source_id=content_source_id,
                                    title=out_stem,
                                    video_path=str(render_res.output_path.resolve()),
                                    original_video_path=str(src_video.resolve()),
                                    caption=final_cap,
                                    first_chapter_url=first_ch_url,
                                    source_reels_url=reels_url,
                                    source_story_url=source_story_url,
                                    total_chapters=total_chapters,
                                    cover_image_url=cover_image_url,
                                    preset_id=pid,
                                    preset_name=preset_name,
                                    batch_id=batch_slug,
                                    origin_mode="option2_auto",
                                    status="ready",
                                ),
                                commit=True,
                            )
                            content_id = c_row.id

                        preset_progress[p_idx] = 100.0
                        _update_item_render_progress(
                            f"Hoàn tất Preset '{preset_name}' ({p_idx + 1}/{total_presets})"
                        )
                        entry_ok = {
                            "preset_id": pid,
                            "preset_name": preset_name,
                            "status": "completed",
                            "output_video_path": str(render_res.output_path.resolve()),
                            "content_item_id": content_id,
                            "encoder_used": render_res.encoder_used,
                            "error_message": None,
                        }
                        results_by_pid[pid] = entry_ok
                        await _persist_incremental_outputs()
                        try:
                            with session_factory() as db_vid:
                                record_usage_delta(db_vid, videos_rendered=1)
                        except Exception:
                            pass
                        return entry_ok
                    except (RenderCancelledError, asyncio.CancelledError):
                        if out_file is not None:
                            try:
                                if out_file.is_file():
                                    out_file.unlink(missing_ok=True)
                            except OSError:
                                pass
                        raise
                    except Exception as exc:
                        if _is_cancelled():
                            if out_file is not None:
                                try:
                                    if out_file.is_file():
                                        out_file.unlink(missing_ok=True)
                                except OSError:
                                    pass
                            raise RenderCancelledError("Tiến trình Auto đã bị hủy.") from exc
                        preset_progress[p_idx] = 100.0
                        detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
                        entry_err = {
                            "preset_id": pid,
                            "preset_name": preset_name,
                            "status": "failed",
                            "output_video_path": None,
                            "content_item_id": None,
                            "encoder_used": None,
                            "error_message": str(detail),
                        }
                        results_by_pid[pid] = entry_err
                        await _persist_incremental_outputs()
                        return entry_err

            try:
                rendered_outputs = list(
                    await asyncio.gather(
                        *(_render_one_preset(p_idx, pid) for p_idx, pid in enumerate(preset_ids))
                    )
                )
            except (RenderCancelledError, asyncio.CancelledError):
                _mark_item_cancelled()
                return

            if _is_cancelled():
                _mark_item_cancelled()
                return

            ok_count = sum(1 for o in rendered_outputs if o.get("status") == "completed")

            with session_factory() as db:
                it = db.get(StudioAutoItem, item_id)
                if it is not None:
                    it.rendered_outputs_json = json.dumps(rendered_outputs, ensure_ascii=False)
                    if ok_count > 0:
                        it.status = "completed"
                        it.checkpoint_stage = "done"
                        it.progress_percent = 100.0
                        it.progress_message = (
                            f"Hoàn thành! Đã tạo {ok_count}/{total_presets} video & lưu vào Tab Content."
                        )
                        it.error_message = (
                            None
                            if ok_count == total_presets
                            else f"{total_presets - ok_count} preset gặp lỗi khi render."
                        )
                    else:
                        it.status = "failed"
                        it.progress_percent = 60.0
                        it.progress_message = "Render tất cả Preset đều thất bại."
                        first_err = next(
                            (o["error_message"] for o in rendered_outputs if o.get("error_message")),
                            "Render thất bại.",
                        )
                        it.error_message = first_err
                    it.updated_at = _utcnow()
                    db.commit()
                _refresh_job_status(db, job_id, sync_excel=True)

    except (RenderCancelledError, VideoDownloadCancelledError, asyncio.CancelledError):
        _mark_item_cancelled()
    except Exception as exc:
        if _is_cancelled():
            _mark_item_cancelled()
            return
        detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
        with session_factory() as db:
            it = db.get(StudioAutoItem, item_id)
            if it is not None:
                job_id_fallback = it.job_id
                it.status = "failed"
                it.progress_message = "Xử lý thất bại."
                it.error_message = str(detail)
                it.updated_at = _utcnow()
                db.commit()
                _refresh_job_status(db, job_id_fallback)
    finally:
        _live_auto_progress.pop(item_id, None)


async def _run_auto_job(
    job_id: int,
    *,
    downloader: VideoDownloader,
    fetcher: StoryHttpFetcher,
    cms_client: CmsApiClient,
    session_factory: sessionmaker,
    item_stage_map: dict[int, str] | None = None,
) -> None:
    cancel_ev = _auto_cancel_events.setdefault(job_id, threading.Event())
    with _auto_procs_lock:
        _auto_active_procs.setdefault(job_id, set())
    with _auto_stories_lock:
        _auto_active_story_ids.setdefault(job_id, set())

    try:
        with session_factory() as db:
            job = db.get(StudioAutoJob, job_id)
            if job is None or job.status == "cancelled" or cancel_ev.is_set():
                return
            job.status = "running"
            if job.started_at is None:
                job.started_at = _utcnow()
            job.paused_at = None
            job.updated_at = _utcnow()
            db.commit()
            max_conc = _clamp_concurrency(getattr(job, "max_concurrency", 2))
            if item_stage_map is not None:
                item_ids = list(item_stage_map.keys())
            else:
                item_ids = list(
                    db.execute(
                        select(StudioAutoItem.id)
                        .where(StudioAutoItem.job_id == job_id)
                        .order_by(StudioAutoItem.index_number.asc(), StudioAutoItem.id.asc())
                    )
                    .scalars()
                    .all()
                )

        item_semaphore = asyncio.Semaphore(max_conc)
        render_semaphore = asyncio.Semaphore(max_conc)
        reserved_paths: set[str] = set()
        reserved_lock = asyncio.Lock()

        def _mark_paused_item(iid: int) -> None:
            with session_factory() as db_p:
                it_p = db_p.get(StudioAutoItem, iid)
                if it_p is not None and it_p.status == "pending":
                    it_p.status = "paused"
                    it_p.progress_message = "Đã tạm dừng — chờ bấm Tiếp tục."
                    it_p.updated_at = _utcnow()
                    db_p.commit()

        def _mark_cancelled_item(iid: int) -> None:
            with session_factory() as db_c:
                it_c = db_c.get(StudioAutoItem, iid)
                if it_c is not None and it_c.status in ("pending", "paused"):
                    it_c.status = "cancelled"
                    it_c.progress_message = "Đã hủy bởi người dùng."
                    it_c.updated_at = _utcnow()
                    db_c.commit()

        async def _run_bounded(iid: int) -> None:
            if cancel_ev.is_set():
                _mark_cancelled_item(iid)
                return
            if job_id in _auto_pause_requested:
                _mark_paused_item(iid)
                return

            async with item_semaphore:
                if cancel_ev.is_set():
                    _mark_cancelled_item(iid)
                    return
                if job_id in _auto_pause_requested:
                    _mark_paused_item(iid)
                    return

                stage = item_stage_map.get(iid, "download") if item_stage_map else "download"
                await _run_item_from_stage(
                    iid,
                    start_stage=stage,
                    downloader=downloader,
                    fetcher=fetcher,
                    cms_client=cms_client,
                    session_factory=session_factory,
                    render_semaphore=render_semaphore,
                    reserved_paths=reserved_paths,
                    reserved_lock=reserved_lock,
                    cancel_event=cancel_ev,
                )

        await asyncio.gather(*(_run_bounded(iid) for iid in item_ids))

        with session_factory() as db:
            # Ensure any remaining pending items reflect graceful pause or cancel
            leftovers = (
                db.execute(
                    select(StudioAutoItem).where(
                        StudioAutoItem.job_id == job_id,
                        StudioAutoItem.status == "pending",
                    )
                )
                .scalars()
                .all()
            )
            now = _utcnow()
            if cancel_ev.is_set():
                for it in leftovers:
                    it.status = "cancelled"
                    it.progress_message = "Đã hủy bởi người dùng."
                    it.updated_at = now
                db.commit()
            elif job_id in _auto_pause_requested:
                for it in leftovers:
                    it.status = "paused"
                    it.progress_message = "Đã tạm dừng — chờ bấm Tiếp tục."
                    it.updated_at = now
                db.commit()
            _refresh_job_status(db, job_id, sync_excel=True)
    finally:
        _auto_pause_requested.discard(job_id)
        _auto_cancel_events.pop(job_id, None)
        with _auto_procs_lock:
            _auto_active_procs.pop(job_id, None)
        with _auto_stories_lock:
            _auto_active_story_ids.pop(job_id, None)


def _spawn_auto_job_task(
    job_id: int,
    *,
    downloader: VideoDownloader,
    fetcher: StoryHttpFetcher,
    cms_client: CmsApiClient,
    session_factory: sessionmaker,
    item_stage_map: dict[int, str] | None = None,
) -> asyncio.Task[Any]:
    _auto_pause_requested.discard(job_id)
    _auto_cancel_events[job_id] = threading.Event()
    task = asyncio.create_task(
        _run_auto_job(
            job_id,
            downloader=downloader,
            fetcher=fetcher,
            cms_client=cms_client,
            session_factory=session_factory,
            item_stage_map=item_stage_map,
        )
    )
    _auto_tasks.add(task)
    _auto_tasks_by_id[job_id] = task

    def _cleanup(t: asyncio.Task[Any]) -> None:
        _auto_tasks.discard(t)
        if _auto_tasks_by_id.get(job_id) is t:
            _auto_tasks_by_id.pop(job_id, None)

    task.add_done_callback(_cleanup)
    return task


async def start_auto_pipeline_job(
    db: Session,
    payload: AutoPipelineCreateRequest,
    *,
    inline: bool = False,
    downloader: VideoDownloader | None = None,
    fetcher: StoryHttpFetcher | None = None,
    cms_client: CmsApiClient | None = None,
) -> AutoPipelineJobOut:
    cleaned_urls: list[str] = []
    seen: set[str] = set()
    for raw in payload.reels_urls:
        u = raw.strip()
        if not u:
            continue
        if not u.startswith(("http://", "https://")):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Link Reels không hợp lệ (cần bắt đầu bằng http:// hoặc https://): '{u}'",
            )
        if looks_like_story_article_url(u):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=format_user_actionable_error(
                    f"Link '{u}' có vẻ là link trang truyện/bài viết, không phải link video Facebook Reels",
                    "Nếu bạn chỉ muốn cào truyện hãy dùng tab 'Cào & Đăng Truyện'; còn ở Auto Pipeline hãy dán link Facebook Reels (VD: https://www.facebook.com/reel/...).",
                ),
            )
        if u not in seen:
            seen.add(u)
            cleaned_urls.append(u)

    if not cleaned_urls:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Vui lòng nhập ít nhất 1 link Reels hợp lệ.",
        )

    preset_objs = []
    if payload.pipeline_mode == "caption_only_wait_video":
        require_full_features_license(db)
        unique_preset_ids: list[int] = []
    else:
        unique_preset_ids = list(dict.fromkeys(payload.preset_ids))
        if not unique_preset_ids:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Kiểu 1 cần chọn ít nhất 1 Preset (hoặc chuyển sang Kiểu 2 nếu muốn chờ gắn video sau).",
            )
        for pid in unique_preset_ids:
            preset_objs.append(studio_service.get_preset_or_404(db, pid))

    if payload.project_id is not None:
        proj = db.get(ContentProject, payload.project_id)
        if proj is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Không tìm thấy Dự án #{payload.project_id}.",
            )

    studio_cfg = studio_service.ensure_studio_settings(db)
    configured_concurrency = _clamp_concurrency(studio_cfg.max_concurrent_video_jobs)
    uses_ai_subtitles = any(bool(p.subtitle_enabled) for p in preset_objs)
    uses_hd_fast = any((p.enhance_mode or "none") == "hd_fast" for p in preset_objs)
    effective_concurrency = enforce_auto_pipeline_entitlements(
        db,
        urls_count=len(cleaned_urls),
        presets_count=len(unique_preset_ids),
        requested_concurrency=(
            _clamp_concurrency(payload.max_concurrency)
            if payload.max_concurrency is not None
            else None
        ),
        uses_ai_subtitles=uses_ai_subtitles,
        uses_hd_fast=uses_hd_fast,
    )
    if payload.max_concurrency is None:
        effective_concurrency = min(effective_concurrency, configured_concurrency)

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    batch_slug = f"auto-{stamp}-{uuid.uuid4().hex[:4]}"
    out_dir = (get_settings().resolved_studio_outputs_dir / batch_slug).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    dl = downloader or get_video_downloader()
    ft = fetcher or get_story_fetcher()
    cm = cms_client or get_cms_client()

    with STUDIO_JOB_START_LOCK:
        ensure_no_other_studio_job_running(db)

        job = StudioAutoJob(
            batch_slug=batch_slug,
            status="queued",
            preset_ids_json=json.dumps(unique_preset_ids),
            pause_before_scrape=bool(payload.pause_before_scrape),
            append_link_to_caption=bool(payload.append_link_to_caption),
            translate_to_en=payload.translate_to_en,
            max_chapters=payload.max_chapters,
            project_id=payload.project_id,
            total_items=len(cleaned_urls),
            completed_items=0,
            waiting_items=0,
            failed_items=0,
            max_concurrency=effective_concurrency,
            output_dir=str(out_dir),
        )
        db.add(job)
        db.flush()

        for idx, url in enumerate(cleaned_urls, start=1):
            db.add(
                StudioAutoItem(
                    job_id=job.id,
                    index_number=idx,
                    reels_url=url,
                    status="pending",
                    checkpoint_stage="download",
                    progress_percent=0.0,
                    progress_message="Đang chờ tải video Reels...",
                )
            )

        db.commit()
        db.refresh(job)
        job_id = job.id

        try:
            record_usage_delta(db, auto_reels_links=len(cleaned_urls), auto_reels_jobs=1)
        except Exception:
            pass

        # Best-effort fire-and-forget log of AutoReels source links to daily Google Sheet (Lite)
        try:
            schedule_autoreels_usage_report(
                db,
                job_id=job.batch_slug,
                pipeline_mode=payload.pipeline_mode,
                reels_urls=cleaned_urls,
            )
        except Exception:
            pass

        if not inline:
            bg_factory = sessionmaker(bind=db.get_bind(), autoflush=False, autocommit=False)
            _spawn_auto_job_task(
                job_id,
                downloader=dl,
                fetcher=ft,
                cms_client=cm,
                session_factory=bg_factory,
            )
            return _serialize_auto_job(db, job)

    inline_factory = sessionmaker(bind=db.get_bind(), autoflush=False, autocommit=False)
    await _run_auto_job(
        job_id,
        downloader=dl,
        fetcher=ft,
        cms_client=cm,
        session_factory=inline_factory,
    )
    db.expire_all()
    return get_auto_job(db, job_id)


async def resume_auto_pipeline_job(
    db: Session,
    job_id: int,
    payload: AutoPipelineJobResumeRequest | None = None,
    *,
    inline: bool = False,
    downloader: VideoDownloader | None = None,
    fetcher: StoryHttpFetcher | None = None,
    cms_client: CmsApiClient | None = None,
) -> AutoPipelineJobOut:
    """Resume a paused (or partially failed/cancelled) Auto job from saved checkpoints."""
    dl = downloader or get_video_downloader()
    ft = fetcher or get_story_fetcher()
    cm = cms_client or get_cms_client()

    with STUDIO_JOB_START_LOCK:
        ensure_no_other_studio_job_running(db, exclude_auto_job_id=job_id)
        job = db.get(StudioAutoJob, job_id)
        if job is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Không tìm thấy tiến trình Auto Pipeline.",
            )
        if job.status in ("queued", "running", "pausing"):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Tiến trình này đang chạy hoặc đang hoàn tất bước tạm dừng.",
            )

        try:
            job_preset_ids = [
                int(x) for x in json.loads(job.preset_ids_json or "[]") if str(x).isdigit()
            ]
        except Exception:
            job_preset_ids = []
        is_type2_job = len(job_preset_ids) == 0
        if is_type2_job:
            require_full_features_license(db)

        req = payload or AutoPipelineJobResumeRequest()
        _, ent = get_effective_entitlements(db)
        if req.max_concurrency is not None:
            job.max_concurrency = max(1, min(_clamp_concurrency(req.max_concurrency), ent.max_concurrency))
        else:
            job.max_concurrency = max(1, min(_clamp_concurrency(job.max_concurrency), ent.max_concurrency))
        if req.max_chapters is not None:
            job.max_chapters = req.max_chapters

        items = (
            db.execute(
                select(StudioAutoItem)
                .where(StudioAutoItem.job_id == job_id)
                .order_by(StudioAutoItem.index_number.asc(), StudioAutoItem.id.asc())
            )
            .scalars()
            .all()
        )

        runnable_statuses = {"paused", "pending"}
        if req.retry_failed or job.status in ("failed", "cancelled"):
            runnable_statuses.update({"failed", "download_failed", "cancelled"})

        item_stage_map: dict[int, str] = {}
        now = _utcnow()
        for it in items:
            if it.status in runnable_statuses:
                stage = _resolve_item_resume_stage(it)
                item_stage_map[it.id] = stage
                it.status = "pending"
                it.error_message = None
                it.progress_message = (
                    "Đang chờ chạy tiếp từ bước tải video..."
                    if stage == "download"
                    else "Đang chờ chạy tiếp từ bước cào truyện..."
                    if stage == "scrape"
                    else (
                        "Đang chờ chạy tiếp bước tạo Gói Nguồn..."
                        if is_type2_job
                        else "Đang chờ chạy tiếp từ bước render Preset..."
                    )
                )
                it.updated_at = now

        if not item_stage_map:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Không có dòng nào đang tạm dừng hoặc cần chạy tiếp.",
            )

        job.status = "running"
        job.paused_at = None
        job.finished_at = None
        job.updated_at = now
        db.commit()
        db.refresh(job)

        if not inline:
            bg_factory = sessionmaker(bind=db.get_bind(), autoflush=False, autocommit=False)
            _spawn_auto_job_task(
                job_id,
                downloader=dl,
                fetcher=ft,
                cms_client=cm,
                session_factory=bg_factory,
                item_stage_map=item_stage_map,
            )
            return _serialize_auto_job(db, job)

    inline_factory = sessionmaker(bind=db.get_bind(), autoflush=False, autocommit=False)
    await _run_auto_job(
        job_id,
        downloader=dl,
        fetcher=ft,
        cms_client=cm,
        session_factory=inline_factory,
        item_stage_map=item_stage_map,
    )
    db.expire_all()
    return get_auto_job(db, job_id)


async def resume_auto_pipeline_item(
    db: Session,
    item_id: int,
    payload: AutoPipelineResumeRequest,
    *,
    inline: bool = False,
    downloader: VideoDownloader | None = None,
    fetcher: StoryHttpFetcher | None = None,
    cms_client: CmsApiClient | None = None,
) -> AutoPipelineItemOut:
    item = db.get(StudioAutoItem, item_id)
    if item is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy dòng Reels trong tiến trình Auto.",
        )
    parent_job = db.get(StudioAutoJob, item.job_id)
    try:
        parent_preset_ids = (
            [int(x) for x in json.loads(parent_job.preset_ids_json or "[]") if str(x).isdigit()]
            if parent_job is not None
            else []
        )
    except Exception:
        parent_preset_ids = []
    is_type2_parent = parent_job is not None and len(parent_preset_ids) == 0
    if is_type2_parent:
        require_full_features_license(db)

    ensure_no_other_studio_job_running(db, exclude_auto_job_id=item.job_id)
    if item.status in ("downloading", "scraping_story", "rendering"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Dòng này đang chạy, vui lòng chờ hoàn tất bước hiện tại.",
        )
    if item.status == "download_failed" and not item.downloaded_video_path:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Video tải bị lỗi nên dòng này đã dừng lại.",
        )

    if payload.story_url is not None and payload.story_url.strip():
        item.story_url = payload.story_url.strip()
    if payload.story_title is not None and payload.story_title.strip():
        item.story_title = payload.story_title.strip()[:255]
    if payload.total_chapters is not None:
        item.total_chapters = payload.total_chapters

    # Decide which stage to resume from
    if payload.first_chapter_url is not None and payload.first_chapter_url.strip():
        item.first_chapter_url = payload.first_chapter_url.strip()
        start_stage = "render"
    elif payload.skip_scrape:
        start_stage = "render"
    else:
        if not (item.story_url and item.story_url.strip()):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Vui lòng nhập Link Truyện hoặc nhập trực tiếp Link Chương 1.",
            )
        start_stage = "scrape"

    item.error_message = None
    item.status = "scraping_story" if start_stage == "scrape" else "rendering"
    item.progress_message = (
        "Đang cào & đăng truyện từ link bạn nhập..."
        if start_stage == "scrape"
        else (
            "Đang tạo Gói Nguồn & lưu vào Tab Content..."
            if is_type2_parent
            else "Đang render Preset & lưu vào Tab Content..."
        )
    )
    item.updated_at = _utcnow()
    db.commit()
    _refresh_job_status(db, item.job_id)

    dl = downloader or get_video_downloader()
    ft = fetcher or get_story_fetcher()
    cm = cms_client or get_cms_client()

    if inline:
        inline_factory = sessionmaker(bind=db.get_bind(), autoflush=False, autocommit=False)
        await _run_item_from_stage(
            item_id,
            start_stage=start_stage,
            downloader=dl,
            fetcher=ft,
            cms_client=cm,
            session_factory=inline_factory,
            translate_to_en_override=payload.translate_to_en,
        )
        db.expire_all()
        updated = db.get(StudioAutoItem, item_id)
        assert updated is not None
        return _serialize_auto_item(updated)

    task = asyncio.create_task(
        _run_item_from_stage(
            item_id,
            start_stage=start_stage,
            downloader=dl,
            fetcher=ft,
            cms_client=cm,
            session_factory=SessionLocal,
            translate_to_en_override=payload.translate_to_en,
        )
    )
    _auto_tasks.add(task)
    task.add_done_callback(_auto_tasks.discard)
    db.refresh(item)
    return _serialize_auto_item(item)


async def scan_auto_item_comments(db: Session, item_id: int) -> dict[str, Any]:
    """On-demand Facebook comment scan for a waiting Auto Pipeline item."""
    item = db.get(StudioAutoItem, item_id)
    if item is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy dòng Reels trong tiến trình Auto.",
        )
    res = await extract_story_url_from_facebook_comments(item.reels_url)
    if res.story_url:
        item.extracted_story_url = res.story_url
        item.story_url = res.story_url
        item.progress_message = "Đã tìm thấy link truyện trong bình luận Reels — bấm 'Cào truyện & Chạy tiếp'."
        item.updated_at = _utcnow()
        db.commit()
        db.refresh(item)
        return {
            "found": True,
            "story_url": res.story_url,
            "source": res.source,
            "comment_excerpt": res.comment_excerpt,
            "fb_logged_in": res.fb_logged_in,
            "message": f"Đã tìm thấy link truyện từ bình luận: {res.story_url}",
            "item": _serialize_auto_item(item),
        }

    hint = (
        "Không tìm thấy link truyện trong bình luận công khai của Reels này."
        if res.fb_logged_in
        else "Chưa tìm thấy link truyện trong bình luận. Hãy bấm nút 'Đăng nhập Facebook' (trình duyệt tích hợp) rồi bấm Quét lại Comment."
    )
    return {
        "found": False,
        "story_url": None,
        "source": None,
        "comment_excerpt": None,
        "fb_logged_in": res.fb_logged_in,
        "message": hint,
        "item": _serialize_auto_item(item),
    }

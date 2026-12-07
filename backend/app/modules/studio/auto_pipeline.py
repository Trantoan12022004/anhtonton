import asyncio
from datetime import datetime, timezone
import json
from pathlib import Path
import re
from urllib.parse import parse_qs, quote, unquote, urlparse
import uuid
import httpx
from fastapi import HTTPException, status
from sqlalchemy import desc, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.modules.content import service as content_service
from app.modules.content.schemas import ContentItemCreate, ContentSourceCreate
from app.modules.license.service import schedule_autoreels_usage_report
from app.modules.media.downloader import (
    VideoDownloadError,
    VideoDownloader,
    get_video_downloader,
)
from app.modules.media.video_utils import generate_dated_random_video_stem
from app.modules.stories import service as stories_service
from app.modules.stories.models import ScrapedStory
from app.modules.stories.cms_client import CmsApiClient, get_cms_client
from app.modules.stories.schemas import StoryScrapeAndPublishRequest, StoryScrapeRequest
from app.modules.stories.scraper import StoryHttpFetcher, get_story_fetcher
from app.modules.studio import service as studio_service
from app.modules.studio.ai_queue import acquire_heavy_ai_slot
from app.modules.studio.lut_utils import slugify_filter
from app.modules.studio.models import StudioAutoItem, StudioAutoJob, StudioPreset
from app.modules.studio.render_engine import render_video_with_preset
from app.modules.studio.schemas import (
    AutoPipelineCreateRequest,
    AutoPipelineItemOut,
    AutoPipelineJobOut,
    AutoPipelineResumeRequest,
    AutoRenderedOutputOut,
)
from app.modules.studio.subtitle_engine import WordTiming, transcribe_video_to_words

_auto_tasks: set[asyncio.Task] = set()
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
    """Extract the most likely story URL from a Reels caption, ignoring social self-links."""
    if not caption or not caption.strip():
        return None
    matches = URL_RE.findall(caption)
    for raw in matches:
        cleaned = _unwrap_facebook_redirect(_clean_matched_url(raw))
        parsed = urlparse(cleaned)
        host = (parsed.netloc or "").lower()
        if not host or "." not in host:
            continue
        if host in SOCIAL_IGNORE_HOSTS:
            continue
        return cleaned
    return None


def compose_final_caption(raw_caption: str | None, first_chapter_url: str | None) -> str:
    """Strip URLs from original Reels caption and append first_chapter_url on a clean new line."""
    cleaned_lines: list[str] = []
    if raw_caption:
        for line in raw_caption.splitlines():
            no_urls = URL_RE.sub("", line).strip()
            # Drop lines that become empty or only punctuation/arrows/labels like "Link:" or "👉"
            if not no_urls:
                if cleaned_lines and cleaned_lines[-1] != "":
                    cleaned_lines.append("")
                continue
            if re.fullmatch(r"[\s:;\-–—|👉👇🔗➡️]+", no_urls):
                continue
            cleaned_lines.append(no_urls)

    # Trim leading/trailing empty lines
    while cleaned_lines and cleaned_lines[0] == "":
        cleaned_lines.pop(0)
    while cleaned_lines and cleaned_lines[-1] == "":
        cleaned_lines.pop()

    base_text = "\n".join(cleaned_lines).strip()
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


def _serialize_auto_item(row: StudioAutoItem) -> AutoPipelineItemOut:
    pct = row.progress_percent
    msg = row.progress_message or ""
    if row.status in ("downloading", "scraping_story", "rendering") and row.id in _live_auto_progress:
        pct, msg = _live_auto_progress[row.id]
    elif row.status == "completed":
        pct = 100.0

    dl_name, dl_thumb, dl_stream = _file_media_urls(row.downloaded_video_path)

    rendered_list: list[AutoRenderedOutputOut] = []
    try:
        raw_outputs = json.loads(row.rendered_outputs_json or "[]")
        if isinstance(raw_outputs, list):
            for entry in raw_outputs:
                if not isinstance(entry, dict):
                    continue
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
    except Exception:
        pass

    return AutoPipelineItemOut(
        id=row.id,
        job_id=row.job_id,
        index_number=row.index_number,
        reels_url=row.reels_url,
        status=row.status,  # type: ignore[arg-type]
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

    if serialized:
        total_pct = sum(
            100.0 if it.status in ("completed", "failed", "download_failed") else it.progress_percent
            for it in serialized
        )
        overall = round(total_pct / len(serialized), 1)
    else:
        overall = 100.0 if job.status in ("completed", "partial", "failed") else 0.0

    return AutoPipelineJobOut(
        id=job.id,
        batch_slug=job.batch_slug,
        status=job.status,  # type: ignore[arg-type]
        preset_ids=preset_ids,
        preset_names=preset_names,
        pause_before_scrape=bool(job.pause_before_scrape),
        translate_to_en=job.translate_to_en,
        total_items=job.total_items,
        completed_items=job.completed_items,
        waiting_items=job.waiting_items,
        failed_items=job.failed_items,
        max_concurrency=max(1, min(int(getattr(job, "max_concurrency", 2) or 2), 4)),
        overall_progress_percent=overall,
        output_dir=job.output_dir,
        started_at=job.started_at,
        finished_at=job.finished_at,
        created_at=job.created_at,
        updated_at=job.updated_at,
        items=serialized,
    )


def _refresh_job_status(db: Session, job_id: int) -> None:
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
    failed = sum(1 for it in items if it.status in ("download_failed", "failed"))
    active = sum(
        1 for it in items if it.status in ("pending", "downloading", "scraping_story", "rendering")
    )

    job.completed_items = completed
    job.waiting_items = waiting
    job.failed_items = failed
    if active > 0:
        job.status = "running"
    elif waiting > 0:
        job.status = "waiting_input"
    elif completed == len(items) and len(items) > 0:
        job.status = "completed"
        job.finished_at = _utcnow()
    elif completed > 0:
        job.status = "partial"
        job.finished_at = _utcnow()
    else:
        job.status = "failed"
        job.finished_at = _utcnow()
    job.updated_at = _utcnow()
    db.commit()


def list_auto_jobs(db: Session, *, limit: int = 20) -> list[AutoPipelineJobOut]:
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
    job = db.get(StudioAutoJob, job_id)
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy tiến trình Auto Pipeline.",
        )
    return _serialize_auto_job(db, job)


def delete_auto_job(db: Session, job_id: int) -> None:
    job = db.get(StudioAutoJob, job_id)
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy tiến trình Auto Pipeline.",
        )
    if job.status in ("queued", "running"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Không thể xóa tiến trình đang chạy.",
        )
    db.delete(job)
    db.commit()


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
) -> None:
    """Execute one Reels item through: download -> extract_link -> scrape -> render_presets -> save_content."""
    cfg = get_settings()
    local_reserved = reserved_paths if reserved_paths is not None else set()
    local_reserved_lock = reserved_lock if reserved_lock is not None else asyncio.Lock()

    try:
        # Load job & item snapshot
        with session_factory() as db:
            item = db.get(StudioAutoItem, item_id)
            if item is None:
                return
            job = db.get(StudioAutoJob, item.job_id)
            if job is None:
                return
            job_id = job.id
            batch_slug = job.batch_slug
            out_dir = Path(job.output_dir)
            job_max_conc = max(1, min(int(getattr(job, "max_concurrency", 2) or 2), 4))
            pause_before_scrape = bool(job.pause_before_scrape)
            effective_translate_to_en = (
                translate_to_en_override
                if translate_to_en_override is not None
                else job.translate_to_en
            )
            preset_ids = [int(x) for x in json.loads(job.preset_ids_json or "[]") if str(x).isdigit()]
            reels_url = item.reels_url
            idx_num = item.index_number

        effective_render_sem = (
            render_semaphore
            if render_semaphore is not None
            else asyncio.Semaphore(job_max_conc)
        )

        downloads_dir = (out_dir / "source_reels").resolve()
        downloads_dir.mkdir(parents=True, exist_ok=True)

        # ---- STAGE 1: Download Reels ----
        if start_stage == "download":
            _live_auto_progress[item_id] = (5.0, "Đang tải video Reels chất lượng cao...")
            with session_factory() as db:
                it = db.get(StudioAutoItem, item_id)
                if it is None:
                    return
                it.status = "downloading"
                it.progress_percent = 5.0
                it.progress_message = "Đang tải video Reels chất lượng cao..."
                it.error_message = None
                it.updated_at = _utcnow()
                db.commit()
                _refresh_job_status(db, job_id)

            def _on_dl_progress(pct: float, _downloaded: int, _total: int) -> None:
                mapped = 5.0 + (pct * 0.25)  # 5% -> 30%
                _live_auto_progress[item_id] = (mapped, f"Đang tải video Reels ({int(pct)}%)...")

            try:
                async with local_reserved_lock:
                    dl_stem = generate_dated_random_video_stem(
                        downloads_dir, ext=".mp4", reserved=local_reserved
                    )
                dl_res = await downloader.download_highest_quality(
                    url=reels_url,
                    output_dir=downloads_dir,
                    stem_name=dl_stem,
                    on_progress=_on_dl_progress,
                )
            except (VideoDownloadError, Exception) as exc:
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

            raw_caption = dl_res.caption or dl_res.title or ""
            extracted_url = extract_story_url_from_caption(raw_caption)
            if extracted_url:
                extracted_url = await _maybe_expand_short_url(extracted_url)

            with session_factory() as db:
                it = db.get(StudioAutoItem, item_id)
                if it is None:
                    return
                it.downloaded_video_path = str(dl_res.saved_path.resolve())
                it.reels_title = dl_res.title
                it.reels_caption = raw_caption
                it.extracted_story_url = extracted_url
                it.story_url = extracted_url
                it.progress_percent = 32.0
                it.updated_at = _utcnow()

                if not extracted_url:
                    it.status = "waiting_story_url"
                    it.progress_message = (
                        "Không tìm thấy link truyện trong caption — nhập link thủ công rồi bấm Chạy tiếp."
                    )
                    db.commit()
                    _refresh_job_status(db, job_id)
                    return

                if pause_before_scrape:
                    it.status = "waiting_story_url"
                    it.progress_message = (
                        "Đã trích xuất link truyện — đang tạm dừng để bạn kiểm tra trước khi cào."
                    )
                    db.commit()
                    _refresh_job_status(db, job_id)
                    return

                db.commit()
            start_stage = "scrape"

        # ---- STAGE 2: Scrape & Publish Story ----
        if start_stage == "scrape":
            with session_factory() as db:
                it = db.get(StudioAutoItem, item_id)
                if it is None:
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
                    )
                    story_row = stories_service.create_scrape_record(db_cms, scrape_req)
                    story_id = story_row.id

                sp_payload = StoryScrapeAndPublishRequest(
                    url=target_story_url,
                    translate_to_en=effective_translate_to_en,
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
                    it.progress_percent = 55.0
                    it.progress_message = (
                        f"Đã cào xong {sp_res.total_chapters} chương — chuẩn bị render Preset..."
                    )
                    it.error_message = None
                    it.updated_at = _utcnow()
                    db.commit()
            except Exception as exc:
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

            start_stage = "render"

        # ---- STAGE 3: Create ContentSource (with sample reference video) + Optional Render M Presets ----
        if start_stage == "render":
            with session_factory() as db:
                it = db.get(StudioAutoItem, item_id)
                if it is None:
                    return
                src_video = Path(it.downloaded_video_path or "")
                if not src_video.is_file():
                    raise RuntimeError("Không tìm thấy file video Reels đã tải để xử lý.")
                first_ch_url = (it.first_chapter_url or "").strip()
                final_cap = compose_final_caption(it.reels_caption, first_ch_url)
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
                src_row = content_service.create_content_source_record(
                    db,
                    ContentSourceCreate(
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

                it.final_caption = final_cap
                it.error_message = None
                it.updated_at = _utcnow()

                if is_type2_caption_only:
                    it.status = "completed"
                    it.progress_percent = 100.0
                    it.progress_message = (
                        "Hoàn thành Kiểu 2! Đã lưu Gói Nguồn (kèm Video mẫu đối chiếu) vào Tab Content — sẵn sàng gắn nhiều video."
                    )
                    db.commit()
                    _refresh_job_status(db, job_id)
                    return

                it.status = "rendering"
                it.progress_percent = 58.0
                it.progress_message = f"Đang render {len(preset_ids)} Preset..."
                db.commit()
                _refresh_job_status(db, job_id)

            subtitle_cache: dict[str, list[WordTiming]] = {}
            subtitle_locks: dict[str, asyncio.Lock] = {}
            total_presets = max(1, len(preset_ids))
            preset_progress: dict[int, float] = {idx: 0.0 for idx in range(len(preset_ids))}

            def _update_item_render_progress(msg: str) -> None:
                avg_sub_pct = sum(preset_progress.values()) / total_presets
                overall_pct = 58.0 + (avg_sub_pct / 100.0) * 40.0
                _live_auto_progress[item_id] = (overall_pct, msg)

            async def _render_one_preset(p_idx: int, pid: int) -> dict:
                async with effective_render_sem:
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

                        precomputed_words: list[WordTiming] | None = None
                        if spec.subtitle_enabled:
                            sub_lock = subtitle_locks.setdefault(spec.subtitle_model, asyncio.Lock())
                            async with sub_lock:
                                if spec.subtitle_model not in subtitle_cache:
                                    def _run_whisper_queued(
                                        vp=src_video,
                                        msize=spec.subtitle_model,
                                        pn=preset_name,
                                    ) -> list[WordTiming]:
                                        with acquire_heavy_ai_slot(
                                            on_wait=lambda: _update_item_render_progress(
                                                f"Preset '{pn}' ({p_idx + 1}/{total_presets}): Đang chờ lượt tạo phụ đề AI (Whisper)..."
                                            )
                                        ):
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

                        render_res = await asyncio.to_thread(
                            render_video_with_preset,
                            ffmpeg_path=cfg.ffmpeg_path,
                            ffprobe_path=cfg.ffprobe_path,
                            input_video=src_video,
                            output_video=out_file,
                            spec=spec,
                            precomputed_words=precomputed_words,
                            on_progress=_on_render_progress,
                        )

                        # Save independent Content row linked to parent ContentSource in Tab Content
                        with session_factory() as db_save:
                            c_row = content_service.create_content_record(
                                db_save,
                                ContentItemCreate(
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
                        return {
                            "preset_id": pid,
                            "preset_name": preset_name,
                            "status": "completed",
                            "output_video_path": str(render_res.output_path.resolve()),
                            "content_item_id": content_id,
                            "encoder_used": render_res.encoder_used,
                            "error_message": None,
                        }
                    except Exception as exc:
                        preset_progress[p_idx] = 100.0
                        detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
                        return {
                            "preset_id": pid,
                            "preset_name": preset_name,
                            "status": "failed",
                            "output_video_path": None,
                            "content_item_id": None,
                            "encoder_used": None,
                            "error_message": str(detail),
                        }

            rendered_outputs = list(
                await asyncio.gather(
                    *(_render_one_preset(p_idx, pid) for p_idx, pid in enumerate(preset_ids))
                )
            )
            ok_count = sum(1 for o in rendered_outputs if o.get("status") == "completed")

            with session_factory() as db:
                it = db.get(StudioAutoItem, item_id)
                if it is not None:
                    it.rendered_outputs_json = json.dumps(rendered_outputs, ensure_ascii=False)
                    if ok_count > 0:
                        it.status = "completed"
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
                _refresh_job_status(db, job_id)

    except Exception as exc:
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
) -> None:
    with session_factory() as db:
        job = db.get(StudioAutoJob, job_id)
        if job is None:
            return
        job.status = "running"
        job.started_at = _utcnow()
        job.updated_at = _utcnow()
        db.commit()
        max_conc = max(1, min(int(getattr(job, "max_concurrency", 2) or 2), 4))
        item_ids = (
            db.execute(
                select(StudioAutoItem.id)
                .where(StudioAutoItem.job_id == job_id)
                .order_by(StudioAutoItem.index_number.asc(), StudioAutoItem.id.asc())
            )
            .scalars()
            .all()
        )

    # Run Reels items and preset renders concurrently using configured Settings concurrency;
    # heavy AI models (Real-ESRGAN & Whisper) still serialize internally to 1 slot.
    item_semaphore = asyncio.Semaphore(max_conc)
    render_semaphore = asyncio.Semaphore(max_conc)
    reserved_paths: set[str] = set()
    reserved_lock = asyncio.Lock()

    async def _run_bounded(iid: int) -> None:
        async with item_semaphore:
            await _run_item_from_stage(
                iid,
                start_stage="download",
                downloader=downloader,
                fetcher=fetcher,
                cms_client=cms_client,
                session_factory=session_factory,
                render_semaphore=render_semaphore,
                reserved_paths=reserved_paths,
                reserved_lock=reserved_lock,
            )

    await asyncio.gather(*(_run_bounded(iid) for iid in item_ids))

    with session_factory() as db:
        _refresh_job_status(db, job_id)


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
        if u not in seen:
            seen.add(u)
            cleaned_urls.append(u)

    if not cleaned_urls:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Vui lòng nhập ít nhất 1 link Reels hợp lệ.",
        )

    if payload.pipeline_mode == "caption_only_wait_video":
        unique_preset_ids: list[int] = []
    else:
        unique_preset_ids = list(dict.fromkeys(payload.preset_ids))
        if not unique_preset_ids:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Kiểu 1 cần chọn ít nhất 1 Preset (hoặc chuyển sang Kiểu 2 nếu muốn chờ gắn video sau).",
            )
        for pid in unique_preset_ids:
            studio_service.get_preset_or_404(db, pid)

    studio_cfg = studio_service.ensure_studio_settings(db)
    effective_concurrency = max(1, min(int(studio_cfg.max_concurrent_video_jobs or 2), 4))

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    batch_slug = f"auto-{stamp}-{uuid.uuid4().hex[:4]}"
    out_dir = (get_settings().resolved_studio_outputs_dir / batch_slug).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    job = StudioAutoJob(
        batch_slug=batch_slug,
        status="queued",
        preset_ids_json=json.dumps(unique_preset_ids),
        pause_before_scrape=bool(payload.pause_before_scrape),
        translate_to_en=payload.translate_to_en,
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
                progress_percent=0.0,
                progress_message="Đang chờ tải video Reels...",
            )
        )

    db.commit()
    db.refresh(job)
    job_id = job.id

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

    dl = downloader or get_video_downloader()
    ft = fetcher or get_story_fetcher()
    cm = cms_client or get_cms_client()

    if inline:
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

    task = asyncio.create_task(
        _run_auto_job(
            job_id,
            downloader=dl,
            fetcher=ft,
            cms_client=cm,
            session_factory=SessionLocal,
        )
    )
    _auto_tasks.add(task)
    task.add_done_callback(_auto_tasks.discard)
    return _serialize_auto_job(db, job)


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
        else "Đang render Preset & lưu vào Tab Content..."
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

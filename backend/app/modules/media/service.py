import asyncio
from datetime import datetime, timezone
import os
from pathlib import Path
import re
from urllib.parse import quote
from fastapi import HTTPException, status
from sqlalchemy import desc, select
from sqlalchemy.orm import Session, selectinload

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.core.error_guidance import format_user_actionable_error, looks_like_story_article_url
from app.modules.media.downloader import (
    VideoDownloadError,
    VideoDownloader,
    get_video_downloader,
)
from app.modules.media.models import (
    MediaDownloadItem,
    MediaDownloadJob,
    MediaFolderBookmark,
    MediaSettings,
)
from app.modules.media.schemas import (
    DownloadCreateRequest,
    DownloadItemOut,
    DownloadJobOut,
    MediaFolderCreate,
    MediaFolderOut,
    MediaSettingsOut,
    MediaSettingsUpdate,
    VideoDeleteResponse,
    VideoFileOut,
    VideoListResponse,
)
from app.modules.media.video_utils import (
    ensure_first_frame_thumbnail,
    is_path_within_roots,
    is_video_file,
    natural_sort_key,
    probe_video_metadata,
    sanitize_filename,
    thumbnail_cache_path,
)

NUMERIC_STEM_RE = re.compile(r"^(\d+)$")
_download_tasks: set[asyncio.Task] = set()


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _normalize_dir(raw_path: str) -> Path:
    cleaned = raw_path.strip().strip('"').strip("'")
    p = Path(cleaned)
    if not p.is_absolute():
        p = (get_settings().resolved_media_dir / p).resolve()
    else:
        p = p.resolve()
    return p


def ensure_default_media_setup(db: Session) -> tuple[MediaSettings, MediaFolderBookmark]:
    cfg = get_settings()
    settings_row = db.execute(select(MediaSettings).where(MediaSettings.id == 1)).scalar_one_or_none()
    if settings_row is None:
        default_dir = cfg.resolved_reels_download_dir
        settings_row = MediaSettings(
            id=1,
            reels_download_dir=str(default_dir),
            default_naming_mode="continue",
            max_concurrent_downloads=3,
        )
        db.add(settings_row)
        db.flush()

    reels_folder = db.execute(
        select(MediaFolderBookmark).where(MediaFolderBookmark.slug == "reels_download")
    ).scalar_one_or_none()
    if reels_folder is None:
        reels_folder = MediaFolderBookmark(
            slug="reels_download",
            name="reels_download",
            dir_path=settings_row.reels_download_dir,
            is_system=True,
            sort_order=0,
        )
        db.add(reels_folder)
        db.flush()
    elif reels_folder.dir_path != settings_row.reels_download_dir:
        reels_folder.dir_path = settings_row.reels_download_dir

    Path(settings_row.reels_download_dir).mkdir(parents=True, exist_ok=True)
    db.commit()
    db.refresh(settings_row)
    db.refresh(reels_folder)
    return settings_row, reels_folder


def get_allowed_roots(db: Session) -> list[Path]:
    settings_row, _ = ensure_default_media_setup(db)
    cfg = get_settings()
    roots: list[Path] = [
        cfg.resolved_media_dir,
        cfg.resolved_local_media_dir,
        Path(settings_row.reels_download_dir),
    ]
    bookmarks = db.execute(select(MediaFolderBookmark)).scalars().all()
    for b in bookmarks:
        roots.append(Path(b.dir_path))
    job_dirs = db.execute(select(MediaDownloadJob.output_dir).distinct()).scalars().all()
    for d in job_dirs:
        if d:
            roots.append(Path(d))
    try:
        from app.modules.content.models import ContentItem, ContentSource

        content_video_paths = db.execute(select(ContentItem.video_path).distinct()).scalars().all()
        for vp in content_video_paths:
            if vp:
                roots.append(Path(vp).parent)
        original_video_paths = (
            db.execute(
                select(ContentItem.original_video_path)
                .where(ContentItem.original_video_path.is_not(None))
                .distinct()
            )
            .scalars()
            .all()
        )
        for op in original_video_paths:
            if op:
                roots.append(Path(op).parent)
        sample_video_paths = (
            db.execute(
                select(ContentSource.sample_video_path)
                .where(ContentSource.sample_video_path.is_not(None))
                .distinct()
            )
            .scalars()
            .all()
        )
        for sp in sample_video_paths:
            if sp:
                roots.append(Path(sp).parent)
    except Exception:
        pass
    return roots


def resolve_authorized_video_path(db: Session, raw_path: str) -> Path:
    allowed = get_allowed_roots(db)
    candidate = Path(raw_path)
    if not candidate.is_absolute():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Đường dẫn file video không hợp lệ.",
        )
    if not is_path_within_roots(candidate, allowed):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Đường dẫn nằm ngoài danh sách thư mục Media được phép truy cập.",
        )
    resolved = candidate.resolve()
    if not is_video_file(resolved):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy file video.",
        )
    return resolved


# --- Settings ---


def get_media_settings(db: Session) -> MediaSettingsOut:
    row, _ = ensure_default_media_setup(db)
    return MediaSettingsOut(
        reels_download_dir=row.reels_download_dir,
        default_naming_mode=row.default_naming_mode,  # type: ignore[arg-type]
        max_concurrent_downloads=row.max_concurrent_downloads,
        updated_at=row.updated_at,
    )


def update_media_settings(db: Session, payload: MediaSettingsUpdate) -> MediaSettingsOut:
    row, reels_folder = ensure_default_media_setup(db)
    if payload.reels_download_dir is not None:
        target = _normalize_dir(payload.reels_download_dir)
        try:
            target.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Không thể tạo hoặc truy cập thư mục '{target}': {exc}",
            ) from exc
        row.reels_download_dir = str(target)
        reels_folder.dir_path = str(target)
    if payload.default_naming_mode is not None:
        row.default_naming_mode = payload.default_naming_mode
    if payload.max_concurrent_downloads is not None:
        row.max_concurrent_downloads = payload.max_concurrent_downloads

    db.commit()
    db.refresh(row)
    return get_media_settings(db)


# --- Folders ---


def _scan_folder_stats(dir_path: Path) -> tuple[bool, int, int]:
    if not dir_path.is_dir():
        return False, 0, 0
    count = 0
    total_size = 0
    try:
        for entry in dir_path.iterdir():
            if is_video_file(entry):
                count += 1
                try:
                    total_size += entry.stat().st_size
                except OSError:
                    pass
    except OSError:
        return False, 0, 0
    return True, count, total_size


def list_folders(db: Session) -> list[MediaFolderOut]:
    ensure_default_media_setup(db)
    bookmarks = (
        db.execute(
            select(MediaFolderBookmark).order_by(
                MediaFolderBookmark.is_system.desc(),
                MediaFolderBookmark.sort_order.asc(),
                MediaFolderBookmark.id.asc(),
            )
        )
        .scalars()
        .all()
    )
    out: list[MediaFolderOut] = []
    for b in bookmarks:
        exists, count, total_size = _scan_folder_stats(Path(b.dir_path))
        out.append(
            MediaFolderOut(
                id=b.id,
                slug=b.slug,
                name=b.name,
                dir_path=b.dir_path,
                exists=exists,
                is_system=b.is_system,
                video_count=count,
                total_size_bytes=total_size,
                created_at=b.created_at,
                updated_at=b.updated_at,
            )
        )
    return out


def create_folder_bookmark(db: Session, payload: MediaFolderCreate) -> MediaFolderOut:
    ensure_default_media_setup(db)
    target = _normalize_dir(payload.dir_path)
    if target.exists() and not target.is_dir():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Đường dẫn '{target}' là file, vui lòng chọn một thư mục.",
        )
    try:
        target.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Không thể truy cập thư mục '{target}': {exc}",
        ) from exc

    target_norm = os.path.normcase(str(target))
    all_bookmarks = db.execute(select(MediaFolderBookmark)).scalars().all()
    existing = next(
        (
            b
            for b in all_bookmarks
            if os.path.normcase(str(Path(b.dir_path).resolve())) == target_norm
        ),
        None,
    )
    if existing is not None:
        if payload.reuse_existing:
            exists, count, total_size = _scan_folder_stats(Path(existing.dir_path))
            return MediaFolderOut(
                id=existing.id,
                slug=existing.slug,
                name=existing.name,
                dir_path=existing.dir_path,
                exists=exists,
                is_system=existing.is_system,
                video_count=count,
                total_size_bytes=total_size,
                created_at=existing.created_at,
                updated_at=existing.updated_at,
            )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Thư mục này đã có trong thư viện với tên '{existing.name}'.",
        )

    display_name = (payload.name or "").strip() or target.name or str(target)
    bookmark = MediaFolderBookmark(
        name=display_name[:120],
        dir_path=str(target),
        is_system=False,
        sort_order=10,
    )
    db.add(bookmark)
    db.commit()
    db.refresh(bookmark)
    exists, count, total_size = _scan_folder_stats(target)
    return MediaFolderOut(
        id=bookmark.id,
        slug=bookmark.slug,
        name=bookmark.name,
        dir_path=bookmark.dir_path,
        exists=exists,
        is_system=bookmark.is_system,
        video_count=count,
        total_size_bytes=total_size,
        created_at=bookmark.created_at,
        updated_at=bookmark.updated_at,
    )


def delete_folder_bookmark(db: Session, folder_id: int) -> None:
    bookmark = db.execute(
        select(MediaFolderBookmark).where(MediaFolderBookmark.id == folder_id)
    ).scalar_one_or_none()
    if bookmark is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy thư mục.")
    if bookmark.is_system:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Không thể xóa thư mục hệ thống mặc định (chỉ có thể đổi đường dẫn lưu).",
        )
    db.delete(bookmark)
    db.commit()


# --- Video Listing, Metadata, Thumbnail, Rename & Delete ---


def _build_media_urls(resolved: Path) -> tuple[str, str]:
    st = resolved.stat()
    encoded_path = quote(str(resolved), safe="")
    version = f"{st.st_mtime_ns}_{st.st_size}"
    return (
        f"/api/v1/media/videos/thumbnail?path={encoded_path}&v={version}",
        f"/api/v1/media/videos/stream?path={encoded_path}&v={version}",
    )


def _serialize_video(video_path: Path, ffprobe_path: str) -> VideoFileOut:
    resolved = video_path.resolve()
    st = resolved.stat()
    meta = probe_video_metadata(resolved, ffprobe_path=ffprobe_path)
    thumb_url, stream_url = _build_media_urls(resolved)
    return VideoFileOut(
        name=resolved.name,
        stem=resolved.stem,
        extension=resolved.suffix.lower(),
        path=str(resolved),
        size_bytes=st.st_size,
        duration_seconds=meta.duration_seconds,
        width=meta.width,
        height=meta.height,
        aspect_ratio=meta.aspect_ratio,
        fps=meta.fps,
        codec=meta.codec,
        modified_at=datetime.fromtimestamp(st.st_mtime, tz=timezone.utc),
        thumbnail_url=thumb_url,
        stream_url=stream_url,
    )


def list_videos(
    db: Session,
    *,
    folder_id: int | None = None,
    folder_slug: str | None = None,
    dir_path: str | None = None,
    search: str | None = None,
    sort_by: str = "newest",
    include_subfolders: bool = False,
) -> VideoListResponse:
    _, default_reels = ensure_default_media_setup(db)
    cfg = get_settings()

    target_folder_id: int | None = None
    folder_name = default_reels.name
    target_dir = Path(default_reels.dir_path)

    if folder_id is not None:
        bm = db.execute(
            select(MediaFolderBookmark).where(MediaFolderBookmark.id == folder_id)
        ).scalar_one_or_none()
        if bm is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy thư mục."
            )
        target_folder_id = bm.id
        folder_name = bm.name
        target_dir = Path(bm.dir_path)
    elif folder_slug:
        bm = db.execute(
            select(MediaFolderBookmark).where(MediaFolderBookmark.slug == folder_slug)
        ).scalar_one_or_none()
        if bm is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy thư mục."
            )
        target_folder_id = bm.id
        folder_name = bm.name
        target_dir = Path(bm.dir_path)
    elif dir_path:
        candidate = Path(dir_path)
        if not candidate.is_absolute() or not is_path_within_roots(candidate, get_allowed_roots(db)):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Thư mục yêu cầu không nằm trong danh sách thư mục Media được phép.",
            )
        target_dir = candidate.resolve()
        folder_name = target_dir.name
    else:
        target_folder_id = default_reels.id

    videos: list[VideoFileOut] = []
    search_q = search.strip().lower() if search and search.strip() else ""
    if target_dir.is_dir():
        if include_subfolders:
            for root_str, dirnames, filenames in os.walk(target_dir, followlinks=False):
                dirnames[:] = [
                    d for d in dirnames if not d.startswith(".") and d != "__pycache__"
                ]
                root_p = Path(root_str)
                for fname in filenames:
                    entry = root_p / fname
                    if not is_video_file(entry):
                        continue
                    if search_q and search_q not in fname.lower():
                        continue
                    try:
                        videos.append(_serialize_video(entry, ffprobe_path=cfg.ffprobe_path))
                    except OSError:
                        continue
        else:
            for entry in target_dir.iterdir():
                if not is_video_file(entry):
                    continue
                if search_q and search_q not in entry.name.lower():
                    continue
                try:
                    videos.append(_serialize_video(entry, ffprobe_path=cfg.ffprobe_path))
                except OSError:
                    continue

    if sort_by == "name":
        videos.sort(key=lambda v: natural_sort_key(v.name))
    elif sort_by == "size":
        videos.sort(key=lambda v: v.size_bytes, reverse=True)
    elif sort_by == "duration":
        videos.sort(key=lambda v: v.duration_seconds or 0.0, reverse=True)
    else:
        videos.sort(key=lambda v: v.modified_at, reverse=True)

    return VideoListResponse(
        folder_id=target_folder_id,
        folder_name=folder_name,
        dir_path=str(target_dir),
        total_count=len(videos),
        total_size_bytes=sum(v.size_bytes for v in videos),
        videos=videos,
    )


def get_video_thumbnail_path(db: Session, raw_path: str) -> Path:
    video_path = resolve_authorized_video_path(db, raw_path)
    cfg = get_settings()
    thumb = ensure_first_frame_thumbnail(
        video_path,
        thumbs_dir=cfg.resolved_thumbs_dir,
        ffmpeg_path=cfg.ffmpeg_path,
    )
    if thumb is None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Không thể trích xuất ảnh frame đầu từ video (kiểm tra FFmpeg).",
        )
    return thumb


def rename_video(db: Session, raw_path: str, new_name: str) -> VideoFileOut:
    video_path = resolve_authorized_video_path(db, raw_path)
    cfg = get_settings()

    try:
        clean_name = sanitize_filename(new_name, fallback_ext=video_path.suffix.lower())
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    target = (video_path.parent / clean_name).resolve()
    if target == video_path:
        return _serialize_video(video_path, ffprobe_path=cfg.ffprobe_path)
    if target.exists():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"File '{clean_name}' đã tồn tại trong thư mục này.",
        )

    old_thumb = thumbnail_cache_path(video_path, cfg.resolved_thumbs_dir)
    try:
        video_path.rename(target)
    except OSError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Không thể đổi tên file: {exc}",
        ) from exc

    if old_thumb.is_file():
        old_thumb.unlink(missing_ok=True)
    return _serialize_video(target, ffprobe_path=cfg.ffprobe_path)


def delete_videos(db: Session, raw_paths: list[str]) -> VideoDeleteResponse:
    cfg = get_settings()
    deleted = 0
    failed: list[str] = []

    for rp in raw_paths:
        try:
            video_path = resolve_authorized_video_path(db, rp)
            thumb = thumbnail_cache_path(video_path, cfg.resolved_thumbs_dir)
            video_path.unlink()
            thumb.unlink(missing_ok=True)
            deleted += 1
        except (HTTPException, OSError):
            failed.append(rp)

    msg = f"Đã xóa {deleted} video."
    if failed:
        msg += f" Không thể xóa {len(failed)} file."
    return VideoDeleteResponse(deleted_count=deleted, failed_paths=failed, message=msg)


# --- Shared Video Download Queue & API ---


def _find_next_numeric_index(target_dir: Path) -> int:
    if not target_dir.is_dir():
        return 1
    max_num = 0
    for entry in target_dir.iterdir():
        if not is_video_file(entry):
            continue
        match = NUMERIC_STEM_RE.match(entry.stem)
        if match:
            max_num = max(max_num, int(match.group(1)))
    return max_num + 1


def _serialize_download_item(item: MediaDownloadItem) -> DownloadItemOut:
    thumb_url: str | None = None
    stream_url: str | None = None
    if item.saved_path:
        saved_p = Path(item.saved_path)
        if saved_p.is_file():
            try:
                thumb_url, stream_url = _build_media_urls(saved_p.resolve())
            except OSError:
                pass
    return DownloadItemOut(
        id=item.id,
        job_id=item.job_id,
        index_number=item.index_number,
        source_url=item.source_url,
        status=item.status,
        progress_percent=round(item.progress_percent, 1),
        downloaded_bytes=item.downloaded_bytes,
        total_bytes=item.total_bytes,
        saved_filename=item.saved_filename,
        saved_path=item.saved_path,
        title=item.title,
        caption=item.caption,
        error_message=item.error_message,
        duration_seconds=item.duration_seconds,
        width=item.width,
        height=item.height,
        size_bytes=item.size_bytes,
        thumbnail_url=thumb_url,
        stream_url=stream_url,
        created_at=item.created_at,
        updated_at=item.updated_at,
    )


def _serialize_download_job(job: MediaDownloadJob) -> DownloadJobOut:
    return DownloadJobOut(
        id=job.id,
        status=job.status,
        output_dir=job.output_dir,
        naming_mode=job.naming_mode,  # type: ignore[arg-type]
        total_items=job.total_items,
        completed_items=job.completed_items,
        failed_items=job.failed_items,
        started_at=job.started_at,
        finished_at=job.finished_at,
        created_at=job.created_at,
        items=[_serialize_download_item(it) for it in (job.items or [])],
    )


def create_download_job(db: Session, payload: DownloadCreateRequest) -> MediaDownloadJob:
    settings_row, _ = ensure_default_media_setup(db)

    cleaned_urls = [u.strip() for u in payload.urls if u and u.strip()]
    if not cleaned_urls:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Vui lòng nhập ít nhất 1 đường dẫn video/Reels hợp lệ.",
        )

    for url in cleaned_urls:
        if not (url.startswith("http://") or url.startswith("https://")):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Link không hợp lệ (phải bắt đầu bằng http:// hoặc https://): {url}",
            )
        if looks_like_story_article_url(url):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=format_user_actionable_error(
                    f"Link '{url}' là trang bài viết/truyện, không phải link video",
                    "Nếu bạn muốn cào truyện hãy dùng tab 'Cào & Đăng Truyện'; còn ở mục Tải video hãy dán link Facebook Reels / video.",
                ),
            )

    naming_mode = payload.naming_mode or settings_row.default_naming_mode
    base_dir = (
        _normalize_dir(payload.output_dir)
        if payload.output_dir and payload.output_dir.strip()
        else Path(settings_row.reels_download_dir).resolve()
    )

    if naming_mode == "batch_folder":
        batch_name = _utcnow().strftime("batch_%Y%m%d_%H%M%S")
        target_dir = (base_dir / batch_name).resolve()
        start_idx = payload.start_index or 1
    elif naming_mode == "overwrite":
        target_dir = base_dir
        start_idx = payload.start_index or 1
    else:
        # "continue": continue after highest numeric filename in target_dir
        target_dir = base_dir
        start_idx = payload.start_index or _find_next_numeric_index(target_dir)

    try:
        target_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Không thể tạo thư mục đích '{target_dir}': {exc}",
        ) from exc

    job = MediaDownloadJob(
        status="pending",
        output_dir=str(target_dir),
        naming_mode=naming_mode,
        total_items=len(cleaned_urls),
    )
    db.add(job)
    db.flush()

    for offset, url in enumerate(cleaned_urls):
        idx = start_idx + offset
        db.add(
            MediaDownloadItem(
                job_id=job.id,
                index_number=idx,
                source_url=url,
                status="pending",
                saved_filename=f"{idx}.mp4",
            )
        )

    db.commit()
    return db.execute(
        select(MediaDownloadJob)
        .options(selectinload(MediaDownloadJob.items))
        .where(MediaDownloadJob.id == job.id)
    ).scalar_one()


async def run_download_job_by_id(
    job_id: int,
    downloader: VideoDownloader,
    session_factory=SessionLocal,
) -> None:
    cfg = get_settings()
    with session_factory() as db:
        job = db.execute(
            select(MediaDownloadJob)
            .options(selectinload(MediaDownloadJob.items))
            .where(MediaDownloadJob.id == job_id)
        ).scalar_one_or_none()
        if job is None:
            return
        settings_row, _ = ensure_default_media_setup(db)
        concurrency = max(1, settings_row.max_concurrent_downloads)
        output_dir = Path(job.output_dir)
        item_specs = [(it.id, it.index_number, it.source_url) for it in job.items]
        job.status = "running"
        job.started_at = _utcnow()
        db.commit()

    sem = asyncio.Semaphore(concurrency)

    async def _process_item(item_id: int, index_num: int, url: str) -> None:
        async with sem:
            with session_factory() as db:
                it = db.execute(
                    select(MediaDownloadItem).where(MediaDownloadItem.id == item_id)
                ).scalar_one_or_none()
                if it is None:
                    return
                it.status = "downloading"
                it.progress_percent = 1.0
                db.commit()

            def _on_progress(pct: float, downloaded: int, total: int) -> None:
                with session_factory() as db:
                    it_p = db.execute(
                        select(MediaDownloadItem).where(MediaDownloadItem.id == item_id)
                    ).scalar_one_or_none()
                    if it_p is not None and it_p.status == "downloading":
                        it_p.progress_percent = pct
                        it_p.downloaded_bytes = downloaded
                        it_p.total_bytes = total
                        db.commit()

            try:
                # If overwriting an existing file with the same stem, remove its old cached thumbnail first
                existing_target = output_dir / f"{index_num}.mp4"
                if existing_target.is_file():
                    try:
                        thumbnail_cache_path(existing_target, cfg.resolved_thumbs_dir).unlink(
                            missing_ok=True
                        )
                    except OSError:
                        pass

                result = await downloader.download_highest_quality(
                    url=url,
                    output_dir=output_dir,
                    stem_name=str(index_num),
                    on_progress=_on_progress,
                )
                meta = probe_video_metadata(result.saved_path, ffprobe_path=cfg.ffprobe_path)
                ensure_first_frame_thumbnail(
                    result.saved_path,
                    thumbs_dir=cfg.resolved_thumbs_dir,
                    ffmpeg_path=cfg.ffmpeg_path,
                )
                with session_factory() as db:
                    it_done = db.execute(
                        select(MediaDownloadItem).where(MediaDownloadItem.id == item_id)
                    ).scalar_one_or_none()
                    job_row = db.execute(
                        select(MediaDownloadJob).where(MediaDownloadJob.id == job_id)
                    ).scalar_one_or_none()
                    if it_done is not None:
                        it_done.status = "completed"
                        it_done.progress_percent = 100.0
                        it_done.saved_filename = result.saved_path.name
                        it_done.saved_path = str(result.saved_path)
                        it_done.title = result.title
                        it_done.caption = result.caption or result.title
                        it_done.duration_seconds = meta.duration_seconds
                        it_done.width = meta.width
                        it_done.height = meta.height
                        it_done.size_bytes = meta.size_bytes
                        it_done.downloaded_bytes = meta.size_bytes
                        it_done.total_bytes = meta.size_bytes
                        it_done.error_message = None
                    if job_row is not None:
                        job_row.completed_items += 1
                    db.commit()
            except (VideoDownloadError, Exception) as exc:
                with session_factory() as db:
                    it_err = db.execute(
                        select(MediaDownloadItem).where(MediaDownloadItem.id == item_id)
                    ).scalar_one_or_none()
                    job_row = db.execute(
                        select(MediaDownloadJob).where(MediaDownloadJob.id == job_id)
                    ).scalar_one_or_none()
                    if it_err is not None:
                        it_err.status = "failed"
                        it_err.error_message = str(exc)
                    if job_row is not None:
                        job_row.failed_items += 1
                    db.commit()

    await asyncio.gather(*[_process_item(iid, num, u) for iid, num, u in item_specs])

    with session_factory() as db:
        job = db.execute(
            select(MediaDownloadJob).where(MediaDownloadJob.id == job_id)
        ).scalar_one_or_none()
        if job is None:
            return
        if job.failed_items == 0:
            job.status = "completed"
        elif job.completed_items == 0:
            job.status = "failed"
        else:
            job.status = "partial"
        job.finished_at = _utcnow()
        db.commit()


def enqueue_video_download(
    db: Session,
    urls: list[str],
    *,
    output_dir: str | None = None,
    naming_mode: str | None = None,
    start_index: int | None = None,
    downloader: VideoDownloader | None = None,
) -> DownloadJobOut:
    """Reusable Python entry point so any backend module can trigger video downloads."""
    payload = DownloadCreateRequest(
        urls=urls,
        output_dir=output_dir,
        naming_mode=naming_mode,  # type: ignore[arg-type]
        start_index=start_index,
    )
    job = create_download_job(db, payload)
    dl = downloader or get_video_downloader()
    task = asyncio.create_task(run_download_job_by_id(job.id, dl))
    _download_tasks.add(task)
    task.add_done_callback(_download_tasks.discard)
    return _serialize_download_job(job)


def list_download_jobs(db: Session, limit: int = 20) -> list[DownloadJobOut]:
    jobs = (
        db.execute(
            select(MediaDownloadJob)
            .options(selectinload(MediaDownloadJob.items))
            .order_by(desc(MediaDownloadJob.id))
            .limit(limit)
        )
        .scalars()
        .all()
    )
    return [_serialize_download_job(j) for j in jobs]


def get_download_job(db: Session, job_id: int) -> DownloadJobOut:
    job = db.execute(
        select(MediaDownloadJob)
        .options(selectinload(MediaDownloadJob.items))
        .where(MediaDownloadJob.id == job_id)
    ).scalar_one_or_none()
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy tiến trình tải video."
        )
    return _serialize_download_job(job)

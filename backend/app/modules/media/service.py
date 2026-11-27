from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.modules.media.models import MediaFolderBookmark, MediaSettings
from app.modules.media.schemas import (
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


def _normalize_dir(raw_path: str) -> Path:
    p = Path(raw_path.strip())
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
    roots: list[Path] = [cfg.resolved_media_dir, Path(settings_row.reels_download_dir)]
    bookmarks = db.execute(select(MediaFolderBookmark)).scalars().all()
    for b in bookmarks:
        roots.append(Path(b.dir_path))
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
    try:
        target.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Không thể truy cập thư mục '{target}': {exc}",
        ) from exc

    existing = db.execute(
        select(MediaFolderBookmark).where(MediaFolderBookmark.dir_path == str(target))
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Thư mục này đã có trong thư viện với tên '{existing.name}'.",
        )

    bookmark = MediaFolderBookmark(
        name=payload.name.strip(),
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


def _serialize_video(video_path: Path, ffprobe_path: str) -> VideoFileOut:
    resolved = video_path.resolve()
    st = resolved.stat()
    meta = probe_video_metadata(resolved, ffprobe_path=ffprobe_path)
    encoded_path = quote(str(resolved), safe="")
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
        thumbnail_url=f"/api/v1/media/videos/thumbnail?path={encoded_path}",
        stream_url=f"/api/v1/media/videos/stream?path={encoded_path}",
    )


def list_videos(
    db: Session,
    *,
    folder_id: int | None = None,
    folder_slug: str | None = None,
    dir_path: str | None = None,
    search: str | None = None,
    sort_by: str = "newest",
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
    if target_dir.is_dir():
        for entry in target_dir.iterdir():
            if not is_video_file(entry):
                continue
            if search and search.strip().lower() not in entry.name.lower():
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

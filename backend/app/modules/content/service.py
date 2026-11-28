from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote
from fastapi import HTTPException, status
from sqlalchemy import desc, or_, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.modules.content.models import ContentItem
from app.modules.content.schemas import (
    ContentBulkActionResponse,
    ContentBulkDeleteRequest,
    ContentBulkStatusRequest,
    ContentItemCreate,
    ContentItemOut,
    ContentItemUpdate,
    ContentListResponse,
    ContentListSummary,
)
from app.modules.media.video_utils import probe_video_metadata


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _serialize_item(row: ContentItem) -> ContentItemOut:
    raw_path = (row.video_path or "").strip()
    path = Path(raw_path) if raw_path else None
    video_exists = bool(path and path.exists() and path.is_file())

    filename = path.name if path else ""
    stem = path.stem if path else ""
    extension = path.suffix.lstrip(".").lower() if path else ""

    size_bytes = 0
    duration_seconds: float | None = None
    width: int | None = None
    height: int | None = None
    aspect_ratio: str | None = None
    fps: float | None = None
    codec: str | None = None
    modified_at: datetime | None = None
    thumbnail_url: str | None = None
    stream_url: str | None = None

    if video_exists and path is not None:
        try:
            stat = path.stat()
            size_bytes = stat.st_size
            modified_at = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc)
            version_tag = f"{stat.st_mtime_ns}_{stat.st_size}"
            encoded_path = quote(str(path.resolve()), safe="")
            thumbnail_url = f"/api/v1/media/videos/thumbnail?path={encoded_path}&v={version_tag}"
            stream_url = f"/api/v1/media/videos/stream?path={encoded_path}&v={version_tag}"
            meta = probe_video_metadata(path.resolve(), get_settings().ffprobe_path)
            duration_seconds = meta.duration_seconds
            width = meta.width
            height = meta.height
            aspect_ratio = meta.aspect_ratio
            fps = meta.fps
            codec = meta.codec
        except OSError:
            video_exists = False

    return ContentItemOut(
        id=row.id,
        title=row.title or stem or filename,
        video_path=row.video_path,
        caption=row.caption or "",
        first_chapter_url=row.first_chapter_url or "",
        source_reels_url=row.source_reels_url,
        source_story_url=row.source_story_url,
        total_chapters=row.total_chapters,
        cover_image_url=row.cover_image_url,
        preset_id=row.preset_id,
        preset_name=row.preset_name,
        batch_id=row.batch_id,
        origin_mode=row.origin_mode,  # type: ignore[arg-type]
        status=row.status,  # type: ignore[arg-type]
        created_at=row.created_at,
        updated_at=row.updated_at,
        video_exists=video_exists,
        video_filename=filename,
        video_stem=stem,
        video_extension=extension,
        video_size_bytes=size_bytes,
        video_duration_seconds=duration_seconds,
        video_width=width,
        video_height=height,
        video_aspect_ratio=aspect_ratio,
        video_fps=fps,
        video_codec=codec,
        video_modified_at=modified_at,
        thumbnail_url=thumbnail_url,
        stream_url=stream_url,
    )


def _normalize_video_path(raw_path: str) -> str:
    cleaned = raw_path.strip()
    if not cleaned:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Đường dẫn video không được để trống.",
        )
    p = Path(cleaned)
    if not p.is_absolute():
        p = (get_settings().resolved_media_dir / p).resolve()
    else:
        p = p.resolve()
    return str(p)


def create_content_record(
    db: Session, payload: ContentItemCreate, *, commit: bool = True
) -> ContentItem:
    """Reusable helper for Option 1 Batch, Option 2 Auto Pipeline, and Manual creation."""
    normalized_video_path = _normalize_video_path(payload.video_path)
    title = payload.title.strip() or Path(normalized_video_path).stem

    row = ContentItem(
        title=title[:255],
        video_path=normalized_video_path,
        caption=payload.caption.strip() if payload.caption else "",
        first_chapter_url=payload.first_chapter_url.strip() if payload.first_chapter_url else "",
        source_reels_url=payload.source_reels_url.strip() if payload.source_reels_url else None,
        source_story_url=payload.source_story_url.strip() if payload.source_story_url else None,
        total_chapters=payload.total_chapters,
        cover_image_url=payload.cover_image_url.strip() if payload.cover_image_url else None,
        preset_id=payload.preset_id,
        preset_name=payload.preset_name.strip()[:200] if payload.preset_name else None,
        batch_id=payload.batch_id.strip()[:64] if payload.batch_id else None,
        origin_mode=payload.origin_mode,
        status=payload.status,
    )
    db.add(row)
    if commit:
        db.commit()
        db.refresh(row)
    else:
        db.flush()
    return row


def create_content_item(db: Session, payload: ContentItemCreate) -> ContentItemOut:
    row = create_content_record(db, payload, commit=True)
    return _serialize_item(row)


def list_content_items(
    db: Session,
    *,
    status_filter: str | None = None,
    origin_mode: str | None = None,
    preset_name: str | None = None,
    batch_id: str | None = None,
    search: str | None = None,
    limit: int = 200,
    offset: int = 0,
) -> ContentListResponse:
    all_meta_rows = db.execute(
        select(
            ContentItem.status,
            ContentItem.origin_mode,
            ContentItem.preset_name,
            ContentItem.batch_id,
        )
    ).all()

    total = len(all_meta_rows)
    ready_count = sum(1 for r in all_meta_rows if r.status == "ready")
    used_count = sum(1 for r in all_meta_rows if r.status == "used")
    archived_count = sum(1 for r in all_meta_rows if r.status == "archived")
    option1_count = sum(1 for r in all_meta_rows if r.origin_mode == "option1_batch")
    option2_count = sum(1 for r in all_meta_rows if r.origin_mode == "option2_auto")
    manual_count = sum(1 for r in all_meta_rows if r.origin_mode == "manual")

    presets = sorted({r.preset_name for r in all_meta_rows if r.preset_name})
    batches = sorted({r.batch_id for r in all_meta_rows if r.batch_id}, reverse=True)

    stmt = select(ContentItem)
    if status_filter and status_filter != "all":
        stmt = stmt.where(ContentItem.status == status_filter)
    if origin_mode and origin_mode != "all":
        stmt = stmt.where(ContentItem.origin_mode == origin_mode)
    if preset_name and preset_name != "all":
        stmt = stmt.where(ContentItem.preset_name == preset_name)
    if batch_id and batch_id != "all":
        stmt = stmt.where(ContentItem.batch_id == batch_id)
    if search and search.strip():
        needle = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(
                ContentItem.title.ilike(needle),
                ContentItem.caption.ilike(needle),
                ContentItem.first_chapter_url.ilike(needle),
                ContentItem.preset_name.ilike(needle),
                ContentItem.video_path.ilike(needle),
                ContentItem.batch_id.ilike(needle),
            )
        )

    stmt = (
        stmt.order_by(desc(ContentItem.created_at), desc(ContentItem.id))
        .offset(max(0, offset))
        .limit(max(1, min(limit, 500)))
    )
    rows = db.execute(stmt).scalars().all()

    return ContentListResponse(
        summary=ContentListSummary(
            total=total,
            ready_count=ready_count,
            used_count=used_count,
            archived_count=archived_count,
            option1_count=option1_count,
            option2_count=option2_count,
            manual_count=manual_count,
        ),
        presets=presets,
        batches=batches,
        items=[_serialize_item(r) for r in rows],
    )


def get_content_item(db: Session, item_id: int) -> ContentItemOut:
    row = db.get(ContentItem, item_id)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy mục Content.",
        )
    return _serialize_item(row)


def update_content_item(
    db: Session, item_id: int, payload: ContentItemUpdate
) -> ContentItemOut:
    row = db.get(ContentItem, item_id)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy mục Content.",
        )

    if payload.title is not None:
        row.title = payload.title.strip()[:255]
    if payload.video_path is not None:
        row.video_path = _normalize_video_path(payload.video_path)
    if payload.caption is not None:
        row.caption = payload.caption
    if payload.first_chapter_url is not None:
        row.first_chapter_url = payload.first_chapter_url.strip()
    if payload.source_reels_url is not None:
        row.source_reels_url = payload.source_reels_url.strip() or None
    if payload.source_story_url is not None:
        row.source_story_url = payload.source_story_url.strip() or None
    if payload.total_chapters is not None:
        row.total_chapters = payload.total_chapters
    if payload.cover_image_url is not None:
        row.cover_image_url = payload.cover_image_url.strip() or None
    if payload.preset_name is not None:
        row.preset_name = payload.preset_name.strip()[:200] or None
    if payload.status is not None:
        row.status = payload.status

    row.updated_at = _utcnow()
    db.commit()
    db.refresh(row)
    return _serialize_item(row)


def _try_delete_unreferenced_video(
    db: Session, video_path: str, failed_files: list[str]
) -> bool:
    remaining = db.execute(
        select(ContentItem.id).where(ContentItem.video_path == video_path).limit(1)
    ).scalar_one_or_none()
    if remaining is not None:
        return False
    p = Path(video_path)
    if not p.exists() or not p.is_file():
        return False
    try:
        p.unlink()
        return True
    except OSError:
        failed_files.append(video_path)
        return False


def delete_content_item(
    db: Session, item_id: int, *, delete_video_file: bool = False
) -> ContentBulkActionResponse:
    row = db.get(ContentItem, item_id)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy mục Content.",
        )
    video_path = row.video_path
    db.delete(row)
    db.commit()

    deleted_files = 0
    failed_files: list[str] = []
    if delete_video_file and video_path:
        if _try_delete_unreferenced_video(db, video_path, failed_files):
            deleted_files = 1

    return ContentBulkActionResponse(
        affected_count=1,
        deleted_files_count=deleted_files,
        failed_files=failed_files,
    )


def bulk_update_status(
    db: Session, payload: ContentBulkStatusRequest
) -> ContentBulkActionResponse:
    rows = (
        db.execute(select(ContentItem).where(ContentItem.id.in_(payload.ids)))
        .scalars()
        .all()
    )
    now = _utcnow()
    for row in rows:
        row.status = payload.status
        row.updated_at = now
    db.commit()
    return ContentBulkActionResponse(affected_count=len(rows))


def bulk_delete_items(
    db: Session, payload: ContentBulkDeleteRequest
) -> ContentBulkActionResponse:
    rows = (
        db.execute(select(ContentItem).where(ContentItem.id.in_(payload.ids)))
        .scalars()
        .all()
    )
    video_paths = [r.video_path for r in rows if r.video_path]
    affected = len(rows)
    for row in rows:
        db.delete(row)
    db.commit()

    deleted_files = 0
    failed_files: list[str] = []
    if payload.delete_video_files:
        for vp in dict.fromkeys(video_paths):
            if _try_delete_unreferenced_video(db, vp, failed_files):
                deleted_files += 1

    return ContentBulkActionResponse(
        affected_count=affected,
        deleted_files_count=deleted_files,
        failed_files=failed_files,
    )

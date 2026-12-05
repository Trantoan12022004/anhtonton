from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote
from fastapi import HTTPException, status
from sqlalchemy import desc, or_, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.modules.content.models import ContentItem, ContentSource
from app.modules.content.schemas import (
    ContentBulkActionResponse,
    ContentBulkDeleteRequest,
    ContentBulkStatusRequest,
    ContentItemCreate,
    ContentItemOut,
    ContentItemUpdate,
    ContentListResponse,
    ContentListSummary,
    ContentSourceAttachResponse,
    ContentSourceAttachVideosRequest,
    ContentSourceCreate,
    ContentSourceListResponse,
    ContentSourceListSummary,
    ContentSourceOut,
    ContentSourceUpdate,
)
from app.modules.facebook.models import FbPage
from app.modules.media.video_utils import probe_video_metadata


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _probe_video_file(raw_path: str | None) -> dict:
    cleaned = (raw_path or "").strip()
    path = Path(cleaned) if cleaned else None
    video_exists = bool(path and path.exists() and path.is_file())

    info = {
        "exists": video_exists,
        "filename": path.name if path else "",
        "stem": path.stem if path else "",
        "extension": path.suffix.lstrip(".").lower() if path else "",
        "size_bytes": 0,
        "duration_seconds": None,
        "width": None,
        "height": None,
        "aspect_ratio": None,
        "fps": None,
        "codec": None,
        "modified_at": None,
        "thumbnail_url": None,
        "stream_url": None,
    }
    if video_exists and path is not None:
        try:
            stat = path.stat()
            info["size_bytes"] = stat.st_size
            info["modified_at"] = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc)
            version_tag = f"{stat.st_mtime_ns}_{stat.st_size}"
            encoded_path = quote(str(path.resolve()), safe="")
            info["thumbnail_url"] = f"/api/v1/media/videos/thumbnail?path={encoded_path}&v={version_tag}"
            info["stream_url"] = f"/api/v1/media/videos/stream?path={encoded_path}&v={version_tag}"
            meta = probe_video_metadata(path.resolve(), get_settings().ffprobe_path)
            info["duration_seconds"] = meta.duration_seconds
            info["width"] = meta.width
            info["height"] = meta.height
            info["aspect_ratio"] = meta.aspect_ratio
            info["fps"] = meta.fps
            info["codec"] = meta.codec
        except OSError:
            info["exists"] = False
    return info


def _load_page_name_map(db: Session, page_ids: set[int]) -> dict[int, str]:
    if not page_ids:
        return {}
    rows = db.execute(select(FbPage.id, FbPage.name).where(FbPage.id.in_(page_ids))).all()
    return {int(r.id): str(r.name) for r in rows}


def _load_source_sample_map(db: Session, source_ids: set[int]) -> dict[int, str | None]:
    if not source_ids:
        return {}
    rows = db.execute(
        select(ContentSource.id, ContentSource.sample_video_path).where(
            ContentSource.id.in_(source_ids)
        )
    ).all()
    return {int(r.id): r.sample_video_path for r in rows}


def _serialize_item(
    row: ContentItem,
    *,
    page_name_map: dict[int, str] | None = None,
    source_sample_map: dict[int, str | None] | None = None,
) -> ContentItemOut:
    info = _probe_video_file(row.video_path)
    resolved_original_path = row.original_video_path or (
        source_sample_map.get(row.source_id)
        if (source_sample_map is not None and row.source_id is not None)
        else None
    )
    orig_info = (
        _probe_video_file(resolved_original_path)
        if resolved_original_path
        else {
            "exists": False,
            "filename": "",
            "size_bytes": 0,
            "duration_seconds": None,
            "width": None,
            "height": None,
            "thumbnail_url": None,
            "stream_url": None,
        }
    )
    owner_name = (
        page_name_map.get(row.owner_page_id)
        if (page_name_map is not None and row.owner_page_id is not None)
        else None
    )
    return ContentItemOut(
        id=row.id,
        source_id=row.source_id,
        owner_page_id=row.owner_page_id,
        owner_page_name=owner_name,
        title=row.title or info["stem"] or info["filename"],
        video_path=row.video_path,
        original_video_path=resolved_original_path,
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
        posted_count=int(row.posted_count or 0),
        last_posted_at=row.last_posted_at,
        created_at=row.created_at,
        updated_at=row.updated_at,
        video_exists=info["exists"],
        video_filename=info["filename"],
        video_stem=info["stem"],
        video_extension=info["extension"],
        video_size_bytes=info["size_bytes"],
        video_duration_seconds=info["duration_seconds"],
        video_width=info["width"],
        video_height=info["height"],
        video_aspect_ratio=info["aspect_ratio"],
        video_fps=info["fps"],
        video_codec=info["codec"],
        video_modified_at=info["modified_at"],
        thumbnail_url=info["thumbnail_url"],
        stream_url=info["stream_url"],
        original_video_exists=orig_info["exists"],
        original_video_filename=orig_info["filename"],
        original_video_size_bytes=orig_info["size_bytes"],
        original_video_duration_seconds=orig_info["duration_seconds"],
        original_video_width=orig_info["width"],
        original_video_height=orig_info["height"],
        original_thumbnail_url=orig_info["thumbnail_url"],
        original_stream_url=orig_info["stream_url"],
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


def _normalize_optional_video_path(raw_path: str | None) -> str | None:
    if not raw_path or not raw_path.strip():
        return None
    return _normalize_video_path(raw_path)


def sync_source_status(db: Session, source_id: int | None) -> None:
    """Keep parent ContentSource status aligned with its child ContentItems."""
    if source_id is None:
        return
    src = db.get(ContentSource, source_id)
    if src is None or src.status == "archived":
        return
    child_statuses = list(
        db.execute(select(ContentItem.status).where(ContentItem.source_id == source_id))
        .scalars()
        .all()
    )
    if not child_statuses:
        if src.status != "used":
            src.status = "waiting_video"
    elif any(st == "ready" for st in child_statuses):
        src.status = "ready"
    elif all(st == "used" for st in child_statuses):
        src.status = "used"
    src.updated_at = _utcnow()


# --- Content Sources (Parent Story/Caption + Sample Reference Video + 0..N Videos) ---


def _serialize_source(
    db: Session,
    src: ContentSource,
    *,
    child_items: list[ContentItem] | None = None,
    page_name_map: dict[int, str] | None = None,
) -> ContentSourceOut:
    items_rows = (
        child_items
        if child_items is not None
        else list(
            db.execute(
                select(ContentItem)
                .where(ContentItem.source_id == src.id)
                .order_by(desc(ContentItem.created_at), desc(ContentItem.id))
            )
            .scalars()
            .all()
        )
    )
    if page_name_map is None:
        pids = {r.owner_page_id for r in items_rows if r.owner_page_id is not None}
        page_name_map = _load_page_name_map(db, pids)

    sample = _probe_video_file(src.sample_video_path)
    source_sample_map = {src.id: src.sample_video_path}
    serialized_items = [
        _serialize_item(r, page_name_map=page_name_map, source_sample_map=source_sample_map)
        for r in items_rows
    ]
    ready_v = sum(1 for r in items_rows if r.status == "ready")
    used_v = sum(1 for r in items_rows if r.status == "used")

    return ContentSourceOut(
        id=src.id,
        title=src.title or f"Nguồn #{src.id}",
        caption=src.caption or "",
        first_chapter_url=src.first_chapter_url or "",
        source_reels_url=src.source_reels_url,
        source_story_url=src.source_story_url,
        total_chapters=src.total_chapters,
        cover_image_url=src.cover_image_url,
        sample_video_path=src.sample_video_path,
        origin_mode=src.origin_mode,  # type: ignore[arg-type]
        status=src.status,  # type: ignore[arg-type]
        created_at=src.created_at,
        updated_at=src.updated_at,
        sample_video_exists=sample["exists"],
        sample_video_filename=sample["filename"],
        sample_video_size_bytes=sample["size_bytes"],
        sample_video_duration_seconds=sample["duration_seconds"],
        sample_video_width=sample["width"],
        sample_video_height=sample["height"],
        sample_thumbnail_url=sample["thumbnail_url"],
        sample_stream_url=sample["stream_url"],
        video_count=len(items_rows),
        ready_video_count=ready_v,
        used_video_count=used_v,
        items=serialized_items,
    )


def create_content_source_record(
    db: Session, payload: ContentSourceCreate, *, commit: bool = True
) -> ContentSource:
    sample_path = _normalize_optional_video_path(payload.sample_video_path)
    title = payload.title.strip() or (Path(sample_path).stem if sample_path else "Nguồn mới")
    row = ContentSource(
        title=title[:255],
        caption=payload.caption.strip() if payload.caption else "",
        first_chapter_url=payload.first_chapter_url.strip() if payload.first_chapter_url else "",
        source_reels_url=payload.source_reels_url.strip() if payload.source_reels_url else None,
        source_story_url=payload.source_story_url.strip() if payload.source_story_url else None,
        total_chapters=payload.total_chapters,
        cover_image_url=payload.cover_image_url.strip() if payload.cover_image_url else None,
        sample_video_path=sample_path,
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


def create_content_source(db: Session, payload: ContentSourceCreate) -> ContentSourceOut:
    row = create_content_source_record(db, payload, commit=True)
    return _serialize_source(db, row, child_items=[])


def list_content_sources(
    db: Session,
    *,
    status_filter: str | None = None,
    origin_mode: str | None = None,
    search: str | None = None,
    limit: int = 200,
    offset: int = 0,
) -> ContentSourceListResponse:
    all_statuses = list(db.execute(select(ContentSource.status)).scalars().all())
    summary = ContentSourceListSummary(
        total=len(all_statuses),
        waiting_video_count=sum(1 for s in all_statuses if s == "waiting_video"),
        ready_count=sum(1 for s in all_statuses if s == "ready"),
        used_count=sum(1 for s in all_statuses if s == "used"),
        archived_count=sum(1 for s in all_statuses if s == "archived"),
    )

    stmt = select(ContentSource)
    if status_filter and status_filter != "all":
        stmt = stmt.where(ContentSource.status == status_filter)
    if origin_mode and origin_mode != "all":
        stmt = stmt.where(ContentSource.origin_mode == origin_mode)
    if search and search.strip():
        needle = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(
                ContentSource.title.ilike(needle),
                ContentSource.caption.ilike(needle),
                ContentSource.first_chapter_url.ilike(needle),
                ContentSource.source_reels_url.ilike(needle),
            )
        )

    rows = (
        db.execute(
            stmt.order_by(desc(ContentSource.created_at), desc(ContentSource.id))
            .offset(max(0, offset))
            .limit(max(1, min(limit, 500)))
        )
        .scalars()
        .all()
    )

    source_ids = [r.id for r in rows]
    children_by_source: dict[int, list[ContentItem]] = {sid: [] for sid in source_ids}
    page_ids: set[int] = set()
    if source_ids:
        children = (
            db.execute(
                select(ContentItem)
                .where(ContentItem.source_id.in_(source_ids))
                .order_by(desc(ContentItem.created_at), desc(ContentItem.id))
            )
            .scalars()
            .all()
        )
        for ch in children:
            if ch.source_id is not None:
                children_by_source.setdefault(ch.source_id, []).append(ch)
            if ch.owner_page_id is not None:
                page_ids.add(ch.owner_page_id)

    page_name_map = _load_page_name_map(db, page_ids)
    return ContentSourceListResponse(
        summary=summary,
        sources=[
            _serialize_source(
                db,
                r,
                child_items=children_by_source.get(r.id, []),
                page_name_map=page_name_map,
            )
            for r in rows
        ],
    )


def update_content_source(
    db: Session, source_id: int, payload: ContentSourceUpdate
) -> ContentSourceOut:
    src = db.get(ContentSource, source_id)
    if src is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy Gói Nguồn Content.",
        )

    caption_changed = False
    link_changed = False
    title_changed = False

    if payload.title is not None:
        src.title = payload.title.strip()[:255]
        title_changed = True
    if payload.caption is not None:
        src.caption = payload.caption
        caption_changed = True
    if payload.first_chapter_url is not None:
        src.first_chapter_url = payload.first_chapter_url.strip()
        link_changed = True
    if payload.source_reels_url is not None:
        src.source_reels_url = payload.source_reels_url.strip() or None
    if payload.source_story_url is not None:
        src.source_story_url = payload.source_story_url.strip() or None
    if payload.total_chapters is not None:
        src.total_chapters = payload.total_chapters
    if payload.cover_image_url is not None:
        src.cover_image_url = payload.cover_image_url.strip() or None
    if payload.sample_video_path is not None:
        src.sample_video_path = _normalize_optional_video_path(payload.sample_video_path)
    if payload.status is not None:
        src.status = payload.status

    if payload.sync_children_caption and (caption_changed or link_changed or title_changed):
        children = (
            db.execute(select(ContentItem).where(ContentItem.source_id == src.id)).scalars().all()
        )
        for ch in children:
            if caption_changed:
                ch.caption = src.caption
            if link_changed:
                ch.first_chapter_url = src.first_chapter_url
            if title_changed and not ch.title:
                ch.title = src.title

    src.updated_at = _utcnow()
    db.commit()
    db.refresh(src)
    return _serialize_source(db, src)


def attach_videos_to_source(
    db: Session, source_id: int, payload: ContentSourceAttachVideosRequest
) -> ContentSourceAttachResponse:
    src = db.get(ContentSource, source_id)
    if src is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy Gói Nguồn Content.",
        )

    cleaned_paths = list(
        dict.fromkeys(_normalize_video_path(p) for p in payload.video_paths if p and p.strip())
    )
    if not cleaned_paths:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Vui lòng chọn ít nhất 1 file video hợp lệ.",
        )

    existing_paths = set(
        db.execute(select(ContentItem.video_path).where(ContentItem.source_id == src.id))
        .scalars()
        .all()
    )

    created_rows: list[ContentItem] = []
    batch_tag = f"src-{src.id}"
    for idx, vp in enumerate(cleaned_paths, start=1):
        if vp in existing_paths:
            continue
        stem = Path(vp).stem
        item_title = f"{src.title} · {stem}" if src.title and stem else (src.title or stem)
        row = ContentItem(
            source_id=src.id,
            title=item_title[:255],
            video_path=vp,
            original_video_path=src.sample_video_path,
            caption=src.caption or "",
            first_chapter_url=src.first_chapter_url or "",
            source_reels_url=src.source_reels_url,
            source_story_url=src.source_story_url,
            total_chapters=src.total_chapters,
            cover_image_url=src.cover_image_url,
            preset_name=payload.preset_name.strip()[:200] if payload.preset_name else None,
            batch_id=batch_tag,
            origin_mode=src.origin_mode,
            status="ready",
        )
        db.add(row)
        db.flush()
        created_rows.append(row)
        existing_paths.add(vp)

    sync_source_status(db, src.id)
    db.commit()
    db.refresh(src)

    serialized_source = _serialize_source(db, src)
    source_sample_map = {src.id: src.sample_video_path}
    created_out = [_serialize_item(r, source_sample_map=source_sample_map) for r in created_rows]
    msg = (
        f"Đã gắn {len(created_out)} video vào nguồn '{src.title}'."
        if created_out
        else f"Các video đã tồn tại sẵn trong nguồn '{src.title}'."
    )
    return ContentSourceAttachResponse(
        source=serialized_source,
        created_items=created_out,
        message=msg,
    )


def delete_content_source(
    db: Session,
    source_id: int,
    *,
    delete_children: bool = False,
    delete_sample_file: bool = False,
) -> ContentBulkActionResponse:
    src = db.get(ContentSource, source_id)
    if src is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy Gói Nguồn Content.",
        )

    sample_path = src.sample_video_path
    children = (
        db.execute(select(ContentItem).where(ContentItem.source_id == src.id)).scalars().all()
    )
    if delete_children:
        for ch in children:
            db.delete(ch)
    else:
        for ch in children:
            ch.source_id = None

    db.delete(src)
    db.commit()

    deleted_files = 0
    failed_files: list[str] = []
    if delete_sample_file and sample_path:
        if _try_delete_unreferenced_video(db, sample_path, failed_files):
            deleted_files += 1

    return ContentBulkActionResponse(
        affected_count=1 + (len(children) if delete_children else 0),
        deleted_files_count=deleted_files,
        failed_files=failed_files,
    )


# --- Content Items ---


def create_content_record(
    db: Session, payload: ContentItemCreate, *, commit: bool = True
) -> ContentItem:
    """Reusable helper for Option 1 Batch, Option 2 Auto Pipeline, Source attach, and Manual creation."""
    normalized_video_path = _normalize_video_path(payload.video_path)
    normalized_original_path = _normalize_optional_video_path(payload.original_video_path)
    title = payload.title.strip() or Path(normalized_video_path).stem

    row = ContentItem(
        source_id=payload.source_id,
        owner_page_id=payload.owner_page_id,
        title=title[:255],
        video_path=normalized_video_path,
        original_video_path=normalized_original_path,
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
    db.flush()
    if payload.source_id is not None:
        sync_source_status(db, payload.source_id)
    if commit:
        db.commit()
        db.refresh(row)
    return row


def create_content_item(db: Session, payload: ContentItemCreate) -> ContentItemOut:
    row = create_content_record(db, payload, commit=True)
    page_name_map = _load_page_name_map(db, {row.owner_page_id} if row.owner_page_id else set())
    source_sample_map = _load_source_sample_map(db, {row.source_id} if row.source_id else set())
    return _serialize_item(row, page_name_map=page_name_map, source_sample_map=source_sample_map)


def list_content_items(
    db: Session,
    *,
    status_filter: str | None = None,
    origin_mode: str | None = None,
    preset_name: str | None = None,
    batch_id: str | None = None,
    source_id: int | None = None,
    owner_page_id: int | None = None,
    unassigned_only: bool = False,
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
    type2_count = sum(1 for r in all_meta_rows if r.origin_mode == "type2_caption_only")
    manual_count = sum(1 for r in all_meta_rows if r.origin_mode == "manual")

    waiting_sources_count = len(
        db.execute(
            select(ContentSource.id).where(ContentSource.status == "waiting_video")
        )
        .scalars()
        .all()
    )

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
    if source_id is not None:
        stmt = stmt.where(ContentItem.source_id == source_id)
    if owner_page_id is not None:
        stmt = stmt.where(ContentItem.owner_page_id == owner_page_id)
    if unassigned_only:
        stmt = stmt.where(ContentItem.owner_page_id.is_(None))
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
    page_ids = {r.owner_page_id for r in rows if r.owner_page_id is not None}
    page_name_map = _load_page_name_map(db, page_ids)
    source_ids = {r.source_id for r in rows if r.source_id is not None}
    source_sample_map = _load_source_sample_map(db, source_ids)

    return ContentListResponse(
        summary=ContentListSummary(
            total=total,
            ready_count=ready_count,
            used_count=used_count,
            archived_count=archived_count,
            option1_count=option1_count,
            option2_count=option2_count,
            type2_count=type2_count,
            manual_count=manual_count,
            waiting_sources_count=waiting_sources_count,
        ),
        presets=presets,
        batches=batches,
        items=[
            _serialize_item(r, page_name_map=page_name_map, source_sample_map=source_sample_map)
            for r in rows
        ],
    )


def get_content_item(db: Session, item_id: int) -> ContentItemOut:
    row = db.get(ContentItem, item_id)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy mục Content.",
        )
    page_name_map = _load_page_name_map(db, {row.owner_page_id} if row.owner_page_id else set())
    source_sample_map = _load_source_sample_map(db, {row.source_id} if row.source_id else set())
    return _serialize_item(row, page_name_map=page_name_map, source_sample_map=source_sample_map)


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
    if payload.original_video_path is not None:
        row.original_video_path = _normalize_optional_video_path(payload.original_video_path)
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
    if row.source_id is not None:
        sync_source_status(db, row.source_id)
    db.commit()
    db.refresh(row)
    page_name_map = _load_page_name_map(db, {row.owner_page_id} if row.owner_page_id else set())
    source_sample_map = _load_source_sample_map(db, {row.source_id} if row.source_id else set())
    return _serialize_item(row, page_name_map=page_name_map, source_sample_map=source_sample_map)


def _try_delete_unreferenced_video(
    db: Session, video_path: str, failed_files: list[str]
) -> bool:
    remaining_item = db.execute(
        select(ContentItem.id)
        .where(
            or_(
                ContentItem.video_path == video_path,
                ContentItem.original_video_path == video_path,
            )
        )
        .limit(1)
    ).scalar_one_or_none()
    if remaining_item is not None:
        return False
    remaining_sample = db.execute(
        select(ContentSource.id).where(ContentSource.sample_video_path == video_path).limit(1)
    ).scalar_one_or_none()
    if remaining_sample is not None:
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
    source_id = row.source_id
    db.delete(row)
    db.flush()
    if source_id is not None:
        sync_source_status(db, source_id)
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
    source_ids: set[int] = set()
    for row in rows:
        row.status = payload.status
        row.updated_at = now
        if row.source_id is not None:
            source_ids.add(row.source_id)
    for sid in source_ids:
        sync_source_status(db, sid)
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
    source_ids = {r.source_id for r in rows if r.source_id is not None}
    affected = len(rows)
    for row in rows:
        db.delete(row)
    db.flush()
    for sid in source_ids:
        sync_source_status(db, sid)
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

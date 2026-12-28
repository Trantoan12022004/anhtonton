from datetime import datetime, timezone
import math
from pathlib import Path
from urllib.parse import quote
from fastapi import HTTPException, status
from sqlalchemy import asc, desc, func, or_, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.modules.autopost.models import AutoPostCampaign, AutoPostItem
from app.modules.content.exporter import (
    ExportContentRow,
    build_content_excel_workbook,
    export_content_bundle_to_directory,
    extract_clean_caption,
    status_to_vietnamese_label,
)
from app.modules.content.models import ContentItem, ContentProject, ContentSource
from app.modules.content.schemas import (
    ContentBulkActionResponse,
    ContentBulkAssignProjectRequest,
    ContentBulkDeleteMixedRequest,
    ContentBulkDeleteRequest,
    ContentBulkStatusRequest,
    ContentBundleExportRequest,
    ContentBundleExportResponse,
    ContentExportRequest,
    ContentItemCreate,
    ContentItemOut,
    ContentItemUpdate,
    ContentListResponse,
    ContentListSummary,
    ContentMoveOrderRequest,
    ContentProjectCreate,
    ContentProjectOut,
    ContentProjectUpdate,
    ContentReorderRequest,
    ContentSourceAttachResponse,
    ContentSourceAttachVideosRequest,
    ContentSourceCreate,
    ContentSourceListResponse,
    ContentSourceListSummary,
    ContentSourceOut,
    ContentSourceUpdate,
    UnifiedContentEntryOut,
    UnifiedContentListResponse,
    UnifiedContentSummary,
)
from app.modules.facebook.models import FbPage
from app.modules.media.video_utils import (
    evict_video_caches,
    get_cached_video_metadata,
    probe_video_metadata,
    schedule_background_probe,
)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _probe_video_file(
    raw_path: str | None,
    *,
    allow_subprocess: bool = False,
    probe_metadata: bool = True,
    missing_probe_paths: list[Path] | None = None,
) -> dict:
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
            resolved = path.resolve()
            stat = resolved.stat()
            info["size_bytes"] = stat.st_size
            info["modified_at"] = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc)
            version_tag = f"{stat.st_mtime_ns}_{stat.st_size}"
            encoded_path = quote(str(resolved), safe="")
            info["thumbnail_url"] = (
                f"/api/v1/media/videos/thumbnail?path={encoded_path}&v={version_tag}"
            )
            info["stream_url"] = f"/api/v1/media/videos/stream?path={encoded_path}&v={version_tag}"

            if probe_metadata:
                if allow_subprocess:
                    cfg = get_settings()
                    meta = probe_video_metadata(
                        resolved,
                        ffprobe_path=cfg.ffprobe_path,
                        ffmpeg_path=cfg.ffmpeg_path,
                    )
                else:
                    meta = get_cached_video_metadata(resolved)
                    if meta is None and missing_probe_paths is not None:
                        missing_probe_paths.append(resolved)
                if meta is not None:
                    info["duration_seconds"] = meta.duration_seconds
                    info["width"] = meta.width
                    info["height"] = meta.height
                    info["aspect_ratio"] = meta.aspect_ratio
                    info["fps"] = meta.fps
                    info["codec"] = meta.codec
        except OSError:
            info["exists"] = False
    return info


def _trigger_bg_probe(missing_paths: list[Path]) -> None:
    if not missing_paths:
        return
    cfg = get_settings()
    schedule_background_probe(
        missing_paths,
        ffprobe_path=cfg.ffprobe_path,
        ffmpeg_path=cfg.ffmpeg_path,
    )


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


def _load_project_map(db: Session, project_ids: set[int]) -> dict[int, tuple[str, str]]:
    if not project_ids:
        return {}
    rows = db.execute(
        select(ContentProject.id, ContentProject.name, ContentProject.color).where(
            ContentProject.id.in_(project_ids)
        )
    ).all()
    return {int(r.id): (str(r.name), str(r.color or "#6366F1")) for r in rows}


def _load_active_campaign_map(db: Session, item_ids: set[int]) -> dict[int, tuple[int, str]]:
    if not item_ids:
        return {}
    rows = db.execute(
        select(
            AutoPostItem.content_item_id,
            AutoPostCampaign.id,
            AutoPostCampaign.name,
        )
        .join(AutoPostCampaign, AutoPostItem.campaign_id == AutoPostCampaign.id)
        .where(
            AutoPostItem.content_item_id.in_(item_ids),
            AutoPostItem.status.in_(("pending", "uploading")),
            AutoPostCampaign.status.in_(("scheduled", "queued", "running", "paused")),
        )
        .order_by(AutoPostCampaign.id.asc())
    ).all()
    result: dict[int, tuple[int, str]] = {}
    for cid, camp_id, camp_name in rows:
        if cid is not None and int(cid) not in result:
            result[int(cid)] = (int(camp_id), str(camp_name))
    return result


def _next_sort_order(db: Session) -> int:
    max_item = db.execute(select(func.max(ContentItem.sort_order))).scalar_one_or_none() or 0
    max_src = db.execute(select(func.max(ContentSource.sort_order))).scalar_one_or_none() or 0
    return int(max(max_item, max_src)) + 1


def _ensure_project_exists(db: Session, project_id: int | None) -> int | None:
    if project_id is None:
        return None
    proj = db.get(ContentProject, project_id)
    if proj is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Không tìm thấy Dự án #{project_id}.",
        )
    return proj.id


def _apply_project_filter(stmt, model_cls, project_filter: str | None):
    if not project_filter or project_filter == "all":
        return stmt
    cleaned = str(project_filter).strip().lower()
    if cleaned in ("unassigned", "none", "null", "0"):
        return stmt.where(model_cls.project_id.is_(None))
    if cleaned.isdigit():
        return stmt.where(model_cls.project_id == int(cleaned))
    return stmt


def _apply_sort(stmt, model_cls, sort_by: str | None):
    mode = (sort_by or "order_asc").strip().lower()
    if mode == "newest":
        return stmt.order_by(desc(model_cls.created_at), desc(model_cls.id))
    if mode == "oldest":
        return stmt.order_by(asc(model_cls.created_at), asc(model_cls.id))
    if mode == "title_asc":
        return stmt.order_by(asc(func.lower(model_cls.title)), asc(model_cls.id))
    if mode == "title_desc":
        return stmt.order_by(desc(func.lower(model_cls.title)), desc(model_cls.id))
    return stmt.order_by(asc(model_cls.sort_order), asc(model_cls.created_at), asc(model_cls.id))


def _zero_video_source_subquery():
    return select(ContentItem.source_id).where(ContentItem.source_id.is_not(None)).distinct()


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
    elif any(st in ("ready", "queued") for st in child_statuses):
        src.status = "ready"
    elif all(st == "used" for st in child_statuses):
        src.status = "used"
    src.updated_at = _utcnow()


# --- Clean Delete Helpers ---


def _handle_autopost_items_on_delete(db: Session, item_ids: list[int]) -> int:
    """Block deletion if any item is actively uploading; mark pending campaign items as skipped."""
    if not item_ids:
        return 0
    active_rows = (
        db.execute(
            select(AutoPostItem)
            .join(AutoPostCampaign, AutoPostItem.campaign_id == AutoPostCampaign.id)
            .where(
                AutoPostItem.content_item_id.in_(item_ids),
                AutoPostItem.status.in_(("pending", "uploading")),
                AutoPostCampaign.status.in_(("scheduled", "queued", "running", "paused")),
            )
        )
        .scalars()
        .all()
    )
    uploading = [r for r in active_rows if r.status == "uploading"]
    if uploading:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Không thể xóa Content đang trong quá trình tải lên Facebook. Vui lòng đợi bài đăng hiện tại hoàn tất hoặc hủy chiến dịch trước.",
        )

    now = _utcnow()
    skipped_by_campaign: dict[int, int] = {}
    for row in active_rows:
        row.status = "skipped"
        row.error_message = "Content đã bị xóa khỏi Kho Content."
        row.content_item_id = None
        row.updated_at = now
        skipped_by_campaign[row.campaign_id] = skipped_by_campaign.get(row.campaign_id, 0) + 1

    if skipped_by_campaign:
        camps = (
            db.execute(
                select(AutoPostCampaign).where(
                    AutoPostCampaign.id.in_(list(skipped_by_campaign.keys()))
                )
            )
            .scalars()
            .all()
        )
        for camp in camps:
            camp.skipped_items = int(camp.skipped_items or 0) + skipped_by_campaign.get(camp.id, 0)
            camp.updated_at = now

    return len(active_rows)


def _try_delete_unreferenced_video(
    db: Session, video_path: str, failed_files: list[str]
) -> tuple[bool, bool]:
    """Delete video file + its cached thumbnail if no DB record still references it.

    Returns (deleted_video_file, deleted_thumbnail_file).
    """
    cleaned = (video_path or "").strip()
    if not cleaned:
        return False, False

    remaining_item = db.execute(
        select(ContentItem.id)
        .where(
            or_(
                ContentItem.video_path == cleaned,
                ContentItem.original_video_path == cleaned,
            )
        )
        .limit(1)
    ).scalar_one_or_none()
    if remaining_item is not None:
        return False, False

    remaining_sample = db.execute(
        select(ContentSource.id).where(ContentSource.sample_video_path == cleaned).limit(1)
    ).scalar_one_or_none()
    if remaining_sample is not None:
        return False, False

    active_ap = db.execute(
        select(AutoPostItem.id)
        .where(
            AutoPostItem.video_path == cleaned,
            AutoPostItem.status.in_(("pending", "uploading")),
        )
        .limit(1)
    ).scalar_one_or_none()
    if active_ap is not None:
        return False, False

    p = Path(cleaned)
    cfg = get_settings()
    deleted_thumb = evict_video_caches(p, cfg.resolved_thumbs_dir)

    if not p.exists() or not p.is_file():
        return False, deleted_thumb
    try:
        p.unlink()
        return True, deleted_thumb
    except OSError:
        failed_files.append(cleaned)
        return False, deleted_thumb


def _cleanup_media_paths(
    db: Session, paths: list[str], failed_files: list[str]
) -> tuple[int, int]:
    deleted_files = 0
    deleted_thumbs = 0
    for vp in dict.fromkeys(p for p in paths if p and p.strip()):
        dv, dt = _try_delete_unreferenced_video(db, vp, failed_files)
        if dv:
            deleted_files += 1
        if dt:
            deleted_thumbs += 1
    return deleted_files, deleted_thumbs


def _cleanup_empty_sources(
    db: Session,
    candidate_source_ids: set[int],
    *,
    cleanup_empty: bool,
) -> tuple[int, list[str]]:
    """Sync or delete parent ContentSources after child ContentItems were removed.

    Returns (deleted_sources_count, orphaned_sample_video_paths).
    """
    if not candidate_source_ids:
        return 0, []

    deleted_sources = 0
    sample_paths: list[str] = []
    for sid in candidate_source_ids:
        remaining_count = (
            db.execute(
                select(func.count(ContentItem.id)).where(ContentItem.source_id == sid)
            ).scalar_one()
            or 0
        )
        if remaining_count == 0 and cleanup_empty:
            src = db.get(ContentSource, sid)
            if src is not None:
                if src.sample_video_path:
                    sample_paths.append(src.sample_video_path)
                db.delete(src)
                deleted_sources += 1
        else:
            sync_source_status(db, sid)
    return deleted_sources, sample_paths


# --- Serialization ---


def _serialize_item(
    row: ContentItem,
    *,
    page_name_map: dict[int, str] | None = None,
    source_sample_map: dict[int, str | None] | None = None,
    project_map: dict[int, tuple[str, str]] | None = None,
    active_campaign_map: dict[int, tuple[int, str]] | None = None,
    allow_subprocess: bool = False,
    missing_probe_paths: list[Path] | None = None,
) -> ContentItemOut:
    info = _probe_video_file(
        row.video_path,
        allow_subprocess=allow_subprocess,
        probe_metadata=True,
        missing_probe_paths=missing_probe_paths,
    )
    resolved_original_path = row.original_video_path or (
        source_sample_map.get(row.source_id)
        if (source_sample_map is not None and row.source_id is not None)
        else None
    )
    orig_info = (
        _probe_video_file(
            resolved_original_path,
            allow_subprocess=allow_subprocess,
            probe_metadata=allow_subprocess,
        )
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
    proj_pair = (
        project_map.get(row.project_id)
        if (project_map is not None and row.project_id is not None)
        else None
    )
    active_camp = active_campaign_map.get(row.id) if active_campaign_map is not None else None
    return ContentItemOut(
        id=row.id,
        project_id=row.project_id,
        project_name=proj_pair[0] if proj_pair else None,
        project_color=proj_pair[1] if proj_pair else None,
        sort_order=int(row.sort_order or 0),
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
        active_campaign_id=active_camp[0] if active_camp else None,
        active_campaign_name=active_camp[1] if active_camp else None,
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


def _serialize_source(
    db: Session,
    src: ContentSource,
    *,
    child_items: list[ContentItem] | None = None,
    page_name_map: dict[int, str] | None = None,
    project_map: dict[int, tuple[str, str]] | None = None,
    allow_subprocess: bool = False,
    missing_probe_paths: list[Path] | None = None,
) -> ContentSourceOut:
    items_rows = (
        child_items
        if child_items is not None
        else list(
            db.execute(
                select(ContentItem)
                .where(ContentItem.source_id == src.id)
                .order_by(
                    asc(ContentItem.sort_order),
                    asc(ContentItem.created_at),
                    asc(ContentItem.id),
                )
            )
            .scalars()
            .all()
        )
    )
    if page_name_map is None:
        pids = {r.owner_page_id for r in items_rows if r.owner_page_id is not None}
        page_name_map = _load_page_name_map(db, pids)
    if project_map is None:
        proj_ids = {r.project_id for r in items_rows if r.project_id is not None}
        if src.project_id is not None:
            proj_ids.add(src.project_id)
        project_map = _load_project_map(db, proj_ids)

    sample = _probe_video_file(
        src.sample_video_path,
        allow_subprocess=allow_subprocess,
        probe_metadata=allow_subprocess,
        missing_probe_paths=missing_probe_paths,
    )
    source_sample_map = {src.id: src.sample_video_path}
    serialized_items = [
        _serialize_item(
            r,
            page_name_map=page_name_map,
            source_sample_map=source_sample_map,
            project_map=project_map,
            allow_subprocess=allow_subprocess,
            missing_probe_paths=missing_probe_paths,
        )
        for r in items_rows
    ]
    ready_v = sum(1 for r in items_rows if r.status == "ready")
    used_v = sum(1 for r in items_rows if r.status == "used")
    proj_pair = project_map.get(src.project_id) if src.project_id is not None else None

    return ContentSourceOut(
        id=src.id,
        project_id=src.project_id,
        project_name=proj_pair[0] if proj_pair else None,
        project_color=proj_pair[1] if proj_pair else None,
        sort_order=int(src.sort_order or 0),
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


# --- Content Projects ---


def list_content_projects(db: Session) -> list[ContentProjectOut]:
    projects = (
        db.execute(
            select(ContentProject).order_by(
                asc(ContentProject.status),
                desc(ContentProject.created_at),
                desc(ContentProject.id),
            )
        )
        .scalars()
        .all()
    )
    item_counts_rows = db.execute(
        select(ContentItem.project_id, func.count(ContentItem.id))
        .where(ContentItem.project_id.is_not(None))
        .group_by(ContentItem.project_id)
    ).all()
    item_counts = {int(pid): int(cnt) for pid, cnt in item_counts_rows if pid is not None}

    sources_with_items = _zero_video_source_subquery()
    waiting_rows = db.execute(
        select(ContentSource.project_id, func.count(ContentSource.id))
        .where(
            ContentSource.project_id.is_not(None),
            ContentSource.id.not_in(sources_with_items),
        )
        .group_by(ContentSource.project_id)
    ).all()
    waiting_counts = {int(pid): int(cnt) for pid, cnt in waiting_rows if pid is not None}

    out: list[ContentProjectOut] = []
    for p in projects:
        ic = item_counts.get(p.id, 0)
        wc = waiting_counts.get(p.id, 0)
        out.append(
            ContentProjectOut(
                id=p.id,
                name=p.name,
                description=p.description,
                color=p.color or "#6366F1",
                status=p.status if p.status in ("active", "archived") else "active",  # type: ignore[arg-type]
                item_count=ic,
                waiting_source_count=wc,
                total_count=ic + wc,
                created_at=p.created_at,
                updated_at=p.updated_at,
            )
        )
    return out


def create_content_project(db: Session, payload: ContentProjectCreate) -> ContentProjectOut:
    name = payload.name.strip()
    if not name:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Tên dự án không được để trống.",
        )
    proj = ContentProject(
        name=name[:160],
        description=(payload.description or "").strip() or None,
        color=(payload.color or "#6366F1").strip()[:24] or "#6366F1",
        status="active",
    )
    db.add(proj)
    db.commit()
    db.refresh(proj)
    return ContentProjectOut(
        id=proj.id,
        name=proj.name,
        description=proj.description,
        color=proj.color,
        status="active",
        item_count=0,
        waiting_source_count=0,
        total_count=0,
        created_at=proj.created_at,
        updated_at=proj.updated_at,
    )


def update_content_project(
    db: Session, project_id: int, payload: ContentProjectUpdate
) -> ContentProjectOut:
    proj = db.get(ContentProject, project_id)
    if proj is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy Dự án.",
        )
    if payload.name is not None:
        cleaned = payload.name.strip()
        if not cleaned:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Tên dự án không được để trống.",
            )
        proj.name = cleaned[:160]
    if payload.description is not None:
        proj.description = payload.description.strip() or None
    if payload.color is not None and payload.color.strip():
        proj.color = payload.color.strip()[:24]
    if payload.status is not None:
        proj.status = payload.status
    proj.updated_at = _utcnow()
    db.commit()
    db.refresh(proj)
    all_projs = list_content_projects(db)
    matched = next((x for x in all_projs if x.id == proj.id), None)
    assert matched is not None
    return matched


def delete_content_project(
    db: Session,
    project_id: int,
    *,
    delete_contents: bool = False,
    delete_video_files: bool = False,
) -> ContentBulkActionResponse:
    proj = db.get(ContentProject, project_id)
    if proj is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy Dự án.",
        )

    items = (
        db.execute(select(ContentItem).where(ContentItem.project_id == project_id)).scalars().all()
    )
    sources = (
        db.execute(select(ContentSource).where(ContentSource.project_id == project_id))
        .scalars()
        .all()
    )

    deleted_files = 0
    deleted_thumbs = 0
    deleted_sources = 0
    failed_files: list[str] = []
    affected = 1

    if delete_contents:
        _handle_autopost_items_on_delete(db, [it.id for it in items])
        media_paths = [it.video_path for it in items if it.video_path]
        media_paths.extend(it.original_video_path for it in items if it.original_video_path)
        media_paths.extend(s.sample_video_path for s in sources if s.sample_video_path)
        affected += len(items) + len(sources)
        deleted_sources = len(sources)
        for it in items:
            db.delete(it)
        for s in sources:
            db.delete(s)
        db.delete(proj)
        db.commit()
        if delete_video_files:
            deleted_files, deleted_thumbs = _cleanup_media_paths(db, media_paths, failed_files)
    else:
        for it in items:
            it.project_id = None
        for s in sources:
            s.project_id = None
        db.delete(proj)
        db.commit()

    return ContentBulkActionResponse(
        affected_count=affected,
        deleted_files_count=deleted_files,
        deleted_sources_count=deleted_sources,
        deleted_thumbs_count=deleted_thumbs,
        failed_files=failed_files,
    )


# --- Content Sources (Parent Story/Caption + Sample Reference Video + 0..N Videos) ---


def create_content_source_record(
    db: Session, payload: ContentSourceCreate, *, commit: bool = True
) -> ContentSource:
    sample_path = _normalize_optional_video_path(payload.sample_video_path)
    title = payload.title.strip() or (Path(sample_path).stem if sample_path else "Nguồn mới")
    valid_project_id = _ensure_project_exists(db, payload.project_id)
    sort_order = (
        int(payload.sort_order) if payload.sort_order is not None else _next_sort_order(db)
    )
    row = ContentSource(
        project_id=valid_project_id,
        sort_order=sort_order,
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
    return _serialize_source(db, row, child_items=[], allow_subprocess=True)


def list_content_sources(
    db: Session,
    *,
    status_filter: str | None = None,
    origin_mode: str | None = None,
    project_id: str | None = None,
    sort_by: str | None = "order_asc",
    search: str | None = None,
    limit: int = 200,
    offset: int = 0,
) -> ContentSourceListResponse:
    status_counts_rows = db.execute(
        select(ContentSource.status, func.count(ContentSource.id)).group_by(ContentSource.status)
    ).all()
    status_counts = {str(st): int(cnt) for st, cnt in status_counts_rows}
    summary = ContentSourceListSummary(
        total=sum(status_counts.values()),
        waiting_video_count=status_counts.get("waiting_video", 0),
        ready_count=status_counts.get("ready", 0),
        used_count=status_counts.get("used", 0),
        archived_count=status_counts.get("archived", 0),
    )

    stmt = select(ContentSource)
    if status_filter and status_filter != "all":
        stmt = stmt.where(ContentSource.status == status_filter)
    if origin_mode and origin_mode != "all":
        stmt = stmt.where(ContentSource.origin_mode == origin_mode)
    stmt = _apply_project_filter(stmt, ContentSource, project_id)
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

    total_filtered = int(
        db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one() or 0
    )

    safe_limit = max(1, min(limit, 1000))
    safe_offset = max(0, offset)
    stmt = _apply_sort(stmt, ContentSource, sort_by).offset(safe_offset).limit(safe_limit)
    rows = db.execute(stmt).scalars().all()

    source_ids = [r.id for r in rows]
    children_by_source: dict[int, list[ContentItem]] = {sid: [] for sid in source_ids}
    page_ids: set[int] = set()
    proj_ids: set[int] = {r.project_id for r in rows if r.project_id is not None}
    if source_ids:
        children = (
            db.execute(
                select(ContentItem)
                .where(ContentItem.source_id.in_(source_ids))
                .order_by(
                    asc(ContentItem.sort_order),
                    asc(ContentItem.created_at),
                    asc(ContentItem.id),
                )
            )
            .scalars()
            .all()
        )
        for ch in children:
            if ch.source_id is not None:
                children_by_source.setdefault(ch.source_id, []).append(ch)
            if ch.owner_page_id is not None:
                page_ids.add(ch.owner_page_id)
            if ch.project_id is not None:
                proj_ids.add(ch.project_id)

    page_name_map = _load_page_name_map(db, page_ids)
    project_map = _load_project_map(db, proj_ids)
    missing_probe_paths: list[Path] = []
    serialized_sources = [
        _serialize_source(
            db,
            r,
            child_items=children_by_source.get(r.id, []),
            page_name_map=page_name_map,
            project_map=project_map,
            allow_subprocess=False,
            missing_probe_paths=missing_probe_paths,
        )
        for r in rows
    ]
    _trigger_bg_probe(missing_probe_paths)

    return ContentSourceListResponse(
        summary=summary,
        total_filtered=total_filtered,
        limit=safe_limit,
        offset=safe_offset,
        has_more=(safe_offset + len(rows)) < total_filtered,
        sources=serialized_sources,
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

    if payload.clear_project:
        src.project_id = None
    elif payload.project_id is not None:
        src.project_id = _ensure_project_exists(db, payload.project_id)
    if payload.sort_order is not None:
        src.sort_order = int(payload.sort_order)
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
    return _serialize_source(db, src, allow_subprocess=False)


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
    next_ord = _next_sort_order(db)
    for vp in cleaned_paths:
        if vp in existing_paths:
            continue
        stem = Path(vp).stem
        item_title = f"{src.title} · {stem}" if src.title and stem else (src.title or stem)
        row = ContentItem(
            project_id=src.project_id,
            sort_order=next_ord,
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
        next_ord += 1

    sync_source_status(db, src.id)
    db.commit()
    db.refresh(src)

    missing_paths: list[Path] = []
    serialized_source = _serialize_source(
        db, src, allow_subprocess=False, missing_probe_paths=missing_paths
    )
    source_sample_map = {src.id: src.sample_video_path}
    created_out = [
        _serialize_item(
            r,
            source_sample_map=source_sample_map,
            allow_subprocess=False,
            missing_probe_paths=missing_paths,
        )
        for r in created_rows
    ]
    _trigger_bg_probe(missing_paths)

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
    delete_children_files: bool = False,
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
    media_paths: list[str] = []
    if delete_children:
        _handle_autopost_items_on_delete(db, [ch.id for ch in children])
        if delete_children_files or delete_sample_file:
            media_paths.extend(ch.video_path for ch in children if ch.video_path)
            media_paths.extend(
                ch.original_video_path for ch in children if ch.original_video_path
            )
        for ch in children:
            db.delete(ch)
    else:
        for ch in children:
            ch.source_id = None

    if delete_sample_file and sample_path:
        media_paths.append(sample_path)

    db.delete(src)
    db.commit()

    failed_files: list[str] = []
    deleted_files, deleted_thumbs = (
        _cleanup_media_paths(db, media_paths, failed_files) if media_paths else (0, 0)
    )

    return ContentBulkActionResponse(
        affected_count=1 + (len(children) if delete_children else 0),
        deleted_files_count=deleted_files,
        deleted_sources_count=1,
        deleted_thumbs_count=deleted_thumbs,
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
    valid_project_id = _ensure_project_exists(db, payload.project_id)
    sort_order = (
        int(payload.sort_order) if payload.sort_order is not None else _next_sort_order(db)
    )

    row = ContentItem(
        project_id=valid_project_id,
        sort_order=sort_order,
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
    project_map = _load_project_map(db, {row.project_id} if row.project_id else set())
    return _serialize_item(
        row,
        page_name_map=page_name_map,
        source_sample_map=source_sample_map,
        project_map=project_map,
        allow_subprocess=True,
    )


def _compute_items_summary_and_facets(
    db: Session, project_id: str | None
) -> tuple[ContentListSummary, list[str], list[str]]:
    status_stmt = _apply_project_filter(
        select(ContentItem.status, func.count(ContentItem.id)).group_by(ContentItem.status),
        ContentItem,
        project_id,
    )
    status_counts = {str(st): int(cnt) for st, cnt in db.execute(status_stmt).all()}

    origin_stmt = _apply_project_filter(
        select(ContentItem.origin_mode, func.count(ContentItem.id)).group_by(
            ContentItem.origin_mode
        ),
        ContentItem,
        project_id,
    )
    origin_counts = {str(og): int(cnt) for og, cnt in db.execute(origin_stmt).all()}

    sources_with_items = _zero_video_source_subquery()
    waiting_stmt = _apply_project_filter(
        select(func.count(ContentSource.id)).where(
            ContentSource.status == "waiting_video",
            ContentSource.id.not_in(sources_with_items),
        ),
        ContentSource,
        project_id,
    )
    waiting_sources_count = int(db.execute(waiting_stmt).scalar_one() or 0)

    presets_stmt = _apply_project_filter(
        select(ContentItem.preset_name)
        .where(ContentItem.preset_name.is_not(None), ContentItem.preset_name != "")
        .distinct()
        .order_by(asc(ContentItem.preset_name)),
        ContentItem,
        project_id,
    )
    presets = [str(p) for p in db.execute(presets_stmt).scalars().all() if p]

    batches_stmt = _apply_project_filter(
        select(ContentItem.batch_id)
        .where(ContentItem.batch_id.is_not(None), ContentItem.batch_id != "")
        .distinct()
        .order_by(desc(ContentItem.batch_id)),
        ContentItem,
        project_id,
    )
    batches = [str(b) for b in db.execute(batches_stmt).scalars().all() if b]

    summary = ContentListSummary(
        total=sum(status_counts.values()),
        ready_count=status_counts.get("ready", 0),
        queued_count=status_counts.get("queued", 0),
        used_count=status_counts.get("used", 0),
        archived_count=status_counts.get("archived", 0),
        option1_count=origin_counts.get("option1_batch", 0),
        option2_count=origin_counts.get("option2_auto", 0),
        type2_count=origin_counts.get("type2_caption_only", 0),
        manual_count=origin_counts.get("manual", 0),
        waiting_sources_count=waiting_sources_count,
    )
    return summary, presets, batches


def list_content_items(
    db: Session,
    *,
    status_filter: str | None = None,
    origin_mode: str | None = None,
    preset_name: str | None = None,
    batch_id: str | None = None,
    source_id: int | None = None,
    owner_page_id: int | None = None,
    project_id: str | None = None,
    sort_by: str | None = "order_asc",
    unassigned_only: bool = False,
    search: str | None = None,
    limit: int = 200,
    offset: int = 0,
) -> ContentListResponse:
    summary, presets, batches = _compute_items_summary_and_facets(db, project_id)

    stmt = select(ContentItem)
    if status_filter and status_filter != "all":
        parts = [p.strip() for p in status_filter.split(",") if p.strip()]
        if len(parts) > 1:
            stmt = stmt.where(ContentItem.status.in_(parts))
        elif len(parts) == 1:
            stmt = stmt.where(ContentItem.status == parts[0])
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
    stmt = _apply_project_filter(stmt, ContentItem, project_id)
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

    total_filtered = int(
        db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one() or 0
    )

    safe_limit = max(1, min(limit, 1000))
    safe_offset = max(0, offset)
    rows = (
        db.execute(_apply_sort(stmt, ContentItem, sort_by).offset(safe_offset).limit(safe_limit))
        .scalars()
        .all()
    )

    page_ids = {r.owner_page_id for r in rows if r.owner_page_id is not None}
    page_name_map = _load_page_name_map(db, page_ids)
    source_ids = {r.source_id for r in rows if r.source_id is not None}
    source_sample_map = _load_source_sample_map(db, source_ids)
    proj_ids = {r.project_id for r in rows if r.project_id is not None}
    project_map = _load_project_map(db, proj_ids)
    active_campaign_map = _load_active_campaign_map(db, {r.id for r in rows})

    missing_probe_paths: list[Path] = []
    serialized_items = [
        _serialize_item(
            r,
            page_name_map=page_name_map,
            source_sample_map=source_sample_map,
            project_map=project_map,
            active_campaign_map=active_campaign_map,
            allow_subprocess=False,
            missing_probe_paths=missing_probe_paths,
        )
        for r in rows
    ]
    _trigger_bg_probe(missing_probe_paths)

    return ContentListResponse(
        summary=summary,
        presets=presets,
        batches=batches,
        total_filtered=total_filtered,
        limit=safe_limit,
        offset=safe_offset,
        has_more=(safe_offset + len(rows)) < total_filtered,
        items=serialized_items,
    )


def list_content_unified(
    db: Session,
    *,
    status_filter: str | None = None,
    origin_mode: str | None = None,
    preset_name: str | None = None,
    batch_id: str | None = None,
    project_id: str | None = None,
    sort_by: str | None = "order_asc",
    search: str | None = None,
    page: int = 1,
    page_size: int = 48,
) -> UnifiedContentListResponse:
    """Single paginated feed combining ContentItems + zero-video waiting ContentSources."""
    item_summary, presets, batches = _compute_items_summary_and_facets(db, project_id)

    sources_with_items = _zero_video_source_subquery()
    zero_src_status_stmt = _apply_project_filter(
        select(ContentSource.status, func.count(ContentSource.id))
        .where(ContentSource.id.not_in(sources_with_items))
        .group_by(ContentSource.status),
        ContentSource,
        project_id,
    )
    zero_src_status_counts = {
        str(st): int(cnt) for st, cnt in db.execute(zero_src_status_stmt).all()
    }
    zero_src_total = sum(zero_src_status_counts.values())

    zero_src_origin_stmt = _apply_project_filter(
        select(ContentSource.origin_mode, func.count(ContentSource.id))
        .where(ContentSource.id.not_in(sources_with_items))
        .group_by(ContentSource.origin_mode),
        ContentSource,
        project_id,
    )
    zero_src_origin_counts = {
        str(og): int(cnt) for og, cnt in db.execute(zero_src_origin_stmt).all()
    }

    summary = UnifiedContentSummary(
        total=item_summary.total + zero_src_total,
        ready_count=item_summary.ready_count,
        queued_count=item_summary.queued_count,
        waiting_count=zero_src_status_counts.get("waiting_video", 0),
        used_count=item_summary.used_count + zero_src_status_counts.get("used", 0),
        archived_count=item_summary.archived_count + zero_src_status_counts.get("archived", 0),
        option1_count=item_summary.option1_count + zero_src_origin_counts.get("option1_batch", 0),
        option2_count=item_summary.option2_count + zero_src_origin_counts.get("option2_auto", 0),
        type2_count=item_summary.type2_count + zero_src_origin_counts.get("type2_caption_only", 0),
        manual_count=item_summary.manual_count + zero_src_origin_counts.get("manual", 0),
    )

    # Lightweight index scan (only sorting keys) for exact server-side pagination across both tables
    # Tuple: (kind, id, sort_order, created_at, title_lower)
    combined_keys: list[tuple[str, int, int, datetime, str]] = []

    if status_filter != "waiting_video":
        stmt_i = select(
            ContentItem.id,
            ContentItem.sort_order,
            ContentItem.created_at,
            ContentItem.title,
        )
        if status_filter and status_filter != "all":
            parts = [p.strip() for p in status_filter.split(",") if p.strip()]
            if len(parts) > 1:
                stmt_i = stmt_i.where(ContentItem.status.in_(parts))
            elif len(parts) == 1:
                stmt_i = stmt_i.where(ContentItem.status == parts[0])
        if origin_mode and origin_mode != "all":
            stmt_i = stmt_i.where(ContentItem.origin_mode == origin_mode)
        if preset_name and preset_name != "all":
            stmt_i = stmt_i.where(ContentItem.preset_name == preset_name)
        if batch_id and batch_id != "all":
            stmt_i = stmt_i.where(ContentItem.batch_id == batch_id)
        stmt_i = _apply_project_filter(stmt_i, ContentItem, project_id)
        if search and search.strip():
            needle = f"%{search.strip()}%"
            stmt_i = stmt_i.where(
                or_(
                    ContentItem.title.ilike(needle),
                    ContentItem.caption.ilike(needle),
                    ContentItem.first_chapter_url.ilike(needle),
                    ContentItem.preset_name.ilike(needle),
                    ContentItem.video_path.ilike(needle),
                    ContentItem.batch_id.ilike(needle),
                )
            )
        for row_id, s_ord, c_at, title in db.execute(stmt_i).all():
            combined_keys.append(
                ("item", int(row_id), int(s_ord or 0), c_at, (title or "").lower())
            )

    include_waiting_sources = (
        (not preset_name or preset_name == "all")
        and (not batch_id or batch_id == "all")
        and status_filter not in ("ready", "queued")
    )
    if include_waiting_sources:
        stmt_s = select(
            ContentSource.id,
            ContentSource.sort_order,
            ContentSource.created_at,
            ContentSource.title,
        ).where(ContentSource.id.not_in(sources_with_items))
        if status_filter and status_filter != "all":
            parts = [p.strip() for p in status_filter.split(",") if p.strip()]
            if len(parts) > 1:
                stmt_s = stmt_s.where(ContentSource.status.in_(parts))
            elif len(parts) == 1:
                stmt_s = stmt_s.where(ContentSource.status == parts[0])
        if origin_mode and origin_mode != "all":
            stmt_s = stmt_s.where(ContentSource.origin_mode == origin_mode)
        stmt_s = _apply_project_filter(stmt_s, ContentSource, project_id)
        if search and search.strip():
            needle = f"%{search.strip()}%"
            stmt_s = stmt_s.where(
                or_(
                    ContentSource.title.ilike(needle),
                    ContentSource.caption.ilike(needle),
                    ContentSource.first_chapter_url.ilike(needle),
                    ContentSource.source_reels_url.ilike(needle),
                )
            )
        for row_id, s_ord, c_at, title in db.execute(stmt_s).all():
            combined_keys.append(
                ("waiting_source", int(row_id), int(s_ord or 0), c_at, (title or "").lower())
            )

    mode = (sort_by or "order_asc").strip().lower()
    if mode == "newest":
        combined_keys.sort(key=lambda x: (x[3], x[1]), reverse=True)
    elif mode == "oldest":
        combined_keys.sort(key=lambda x: (x[3], x[1]))
    elif mode == "title_asc":
        combined_keys.sort(key=lambda x: (x[4], x[1]))
    elif mode == "title_desc":
        combined_keys.sort(key=lambda x: (x[4], x[1]), reverse=True)
    else:
        combined_keys.sort(key=lambda x: (x[2], x[3], x[1]))

    total_filtered = len(combined_keys)
    safe_page_size = max(1, min(page_size, 200))
    total_pages = max(1, math.ceil(total_filtered / safe_page_size)) if total_filtered > 0 else 1
    safe_page = max(1, min(page, total_pages))
    start_idx = (safe_page - 1) * safe_page_size
    page_slice = combined_keys[start_idx : start_idx + safe_page_size]

    page_item_ids = [k[1] for k in page_slice if k[0] == "item"]
    page_source_ids = [k[1] for k in page_slice if k[0] == "waiting_source"]

    items_by_id: dict[int, ContentItem] = {}
    if page_item_ids:
        for obj in (
            db.execute(select(ContentItem).where(ContentItem.id.in_(page_item_ids)))
            .scalars()
            .all()
        ):
            items_by_id[obj.id] = obj

    sources_by_id: dict[int, ContentSource] = {}
    if page_source_ids:
        for obj in (
            db.execute(select(ContentSource).where(ContentSource.id.in_(page_source_ids)))
            .scalars()
            .all()
        ):
            sources_by_id[obj.id] = obj

    page_ids = {r.owner_page_id for r in items_by_id.values() if r.owner_page_id is not None}
    page_name_map = _load_page_name_map(db, page_ids)
    item_source_ids = {r.source_id for r in items_by_id.values() if r.source_id is not None}
    source_sample_map = _load_source_sample_map(db, item_source_ids)
    proj_ids = {r.project_id for r in items_by_id.values() if r.project_id is not None} | {
        s.project_id for s in sources_by_id.values() if s.project_id is not None
    }
    project_map = _load_project_map(db, proj_ids)
    active_campaign_map = _load_active_campaign_map(db, set(items_by_id.keys()))

    missing_probe_paths: list[Path] = []
    entries: list[UnifiedContentEntryOut] = []
    for kind, row_id, s_ord, c_at, _tl in page_slice:
        if kind == "item":
            it = items_by_id.get(row_id)
            if it is None:
                continue
            entries.append(
                UnifiedContentEntryOut(
                    kind="item",
                    key=f"item-{it.id}",
                    sort_order=s_ord,
                    created_at=c_at,
                    item=_serialize_item(
                        it,
                        page_name_map=page_name_map,
                        source_sample_map=source_sample_map,
                        project_map=project_map,
                        active_campaign_map=active_campaign_map,
                        allow_subprocess=False,
                        missing_probe_paths=missing_probe_paths,
                    ),
                )
            )
        else:
            src = sources_by_id.get(row_id)
            if src is None:
                continue
            entries.append(
                UnifiedContentEntryOut(
                    kind="waiting_source",
                    key=f"source-{src.id}",
                    sort_order=s_ord,
                    created_at=c_at,
                    source=_serialize_source(
                        db,
                        src,
                        child_items=[],
                        page_name_map=page_name_map,
                        project_map=project_map,
                        allow_subprocess=False,
                        missing_probe_paths=missing_probe_paths,
                    ),
                )
            )

    _trigger_bg_probe(missing_probe_paths)

    return UnifiedContentListResponse(
        summary=summary,
        presets=presets,
        batches=batches,
        total_filtered=total_filtered,
        page=safe_page,
        page_size=safe_page_size,
        total_pages=total_pages,
        has_more=safe_page < total_pages,
        entries=entries,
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
    project_map = _load_project_map(db, {row.project_id} if row.project_id else set())
    active_campaign_map = _load_active_campaign_map(db, {row.id})
    return _serialize_item(
        row,
        page_name_map=page_name_map,
        source_sample_map=source_sample_map,
        project_map=project_map,
        active_campaign_map=active_campaign_map,
        allow_subprocess=True,
    )


def update_content_item(
    db: Session, item_id: int, payload: ContentItemUpdate
) -> ContentItemOut:
    row = db.get(ContentItem, item_id)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy mục Content.",
        )

    if payload.clear_project:
        row.project_id = None
    elif payload.project_id is not None:
        row.project_id = _ensure_project_exists(db, payload.project_id)
    if payload.sort_order is not None:
        row.sort_order = int(payload.sort_order)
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
    project_map = _load_project_map(db, {row.project_id} if row.project_id else set())
    return _serialize_item(
        row,
        page_name_map=page_name_map,
        source_sample_map=source_sample_map,
        project_map=project_map,
        allow_subprocess=False,
    )


def delete_content_item(
    db: Session,
    item_id: int,
    *,
    delete_video_file: bool = False,
    delete_original_file: bool = False,
    cleanup_empty_source: bool = False,
) -> ContentBulkActionResponse:
    row = db.get(ContentItem, item_id)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy mục Content.",
        )

    _handle_autopost_items_on_delete(db, [row.id])

    media_paths: list[str] = []
    if delete_video_file and row.video_path:
        media_paths.append(row.video_path)
    if delete_original_file and row.original_video_path:
        media_paths.append(row.original_video_path)

    source_id = row.source_id
    db.delete(row)
    db.flush()

    deleted_sources = 0
    if source_id is not None:
        deleted_sources, sample_paths = _cleanup_empty_sources(
            db, {source_id}, cleanup_empty=cleanup_empty_source
        )
        if delete_original_file:
            media_paths.extend(sample_paths)

    db.commit()

    failed_files: list[str] = []
    deleted_files, deleted_thumbs = (
        _cleanup_media_paths(db, media_paths, failed_files) if media_paths else (0, 0)
    )

    return ContentBulkActionResponse(
        affected_count=1,
        deleted_files_count=deleted_files,
        deleted_sources_count=deleted_sources,
        deleted_thumbs_count=deleted_thumbs,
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
    _handle_autopost_items_on_delete(db, [r.id for r in rows])

    media_paths: list[str] = []
    if payload.delete_video_files:
        media_paths.extend(r.video_path for r in rows if r.video_path)
    if payload.delete_original_files:
        media_paths.extend(r.original_video_path for r in rows if r.original_video_path)

    source_ids = {r.source_id for r in rows if r.source_id is not None}
    affected = len(rows)
    for row in rows:
        db.delete(row)
    db.flush()

    deleted_sources, sample_paths = _cleanup_empty_sources(
        db, source_ids, cleanup_empty=payload.cleanup_empty_sources
    )
    if payload.delete_original_files:
        media_paths.extend(sample_paths)

    db.commit()

    failed_files: list[str] = []
    deleted_files, deleted_thumbs = (
        _cleanup_media_paths(db, media_paths, failed_files) if media_paths else (0, 0)
    )

    return ContentBulkActionResponse(
        affected_count=affected,
        deleted_files_count=deleted_files,
        deleted_sources_count=deleted_sources,
        deleted_thumbs_count=deleted_thumbs,
        failed_files=failed_files,
    )


def bulk_delete_mixed(
    db: Session, payload: ContentBulkDeleteMixedRequest
) -> ContentBulkActionResponse:
    if not payload.item_ids and not payload.source_ids:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Vui lòng chọn ít nhất 1 mục Content để xóa.",
        )

    item_rows = (
        db.execute(select(ContentItem).where(ContentItem.id.in_(payload.item_ids))).scalars().all()
        if payload.item_ids
        else []
    )
    source_rows = (
        db.execute(select(ContentSource).where(ContentSource.id.in_(payload.source_ids)))
        .scalars()
        .all()
        if payload.source_ids
        else []
    )

    _handle_autopost_items_on_delete(db, [r.id for r in item_rows])

    media_paths: list[str] = []
    if payload.delete_video_files:
        media_paths.extend(r.video_path for r in item_rows if r.video_path)
        media_paths.extend(s.sample_video_path for s in source_rows if s.sample_video_path)
    if payload.delete_original_files:
        media_paths.extend(r.original_video_path for r in item_rows if r.original_video_path)
        media_paths.extend(s.sample_video_path for s in source_rows if s.sample_video_path)

    deleted_source_ids = {s.id for s in source_rows}
    parent_source_ids = {
        r.source_id
        for r in item_rows
        if r.source_id is not None and r.source_id not in deleted_source_ids
    }

    for r in item_rows:
        db.delete(r)
    for s in source_rows:
        surviving = (
            db.execute(select(ContentItem).where(ContentItem.source_id == s.id)).scalars().all()
        )
        for ch in surviving:
            ch.source_id = None
        db.delete(s)
    db.flush()

    cleaned_empty_sources, sample_paths = _cleanup_empty_sources(
        db, parent_source_ids, cleanup_empty=payload.cleanup_empty_sources
    )
    if payload.delete_original_files:
        media_paths.extend(sample_paths)

    db.commit()

    failed_files: list[str] = []
    deleted_files, deleted_thumbs = (
        _cleanup_media_paths(db, media_paths, failed_files) if media_paths else (0, 0)
    )

    return ContentBulkActionResponse(
        affected_count=len(item_rows) + len(source_rows),
        deleted_files_count=deleted_files,
        deleted_sources_count=len(source_rows) + cleaned_empty_sources,
        deleted_thumbs_count=deleted_thumbs,
        failed_files=failed_files,
    )


def bulk_assign_project(
    db: Session, payload: ContentBulkAssignProjectRequest
) -> ContentBulkActionResponse:
    if not payload.item_ids and not payload.source_ids:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Vui lòng chọn ít nhất 1 mục Content.",
        )
    valid_project_id = _ensure_project_exists(db, payload.project_id)
    now = _utcnow()
    affected = 0

    if payload.item_ids:
        items = (
            db.execute(select(ContentItem).where(ContentItem.id.in_(payload.item_ids)))
            .scalars()
            .all()
        )
        for it in items:
            it.project_id = valid_project_id
            it.updated_at = now
        affected += len(items)

    if payload.source_ids:
        sources = (
            db.execute(select(ContentSource).where(ContentSource.id.in_(payload.source_ids)))
            .scalars()
            .all()
        )
        for src in sources:
            src.project_id = valid_project_id
            src.updated_at = now
        affected += len(sources)

    db.commit()
    return ContentBulkActionResponse(affected_count=affected)


def reorder_content_entries(
    db: Session, payload: ContentReorderRequest
) -> ContentBulkActionResponse:
    item_ids = [e.id for e in payload.entries if e.kind == "item"]
    source_ids = [e.id for e in payload.entries if e.kind == "source"]

    items_by_id = (
        {
            r.id: r
            for r in db.execute(select(ContentItem).where(ContentItem.id.in_(item_ids)))
            .scalars()
            .all()
        }
        if item_ids
        else {}
    )
    sources_by_id = (
        {
            r.id: r
            for r in db.execute(select(ContentSource).where(ContentSource.id.in_(source_ids)))
            .scalars()
            .all()
        }
        if source_ids
        else {}
    )

    now = _utcnow()
    affected = 0
    for ord_idx, entry in enumerate(payload.entries, start=1):
        if entry.kind == "item":
            row = items_by_id.get(entry.id)
            if row is not None:
                row.sort_order = ord_idx
                row.updated_at = now
                affected += 1
        elif entry.kind == "source":
            row_s = sources_by_id.get(entry.id)
            if row_s is not None:
                row_s.sort_order = ord_idx
                row_s.updated_at = now
                affected += 1

    db.commit()
    return ContentBulkActionResponse(affected_count=affected)


def move_content_order(
    db: Session, payload: ContentMoveOrderRequest
) -> ContentBulkActionResponse:
    """Move a single item or waiting source up/down/top/bottom safely across paginated views."""
    sources_with_items = _zero_video_source_subquery()
    stmt_i = _apply_project_filter(
        select(ContentItem.id, ContentItem.sort_order, ContentItem.created_at),
        ContentItem,
        payload.project_id,
    )
    stmt_s = _apply_project_filter(
        select(ContentSource.id, ContentSource.sort_order, ContentSource.created_at).where(
            ContentSource.id.not_in(sources_with_items)
        ),
        ContentSource,
        payload.project_id,
    )

    combined: list[tuple[str, int, int, datetime]] = []
    for row_id, s_ord, c_at in db.execute(stmt_i).all():
        combined.append(("item", int(row_id), int(s_ord or 0), c_at))
    for row_id, s_ord, c_at in db.execute(stmt_s).all():
        combined.append(("source", int(row_id), int(s_ord or 0), c_at))

    combined.sort(key=lambda x: (x[2], x[3], x[1]))
    target_idx = next(
        (i for i, entry in enumerate(combined) if entry[0] == payload.kind and entry[1] == payload.id),
        -1,
    )
    if target_idx == -1:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy mục Content cần đổi vị trí.",
        )

    if payload.direction == "up":
        new_idx = max(0, target_idx - 1)
    elif payload.direction == "down":
        new_idx = min(len(combined) - 1, target_idx + 1)
    elif payload.direction == "top":
        new_idx = 0
    else:
        new_idx = len(combined) - 1

    if new_idx == target_idx:
        return ContentBulkActionResponse(affected_count=0)

    moved = combined.pop(target_idx)
    combined.insert(new_idx, moved)

    item_ids = [e[1] for e in combined if e[0] == "item"]
    source_ids = [e[1] for e in combined if e[0] == "source"]
    items_by_id = (
        {
            r.id: r
            for r in db.execute(select(ContentItem).where(ContentItem.id.in_(item_ids)))
            .scalars()
            .all()
        }
        if item_ids
        else {}
    )
    sources_by_id = (
        {
            r.id: r
            for r in db.execute(select(ContentSource).where(ContentSource.id.in_(source_ids)))
            .scalars()
            .all()
        }
        if source_ids
        else {}
    )

    now = _utcnow()
    affected = 0
    for ord_idx, (kind, row_id, old_ord, _c_at) in enumerate(combined, start=1):
        if old_ord == ord_idx:
            continue
        if kind == "item":
            obj = items_by_id.get(row_id)
            if obj is not None:
                obj.sort_order = ord_idx
                obj.updated_at = now
                affected += 1
        else:
            obj_s = sources_by_id.get(row_id)
            if obj_s is not None:
                obj_s.sort_order = ord_idx
                obj_s.updated_at = now
                affected += 1

    db.commit()
    return ContentBulkActionResponse(affected_count=affected)


# --- Excel & Folder Bundle Export ---


def _collect_export_rows(db: Session, payload: ContentExportRequest) -> list[ExportContentRow]:
    explicit_selection = payload.item_ids is not None or payload.source_ids is not None
    items: list[ContentItem] = []
    sources: list[ContentSource] = []

    if explicit_selection:
        if payload.item_ids:
            items = list(
                db.execute(select(ContentItem).where(ContentItem.id.in_(payload.item_ids)))
                .scalars()
                .all()
            )
        if payload.source_ids:
            sources = list(
                db.execute(select(ContentSource).where(ContentSource.id.in_(payload.source_ids)))
                .scalars()
                .all()
            )
    else:
        if payload.status != "waiting_video":
            stmt_i = select(ContentItem)
            if payload.status and payload.status != "all":
                stmt_i = stmt_i.where(ContentItem.status == payload.status)
            if payload.origin_mode and payload.origin_mode != "all":
                stmt_i = stmt_i.where(ContentItem.origin_mode == payload.origin_mode)
            if payload.preset_name and payload.preset_name != "all":
                stmt_i = stmt_i.where(ContentItem.preset_name == payload.preset_name)
            if payload.batch_id and payload.batch_id != "all":
                stmt_i = stmt_i.where(ContentItem.batch_id == payload.batch_id)
            stmt_i = _apply_project_filter(stmt_i, ContentItem, payload.project_id)
            if payload.search and payload.search.strip():
                needle = f"%{payload.search.strip()}%"
                stmt_i = stmt_i.where(
                    or_(
                        ContentItem.title.ilike(needle),
                        ContentItem.caption.ilike(needle),
                        ContentItem.first_chapter_url.ilike(needle),
                        ContentItem.preset_name.ilike(needle),
                        ContentItem.video_path.ilike(needle),
                        ContentItem.batch_id.ilike(needle),
                    )
                )
            items = list(
                db.execute(_apply_sort(stmt_i, ContentItem, payload.sort_by)).scalars().all()
            )

        if (
            payload.include_waiting_sources
            and (not payload.preset_name or payload.preset_name == "all")
            and (not payload.batch_id or payload.batch_id == "all")
            and payload.status not in ("ready", "queued")
        ):
            sources_with_items = _zero_video_source_subquery()
            stmt_s = select(ContentSource).where(ContentSource.id.not_in(sources_with_items))
            if payload.status and payload.status != "all":
                stmt_s = stmt_s.where(ContentSource.status == payload.status)
            if payload.origin_mode and payload.origin_mode != "all":
                stmt_s = stmt_s.where(ContentSource.origin_mode == payload.origin_mode)
            stmt_s = _apply_project_filter(stmt_s, ContentSource, payload.project_id)
            if payload.search and payload.search.strip():
                needle = f"%{payload.search.strip()}%"
                stmt_s = stmt_s.where(
                    or_(
                        ContentSource.title.ilike(needle),
                        ContentSource.caption.ilike(needle),
                        ContentSource.first_chapter_url.ilike(needle),
                        ContentSource.source_reels_url.ilike(needle),
                    )
                )
            sources = list(
                db.execute(_apply_sort(stmt_s, ContentSource, payload.sort_by)).scalars().all()
            )

    proj_ids = {r.project_id for r in items if r.project_id is not None} | {
        s.project_id for s in sources if s.project_id is not None
    }
    project_map = _load_project_map(db, proj_ids)

    combined: list[tuple[str, int, datetime, int, str, ContentItem | ContentSource]] = []
    for it in items:
        combined.append(
            ("item", int(it.sort_order or 0), it.created_at, it.id, (it.title or "").lower(), it)
        )
    for src in sources:
        combined.append(
            (
                "source",
                int(src.sort_order or 0),
                src.created_at,
                src.id,
                (src.title or "").lower(),
                src,
            )
        )

    mode = (payload.sort_by or "order_asc").strip().lower()
    if mode == "newest":
        combined.sort(key=lambda x: (x[2], x[3]), reverse=True)
    elif mode == "oldest":
        combined.sort(key=lambda x: (x[2], x[3]))
    elif mode == "title_asc":
        combined.sort(key=lambda x: (x[4], x[3]))
    elif mode == "title_desc":
        combined.sort(key=lambda x: (x[4], x[3]), reverse=True)
    else:
        combined.sort(key=lambda x: (x[1], x[2], x[3]))

    export_rows: list[ExportContentRow] = []
    for idx_num, (kind, _ord, _dt, _id, _tl, obj) in enumerate(combined, start=1):
        proj_name = project_map.get(obj.project_id, ("", ""))[0] if obj.project_id else ""
        if kind == "item":
            assert isinstance(obj, ContentItem)
            vp = (obj.video_path or "").strip()
            p = Path(vp) if vp else None
            export_rows.append(
                ExportContentRow(
                    index_number=idx_num,
                    video_path=vp,
                    video_filename=p.name if p else "",
                    video_stem=p.stem if p else "",
                    title=obj.title or (p.stem if p else ""),
                    clean_caption=extract_clean_caption(obj.caption, obj.first_chapter_url),
                    first_chapter_url=obj.first_chapter_url or "",
                    full_caption=obj.caption or "",
                    source_story_url=obj.source_story_url or "",
                    source_reels_url=obj.source_reels_url or "",
                    total_chapters=obj.total_chapters,
                    preset_name=obj.preset_name or "",
                    project_name=proj_name,
                    status_label=status_to_vietnamese_label(obj.status),
                )
            )
        else:
            assert isinstance(obj, ContentSource)
            export_rows.append(
                ExportContentRow(
                    index_number=idx_num,
                    video_path="",
                    video_filename="",
                    video_stem="",
                    title=obj.title or f"Nguồn #{obj.id}",
                    clean_caption=extract_clean_caption(obj.caption, obj.first_chapter_url),
                    first_chapter_url=obj.first_chapter_url or "",
                    full_caption=obj.caption or "",
                    source_story_url=obj.source_story_url or "",
                    source_reels_url=obj.source_reels_url or "",
                    total_chapters=obj.total_chapters,
                    preset_name="Chờ gắn video",
                    project_name=proj_name,
                    status_label=status_to_vietnamese_label(obj.status),
                )
            )

    return export_rows


def export_content_excel_bytes(db: Session, payload: ContentExportRequest) -> tuple[bytes, str]:
    rows = _collect_export_rows(db, payload)
    if not rows:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Không có mục Content nào phù hợp để xuất Excel.",
        )
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    fname = (payload.filename or "").strip() or f"content_export_{stamp}.xlsx"
    if not fname.lower().endswith(".xlsx"):
        fname = f"{fname}.xlsx"
    data = build_content_excel_workbook(rows, sheet_title="Kho Content")
    return data, fname


def export_content_bundle(
    db: Session, payload: ContentBundleExportRequest
) -> ContentBundleExportResponse:
    rows = _collect_export_rows(db, payload)
    if not rows:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Không có mục Content nào phù hợp để xuất trọn gói.",
        )
    target = Path(payload.target_dir.strip())
    if not str(target).strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Đường dẫn thư mục đích không hợp lệ.",
        )
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    excel_name = (payload.excel_filename or "").strip() or f"content_export_{stamp}.xlsx"
    try:
        res = export_content_bundle_to_directory(
            rows,
            target,
            prefix_sequence=payload.prefix_sequence,
            excel_filename=excel_name,
            sheet_title="Kho Content",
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

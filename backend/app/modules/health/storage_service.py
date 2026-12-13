import json
import logging
import os
from pathlib import Path
import shutil
import threading
import uuid
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import (
    get_active_custom_media_dir,
    get_settings,
    set_active_custom_media_dir,
)
from app.modules.autopost.models import AutoPostCampaign, AutoPostItem
from app.modules.content.models import ContentItem, ContentSource
from app.modules.health.schemas import (
    StorageLocationUpdateRequest,
    StorageLocationUpdateResponse,
)
from app.modules.media.models import (
    MediaDownloadItem,
    MediaDownloadJob,
    MediaFolderBookmark,
    MediaSettings,
)
from app.modules.stories.models import ScrapedStory, StoryChapter, StoryCmsConfig
from app.modules.studio.job_guard import get_active_studio_job
from app.modules.studio.models import (
    StudioAutoItem,
    StudioAutoJob,
    StudioBatchItem,
    StudioBatchJob,
    StudioColorFilter,
    StudioIconAsset,
    StudioOutroAsset,
    StudioPreset,
)
from app.modules.studio.service import ensure_studio_settings

logger = logging.getLogger(__name__)

_STORAGE_SWITCH_LOCK = threading.Lock()
_TRANSIENT_CACHE_DIR_NAMES = {".thumbs", ".previews"}
_MIN_FREE_SPACE_BUFFER_BYTES = 100 * 1024 * 1024  # 100 MB safety headroom


def _same_path(a: Path, b: Path) -> bool:
    return os.path.normcase(str(a.resolve())) == os.path.normcase(str(b.resolve()))


def _is_subpath(child: Path, parent: Path) -> bool:
    child_norm = os.path.normcase(str(child.resolve()))
    parent_norm = os.path.normcase(str(parent.resolve())).rstrip("\\/")
    if child_norm == parent_norm:
        return True
    return child_norm.startswith(parent_norm + os.sep)


def _rewrite_path_prefix(raw: str | None, old_root: Path, new_root: Path) -> tuple[str | None, bool]:
    if not raw or not isinstance(raw, str):
        return raw, False
    cleaned = raw.strip()
    if not cleaned:
        return raw, False
    try:
        cand = Path(cleaned)
        if not cand.is_absolute():
            return raw, False
        cand_norm = os.path.normcase(str(cand.resolve()))
        old_norm = os.path.normcase(str(old_root.resolve())).rstrip("\\/")
        if cand_norm == old_norm:
            return str(new_root.resolve()), True
        prefix = old_norm + os.sep
        if cand_norm.startswith(prefix):
            rel = str(cand.resolve())[len(str(old_root.resolve()).rstrip("\\/")) + 1 :]
            return str((new_root / rel).resolve()), True
    except OSError:
        return raw, False
    return raw, False


def _probe_directory_writable(target_dir: Path) -> None:
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Không thể tạo hoặc truy cập thư mục '{target_dir}': {exc}. "
                "Vui lòng kiểm tra lại ổ đĩa có đang kết nối và bạn có quyền ghi hay không."
            ),
        ) from exc

    probe = target_dir / f".autoreel_write_probe_{os.getpid()}_{uuid.uuid4().hex[:6]}.tmp"
    try:
        probe.write_bytes(b"ok")
        probe.unlink(missing_ok=True)
    except OSError as exc:
        try:
            probe.unlink(missing_ok=True)
        except OSError:
            pass
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Không có quyền ghi vào thư mục '{target_dir}': {exc}. "
                "Vui lòng chọn thư mục khác (tránh thư mục hệ thống như C:\\Windows hoặc C:\\Program Files)."
            ),
        ) from exc


def load_custom_media_dir_from_db(db: Session) -> Path | None:
    """Restore user's configured custom Content & Media directory on backend startup."""
    studio_row = ensure_studio_settings(db)
    raw = (studio_row.custom_media_dir or "").strip()
    if not raw:
        set_active_custom_media_dir(None)
        return None
    try:
        target = Path(raw)
        if not target.is_absolute():
            logger.warning("Ignoring non-absolute custom_media_dir in DB: %s", raw)
            set_active_custom_media_dir(None)
            return None
        resolved = set_active_custom_media_dir(target)
        logger.info("Loaded custom Content & Media storage directory: %s", resolved)
        return resolved
    except OSError as exc:
        logger.warning(
            "Configured custom_media_dir '%s' is unavailable (%s); falling back to default local media dir.",
            raw,
            exc,
        )
        set_active_custom_media_dir(None)
        return None


def _ensure_no_active_storage_writers(db: Session) -> None:
    active_studio = get_active_studio_job(db)
    if active_studio is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Không thể đổi thư mục lưu lúc này vì đang có {active_studio['label']} đang chạy. "
                "Vui lòng chờ hoàn tất, Tạm dừng hoặc Hủy tiến trình trước rồi thử lại."
            ),
        )

    active_dl = (
        db.execute(
            select(MediaDownloadJob.id).where(MediaDownloadJob.status.in_(("pending", "running")))
        )
        .scalars()
        .first()
    )
    if active_dl is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Đang có tiến trình tải video Reels chạy nền. Vui lòng chờ tải xong rồi đổi thư mục lưu.",
        )

    active_camp = (
        db.execute(
            select(AutoPostCampaign.name).where(AutoPostCampaign.status.in_(("queued", "running")))
        )
        .scalars()
        .first()
    )
    if active_camp is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Đang có chiến dịch Auto Post '{active_camp}' đang chạy. "
                "Vui lòng tạm dừng hoặc chờ chiến dịch chạy xong rồi đổi thư mục lưu."
            ),
        )

    active_story = (
        db.execute(
            select(ScrapedStory.title).where(
                ScrapedStory.status.in_(("extracting", "scraping", "translating", "publishing"))
            )
        )
        .scalars()
        .first()
    )
    if active_story is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Đang có tiến trình cào/đăng truyện chạy nền. Vui lòng chờ hoàn tất rồi đổi thư mục lưu.",
        )


def _collect_movable_files(old_dir: Path) -> list[tuple[Path, Path, int]]:
    """Return list of (src_file, relative_path, size_bytes) excluding transient caches."""
    if not old_dir.is_dir():
        return []
    old_resolved = old_dir.resolve()
    files: list[tuple[Path, Path, int]] = []
    stack: list[Path] = [old_resolved]
    while stack:
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                for entry in it:
                    try:
                        if entry.is_symlink():
                            continue
                        ep = Path(entry.path)
                        if entry.is_dir(follow_symlinks=False):
                            if entry.name in _TRANSIENT_CACHE_DIR_NAMES:
                                continue
                            stack.append(ep)
                        elif entry.is_file(follow_symlinks=False):
                            rel = ep.relative_to(old_resolved)
                            files.append((ep, rel, entry.stat(follow_symlinks=False).st_size))
                    except OSError:
                        continue
        except OSError:
            continue
    return files


def _copy_files_atomically(
    files: list[tuple[Path, Path, int]],
    new_dir: Path,
) -> tuple[list[Path], int, int]:
    """Copy all source files into new_dir using atomic temp files.

    Returns (copied_source_paths, moved_files_count, moved_bytes).
    """
    copied_sources: list[Path] = []
    moved_files = 0
    moved_bytes = 0

    for src, rel, size in files:
        dst = (new_dir / rel).resolve()
        dst.parent.mkdir(parents=True, exist_ok=True)
        # Skip copying if identical file already exists at target
        if dst.is_file():
            try:
                if dst.stat().st_size == size:
                    copied_sources.append(src)
                    moved_files += 1
                    moved_bytes += size
                    continue
            except OSError:
                pass
        tmp = dst.with_name(f".{dst.name}.moving_{uuid.uuid4().hex[:6]}.tmp")
        try:
            shutil.copy2(src, tmp)
            os.replace(tmp, dst)
            copied_sources.append(src)
            moved_files += 1
            moved_bytes += size
        except OSError as exc:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=(
                    f"Di chuyển file '{src.name}' sang '{new_dir}' thất bại ({exc}). "
                    "Dữ liệu gốc ở thư mục cũ vẫn được giữ nguyên vẹn."
                ),
            ) from exc

    return copied_sources, moved_files, moved_bytes


def _rewrite_json_paths(raw_json: str | None, keys: tuple[str, ...], old_root: Path, new_root: Path) -> tuple[str | None, bool]:
    if not raw_json or not raw_json.strip():
        return raw_json, False
    try:
        parsed = json.loads(raw_json)
    except Exception:
        return raw_json, False
    if not isinstance(parsed, list):
        return raw_json, False
    changed = False
    for entry in parsed:
        if not isinstance(entry, dict):
            continue
        for k in keys:
            val = entry.get(k)
            if isinstance(val, str) and val.strip():
                rewritten, did = _rewrite_path_prefix(val, old_root, new_root)
                if did and rewritten is not None:
                    entry[k] = rewritten
                    changed = True
    if not changed:
        return raw_json, False
    return json.dumps(parsed, ensure_ascii=False), True


def _rewrite_all_db_paths(db: Session, old_root: Path, new_root: Path) -> int:
    """Rewrite every filesystem path stored in SQLite that points under old_root -> new_root."""
    updated = 0

    def _update_row_attrs(rows, attrs: tuple[str, ...]) -> None:
        nonlocal updated
        for row in rows:
            row_changed = False
            for attr in attrs:
                cur_val = getattr(row, attr, None)
                new_val, did = _rewrite_path_prefix(cur_val, old_root, new_root)
                if did:
                    setattr(row, attr, new_val)
                    row_changed = True
            if row_changed:
                updated += 1

    _update_row_attrs(
        db.execute(select(ContentItem)).scalars().all(),
        ("video_path", "original_video_path"),
    )
    _update_row_attrs(
        db.execute(select(ContentSource)).scalars().all(),
        ("sample_video_path",),
    )
    _update_row_attrs(
        db.execute(select(AutoPostItem)).scalars().all(),
        ("video_path",),
    )
    _update_row_attrs(
        db.execute(select(StudioBatchJob)).scalars().all(),
        ("output_dir",),
    )
    _update_row_attrs(
        db.execute(select(StudioBatchItem)).scalars().all(),
        ("source_video_path", "output_video_path"),
    )
    _update_row_attrs(
        db.execute(select(StudioAutoJob)).scalars().all(),
        ("output_dir", "excel_export_path"),
    )

    for auto_item in db.execute(select(StudioAutoItem)).scalars().all():
        changed = False
        new_dl, did_dl = _rewrite_path_prefix(auto_item.downloaded_video_path, old_root, new_root)
        if did_dl:
            auto_item.downloaded_video_path = new_dl
            changed = True
        new_json, did_json = _rewrite_json_paths(
            auto_item.rendered_outputs_json,
            ("output_video_path", "video_path"),
            old_root,
            new_root,
        )
        if did_json and new_json is not None:
            auto_item.rendered_outputs_json = new_json
            changed = True
        if changed:
            updated += 1

    _update_row_attrs(
        db.execute(select(StudioColorFilter)).scalars().all(),
        ("lut_cube_path", "cover_local_path"),
    )
    _update_row_attrs(
        db.execute(select(StudioIconAsset)).scalars().all(),
        ("file_path",),
    )
    _update_row_attrs(
        db.execute(select(StudioOutroAsset)).scalars().all(),
        ("file_path",),
    )
    _update_row_attrs(
        db.execute(select(StudioPreset)).scalars().all(),
        ("preview_video_path",),
    )
    _update_row_attrs(
        db.execute(select(MediaSettings)).scalars().all(),
        ("reels_download_dir",),
    )
    _update_row_attrs(
        db.execute(select(MediaFolderBookmark)).scalars().all(),
        ("dir_path",),
    )
    _update_row_attrs(
        db.execute(select(MediaDownloadJob)).scalars().all(),
        ("output_dir",),
    )
    _update_row_attrs(
        db.execute(select(MediaDownloadItem)).scalars().all(),
        ("saved_path",),
    )
    _update_row_attrs(
        db.execute(select(StoryCmsConfig)).scalars().all(),
        ("story_output_dir",),
    )
    _update_row_attrs(
        db.execute(select(ScrapedStory)).scalars().all(),
        ("cover_local_path", "output_dir"),
    )

    for chapter in db.execute(select(StoryChapter)).scalars().all():
        new_json, did_json = _rewrite_json_paths(
            chapter.content_elements_json,
            ("local_path",),
            old_root,
            new_root,
        )
        if did_json and new_json is not None:
            chapter.content_elements_json = new_json
            updated += 1

    return updated


def _sync_default_subdirs_after_switch(db: Session, old_root: Path, new_root: Path) -> None:
    """Point default Reels download & Story output subdirs to the new media root."""
    new_reels_dir = (new_root / "reels_download").resolve()
    new_story_dir = (new_root / "story").resolve()
    new_studio_outputs = (new_root / "studio" / "outputs").resolve()
    new_reels_dir.mkdir(parents=True, exist_ok=True)
    new_story_dir.mkdir(parents=True, exist_ok=True)
    new_studio_outputs.mkdir(parents=True, exist_ok=True)

    media_row = db.execute(select(MediaSettings).where(MediaSettings.id == 1)).scalar_one_or_none()
    if media_row is not None:
        cur_reels = (media_row.reels_download_dir or "").strip()
        if not cur_reels or _is_subpath(Path(cur_reels), old_root):
            media_row.reels_download_dir = str(new_reels_dir)

        reels_bm = db.execute(
            select(MediaFolderBookmark).where(MediaFolderBookmark.slug == "reels_download")
        ).scalar_one_or_none()
        if reels_bm is not None:
            reels_bm.dir_path = media_row.reels_download_dir

    story_cfg = db.execute(select(StoryCmsConfig).where(StoryCmsConfig.id == 1)).scalar_one_or_none()
    if story_cfg is not None:
        cur_story = (story_cfg.story_output_dir or "").strip()
        if not cur_story or _is_subpath(Path(cur_story), old_root):
            story_cfg.story_output_dir = str(new_story_dir)


def _cleanup_moved_sources(copied_sources: list[Path], old_dir: Path) -> int:
    skipped_locked = 0
    for src in copied_sources:
        try:
            src.unlink(missing_ok=True)
        except OSError:
            skipped_locked += 1

    # Remove empty subdirectories inside old_dir (never remove old_dir itself)
    if old_dir.is_dir():
        subdirs = sorted(
            (p for p in old_dir.rglob("*") if p.is_dir() and p.name not in _TRANSIENT_CACHE_DIR_NAMES),
            key=lambda p: len(p.parts),
            reverse=True,
        )
        for sub in subdirs:
            try:
                sub.rmdir()
            except OSError:
                continue
    return skipped_locked


def update_storage_location(
    db: Session,
    payload: StorageLocationUpdateRequest,
) -> StorageLocationUpdateResponse:
    from app.modules.health.service import get_system_settings

    with _STORAGE_SWITCH_LOCK:
        _ensure_no_active_storage_writers(db)

        cfg = get_settings()
        default_dir = cfg.resolved_local_media_dir.resolve()
        old_dir = cfg.resolved_media_dir.resolve()

        if payload.reset_to_default:
            target_dir = default_dir
            is_default_target = True
        else:
            raw = (payload.target_dir or "").strip()
            if not raw:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Vui lòng chọn thư mục lưu Content hợp lệ.",
                )
            cand = Path(raw)
            if not cand.is_absolute():
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Đường dẫn thư mục lưu phải là đường dẫn đầy đủ (VD: D:\\AutoReel-Content).",
                )
            if cand.exists() and not cand.is_dir():
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Đường dẫn '{cand}' là một tệp tin, không phải thư mục.",
                )
            target_dir = cand.resolve()
            is_default_target = _same_path(target_dir, default_dir)

        studio_row = ensure_studio_settings(db)

        # No-op if already pointing at target_dir
        if _same_path(target_dir, old_dir):
            desired_db_val = None if is_default_target else str(target_dir)
            if studio_row.custom_media_dir != desired_db_val:
                studio_row.custom_media_dir = desired_db_val
                db.commit()
            set_active_custom_media_dir(None if is_default_target else target_dir)
            return StorageLocationUpdateResponse(
                previous_media_dir=str(old_dir),
                media_dir=str(target_dir),
                is_custom=not is_default_target,
                moved_files=0,
                moved_bytes=0,
                skipped_locked_files=0,
                updated_db_records=0,
                message=f"Hệ thống đang sử dụng sẵn thư mục lưu này: {target_dir}",
                settings=get_system_settings(db),
            )

        if payload.move_existing:
            if _is_subpath(target_dir, old_dir) or _is_subpath(old_dir, target_dir):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        "Không thể di chuyển dữ liệu vào thư mục con hoặc thư mục cha trực tiếp của thư mục hiện tại. "
                        "Vui lòng chọn một thư mục tách biệt (VD: D:\\AutoReel-Content)."
                    ),
                )

        _probe_directory_writable(target_dir)

        moved_files = 0
        moved_bytes = 0
        skipped_locked = 0
        updated_db_records = 0
        copied_sources: list[Path] = []

        if payload.move_existing:
            movable = _collect_movable_files(old_dir)
            total_needed = sum(size for _src, _rel, size in movable)
            if total_needed > 0:
                try:
                    usage = shutil.disk_usage(target_dir)
                    if usage.free < total_needed + _MIN_FREE_SPACE_BUFFER_BYTES:
                        need_gb = (total_needed + _MIN_FREE_SPACE_BUFFER_BYTES) / (1024**3)
                        free_gb = usage.free / (1024**3)
                        raise HTTPException(
                            status_code=status.HTTP_400_BAD_REQUEST,
                            detail=(
                                f"Ổ đĩa đích không đủ dung lượng trống để di chuyển dữ liệu cũ "
                                f"(cần khoảng {need_gb:.2f} GB, còn trống {free_gb:.2f} GB). "
                                "Vui lòng giải phóng thêm dung lượng hoặc bỏ tick 'Di chuyển dữ liệu cũ'."
                            ),
                        )
                except HTTPException:
                    raise
                except OSError:
                    pass

            if movable:
                copied_sources, moved_files, moved_bytes = _copy_files_atomically(movable, target_dir)

            updated_db_records = _rewrite_all_db_paths(db, old_dir, target_dir)

        _sync_default_subdirs_after_switch(db, old_dir, target_dir)
        studio_row.custom_media_dir = None if is_default_target else str(target_dir)
        db.commit()
        db.refresh(studio_row)

        # Activate immediately in runtime without needing app restart
        set_active_custom_media_dir(None if is_default_target else target_dir)

        if copied_sources:
            skipped_locked = _cleanup_moved_sources(copied_sources, old_dir)

        if payload.move_existing:
            mb = moved_bytes / (1024 * 1024)
            extra = (
                f" ({skipped_locked} tệp cũ đang mở nên chưa xóa bản sao gốc)"
                if skipped_locked > 0
                else ""
            )
            msg = (
                f"Đã đổi thư mục lưu sang '{target_dir}' và di chuyển {moved_files} tệp "
                f"({mb:.1f} MB), cập nhật {updated_db_records} bản ghi trong Kho Content{extra}."
            )
        else:
            msg = (
                f"Đã đổi thư mục lưu sang '{target_dir}'. "
                "Mọi Content, video tải về và video render mới sẽ được lưu tại đây (các Content cũ vẫn xem & đăng bình thường)."
            )

        return StorageLocationUpdateResponse(
            previous_media_dir=str(old_dir),
            media_dir=str(target_dir),
            is_custom=not is_default_target,
            moved_files=moved_files,
            moved_bytes=moved_bytes,
            skipped_locked_files=skipped_locked,
            updated_db_records=updated_db_records,
            message=msg,
            settings=get_system_settings(db),
        )

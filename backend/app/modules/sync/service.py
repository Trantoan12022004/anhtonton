from datetime import datetime
import json
import os
from pathlib import Path
import sqlite3
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings, set_active_sync_media_dir
from app.core.security import migrate_legacy_encrypted_secrets
from app.modules.media.models import MediaFolderBookmark, MediaSettings
from app.modules.stories.models import StoryCmsConfig
from app.modules.sync.models import SyncState, default_device_name, utcnow
from app.modules.sync.schemas import (
    DriveCandidateOut,
    SyncActionResultOut,
    SyncConfigUpdate,
    SyncCountsOut,
    SyncManifestOut,
    SyncStatusOut,
)
from app.modules.sync.serializer import (
    compute_local_counts,
    export_workspace_snapshot,
    import_workspace_snapshot,
)

WORKSPACE_DB_FILENAME = "workspace_db.json"
MANIFEST_FILENAME = "manifest.json"
MAX_BACKUPS_TO_KEEP = 5


def ensure_sync_state(db: Session) -> SyncState:
    row = db.execute(select(SyncState).where(SyncState.id == 1)).scalar_one_or_none()
    if row is None:
        row = SyncState(
            id=1,
            sync_dir=None,
            device_name=default_device_name(),
            auto_sync_enabled=True,
            last_synced_revision=0,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
    return row


def _read_manifest(sync_dir: Path) -> dict | None:
    man_path = sync_dir / MANIFEST_FILENAME
    if man_path.is_file():
        try:
            data = json.loads(man_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    snap_path = sync_dir / WORKSPACE_DB_FILENAME
    if snap_path.is_file():
        try:
            data = json.loads(snap_path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("manifest"), dict):
                return data["manifest"]
        except Exception:
            pass
    return None


def _atomic_write_json(target: Path, payload: dict) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, target)


def _list_backups() -> list[Path]:
    backups_dir = get_settings().resolved_backups_dir
    if not backups_dir.is_dir():
        return []
    return sorted(
        backups_dir.glob("pre-sync-*.db"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )


def _get_sqlite_file_path(db: Session) -> Path | None:
    try:
        bind = db.get_bind()
        raw_db = getattr(bind.url, "database", None)
        if not raw_db or raw_db == ":memory:":
            return None
        p = Path(raw_db).resolve()
        return p if p.is_file() else None
    except Exception:
        return None


def _create_pre_sync_backup(db: Session) -> Path | None:
    src_db = _get_sqlite_file_path(db)
    if src_db is None:
        return None
    backups_dir = get_settings().resolved_backups_dir
    backups_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    dst = (backups_dir / f"pre-sync-{stamp}.db").resolve()
    src_conn = sqlite3.connect(str(src_db))
    dst_conn = sqlite3.connect(str(dst))
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()

    # Prune old backups
    all_baks = _list_backups()
    for stale in all_baks[MAX_BACKUPS_TO_KEEP:]:
        try:
            stale.unlink(missing_ok=True)
        except OSError:
            pass
    return dst


def _align_default_media_folders(db: Session, sync_dir: Path | None) -> None:
    """Point default reels_download / story dirs directly into <sync_dir>/media when active."""
    if sync_dir is not None:
        media_root = set_active_sync_media_dir(sync_dir / "media")
    else:
        set_active_sync_media_dir(None)
        media_root = get_settings().resolved_media_dir

    if media_root is None:
        return

    reels_dir = (media_root / "reels_download").resolve()
    story_dir = (media_root / "story").resolve()
    reels_dir.mkdir(parents=True, exist_ok=True)
    story_dir.mkdir(parents=True, exist_ok=True)
    (media_root / "studio" / "filters").mkdir(parents=True, exist_ok=True)
    (media_root / "studio" / "icons").mkdir(parents=True, exist_ok=True)
    (media_root / "studio" / "outros").mkdir(parents=True, exist_ok=True)
    (media_root / "studio" / "outputs").mkdir(parents=True, exist_ok=True)

    changed = False
    m_cfg = db.execute(select(MediaSettings).where(MediaSettings.id == 1)).scalar_one_or_none()
    if m_cfg is not None and m_cfg.reels_download_dir != str(reels_dir):
        m_cfg.reels_download_dir = str(reels_dir)
        changed = True

    sys_folder = db.execute(
        select(MediaFolderBookmark).where(MediaFolderBookmark.slug == "reels_download")
    ).scalar_one_or_none()
    if sys_folder is not None and sys_folder.dir_path != str(reels_dir):
        sys_folder.dir_path = str(reels_dir)
        changed = True

    s_cfg = db.execute(select(StoryCmsConfig).where(StoryCmsConfig.id == 1)).scalar_one_or_none()
    if s_cfg is not None and s_cfg.story_output_dir != str(story_dir):
        s_cfg.story_output_dir = str(story_dir)
        changed = True

    if changed:
        db.commit()


def detect_google_drive_dirs() -> list[DriveCandidateOut]:
    candidates: list[Path] = []
    # Common Google Drive for Desktop mount points on Windows
    for letter in ("G", "H", "I", "J", "D", "E", "F"):
        for sub in ("My Drive", "Drive của tôi", "Drive cua toi"):
            p = Path(f"{letter}:\\{sub}")
            if p.is_dir():
                candidates.append(p)
    home = Path.home()
    for name in ("Google Drive", "My Drive", "Drive của tôi"):
        p = home / name
        if p.is_dir():
            candidates.append(p)

    seen: set[str] = set()
    results: list[DriveCandidateOut] = []
    for root in candidates:
        key = os.path.normcase(str(root.resolve()))
        if key in seen:
            continue
        seen.add(key)
        suggested = root / "AnhtontonData"
        has_data = (suggested / WORKSPACE_DB_FILENAME).is_file()
        results.append(
            DriveCandidateOut(
                drive_root=str(root.resolve()),
                suggested_sync_dir=str(suggested),
                already_has_data=has_data,
            )
        )
    return results


def get_sync_status(db: Session) -> SyncStatusOut:
    row = ensure_sync_state(db)
    settings = get_settings()
    local_counts = SyncCountsOut(**compute_local_counts(db))
    backups = _list_backups()

    configured = bool(row.sync_dir and row.sync_dir.strip())
    sync_path = Path(row.sync_dir.strip()) if configured else None
    sync_dir_exists = bool(sync_path and sync_path.is_dir())

    drive_manifest_raw = _read_manifest(sync_path) if sync_dir_exists and sync_path else None
    drive_manifest: SyncManifestOut | None = None
    drive_revision = 0
    if drive_manifest_raw is not None:
        drive_revision = int(drive_manifest_raw.get("revision") or 0)
        raw_counts = drive_manifest_raw.get("counts") or {}
        drive_manifest = SyncManifestOut(
            revision=drive_revision,
            updated_at=drive_manifest_raw.get("updated_at"),
            device_name=drive_manifest_raw.get("device_name"),
            counts=SyncCountsOut(**{k: int(v or 0) for k, v in raw_counts.items() if k in SyncCountsOut.model_fields}),
        )

    if not configured:
        state_str = "not_configured"
    elif not sync_dir_exists:
        state_str = "dir_missing"
    elif drive_revision == 0:
        state_str = "empty_drive"
    elif drive_revision > row.last_synced_revision:
        state_str = "drive_newer"
    elif row.last_synced_revision > drive_revision:
        state_str = "local_only"
    else:
        state_str = "in_sync"

    return SyncStatusOut(
        configured=configured,
        sync_dir=row.sync_dir,
        sync_dir_exists=sync_dir_exists,
        media_dir=str(settings.resolved_media_dir),
        device_name=row.device_name,
        auto_sync_enabled=row.auto_sync_enabled,
        local_revision=row.last_synced_revision,
        drive_revision=drive_revision,
        state=state_str,
        last_synced_at=row.last_synced_at,
        last_sync_direction=row.last_sync_direction,
        last_error=row.last_error,
        drive_manifest=drive_manifest,
        local_counts=local_counts,
        has_backup=len(backups) > 0,
        latest_backup_name=backups[0].name if backups else None,
    )


def save_workspace_to_drive(db: Session) -> SyncActionResultOut:
    row = ensure_sync_state(db)
    if not row.sync_dir or not row.sync_dir.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Chưa chọn thư mục đồng bộ Google Drive.",
        )
    sync_path = Path(row.sync_dir.strip()).resolve()
    try:
        sync_path.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Không thể truy cập thư mục đồng bộ '{sync_path}': {exc}",
        ) from exc

    migrate_legacy_encrypted_secrets(db)

    existing_manifest = _read_manifest(sync_path)
    drive_rev = int(existing_manifest.get("revision") or 0) if existing_manifest else 0
    next_rev = max(row.last_synced_revision, drive_rev) + 1

    try:
        snapshot, manifest, copied_ext = export_workspace_snapshot(
            db,
            sync_dir=sync_path,
            device_name=row.device_name,
            next_revision=next_rev,
        )
        _atomic_write_json(sync_path / WORKSPACE_DB_FILENAME, snapshot)
        _atomic_write_json(sync_path / MANIFEST_FILENAME, manifest)
    except Exception as exc:
        row.last_error = str(exc)
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Lưu đồng bộ thất bại: {exc}",
        ) from exc

    row.last_synced_revision = next_rev
    row.last_synced_at = utcnow()
    row.last_sync_direction = "save"
    row.last_error = None
    db.commit()

    ext_note = f" (đã copy {copied_ext} file media ngoài vào thư mục Drive)" if copied_ext > 0 else ""
    return SyncActionResultOut(
        action="saved",
        message=f"Đã lưu dữ liệu đồng bộ (Rev #{next_rev}) vào '{sync_path}'{ext_note}.",
        revision=next_rev,
        copied_external_files=copied_ext,
        status=get_sync_status(db),
    )


def load_workspace_from_drive(db: Session) -> SyncActionResultOut:
    row = ensure_sync_state(db)
    if not row.sync_dir or not row.sync_dir.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Chưa chọn thư mục đồng bộ Google Drive.",
        )
    sync_path = Path(row.sync_dir.strip()).resolve()
    snap_path = sync_path / WORKSPACE_DB_FILENAME
    if not snap_path.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Chưa tìm thấy file '{WORKSPACE_DB_FILENAME}' trong thư mục '{sync_path}'.",
        )

    backup_path = _create_pre_sync_backup(db)
    try:
        snapshot = json.loads(snap_path.read_text(encoding="utf-8"))
        manifest = import_workspace_snapshot(db, snapshot, sync_dir=sync_path)
    except Exception as exc:
        row.last_error = str(exc)
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Tải dữ liệu đồng bộ thất bại: {exc}",
        ) from exc

    loaded_rev = int(manifest.get("revision") or 1)
    row = ensure_sync_state(db)
    row.last_synced_revision = loaded_rev
    row.last_synced_at = utcnow()
    row.last_sync_direction = "load"
    row.last_error = None
    db.commit()

    _align_default_media_folders(db, sync_path)

    src_dev = manifest.get("device_name") or "máy khác"
    return SyncActionResultOut(
        action="loaded",
        message=f"Đã tải dữ liệu đồng bộ (Rev #{loaded_rev} từ {src_dev}) về máy thành công!",
        revision=loaded_rev,
        backup_path=str(backup_path) if backup_path else None,
        status=get_sync_status(db),
    )


def configure_sync(db: Session, payload: SyncConfigUpdate) -> SyncActionResultOut:
    row = ensure_sync_state(db)

    if payload.device_name is not None and payload.device_name.strip():
        row.device_name = payload.device_name.strip()[:120]
    if payload.auto_sync_enabled is not None:
        row.auto_sync_enabled = payload.auto_sync_enabled

    dir_changed = False
    if payload.clear_sync_dir:
        row.sync_dir = None
        row.last_synced_revision = 0
        row.last_error = None
        dir_changed = True
        db.commit()
        _align_default_media_folders(db, None)
        return SyncActionResultOut(
            action="noop",
            message="Đã ngắt kết nối thư mục đồng bộ (chuyển về lưu trữ cục bộ).",
            revision=0,
            status=get_sync_status(db),
        )

    if payload.sync_dir is not None and payload.sync_dir.strip():
        target = Path(payload.sync_dir.strip()).resolve()
        try:
            target.mkdir(parents=True, exist_ok=True)
            (target / "media").mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Không thể tạo/mở thư mục '{target}': {exc}",
            ) from exc
        if row.sync_dir != str(target):
            dir_changed = True
            row.sync_dir = str(target)
            row.last_synced_revision = 0
            row.last_error = None

    db.commit()
    db.refresh(row)

    active_path = Path(row.sync_dir) if row.sync_dir else None
    if active_path and active_path.is_dir():
        _align_default_media_folders(db, active_path)

        if dir_changed and payload.auto_load_if_exists:
            if (active_path / WORKSPACE_DB_FILENAME).is_file():
                return load_workspace_from_drive(db)
            # Brand new empty sync folder -> immediately save current data if any
            counts = compute_local_counts(db)
            if any(v > 0 for v in counts.values()):
                return save_workspace_to_drive(db)

    return SyncActionResultOut(
        action="noop",
        message="Đã cập nhật cài đặt thư mục đồng bộ.",
        revision=row.last_synced_revision,
        status=get_sync_status(db),
    )


def run_auto_sync(db: Session) -> SyncActionResultOut:
    row = ensure_sync_state(db)
    if not row.sync_dir or not row.sync_dir.strip():
        return SyncActionResultOut(
            action="noop",
            message="Chưa cấu hình thư mục đồng bộ.",
            revision=0,
            status=get_sync_status(db),
        )
    sync_path = Path(row.sync_dir.strip())
    if not sync_path.is_dir():
        return SyncActionResultOut(
            action="noop",
            message=f"Thư mục đồng bộ '{sync_path}' hiện chưa khả dụng (kiểm tra ổ Google Drive).",
            revision=row.last_synced_revision,
            status=get_sync_status(db),
        )

    _align_default_media_folders(db, sync_path)

    manifest = _read_manifest(sync_path)
    drive_rev = int(manifest.get("revision") or 0) if manifest else 0

    if drive_rev > row.last_synced_revision and (sync_path / WORKSPACE_DB_FILENAME).is_file():
        return load_workspace_from_drive(db)

    if drive_rev == 0:
        counts = compute_local_counts(db)
        if any(v > 0 for v in counts.values()):
            return save_workspace_to_drive(db)

    return SyncActionResultOut(
        action="noop",
        message="Dữ liệu trên máy đã khớp với bản mới nhất trong thư mục Google Drive.",
        revision=row.last_synced_revision,
        status=get_sync_status(db),
    )


def restore_latest_backup(db: Session) -> SyncActionResultOut:
    backups = _list_backups()
    if not backups:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy bản backup nào để hoàn tác.",
        )
    target_db = _get_sqlite_file_path(db)
    if target_db is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Không thể hoàn tác trên cơ sở dữ liệu in-memory.",
        )
    latest = backups[0]
    db.close()
    src_conn = sqlite3.connect(str(latest))
    dst_conn = sqlite3.connect(str(target_db))
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()

    return SyncActionResultOut(
        action="restored",
        message=f"Đã hoàn tác cơ sở dữ liệu từ bản backup '{latest.name}'.",
        revision=ensure_sync_state(db).last_synced_revision,
        backup_path=str(latest),
        status=get_sync_status(db),
    )


def bootstrap_sync_on_startup(db: Session) -> None:
    """Called once during FastAPI lifespan startup."""
    try:
        migrate_legacy_encrypted_secrets(db)
    except Exception:
        db.rollback()

    try:
        row = ensure_sync_state(db)
        if row.sync_dir and Path(row.sync_dir).is_dir():
            _align_default_media_folders(db, Path(row.sync_dir))
            if row.auto_sync_enabled:
                run_auto_sync(db)
    except Exception as exc:
        try:
            row = ensure_sync_state(db)
            row.last_error = f"Auto-sync startup error: {exc}"
            db.commit()
        except Exception:
            db.rollback()

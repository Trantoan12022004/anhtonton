from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.modules.sync import service
from app.modules.sync.schemas import (
    DriveCandidateOut,
    SyncActionResultOut,
    SyncConfigUpdate,
    SyncStatusOut,
)

router = APIRouter(prefix="/sync", tags=["Drive Folder Sync"])


@router.get("/detect-drive", response_model=list[DriveCandidateOut])
def get_detect_drive() -> list[DriveCandidateOut]:
    return service.detect_google_drive_dirs()


@router.get("/status", response_model=SyncStatusOut)
def get_sync_status(db: Session = Depends(get_db)) -> SyncStatusOut:
    return service.get_sync_status(db)


@router.patch("/config", response_model=SyncActionResultOut)
def patch_sync_config(
    payload: SyncConfigUpdate,
    db: Session = Depends(get_db),
) -> SyncActionResultOut:
    return service.configure_sync(db, payload)


@router.post("/save", response_model=SyncActionResultOut)
def post_sync_save(
    reason: str | None = Query(default=None),
    if_auto: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> SyncActionResultOut:
    _ = reason
    if if_auto:
        row = service.ensure_sync_state(db)
        if not row.sync_dir or not row.auto_sync_enabled:
            return SyncActionResultOut(
                action="noop",
                message="Bỏ qua tự lưu vì chưa cấu hình hoặc đã tắt tự đồng bộ.",
                revision=row.last_synced_revision,
                status=service.get_sync_status(db),
            )
    return service.save_workspace_to_drive(db)


@router.post("/load", response_model=SyncActionResultOut)
def post_sync_load(db: Session = Depends(get_db)) -> SyncActionResultOut:
    return service.load_workspace_from_drive(db)


@router.post("/auto-sync", response_model=SyncActionResultOut)
def post_auto_sync(db: Session = Depends(get_db)) -> SyncActionResultOut:
    return service.run_auto_sync(db)


@router.post("/restore-backup", response_model=SyncActionResultOut)
def post_restore_backup(db: Session = Depends(get_db)) -> SyncActionResultOut:
    return service.restore_latest_backup(db)

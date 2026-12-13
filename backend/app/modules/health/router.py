from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.modules.health.schemas import (
    ActiveJobsResponse,
    ClearCacheResponse,
    HealthResponse,
    StorageLocationUpdateRequest,
    StorageLocationUpdateResponse,
    SystemSettingsOut,
    SystemSettingsUpdate,
)
from app.modules.health.service import (
    clear_temp_cache,
    get_active_jobs_status,
    get_health_status,
    get_system_settings,
    update_system_settings,
)
from app.modules.health.storage_service import update_storage_location

router = APIRouter(prefix="/health", tags=["Health"])
system_router = APIRouter(prefix="/system", tags=["System Settings"])


@router.get("", response_model=HealthResponse)
def read_health(db: Session = Depends(get_db)) -> HealthResponse:
    return get_health_status(db)


@router.get("/active-jobs", response_model=ActiveJobsResponse)
def read_active_jobs(db: Session = Depends(get_db)) -> ActiveJobsResponse:
    return get_active_jobs_status(db)


@system_router.get("/settings", response_model=SystemSettingsOut)
def read_system_settings(db: Session = Depends(get_db)) -> SystemSettingsOut:
    return get_system_settings(db)


@system_router.patch("/settings", response_model=SystemSettingsOut)
def patch_system_settings(
    payload: SystemSettingsUpdate,
    db: Session = Depends(get_db),
) -> SystemSettingsOut:
    return update_system_settings(db, payload)


@system_router.post("/clear-cache", response_model=ClearCacheResponse)
def post_clear_cache() -> ClearCacheResponse:
    return clear_temp_cache()


@system_router.post("/storage-dir", response_model=StorageLocationUpdateResponse)
def post_storage_location(
    payload: StorageLocationUpdateRequest,
    db: Session = Depends(get_db),
) -> StorageLocationUpdateResponse:
    return update_storage_location(db, payload)

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.modules.content import service
from app.modules.content.schemas import (
    ContentBulkActionResponse,
    ContentBulkDeleteRequest,
    ContentBulkStatusRequest,
    ContentItemCreate,
    ContentItemOut,
    ContentItemUpdate,
    ContentListResponse,
)

router = APIRouter(prefix="/content", tags=["Content Warehouse"])


@router.get("", response_model=ContentListResponse)
def list_content(
    status_filter: str | None = Query(default=None, alias="status"),
    origin_mode: str | None = Query(default=None),
    preset_name: str | None = Query(default=None),
    batch_id: str | None = Query(default=None),
    search: str | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> ContentListResponse:
    return service.list_content_items(
        db,
        status_filter=status_filter,
        origin_mode=origin_mode,
        preset_name=preset_name,
        batch_id=batch_id,
        search=search,
        limit=limit,
        offset=offset,
    )


@router.get("/{item_id}", response_model=ContentItemOut)
def get_content(item_id: int, db: Session = Depends(get_db)) -> ContentItemOut:
    return service.get_content_item(db, item_id)


@router.post("", response_model=ContentItemOut, status_code=status.HTTP_201_CREATED)
def create_content(
    payload: ContentItemCreate, db: Session = Depends(get_db)
) -> ContentItemOut:
    return service.create_content_item(db, payload)


@router.patch("/{item_id}", response_model=ContentItemOut)
def update_content(
    item_id: int, payload: ContentItemUpdate, db: Session = Depends(get_db)
) -> ContentItemOut:
    return service.update_content_item(db, item_id, payload)


@router.delete("/{item_id}", response_model=ContentBulkActionResponse)
def delete_content(
    item_id: int,
    delete_video_file: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> ContentBulkActionResponse:
    return service.delete_content_item(db, item_id, delete_video_file=delete_video_file)


@router.post("/bulk-status", response_model=ContentBulkActionResponse)
def bulk_status(
    payload: ContentBulkStatusRequest, db: Session = Depends(get_db)
) -> ContentBulkActionResponse:
    return service.bulk_update_status(db, payload)


@router.post("/bulk-delete", response_model=ContentBulkActionResponse)
def bulk_delete(
    payload: ContentBulkDeleteRequest, db: Session = Depends(get_db)
) -> ContentBulkActionResponse:
    return service.bulk_delete_items(db, payload)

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
    ContentSourceAttachResponse,
    ContentSourceAttachVideosRequest,
    ContentSourceCreate,
    ContentSourceListResponse,
    ContentSourceOut,
    ContentSourceUpdate,
)

router = APIRouter(prefix="/content", tags=["Content Warehouse"])


# --- Content Sources (placed BEFORE /{item_id} to prevent route shadowing) ---


@router.get("/sources", response_model=ContentSourceListResponse)
def list_content_sources(
    status_filter: str | None = Query(default=None, alias="status"),
    origin_mode: str | None = Query(default=None),
    search: str | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> ContentSourceListResponse:
    return service.list_content_sources(
        db,
        status_filter=status_filter,
        origin_mode=origin_mode,
        search=search,
        limit=limit,
        offset=offset,
    )


@router.post("/sources", response_model=ContentSourceOut, status_code=status.HTTP_201_CREATED)
def create_content_source(
    payload: ContentSourceCreate, db: Session = Depends(get_db)
) -> ContentSourceOut:
    return service.create_content_source(db, payload)


@router.patch("/sources/{source_id}", response_model=ContentSourceOut)
def update_content_source(
    source_id: int, payload: ContentSourceUpdate, db: Session = Depends(get_db)
) -> ContentSourceOut:
    return service.update_content_source(db, source_id, payload)


@router.post("/sources/{source_id}/attach-videos", response_model=ContentSourceAttachResponse)
def attach_videos(
    source_id: int,
    payload: ContentSourceAttachVideosRequest,
    db: Session = Depends(get_db),
) -> ContentSourceAttachResponse:
    return service.attach_videos_to_source(db, source_id, payload)


@router.delete("/sources/{source_id}", response_model=ContentBulkActionResponse)
def delete_content_source(
    source_id: int,
    delete_children: bool = Query(default=False),
    delete_sample_file: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> ContentBulkActionResponse:
    return service.delete_content_source(
        db,
        source_id,
        delete_children=delete_children,
        delete_sample_file=delete_sample_file,
    )


# --- Content Items ---


@router.get("", response_model=ContentListResponse)
def list_content(
    status_filter: str | None = Query(default=None, alias="status"),
    origin_mode: str | None = Query(default=None),
    preset_name: str | None = Query(default=None),
    batch_id: str | None = Query(default=None),
    source_id: int | None = Query(default=None),
    owner_page_id: int | None = Query(default=None),
    unassigned_only: bool = Query(default=False),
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
        source_id=source_id,
        owner_page_id=owner_page_id,
        unassigned_only=unassigned_only,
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

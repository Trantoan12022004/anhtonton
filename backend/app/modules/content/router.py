from urllib.parse import quote
from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.modules.content import service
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
    ContentMoveOrderRequest,
    ContentProjectCreate,
    ContentProjectOut,
    ContentProjectUpdate,
    ContentReorderRequest,
    ContentSourceAttachResponse,
    ContentSourceAttachVideosRequest,
    ContentSourceCreate,
    ContentSourceListResponse,
    ContentSourceOut,
    ContentSourceUpdate,
    UnifiedContentListResponse,
)

router = APIRouter(prefix="/content", tags=["Content Warehouse"])


# --- Content Projects (placed BEFORE /{item_id} to prevent route shadowing) ---


@router.get("/projects", response_model=list[ContentProjectOut])
def list_content_projects(db: Session = Depends(get_db)) -> list[ContentProjectOut]:
    return service.list_content_projects(db)


@router.post("/projects", response_model=ContentProjectOut, status_code=status.HTTP_201_CREATED)
def create_content_project(
    payload: ContentProjectCreate, db: Session = Depends(get_db)
) -> ContentProjectOut:
    return service.create_content_project(db, payload)


@router.patch("/projects/{project_id}", response_model=ContentProjectOut)
def update_content_project(
    project_id: int, payload: ContentProjectUpdate, db: Session = Depends(get_db)
) -> ContentProjectOut:
    return service.update_content_project(db, project_id, payload)


@router.delete("/projects/{project_id}", response_model=ContentBulkActionResponse)
def delete_content_project(
    project_id: int,
    delete_contents: bool = Query(default=False),
    delete_video_files: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> ContentBulkActionResponse:
    return service.delete_content_project(
        db,
        project_id,
        delete_contents=delete_contents,
        delete_video_files=delete_video_files,
    )


# --- Unified Paginated Content Feed (Items + Zero-Video Waiting Sources) ---


@router.get("/unified", response_model=UnifiedContentListResponse)
def list_content_unified(
    status_filter: str | None = Query(default=None, alias="status"),
    origin_mode: str | None = Query(default=None),
    preset_name: str | None = Query(default=None),
    batch_id: str | None = Query(default=None),
    project_id: str | None = Query(default=None),
    sort_by: str | None = Query(default="order_asc"),
    search: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=48, ge=1, le=200),
    db: Session = Depends(get_db),
) -> UnifiedContentListResponse:
    return service.list_content_unified(
        db,
        status_filter=status_filter,
        origin_mode=origin_mode,
        preset_name=preset_name,
        batch_id=batch_id,
        project_id=project_id,
        sort_by=sort_by,
        search=search,
        page=page,
        page_size=page_size,
    )


# --- Content Sources (placed BEFORE /{item_id} to prevent route shadowing) ---


@router.get("/sources", response_model=ContentSourceListResponse)
def list_content_sources(
    status_filter: str | None = Query(default=None, alias="status"),
    origin_mode: str | None = Query(default=None),
    project_id: str | None = Query(default=None),
    sort_by: str | None = Query(default="order_asc"),
    search: str | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> ContentSourceListResponse:
    return service.list_content_sources(
        db,
        status_filter=status_filter,
        origin_mode=origin_mode,
        project_id=project_id,
        sort_by=sort_by,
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
    delete_children_files: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> ContentBulkActionResponse:
    return service.delete_content_source(
        db,
        source_id,
        delete_children=delete_children,
        delete_sample_file=delete_sample_file,
        delete_children_files=delete_children_files,
    )


# --- Ordering, Bulk Actions & Excel / Bundle Export ---


@router.post("/reorder", response_model=ContentBulkActionResponse)
def reorder_content(
    payload: ContentReorderRequest, db: Session = Depends(get_db)
) -> ContentBulkActionResponse:
    return service.reorder_content_entries(db, payload)


@router.post("/move-order", response_model=ContentBulkActionResponse)
def move_content_order(
    payload: ContentMoveOrderRequest, db: Session = Depends(get_db)
) -> ContentBulkActionResponse:
    return service.move_content_order(db, payload)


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


@router.post("/bulk-delete-mixed", response_model=ContentBulkActionResponse)
def bulk_delete_mixed(
    payload: ContentBulkDeleteMixedRequest, db: Session = Depends(get_db)
) -> ContentBulkActionResponse:
    return service.bulk_delete_mixed(db, payload)


@router.post("/bulk-assign-project", response_model=ContentBulkActionResponse)
def bulk_assign_project(
    payload: ContentBulkAssignProjectRequest, db: Session = Depends(get_db)
) -> ContentBulkActionResponse:
    return service.bulk_assign_project(db, payload)


@router.post("/export-excel")
def export_excel(
    payload: ContentExportRequest, db: Session = Depends(get_db)
) -> Response:
    data, filename = service.export_content_excel_bytes(db, payload)
    encoded = quote(filename)
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f"attachment; filename=\"{filename}\"; filename*=UTF-8''{encoded}",
        },
    )


@router.post("/export-bundle", response_model=ContentBundleExportResponse)
def export_bundle(
    payload: ContentBundleExportRequest, db: Session = Depends(get_db)
) -> ContentBundleExportResponse:
    return service.export_content_bundle(db, payload)


# --- Content Items ---


@router.get("", response_model=ContentListResponse)
def list_content(
    status_filter: str | None = Query(default=None, alias="status"),
    origin_mode: str | None = Query(default=None),
    preset_name: str | None = Query(default=None),
    batch_id: str | None = Query(default=None),
    source_id: int | None = Query(default=None),
    owner_page_id: int | None = Query(default=None),
    project_id: str | None = Query(default=None),
    sort_by: str | None = Query(default="order_asc"),
    unassigned_only: bool = Query(default=False),
    search: str | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=1000),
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
        project_id=project_id,
        sort_by=sort_by,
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
    delete_original_file: bool = Query(default=False),
    cleanup_empty_source: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> ContentBulkActionResponse:
    return service.delete_content_item(
        db,
        item_id,
        delete_video_file=delete_video_file,
        delete_original_file=delete_original_file,
        cleanup_empty_source=cleanup_empty_source,
    )

import asyncio
from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.modules.analytics import detach_service, page_refresh_service, post_delete_service, service
from app.modules.analytics.graph_analytics import MetaAnalyticsClient, get_analytics_client
from app.modules.analytics.scheduler import analytics_scheduler
from app.modules.analytics.schemas import (
    AnalyticsPageSummaryOut,
    AnalyticsPagesListResponse,
    AnalyticsSettingsOut,
    AnalyticsSettingsUpdate,
    BulkActionResponse,
    BulkAssignPageGroupRequest,
    BulkDeletePostsResponse,
    BulkDeleteReelsRequest,
    BulkPageLockRequest,
    BulkPageUnlockRequest,
    PageDetachExecuteRequest,
    PageDetachJobOut,
    PageDetachPreviewRequest,
    PageDetachPreviewResponse,
    PageDetailOut,
    PageGroupCreate,
    PageGroupOut,
    PageGroupUpdate,
    PageGrowthResponse,
    PageLockRequest,
    PageRefreshExecuteRequest,
    PageRefreshJobOut,
    PageRefreshPreviewRequest,
    PageRefreshPreviewResponse,
    PageVerifyUnlockResponse,
    SyncJobOut,
    SyncTriggerRequest,
    TopReelItemOut,
)
from app.modules.facebook.bm_client import MetaBmClient, get_bm_client
from app.modules.facebook.graph_client import MetaGraphClient, get_graph_client

router = APIRouter(prefix="/analytics", tags=["Fanpage Analytics"])

_background_tasks: set[asyncio.Task] = set()


# --- Page Groups ---


@router.get("/page-groups", response_model=list[PageGroupOut])
def get_page_groups(db: Session = Depends(get_db)) -> list[PageGroupOut]:
    return service.list_page_groups(db)


@router.post("/page-groups", response_model=PageGroupOut, status_code=status.HTTP_201_CREATED)
def post_page_group(payload: PageGroupCreate, db: Session = Depends(get_db)) -> PageGroupOut:
    return service.create_page_group(db, payload)


@router.patch("/page-groups/{group_id}", response_model=PageGroupOut)
def patch_page_group(
    group_id: int, payload: PageGroupUpdate, db: Session = Depends(get_db)
) -> PageGroupOut:
    return service.update_page_group(db, group_id, payload)


@router.delete("/page-groups/{group_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_page_group(group_id: int, db: Session = Depends(get_db)) -> Response:
    service.delete_page_group(db, group_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/pages/assign-group", response_model=BulkActionResponse)
def post_assign_pages_group(
    payload: BulkAssignPageGroupRequest, db: Session = Depends(get_db)
) -> BulkActionResponse:
    return service.assign_pages_group(db, payload.page_ids, payload.page_group_id)


# --- Pages & Status / Locks ---


@router.get("/pages", response_model=AnalyticsPagesListResponse)
def get_pages(
    page_group_id: int | None = Query(default=None),
    ungrouped_only: bool = Query(default=False),
    status_filter: str | None = Query(default=None),
    search: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> AnalyticsPagesListResponse:
    return service.list_analytics_pages(
        db,
        page_group_id=page_group_id,
        ungrouped_only=ungrouped_only,
        status_filter=status_filter,
        search=search,
    )


@router.post("/pages/bulk-lock", response_model=BulkActionResponse)
def post_bulk_lock_pages(
    payload: BulkPageLockRequest, db: Session = Depends(get_db)
) -> BulkActionResponse:
    return service.bulk_lock_pages(db, payload.page_ids, payload.duration_hours, payload.reason)


@router.post("/pages/bulk-unlock", response_model=BulkActionResponse)
def post_bulk_unlock_pages(
    payload: BulkPageUnlockRequest, db: Session = Depends(get_db)
) -> BulkActionResponse:
    return service.bulk_unlock_pages(db, payload.page_ids)


# --- Safe Detach Pages from Token ---


@router.post("/pages/detach/preview", response_model=PageDetachPreviewResponse)
def post_detach_pages_preview(
    payload: PageDetachPreviewRequest, db: Session = Depends(get_db)
) -> PageDetachPreviewResponse:
    return detach_service.build_detach_preview(db, payload.page_ids)


@router.post("/pages/detach", response_model=PageDetachJobOut, status_code=status.HTTP_202_ACCEPTED)
async def post_detach_pages(
    payload: PageDetachExecuteRequest,
    inline: bool = Query(default=False),
    db: Session = Depends(get_db),
    bm_client: MetaBmClient = Depends(get_bm_client),
) -> PageDetachJobOut:
    job, target_pairs = detach_service.create_detach_job(db, payload)
    job_id = job.id

    if inline:
        from sqlalchemy.orm import sessionmaker

        inline_factory = sessionmaker(bind=db.get_bind(), autoflush=False, autocommit=False)
        await detach_service.run_detach_job_by_id(
            job_id,
            target_pairs,
            bm_client,
            mode=payload.mode,
            pace_preset=payload.pace_preset,
            purge_orphan_pages=payload.purge_orphan_pages,
            reason=payload.reason,
            session_factory=inline_factory,
            skip_delays=True,
        )
        db.expire_all()
        return detach_service.get_detach_job(db, job_id)

    task = asyncio.create_task(
        detach_service.run_detach_job_by_id(
            job_id,
            target_pairs,
            bm_client,
            mode=payload.mode,
            pace_preset=payload.pace_preset,
            purge_orphan_pages=payload.purge_orphan_pages,
            reason=payload.reason,
        )
    )
    detach_service.register_detach_task(job_id, task)
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)
    return detach_service.get_detach_job(db, job_id)


@router.get("/pages/detach/jobs/latest", response_model=PageDetachJobOut | None)
def get_latest_detach_job(db: Session = Depends(get_db)) -> PageDetachJobOut | None:
    return detach_service.get_latest_detach_job(db)


@router.get("/pages/detach/jobs/{job_id}", response_model=PageDetachJobOut)
def get_detach_job(job_id: int, db: Session = Depends(get_db)) -> PageDetachJobOut:
    return detach_service.get_detach_job(db, job_id)


@router.post("/pages/detach/jobs/{job_id}/cancel", response_model=PageDetachJobOut)
def post_cancel_detach_job(job_id: int, db: Session = Depends(get_db)) -> PageDetachJobOut:
    return detach_service.cancel_detach_job(db, job_id)


# --- Safe Bulk Page Refresh (Delete All Reels + Reset State) ---


@router.post("/pages/refresh/preview", response_model=PageRefreshPreviewResponse)
def post_refresh_pages_preview(
    payload: PageRefreshPreviewRequest, db: Session = Depends(get_db)
) -> PageRefreshPreviewResponse:
    return page_refresh_service.build_refresh_preview(db, payload.page_ids)


@router.post("/pages/refresh", response_model=PageRefreshJobOut, status_code=status.HTTP_202_ACCEPTED)
async def post_refresh_pages(
    payload: PageRefreshExecuteRequest,
    inline: bool = Query(default=False),
    db: Session = Depends(get_db),
    graph_client: MetaGraphClient = Depends(get_graph_client),
) -> PageRefreshJobOut:
    job, target_page_ids = page_refresh_service.create_refresh_job(db, payload)
    job_id = job.id

    if inline:
        from sqlalchemy.orm import sessionmaker

        inline_factory = sessionmaker(bind=db.get_bind(), autoflush=False, autocommit=False)
        await page_refresh_service.run_refresh_job_by_id(
            job_id,
            target_page_ids,
            graph_client,
            session_factory=inline_factory,
            skip_delays=True,
        )
        db.expire_all()
        return page_refresh_service.get_refresh_job(db, job_id)

    task = asyncio.create_task(
        page_refresh_service.run_refresh_job_by_id(job_id, target_page_ids, graph_client)
    )
    page_refresh_service.register_refresh_task(job_id, task)
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)
    return page_refresh_service.get_refresh_job(db, job_id)


@router.get("/pages/refresh/jobs/latest", response_model=PageRefreshJobOut | None)
def get_latest_refresh_job(db: Session = Depends(get_db)) -> PageRefreshJobOut | None:
    return page_refresh_service.get_latest_refresh_job(db)


@router.get("/pages/refresh/jobs/{job_id}", response_model=PageRefreshJobOut)
def get_refresh_job(job_id: int, db: Session = Depends(get_db)) -> PageRefreshJobOut:
    return page_refresh_service.get_refresh_job(db, job_id)


@router.post("/pages/refresh/jobs/{job_id}/cancel", response_model=PageRefreshJobOut)
def post_cancel_refresh_job(job_id: int, db: Session = Depends(get_db)) -> PageRefreshJobOut:
    return page_refresh_service.cancel_refresh_job(db, job_id)


@router.get("/pages/{page_id}", response_model=PageDetailOut)
def get_page_detail(page_id: int, db: Session = Depends(get_db)) -> PageDetailOut:
    return service.get_page_detail(db, page_id)


@router.get("/pages/{page_id}/growth", response_model=PageGrowthResponse)
def get_page_growth(
    page_id: int,
    reel_ids: str | None = Query(default=None, description="Comma-separated reel IDs"),
    mode: str = Query(default="cumulative", pattern="^(cumulative|delta)$"),
    range: str = Query(default="7d", pattern="^(24h|7d|30d|all)$"),
    db: Session = Depends(get_db),
) -> PageGrowthResponse:
    parsed_ids: list[int] | None = None
    if reel_ids:
        parsed_ids = [int(x) for x in reel_ids.split(",") if x.strip().isdigit()]
    return service.get_page_growth(db, page_id, reel_ids=parsed_ids, mode=mode, time_range=range)


@router.post("/pages/{page_id}/lock", response_model=AnalyticsPageSummaryOut)
def post_lock_page(
    page_id: int, payload: PageLockRequest, db: Session = Depends(get_db)
) -> AnalyticsPageSummaryOut:
    return service.lock_page_manual(db, page_id, payload)


@router.post("/pages/{page_id}/unlock", response_model=AnalyticsPageSummaryOut)
def post_unlock_page(page_id: int, db: Session = Depends(get_db)) -> AnalyticsPageSummaryOut:
    return service.unlock_page(db, page_id)


@router.post("/pages/{page_id}/verify-unlock", response_model=PageVerifyUnlockResponse)
async def post_verify_unlock_page(
    page_id: int,
    db: Session = Depends(get_db),
    graph_client: MetaGraphClient = Depends(get_graph_client),
) -> PageVerifyUnlockResponse:
    return await service.verify_and_unlock_page(db, page_id, graph_client)


# --- Top Reels ---


@router.get("/top-reels", response_model=list[TopReelItemOut])
def get_top_reels(
    page_group_id: int | None = Query(default=None),
    period: str = Query(default="all", pattern="^(24h|7d|30d|all)$"),
    sort_by: str = Query(default="views", pattern="^(views|delta_24h|engagement|watch_time)$"),
    viral_only: bool = Query(default=False),
    limit: int = Query(default=30, ge=1, le=100),
    db: Session = Depends(get_db),
) -> list[TopReelItemOut]:
    return service.list_top_reels(
        db,
        page_group_id=page_group_id,
        period=period,
        sort_by=sort_by,
        viral_only=viral_only,
        limit=limit,
    )


@router.post("/reels/bulk-delete", response_model=BulkDeletePostsResponse)
async def post_bulk_delete_reels(
    payload: BulkDeleteReelsRequest,
    inline: bool = Query(default=False),
    db: Session = Depends(get_db),
    graph_client: MetaGraphClient = Depends(get_graph_client),
) -> BulkDeletePostsResponse:
    return await post_delete_service.bulk_delete_analytics_reels(
        db,
        payload.reel_ids,
        graph_client,
        remove_local_if_missing_on_fb=payload.remove_local_if_missing_on_fb,
        skip_delays=inline,
    )


# --- Auto-Sync Settings & Background Refresh ---


@router.get("/settings", response_model=AnalyticsSettingsOut)
def get_settings(db: Session = Depends(get_db)) -> AnalyticsSettingsOut:
    return service.get_settings_out(db, next_run_at=analytics_scheduler.get_next_run_time())


@router.patch("/settings", response_model=AnalyticsSettingsOut)
def patch_settings(
    payload: AnalyticsSettingsUpdate, db: Session = Depends(get_db)
) -> AnalyticsSettingsOut:
    updated = service.update_settings(db, payload)
    analytics_scheduler.apply_settings(updated.auto_sync_enabled, updated.sync_interval_minutes)
    return service.get_settings_out(db, next_run_at=analytics_scheduler.get_next_run_time())


@router.post("/sync", response_model=SyncJobOut, status_code=status.HTTP_202_ACCEPTED)
async def post_sync(
    payload: SyncTriggerRequest,
    inline: bool = Query(default=False),
    db: Session = Depends(get_db),
    analytics_client: MetaAnalyticsClient = Depends(get_analytics_client),
) -> SyncJobOut:
    job, target_ids = service.create_sync_job(
        db,
        trigger_type="manual",
        page_ids=payload.page_ids,
        page_group_id=payload.page_group_id,
        sync_mode=payload.sync_mode,
    )
    job_id = job.id
    session_factory = db.get_bind()

    if inline:
        from sqlalchemy.orm import sessionmaker

        inline_factory = sessionmaker(bind=session_factory, autoflush=False, autocommit=False)
        await service.run_sync_job_by_id(
            job_id, target_ids, analytics_client, session_factory=inline_factory, skip_delays=True
        )
        db.expire_all()
        return service.get_sync_job(db, job_id)

    task = asyncio.create_task(
        service.run_sync_job_by_id(job_id, target_ids, analytics_client)
    )
    service.register_sync_task(job_id, task)
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)
    return service.get_sync_job(db, job_id)


@router.get("/sync/jobs/latest", response_model=SyncJobOut | None)
def get_latest_sync_job(db: Session = Depends(get_db)) -> SyncJobOut | None:
    return service.get_latest_sync_job(db)


@router.get("/sync/jobs/{job_id}", response_model=SyncJobOut)
def get_sync_job(job_id: int, db: Session = Depends(get_db)) -> SyncJobOut:
    return service.get_sync_job(db, job_id)


@router.post("/sync/jobs/{job_id}/cancel", response_model=SyncJobOut)
def post_cancel_sync_job(job_id: int, db: Session = Depends(get_db)) -> SyncJobOut:
    return service.cancel_sync_job(db, job_id)

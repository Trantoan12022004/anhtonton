import asyncio
from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.modules.facebook import assign_service, bm_service, service
from app.modules.facebook.bm_client import MetaBmClient, get_bm_client
from app.modules.facebook.graph_client import MetaGraphClient, get_graph_client
from app.modules.facebook.schemas import (
    AssignableCatalogResponse,
    BmAppOut,
    BmAppSecretSaveRequest,
    BmAutoProvisionTokenRequest,
    BmAutoProvisionTokenResponse,
    BmConnectionCreate,
    BmConnectionOut,
    BmConnectionUpdate,
    BmPageExcludeRequest,
    BmPageOut,
    BmPagesBulkExcludeRequest,
    BmSyncResponse,
    BmSystemUserOut,
    GroupSyncResponse,
    PageAssignExecuteRequest,
    PageAssignJobOut,
    PageAssignPreviewRequest,
    PageAssignPreviewResponse,
    PageMasterOut,
    PagesOverviewResponse,
    PageTokenPriorityUpdateRequest,
    TokenBatchVerifyRequest,
    TokenBatchVerifyResponse,
    TokenCreate,
    TokenDailyUsageResetResponse,
    TokenErrorLogClearResponse,
    TokenErrorLogListResponse,
    TokenGroupCreate,
    TokenGroupOut,
    TokenGroupUpdate,
    TokenLockRequest,
    TokenOut,
    TokenPageLinkOut,
    TokenPageToggleRequest,
    TokenPromotePrimaryResponse,
    TokenSyncResponse,
    TokenUnlockRequest,
    TokenUnlockResponse,
    TokenUpdate,
    TokenVerifyRequest,
    TokenVerifyResponse,
)

router = APIRouter(prefix="/facebook", tags=["Facebook Pages & Tokens"])
_background_tasks: set[asyncio.Task] = set()


# --- Groups ---


@router.get("/groups", response_model=list[TokenGroupOut])
def get_groups(db: Session = Depends(get_db)) -> list[TokenGroupOut]:
    return service.list_groups(db)


@router.post("/groups", response_model=TokenGroupOut, status_code=status.HTTP_201_CREATED)
def post_group(payload: TokenGroupCreate, db: Session = Depends(get_db)) -> TokenGroupOut:
    return service.create_group(db, payload)


@router.patch("/groups/{group_id}", response_model=TokenGroupOut)
def patch_group(
    group_id: int, payload: TokenGroupUpdate, db: Session = Depends(get_db)
) -> TokenGroupOut:
    return service.update_group(db, group_id, payload)


@router.delete("/groups/{group_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_group(group_id: int, db: Session = Depends(get_db)) -> Response:
    service.delete_group(db, group_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/groups/{group_id}/sync", response_model=GroupSyncResponse)
async def sync_group(
    group_id: int,
    db: Session = Depends(get_db),
    graph_client: MetaGraphClient = Depends(get_graph_client),
) -> GroupSyncResponse:
    return await service.sync_group_tokens(db, group_id, graph_client)


# --- Tokens ---


@router.get("/tokens", response_model=list[TokenOut])
def get_tokens(
    group_id: int | None = Query(default=None),
    ungrouped_only: bool = Query(default=False),
    locked_filter: str | None = Query(default=None, pattern="^(active|locked)$"),
    search: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[TokenOut]:
    return service.list_tokens(
        db,
        group_id=group_id,
        ungrouped_only=ungrouped_only,
        locked_filter=locked_filter,
        search=search,
    )


@router.post("/tokens", response_model=TokenSyncResponse, status_code=status.HTTP_201_CREATED)
async def post_token(
    payload: TokenCreate,
    db: Session = Depends(get_db),
    graph_client: MetaGraphClient = Depends(get_graph_client),
) -> TokenSyncResponse:
    return await service.create_token_and_sync(db, payload, graph_client)


@router.post("/tokens/verify-batch", response_model=TokenBatchVerifyResponse)
async def post_verify_tokens_batch(
    payload: TokenBatchVerifyRequest,
    db: Session = Depends(get_db),
    graph_client: MetaGraphClient = Depends(get_graph_client),
) -> TokenBatchVerifyResponse:
    return await service.verify_tokens_batch(db, payload, graph_client)


@router.post("/tokens/reset-daily-usage", response_model=TokenDailyUsageResetResponse)
def post_reset_all_tokens_daily_usage(
    db: Session = Depends(get_db),
) -> TokenDailyUsageResetResponse:
    return service.reset_token_daily_usage(db, token_id=None)


@router.post("/tokens/{token_id}/reset-daily-usage", response_model=TokenDailyUsageResetResponse)
def post_reset_token_daily_usage(
    token_id: int,
    db: Session = Depends(get_db),
) -> TokenDailyUsageResetResponse:
    return service.reset_token_daily_usage(db, token_id=token_id)


@router.patch("/tokens/{token_id}", response_model=TokenOut)
def patch_token(
    token_id: int, payload: TokenUpdate, db: Session = Depends(get_db)
) -> TokenOut:
    return service.update_token(db, token_id, payload)


@router.delete("/tokens/{token_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_token(token_id: int, db: Session = Depends(get_db)) -> Response:
    service.delete_token(db, token_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/tokens/{token_id}/sync", response_model=TokenSyncResponse)
async def post_sync_token(
    token_id: int,
    db: Session = Depends(get_db),
    graph_client: MetaGraphClient = Depends(get_graph_client),
) -> TokenSyncResponse:
    return await service.sync_token(db, token_id, graph_client)


@router.post("/tokens/{token_id}/verify", response_model=TokenVerifyResponse)
async def post_verify_token(
    token_id: int,
    payload: TokenVerifyRequest,
    db: Session = Depends(get_db),
    graph_client: MetaGraphClient = Depends(get_graph_client),
) -> TokenVerifyResponse:
    return await service.verify_token(db, token_id, payload, graph_client)


@router.post("/tokens/{token_id}/lock", response_model=TokenOut)
def post_lock_token(
    token_id: int,
    payload: TokenLockRequest,
    db: Session = Depends(get_db),
) -> TokenOut:
    return service.lock_token_manual(db, token_id, payload)


@router.post("/tokens/{token_id}/unlock", response_model=TokenUnlockResponse)
async def post_unlock_token(
    token_id: int,
    payload: TokenUnlockRequest,
    db: Session = Depends(get_db),
    graph_client: MetaGraphClient = Depends(get_graph_client),
) -> TokenUnlockResponse:
    return await service.unlock_token(db, token_id, payload, graph_client)


@router.post("/tokens/{token_id}/set-primary", response_model=TokenPromotePrimaryResponse)
def post_promote_token_primary(
    token_id: int,
    db: Session = Depends(get_db),
) -> TokenPromotePrimaryResponse:
    return service.promote_token_as_primary(db, token_id)


# --- Pages ---


@router.get("/tokens/{token_id}/pages", response_model=list[TokenPageLinkOut])
def get_token_pages(token_id: int, db: Session = Depends(get_db)) -> list[TokenPageLinkOut]:
    return service.list_token_pages(db, token_id)


@router.patch("/tokens/{token_id}/pages/{page_id}", response_model=TokenPageLinkOut)
def patch_token_page(
    token_id: int,
    page_id: int,
    payload: TokenPageToggleRequest,
    db: Session = Depends(get_db),
) -> TokenPageLinkOut:
    return service.toggle_token_page(db, token_id, page_id, payload.is_enabled)


@router.get("/pages", response_model=PagesOverviewResponse)
def get_pages_overview(
    expected_tokens: int | None = Query(default=None, ge=1, le=50),
    group_id: int | None = Query(default=None),
    coverage: str = Query(
        default="all",
        pattern="^(all|complete|missing|excess_or_duplicate|has_locked)$",
    ),
    search: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> PagesOverviewResponse:
    target = expected_tokens or get_settings().default_expected_tokens_per_page
    return service.list_pages_overview(
        db,
        expected_tokens=target,
        group_id=group_id,
        coverage=coverage,
        search=search,
    )


@router.put("/pages/{page_id}/token-priorities", response_model=PageMasterOut)
def put_page_token_priorities(
    page_id: int,
    payload: PageTokenPriorityUpdateRequest,
    db: Session = Depends(get_db),
) -> PageMasterOut:
    return service.update_page_token_priorities(db, page_id, payload)


# --- Safe Bulk Page Assign to Token ---


@router.get("/pages/assign/catalog", response_model=AssignableCatalogResponse)
def get_assignable_pages_catalog(
    bm_id: int | None = Query(default=None),
    search: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> AssignableCatalogResponse:
    return assign_service.list_assignable_catalog(db, bm_id=bm_id, search=search)


@router.post("/pages/assign/preview", response_model=PageAssignPreviewResponse)
def post_assign_pages_preview(
    payload: PageAssignPreviewRequest, db: Session = Depends(get_db)
) -> PageAssignPreviewResponse:
    return assign_service.build_assign_preview(db, payload)


@router.post(
    "/pages/assign",
    response_model=PageAssignJobOut,
    status_code=status.HTTP_202_ACCEPTED,
)
async def post_assign_pages(
    payload: PageAssignExecuteRequest,
    inline: bool = Query(default=False),
    db: Session = Depends(get_db),
    bm_client: MetaBmClient = Depends(get_bm_client),
    graph_client: MetaGraphClient = Depends(get_graph_client),
) -> PageAssignJobOut:
    job, target_pairs, tasks = assign_service.create_assign_job(db, payload)
    job_id = job.id

    if inline:
        from sqlalchemy.orm import sessionmaker

        inline_factory = sessionmaker(bind=db.get_bind(), autoflush=False, autocommit=False)
        await assign_service.run_assign_job_by_id(
            job_id,
            target_pairs,
            tasks,
            bm_client,
            graph_client,
            pace_preset=payload.pace_preset,
            auto_sync_tokens=payload.auto_sync_tokens,
            session_factory=inline_factory,
            skip_delays=True,
        )
        db.expire_all()
        return assign_service.get_assign_job(db, job_id)

    task = asyncio.create_task(
        assign_service.run_assign_job_by_id(
            job_id,
            target_pairs,
            tasks,
            bm_client,
            graph_client,
            pace_preset=payload.pace_preset,
            auto_sync_tokens=payload.auto_sync_tokens,
        )
    )
    assign_service.register_assign_task(job_id, task)
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)
    return assign_service.get_assign_job(db, job_id)


@router.get("/pages/assign/jobs/latest", response_model=PageAssignJobOut | None)
def get_latest_assign_job(db: Session = Depends(get_db)) -> PageAssignJobOut | None:
    return assign_service.get_latest_assign_job(db)


@router.get("/pages/assign/jobs/{job_id}", response_model=PageAssignJobOut)
def get_assign_job(job_id: int, db: Session = Depends(get_db)) -> PageAssignJobOut:
    return assign_service.get_assign_job(db, job_id)


@router.post("/pages/assign/jobs/{job_id}/cancel", response_model=PageAssignJobOut)
def post_cancel_assign_job(job_id: int, db: Session = Depends(get_db)) -> PageAssignJobOut:
    return assign_service.cancel_assign_job(db, job_id)


# --- Business Manager Read-Only Directory & Local Exclusion ---


@router.get("/bm/connections", response_model=list[BmConnectionOut])
def get_bm_connections(db: Session = Depends(get_db)) -> list[BmConnectionOut]:
    return bm_service.list_bm_connections(db)


@router.post("/bm/connections", response_model=BmSyncResponse, status_code=status.HTTP_201_CREATED)
async def post_bm_connection(
    payload: BmConnectionCreate,
    db: Session = Depends(get_db),
    bm_client: MetaBmClient = Depends(get_bm_client),
) -> BmSyncResponse:
    return await bm_service.create_bm_connection(db, payload, bm_client)


@router.patch("/bm/connections/{bm_id}", response_model=BmConnectionOut)
async def patch_bm_connection(
    bm_id: int,
    payload: BmConnectionUpdate,
    db: Session = Depends(get_db),
    bm_client: MetaBmClient = Depends(get_bm_client),
) -> BmConnectionOut:
    return await bm_service.update_bm_connection(db, bm_id, payload, bm_client)


@router.delete("/bm/connections/{bm_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_bm_connection(bm_id: int, db: Session = Depends(get_db)) -> Response:
    bm_service.delete_bm_connection(db, bm_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/bm/connections/{bm_id}/sync", response_model=BmSyncResponse)
async def post_sync_bm_connection(
    bm_id: int,
    db: Session = Depends(get_db),
    bm_client: MetaBmClient = Depends(get_bm_client),
) -> BmSyncResponse:
    return await bm_service.sync_bm_connection(db, bm_id, bm_client)


@router.get("/bm/connections/{bm_id}/system-users", response_model=list[BmSystemUserOut])
def get_bm_system_users(bm_id: int, db: Session = Depends(get_db)) -> list[BmSystemUserOut]:
    return bm_service.list_bm_system_users(db, bm_id)


@router.get("/bm/connections/{bm_id}/pages", response_model=list[BmPageOut])
def get_bm_pages(
    bm_id: int,
    assignment_filter: str = Query(
        default="unassigned", pattern="^(unassigned|assigned|excluded|active_all|all)$"
    ),
    search: str | None = Query(default=None),
    sort_by: str = Query(default="followers_desc", pattern="^(followers_desc|followers_asc|name_asc)$"),
    db: Session = Depends(get_db),
) -> list[BmPageOut]:
    return bm_service.list_bm_pages(
        db, bm_id, assignment_filter=assignment_filter, search=search, sort_by=sort_by
    )


@router.post("/bm/connections/{bm_id}/pages/{fb_page_id}/exclude", response_model=BmPageOut)
def post_exclude_bm_page(
    bm_id: int,
    fb_page_id: str,
    payload: BmPageExcludeRequest,
    db: Session = Depends(get_db),
) -> BmPageOut:
    return bm_service.set_bm_page_excluded(db, bm_id, fb_page_id, payload)


@router.post("/bm/connections/{bm_id}/pages/bulk-exclude")
def post_bulk_exclude_bm_pages(
    bm_id: int,
    payload: BmPagesBulkExcludeRequest,
    db: Session = Depends(get_db),
) -> dict[str, int]:
    return bm_service.bulk_set_bm_pages_excluded(db, bm_id, payload)


@router.get("/bm/connections/{bm_id}/apps", response_model=list[BmAppOut])
def get_bm_apps(bm_id: int, db: Session = Depends(get_db)) -> list[BmAppOut]:
    return bm_service.list_bm_apps(db, bm_id)


@router.put("/bm/connections/{bm_id}/apps/{fb_app_id}/secret", response_model=BmAppOut)
def put_bm_app_secret(
    bm_id: int,
    fb_app_id: str,
    payload: BmAppSecretSaveRequest,
    db: Session = Depends(get_db),
) -> BmAppOut:
    return bm_service.save_bm_app_secret(db, bm_id, fb_app_id, payload)


@router.post(
    "/bm/connections/{bm_id}/auto-provision-token",
    response_model=BmAutoProvisionTokenResponse,
    status_code=status.HTTP_201_CREATED,
)
async def post_auto_provision_bm_token(
    bm_id: int,
    payload: BmAutoProvisionTokenRequest,
    inline: bool = Query(default=False),
    db: Session = Depends(get_db),
    bm_client: MetaBmClient = Depends(get_bm_client),
    graph_client: MetaGraphClient = Depends(get_graph_client),
) -> BmAutoProvisionTokenResponse:
    return await bm_service.auto_provision_system_user_token(
        db,
        bm_id,
        payload,
        bm_client,
        graph_client,
        inline=inline,
        background_tasks=_background_tasks,
    )


# --- Persistent Token Error & Auto-Purged Suspended Page History ---


@router.get("/error-logs", response_model=TokenErrorLogListResponse)
def get_token_error_logs(
    event_type: str | None = Query(default=None),
    token_id: int | None = Query(default=None),
    search: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
) -> TokenErrorLogListResponse:
    return service.list_token_error_logs(
        db,
        event_type=event_type,
        token_id=token_id,
        search=search,
        limit=limit,
    )


@router.delete("/error-logs", response_model=TokenErrorLogClearResponse)
def delete_token_error_logs(
    event_type: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> TokenErrorLogClearResponse:
    return service.clear_token_error_logs(db, event_type=event_type)

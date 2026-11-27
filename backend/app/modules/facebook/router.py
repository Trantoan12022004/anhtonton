from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.modules.facebook import service
from app.modules.facebook.graph_client import MetaGraphClient, get_graph_client
from app.modules.facebook.schemas import (
    GroupSyncResponse,
    PagesOverviewResponse,
    TokenBatchVerifyRequest,
    TokenBatchVerifyResponse,
    TokenCreate,
    TokenGroupCreate,
    TokenGroupOut,
    TokenGroupUpdate,
    TokenLockRequest,
    TokenOut,
    TokenPageLinkOut,
    TokenPageToggleRequest,
    TokenSyncResponse,
    TokenUnlockRequest,
    TokenUnlockResponse,
    TokenUpdate,
    TokenVerifyRequest,
    TokenVerifyResponse,
)

router = APIRouter(prefix="/facebook", tags=["Facebook Pages & Tokens"])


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

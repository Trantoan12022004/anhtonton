from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.modules.analytics import post_delete_service
from app.modules.analytics.schemas import BulkDeletePostsResponse
from app.modules.autopost import service
from app.modules.autopost.publisher import MetaReelsPublisher, get_reels_publisher
from app.modules.autopost.schemas import (
    AutoPostCampaignCreateRequest,
    AutoPostCampaignOut,
    AutoPostItemOut,
    AutoPostPreviewRequest,
    AutoPostPreviewResponse,
    AutoPostProxyTestRequest,
    AutoPostProxyTestResponse,
    AutoPostSettingsOut,
    AutoPostSettingsUpdate,
    AutoPostSingleRepostRequest,
    AutoPostTargetsResponse,
    BulkDeleteAutoPostItemsRequest,
    BulkTopViewPreviewResponse,
    BulkTopViewRepostRequest,
    ImportTopViewLocalRequest,
    ImportTopViewLocalResponse,
    PageTopViewsResponse,
)
from app.modules.facebook.graph_client import MetaGraphClient, get_graph_client
from app.modules.media.downloader import VideoDownloader, get_video_downloader

router = APIRouter(prefix="/autopost", tags=["Auto Post"])


@router.get("/settings", response_model=AutoPostSettingsOut)
def get_settings(db: Session = Depends(get_db)) -> AutoPostSettingsOut:
    return service.get_settings_out(db)


@router.put("/settings", response_model=AutoPostSettingsOut)
def put_settings(
    payload: AutoPostSettingsUpdate, db: Session = Depends(get_db)
) -> AutoPostSettingsOut:
    return service.update_settings(db, payload)


@router.post("/proxy/test", response_model=AutoPostProxyTestResponse)
async def post_test_proxy(
    payload: AutoPostProxyTestRequest, db: Session = Depends(get_db)
) -> AutoPostProxyTestResponse:
    return await service.test_proxy_connection(db, payload)


@router.get("/targets", response_model=AutoPostTargetsResponse)
def get_targets(
    token_group_id: int | None = Query(default=None),
    token_distribution_mode: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> AutoPostTargetsResponse:
    return service.get_autopost_targets(
        db,
        token_group_id=token_group_id,
        token_distribution_mode=token_distribution_mode,
    )


@router.get("/pages/{page_id}/top-views", response_model=PageTopViewsResponse)
def get_page_top_views(
    page_id: int,
    limit: int | None = Query(default=None, ge=1, le=50),
    period: str = Query(default="all", pattern="^(7d|30d|all)$"),
    sort_by: str = Query(default="top_views", pattern="^(top_views|latest)$"),
    db: Session = Depends(get_db),
) -> PageTopViewsResponse:
    return service.get_page_top_views(
        db, page_id, limit=limit, period=period, sort_by=sort_by
    )


@router.get("/pages/{page_id}/latest-posts", response_model=PageTopViewsResponse)
def get_page_latest_posts(
    page_id: int,
    limit: int | None = Query(default=None, ge=1, le=50),
    period: str = Query(default="all", pattern="^(7d|30d|all)$"),
    db: Session = Depends(get_db),
) -> PageTopViewsResponse:
    return service.get_page_top_views(
        db, page_id, limit=limit, period=period, sort_by="latest"
    )


@router.get("/pages/{page_id}/history", response_model=list[AutoPostItemOut])
def get_page_history(
    page_id: int,
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> list[AutoPostItemOut]:
    return service.list_page_posted_history(db, page_id, limit=limit)


@router.post("/top-views/{reel_id}/import-local", response_model=ImportTopViewLocalResponse)
async def post_import_top_view_local(
    reel_id: int,
    payload: ImportTopViewLocalRequest,
    db: Session = Depends(get_db),
    downloader: VideoDownloader = Depends(get_video_downloader),
) -> ImportTopViewLocalResponse:
    return await service.import_top_view_to_local_content(db, reel_id, payload, downloader=downloader)


@router.post("/campaigns/preview", response_model=AutoPostPreviewResponse)
def post_preview_campaign(
    payload: AutoPostPreviewRequest, db: Session = Depends(get_db)
) -> AutoPostPreviewResponse:
    return service.preview_campaign(db, payload)


@router.post("/campaigns", response_model=AutoPostCampaignOut, status_code=status.HTTP_201_CREATED)
async def post_create_campaign(
    payload: AutoPostCampaignCreateRequest,
    inline: bool = Query(default=False),
    db: Session = Depends(get_db),
    publisher: MetaReelsPublisher = Depends(get_reels_publisher),
) -> AutoPostCampaignOut:
    return await service.create_campaign(db, payload, inline=inline, publisher=publisher)


@router.post("/repost/single", response_model=AutoPostCampaignOut, status_code=status.HTTP_201_CREATED)
async def post_single_repost(
    payload: AutoPostSingleRepostRequest,
    inline: bool = Query(default=False),
    db: Session = Depends(get_db),
    publisher: MetaReelsPublisher = Depends(get_reels_publisher),
    downloader: VideoDownloader = Depends(get_video_downloader),
) -> AutoPostCampaignOut:
    return await service.create_single_repost(
        db, payload, inline=inline, publisher=publisher, downloader=downloader
    )


@router.post("/repost/bulk-top-views/preview", response_model=BulkTopViewPreviewResponse)
def post_preview_bulk_top_views_repost(
    payload: BulkTopViewRepostRequest,
    db: Session = Depends(get_db),
) -> BulkTopViewPreviewResponse:
    return service.preview_bulk_top_views_repost(db, payload)


@router.post("/repost/bulk-top-views", response_model=AutoPostCampaignOut, status_code=status.HTTP_201_CREATED)
async def post_bulk_top_views_repost(
    payload: BulkTopViewRepostRequest,
    inline: bool = Query(default=False),
    db: Session = Depends(get_db),
    publisher: MetaReelsPublisher = Depends(get_reels_publisher),
    downloader: VideoDownloader = Depends(get_video_downloader),
) -> AutoPostCampaignOut:
    return await service.create_bulk_top_views_repost(
        db, payload, inline=inline, publisher=publisher, downloader=downloader
    )


@router.post("/repost/bulk-latest/preview", response_model=BulkTopViewPreviewResponse)
def post_preview_bulk_latest_repost(
    payload: BulkTopViewRepostRequest,
    db: Session = Depends(get_db),
) -> BulkTopViewPreviewResponse:
    forced = payload.model_copy(update={"selection_mode": "latest"})
    return service.preview_bulk_top_views_repost(db, forced)


@router.post("/repost/bulk-latest", response_model=AutoPostCampaignOut, status_code=status.HTTP_201_CREATED)
async def post_bulk_latest_repost(
    payload: BulkTopViewRepostRequest,
    inline: bool = Query(default=False),
    db: Session = Depends(get_db),
    publisher: MetaReelsPublisher = Depends(get_reels_publisher),
    downloader: VideoDownloader = Depends(get_video_downloader),
) -> AutoPostCampaignOut:
    forced = payload.model_copy(update={"selection_mode": "latest"})
    return await service.create_bulk_top_views_repost(
        db, forced, inline=inline, publisher=publisher, downloader=downloader
    )


@router.get("/campaigns", response_model=list[AutoPostCampaignOut])
def get_campaigns(
    limit: int = Query(default=30, ge=1, le=100),
    db: Session = Depends(get_db),
) -> list[AutoPostCampaignOut]:
    return service.list_campaigns(db, limit=limit)


@router.get("/campaigns/{campaign_id}", response_model=AutoPostCampaignOut)
def get_campaign_detail(
    campaign_id: int, db: Session = Depends(get_db)
) -> AutoPostCampaignOut:
    return service.get_campaign(db, campaign_id)


@router.post("/campaigns/{campaign_id}/pause", response_model=AutoPostCampaignOut)
def post_pause_campaign(
    campaign_id: int, db: Session = Depends(get_db)
) -> AutoPostCampaignOut:
    return service.pause_campaign(db, campaign_id)


@router.post("/campaigns/{campaign_id}/resume", response_model=AutoPostCampaignOut)
async def post_resume_campaign(
    campaign_id: int,
    inline: bool = Query(default=False),
    db: Session = Depends(get_db),
    publisher: MetaReelsPublisher = Depends(get_reels_publisher),
    downloader: VideoDownloader = Depends(get_video_downloader),
) -> AutoPostCampaignOut:
    return await service.resume_campaign(
        db, campaign_id, inline=inline, publisher=publisher, downloader=downloader
    )


@router.post("/campaigns/{campaign_id}/start-now", response_model=AutoPostCampaignOut)
async def post_start_queued_campaign_now(
    campaign_id: int,
    inline: bool = Query(default=False),
    db: Session = Depends(get_db),
    publisher: MetaReelsPublisher = Depends(get_reels_publisher),
    downloader: VideoDownloader = Depends(get_video_downloader),
) -> AutoPostCampaignOut:
    return await service.start_queued_campaign_now(
        db, campaign_id, inline=inline, publisher=publisher, downloader=downloader
    )


@router.post("/campaigns/{campaign_id}/cancel", response_model=AutoPostCampaignOut)
def post_cancel_campaign(
    campaign_id: int, db: Session = Depends(get_db)
) -> AutoPostCampaignOut:
    return service.cancel_campaign(db, campaign_id)


@router.post("/campaigns/{campaign_id}/retry-failed", response_model=AutoPostCampaignOut)
async def post_retry_failed(
    campaign_id: int,
    token_group_id: int | None = Query(default=None),
    inline: bool = Query(default=False),
    db: Session = Depends(get_db),
    publisher: MetaReelsPublisher = Depends(get_reels_publisher),
    downloader: VideoDownloader = Depends(get_video_downloader),
) -> AutoPostCampaignOut:
    return await service.retry_failed_items(
        db,
        campaign_id,
        token_group_id=token_group_id,
        inline=inline,
        publisher=publisher,
        downloader=downloader,
    )


@router.post("/items/{item_id}/retry-comment", response_model=AutoPostItemOut)
async def post_retry_item_comment(
    item_id: int,
    db: Session = Depends(get_db),
    publisher: MetaReelsPublisher = Depends(get_reels_publisher),
) -> AutoPostItemOut:
    return await service.retry_item_comment(db, item_id, publisher=publisher)


@router.post("/items/bulk-delete", response_model=BulkDeletePostsResponse)
async def post_bulk_delete_autopost_items(
    payload: BulkDeleteAutoPostItemsRequest,
    inline: bool = Query(default=False),
    db: Session = Depends(get_db),
    graph_client: MetaGraphClient = Depends(get_graph_client),
) -> BulkDeletePostsResponse:
    return await post_delete_service.bulk_delete_autopost_items(
        db,
        payload.item_ids,
        graph_client,
        remove_local_if_missing_on_fb=payload.remove_local_if_missing_on_fb,
        skip_delays=inline,
    )

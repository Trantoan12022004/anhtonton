import asyncio
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session, sessionmaker

from app.core.database import get_db
from app.modules.license import service as license_service
from app.modules.stories import service
from app.modules.stories.cms_client import CmsApiClient, get_cms_client
from app.modules.stories.feji_admin_client import FejiAdminClient, get_feji_admin_client
from app.modules.stories.schemas import (
    CmsMetadataOut,
    SiteProfileOut,
    StoryConfigOut,
    StoryConfigUpdate,
    StoryDetailOut,
    StoryPublishRequest,
    StoryPublishResultOut,
    StoryScrapeAndPublishOut,
    StoryScrapeAndPublishRequest,
    StoryScrapeRequest,
    StorySiteIssueCreate,
    StorySiteIssueListOut,
    StorySiteIssueOut,
    StorySiteIssueUpdate,
    StorySummaryOut,
    StoryUnpublishOut,
)
from app.modules.stories.scraper import StoryHttpFetcher, get_story_fetcher
from app.modules.stories.sheets_issues_client import IssueSheetClient, get_issue_sheet_client
from app.modules.stories.ttc_cms_client import TtcCmsClient, get_ttc_cms_client
from app.modules.stories.ttc_studio_client import TtcStudioClient, get_ttc_studio_client

router = APIRouter(prefix="/stories", tags=["Story Scraper & CMS"])

_scrape_tasks: set[asyncio.Task] = set()


@router.get("/config", response_model=StoryConfigOut)
def get_config(db: Session = Depends(get_db)) -> StoryConfigOut:
    return service.get_config_out(db)


@router.patch("/config", response_model=StoryConfigOut)
async def patch_config(
    payload: StoryConfigUpdate,
    db: Session = Depends(get_db),
) -> StoryConfigOut:
    updated = service.update_config(db, payload)
    license_service.schedule_posting_config_sync(
        db,
        event_source="config_save",
        require_configured=False,
    )
    return updated


@router.post("/cms/connect", response_model=CmsMetadataOut)
async def post_cms_connect(
    db: Session = Depends(get_db),
    cms_client: CmsApiClient = Depends(get_cms_client),
    ttc_cms_client: TtcCmsClient = Depends(get_ttc_cms_client),
    ttc_studio_client: TtcStudioClient = Depends(get_ttc_studio_client),
    feji_admin_client: FejiAdminClient = Depends(get_feji_admin_client),
) -> CmsMetadataOut:
    meta = await service.connect_cms_metadata(
        db, cms_client, ttc_cms_client, ttc_studio_client, feji_admin_client
    )
    license_service.schedule_posting_config_sync(
        db,
        event_source="cms_connect",
        require_configured=False,
    )
    return meta


@router.get("/site-profiles", response_model=list[SiteProfileOut])
def get_site_profiles(db: Session = Depends(get_db)) -> list[SiteProfileOut]:
    return service.list_site_profiles(db)


@router.delete("/site-profiles/{profile_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_site_profile(profile_id: int, db: Session = Depends(get_db)) -> Response:
    service.delete_site_profile(db, profile_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/site-issues", response_model=StorySiteIssueListOut)
async def get_site_issues(
    status_filter: str = Query(default="all", alias="status"),
    issue_type: str | None = Query(default=None),
    source_mode: str | None = Query(default=None),
    q: str | None = Query(default=None),
    db: Session = Depends(get_db),
    sheet_client: IssueSheetClient = Depends(get_issue_sheet_client),
) -> StorySiteIssueListOut:
    return await service.list_site_issues_from_sheet(
        db,
        sheet_client,
        status_filter=status_filter,
        issue_type=issue_type,
        source_mode=source_mode,
        q=q,
    )


@router.post("/site-issues", response_model=StorySiteIssueOut, status_code=status.HTTP_201_CREATED)
async def post_site_issue(
    payload: StorySiteIssueCreate,
    db: Session = Depends(get_db),
    sheet_client: IssueSheetClient = Depends(get_issue_sheet_client),
) -> StorySiteIssueOut:
    return await service.report_site_issue_to_sheet(db, payload, sheet_client)


@router.patch("/site-issues/{issue_id}", response_model=StorySiteIssueOut)
def patch_site_issue(
    issue_id: str,
    payload: StorySiteIssueUpdate,
    db: Session = Depends(get_db),
) -> StorySiteIssueOut:
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Trạng thái báo lỗi được quản trị viên cập nhật trực tiếp trên Google Sheets.",
    )


@router.delete("/site-issues/{issue_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_site_issue(issue_id: str, db: Session = Depends(get_db)) -> Response:
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Báo lỗi được quản trị viên quản lý trực tiếp trên Google Sheets.",
    )


@router.post("/scrape", response_model=StoryDetailOut, status_code=status.HTTP_202_ACCEPTED)
async def post_scrape_story(
    payload: StoryScrapeRequest,
    inline: bool = Query(default=False),
    db: Session = Depends(get_db),
    fetcher: StoryHttpFetcher = Depends(get_story_fetcher),
) -> StoryDetailOut:
    story = service.create_scrape_record(db, payload)
    story_id = story.id

    if inline:
        inline_factory = sessionmaker(bind=db.get_bind(), autoflush=False, autocommit=False)
        await service.run_scrape_job_by_id(
            story_id, payload, fetcher, session_factory=inline_factory
        )
        db.expire_all()
        return service.get_story_detail(db, story_id)

    task = asyncio.create_task(
        service.run_scrape_job_by_id(story_id, payload, fetcher)
    )
    _scrape_tasks.add(task)
    task.add_done_callback(_scrape_tasks.discard)
    return service.get_story_detail(db, story_id)


@router.post("/scrape-and-publish", response_model=StoryScrapeAndPublishOut)
async def post_scrape_and_publish_story(
    payload: StoryScrapeAndPublishRequest,
    background: bool = Query(default=False),
    db: Session = Depends(get_db),
    fetcher: StoryHttpFetcher = Depends(get_story_fetcher),
    cms_client: CmsApiClient = Depends(get_cms_client),
    ttc_cms_client: TtcCmsClient = Depends(get_ttc_cms_client),
    ttc_studio_client: TtcStudioClient = Depends(get_ttc_studio_client),
    feji_admin_client: FejiAdminClient = Depends(get_feji_admin_client),
) -> StoryScrapeAndPublishOut:
    service.require_cms_token_configured(db)
    scrape_req = StoryScrapeRequest(
        url=payload.url,
        download_images=payload.download_images,
        translate_to_en=payload.translate_to_en,
        delay_seconds=payload.delay_seconds,
        max_chapters=payload.max_chapters,
    )
    story = service.create_scrape_record(db, scrape_req)
    story_id = story.id

    if background:
        task = asyncio.create_task(
            service.run_scrape_and_publish_job_by_id(
                story_id,
                payload,
                fetcher,
                cms_client,
                ttc_cms_client=ttc_cms_client,
                ttc_studio_client=ttc_studio_client,
                feji_admin_client=feji_admin_client,
                raise_on_error=False,
            )
        )
        _scrape_tasks.add(task)
        task.add_done_callback(_scrape_tasks.discard)
        return service.get_story_compact_result(db, story_id)

    inline_factory = sessionmaker(bind=db.get_bind(), autoflush=False, autocommit=False)
    result = await service.run_scrape_and_publish_job_by_id(
        story_id,
        payload,
        fetcher,
        cms_client,
        ttc_cms_client=ttc_cms_client,
        ttc_studio_client=ttc_studio_client,
        feji_admin_client=feji_admin_client,
        session_factory=inline_factory,
        raise_on_error=True,
    )
    db.expire_all()
    return result


@router.get("/{story_id}/result", response_model=StoryScrapeAndPublishOut)
def get_story_result(story_id: int, db: Session = Depends(get_db)) -> StoryScrapeAndPublishOut:
    return service.get_story_compact_result(db, story_id)


@router.post("/{story_id}/cancel")
def post_cancel_scrape(story_id: int) -> dict[str, bool]:
    return {"cancelled": service.cancel_scrape(story_id)}


@router.get("", response_model=list[StorySummaryOut])
def get_stories(
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> list[StorySummaryOut]:
    return service.list_stories(db, limit=limit)


@router.get("/{story_id}", response_model=StoryDetailOut)
def get_story(story_id: int, db: Session = Depends(get_db)) -> StoryDetailOut:
    return service.get_story_detail(db, story_id)


@router.delete("/{story_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_story(story_id: int, db: Session = Depends(get_db)) -> Response:
    service.delete_story(db, story_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{story_id}/publish", response_model=StoryPublishResultOut)
async def post_publish_story(
    story_id: int,
    payload: StoryPublishRequest,
    db: Session = Depends(get_db),
    cms_client: CmsApiClient = Depends(get_cms_client),
    ttc_cms_client: TtcCmsClient = Depends(get_ttc_cms_client),
    ttc_studio_client: TtcStudioClient = Depends(get_ttc_studio_client),
    feji_admin_client: FejiAdminClient = Depends(get_feji_admin_client),
) -> StoryPublishResultOut:
    return await service.publish_story(
        db, story_id, payload, cms_client, ttc_cms_client, ttc_studio_client, feji_admin_client
    )


@router.post("/{story_id}/verify", response_model=StoryPublishResultOut)
async def post_verify_story(
    story_id: int,
    db: Session = Depends(get_db),
    cms_client: CmsApiClient = Depends(get_cms_client),
    ttc_cms_client: TtcCmsClient = Depends(get_ttc_cms_client),
    ttc_studio_client: TtcStudioClient = Depends(get_ttc_studio_client),
    feji_admin_client: FejiAdminClient = Depends(get_feji_admin_client),
) -> StoryPublishResultOut:
    return await service.verify_story_publication(
        db, story_id, cms_client, ttc_cms_client, ttc_studio_client, feji_admin_client
    )


@router.post("/{story_id}/unpublish", response_model=StoryUnpublishOut)
async def post_unpublish_story(
    story_id: int,
    db: Session = Depends(get_db),
    cms_client: CmsApiClient = Depends(get_cms_client),
    ttc_cms_client: TtcCmsClient = Depends(get_ttc_cms_client),
    ttc_studio_client: TtcStudioClient = Depends(get_ttc_studio_client),
    feji_admin_client: FejiAdminClient = Depends(get_feji_admin_client),
) -> StoryUnpublishOut:
    return await service.unpublish_story(
        db, story_id, cms_client, ttc_cms_client, ttc_studio_client, feji_admin_client
    )

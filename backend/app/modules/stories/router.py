import asyncio
from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session, sessionmaker

from app.core.database import get_db
from app.modules.stories import service
from app.modules.stories.agy_helper import AgyCliHelper, get_agy_helper
from app.modules.stories.cms_client import CmsApiClient, get_cms_client
from app.modules.stories.schemas import (
    CmsMetadataOut,
    SiteProfileOut,
    StoryConfigOut,
    StoryConfigUpdate,
    StoryDetailOut,
    StoryPublishRequest,
    StoryPublishResultOut,
    StoryScrapeRequest,
    StorySummaryOut,
    StoryUnpublishOut,
)
from app.modules.stories.scraper import StoryHttpFetcher, get_story_fetcher

router = APIRouter(prefix="/stories", tags=["Story Scraper & CMS"])

_scrape_tasks: set[asyncio.Task] = set()


@router.get("/config", response_model=StoryConfigOut)
def get_config(
    db: Session = Depends(get_db),
    agy_helper: AgyCliHelper = Depends(get_agy_helper),
) -> StoryConfigOut:
    return service.get_config_out(db, agy_helper)


@router.patch("/config", response_model=StoryConfigOut)
def patch_config(
    payload: StoryConfigUpdate,
    db: Session = Depends(get_db),
    agy_helper: AgyCliHelper = Depends(get_agy_helper),
) -> StoryConfigOut:
    return service.update_config(db, payload, agy_helper)


@router.post("/cms/connect", response_model=CmsMetadataOut)
async def post_cms_connect(
    db: Session = Depends(get_db),
    cms_client: CmsApiClient = Depends(get_cms_client),
) -> CmsMetadataOut:
    return await service.connect_cms_metadata(db, cms_client)


@router.get("/site-profiles", response_model=list[SiteProfileOut])
def get_site_profiles(db: Session = Depends(get_db)) -> list[SiteProfileOut]:
    return service.list_site_profiles(db)


@router.delete("/site-profiles/{profile_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_site_profile(profile_id: int, db: Session = Depends(get_db)) -> Response:
    service.delete_site_profile(db, profile_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/scrape", response_model=StoryDetailOut, status_code=status.HTTP_202_ACCEPTED)
async def post_scrape_story(
    payload: StoryScrapeRequest,
    inline: bool = Query(default=False),
    db: Session = Depends(get_db),
    fetcher: StoryHttpFetcher = Depends(get_story_fetcher),
    agy_helper: AgyCliHelper = Depends(get_agy_helper),
) -> StoryDetailOut:
    story = service.create_scrape_record(db, payload)
    story_id = story.id

    if inline:
        inline_factory = sessionmaker(bind=db.get_bind(), autoflush=False, autocommit=False)
        await service.run_scrape_job_by_id(
            story_id, payload, fetcher, agy_helper, session_factory=inline_factory
        )
        db.expire_all()
        return service.get_story_detail(db, story_id)

    task = asyncio.create_task(
        service.run_scrape_job_by_id(story_id, payload, fetcher, agy_helper)
    )
    _scrape_tasks.add(task)
    task.add_done_callback(_scrape_tasks.discard)
    return service.get_story_detail(db, story_id)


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
) -> StoryPublishResultOut:
    return await service.publish_story(db, story_id, payload, cms_client)


@router.post("/{story_id}/verify", response_model=StoryPublishResultOut)
async def post_verify_story(
    story_id: int,
    db: Session = Depends(get_db),
    cms_client: CmsApiClient = Depends(get_cms_client),
) -> StoryPublishResultOut:
    return await service.verify_story_publication(db, story_id, cms_client)


@router.post("/{story_id}/unpublish", response_model=StoryUnpublishOut)
async def post_unpublish_story(
    story_id: int,
    db: Session = Depends(get_db),
    cms_client: CmsApiClient = Depends(get_cms_client),
) -> StoryUnpublishOut:
    return await service.unpublish_story(db, story_id, cms_client)

from contextlib import asynccontextmanager
from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import get_settings
from app.core.database import SessionLocal, get_db, init_db
from app.core.proxy import load_meta_proxy_from_db
from app.modules.analytics import models as _analytics_models  # noqa: F401
from app.modules.analytics import service as analytics_service
from app.modules.analytics.router import router as analytics_router
from app.modules.analytics.scheduler import analytics_scheduler
from app.modules.autopost import models as _autopost_models  # noqa: F401
from app.modules.autopost import service as autopost_service
from app.modules.autopost.router import router as autopost_router
from app.modules.autopost.scheduler import autopost_scheduler
from app.modules.content import models as _content_models  # noqa: F401
from app.modules.content.router import router as content_router
from app.modules.facebook import models as _facebook_models  # noqa: F401
from app.modules.facebook.router import router as facebook_router
from app.modules.health.router import router as health_router, system_router
from app.modules.health.storage_service import load_custom_media_dir_from_db
from app.modules.license import models as _license_models  # noqa: F401
from app.modules.license.router import router as license_router
from app.modules.license.service import require_full_features_license, require_valid_license
from app.modules.media import models as _media_models  # noqa: F401
from app.modules.media.router import router as media_router
from app.modules.stories import models as _stories_models  # noqa: F401
from app.modules.stories.router import router as stories_router
from app.modules.studio import auto_pipeline as studio_auto_pipeline
from app.modules.studio import models as _studio_models  # noqa: F401
from app.modules.studio import pipeline as studio_batch_pipeline
from app.modules.studio.router import router as studio_router
from app.modules.sync import models as _sync_models  # noqa: F401


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    _ = settings.resolved_media_dir
    is_isolated_test = get_db in _app.dependency_overrides
    if not is_isolated_test:
        init_db()
        with SessionLocal() as db:
            load_custom_media_dir_from_db(db)
            load_meta_proxy_from_db(db)
            analytics_service.recover_orphaned_sync_jobs(db, force_all=True)
            autopost_service.recover_orphaned_campaigns(db)
            studio_batch_pipeline.recover_orphaned_batch_jobs(db, force_all=True)
            studio_auto_pipeline.recover_orphaned_auto_jobs(db, force_all=True)
        analytics_scheduler.start()
        autopost_scheduler.start()
    try:
        yield
    finally:
        if not is_isolated_test:
            autopost_scheduler.shutdown()
            analytics_scheduler.shutdown()


def create_app() -> FastAPI:
    settings = get_settings()
    application = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:5174",
            "http://127.0.0.1:5174",
            "app://-",
            "null",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    application.include_router(health_router, prefix="/api/v1")
    application.include_router(license_router, prefix="/api/v1")
    application.include_router(system_router, prefix="/api/v1")

    license_guard = [Depends(require_valid_license)]
    full_feature_guard = [Depends(require_full_features_license)]
    application.include_router(facebook_router, prefix="/api/v1", dependencies=full_feature_guard)
    application.include_router(analytics_router, prefix="/api/v1", dependencies=full_feature_guard)
    application.include_router(autopost_router, prefix="/api/v1", dependencies=full_feature_guard)
    application.include_router(content_router, prefix="/api/v1", dependencies=license_guard)
    application.include_router(media_router, prefix="/api/v1", dependencies=license_guard)
    application.include_router(stories_router, prefix="/api/v1", dependencies=license_guard)
    application.include_router(studio_router, prefix="/api/v1", dependencies=license_guard)
    return application


app = create_app()

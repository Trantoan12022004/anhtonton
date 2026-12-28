from pathlib import Path
from urllib.parse import quote
from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.core.config import set_electron_bridge_credentials
from app.core.database import get_db
from app.modules.content.schemas import ContentBundleExportResponse
from app.modules.license.service import require_full_features_license
from app.modules.media.downloader import VideoDownloader, get_video_downloader
from app.modules.stories.cms_client import CmsApiClient, get_cms_client
from app.modules.stories.scraper import StoryHttpFetcher, get_story_fetcher
from app.modules.studio import ai_video_service, auto_pipeline, job_guard, pipeline, service
from app.modules.studio.schemas import (
    ActiveStudioJobOut,
    AiVideoSettingsOut,
    AiVideoSettingsUpdate,
    AutoPipelineBundleExportRequest,
    AutoPipelineCreateRequest,
    AutoPipelineItemOut,
    AutoPipelineJobOut,
    AutoPipelineJobResumeRequest,
    AutoPipelineResumeRequest,
    BatchRenderCreateRequest,
    BatchRenderJobOut,
    CapcutScanResultOut,
    ColorFilterOut,
    CommentScanOut,
    DopieEstimateOut,
    DopieEstimateRequest,
    DopieStatusOut,
    ElectronBridgeRegisterRequest,
    IconAssetOut,
    OutroAssetOut,
    OutroFromPathRequest,
    PresetTestRenderOut,
    PresetTestRenderRequest,
    RealesrganInstallOut,
    StudioPresetCreate,
    StudioPresetOut,
    StudioPresetUpdate,
    StudioSettingsOut,
    StudioSettingsUpdate,
    TestRenderJobOut,
    TtdSessionStatusOut,
)

router = APIRouter(prefix="/studio", tags=["Video Studio & Presets"])


# --- Settings & Local AI Tools ---


@router.get("/settings", response_model=StudioSettingsOut)
def get_studio_settings(db: Session = Depends(get_db)) -> StudioSettingsOut:
    return service.get_studio_settings_out(db)


@router.patch("/settings", response_model=StudioSettingsOut)
def patch_studio_settings(
    payload: StudioSettingsUpdate, db: Session = Depends(get_db)
) -> StudioSettingsOut:
    return service.update_studio_settings(db, payload)


@router.post("/tools/install-realesrgan", response_model=RealesrganInstallOut)
async def post_install_realesrgan(db: Session = Depends(get_db)) -> RealesrganInstallOut:
    return await service.install_realesrgan_tool(db)


# --- Color Filters (CapCut Cache + Custom + Builtin) ---


@router.get("/filters", response_model=list[ColorFilterOut])
def get_filters(
    source_type: str | None = Query(default=None),
    search: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[ColorFilterOut]:
    return service.list_color_filters(db, source_type=source_type, search=search)


@router.post("/filters/scan-capcut", response_model=CapcutScanResultOut)
def post_scan_capcut_filters(
    capcut_cache_dir: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> CapcutScanResultOut:
    return service.scan_and_import_capcut_filters(db, capcut_cache_dir_override=capcut_cache_dir)


@router.post("/filters/import", response_model=ColorFilterOut, status_code=status.HTTP_201_CREATED)
async def post_import_custom_filter(
    name: str = Form(...),
    category: str | None = Form(default=None),
    lut_file: UploadFile = File(...),
    cover_file: UploadFile | None = File(default=None),
    db: Session = Depends(get_db),
) -> ColorFilterOut:
    lut_bytes = await lut_file.read()
    cover_bytes = await cover_file.read() if cover_file is not None else None
    return service.import_custom_filter(
        db,
        name=name,
        category=category,
        lut_filename=lut_file.filename or "custom.cube",
        lut_bytes=lut_bytes,
        cover_filename=cover_file.filename if cover_file else None,
        cover_bytes=cover_bytes,
    )


@router.delete("/filters/{filter_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_filter(filter_id: int, db: Session = Depends(get_db)) -> Response:
    service.delete_color_filter(db, filter_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/filters/{filter_id}/cover")
def get_filter_cover(
    filter_id: int,
    v: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> FileResponse:
    cover_path = service.get_filter_cover_path(db, filter_id)
    ext = Path(cover_path).suffix.lower()
    media_type = "image/webp" if ext == ".webp" else "image/png" if ext == ".png" else "image/jpeg"
    cache_header = "private, max-age=31536000, immutable" if v else "no-cache"
    return FileResponse(path=str(cover_path), media_type=media_type, headers={"Cache-Control": cache_header})


@router.get("/filters/preview-frame")
def get_filter_preview_frame(
    filter_id: int | None = Query(default=None),
    video_path: str | None = Query(default=None),
    intensity: float = Query(default=100.0, ge=0.0, le=100.0),
    db: Session = Depends(get_db),
) -> FileResponse:
    out_path = service.render_filter_preview_frame(
        db,
        filter_id=filter_id,
        video_path=video_path,
        intensity=intensity,
    )
    return FileResponse(
        path=str(out_path),
        media_type="image/jpeg",
        headers={"Cache-Control": "private, max-age=300"},
    )


@router.get("/video-frame")
def get_video_frame_preview(
    video_path: str | None = Query(default=None),
    time_percent: float = Query(default=5.0, ge=0.0, le=100.0),
    db: Session = Depends(get_db),
) -> FileResponse:
    out_path = service.render_video_frame_preview(
        db,
        video_path=video_path,
        time_percent=time_percent,
    )
    return FileResponse(
        path=str(out_path),
        media_type="image/jpeg",
        headers={"Cache-Control": "private, max-age=300"},
    )


# --- Icon Library (PNG + Offline Background Removal) ---


@router.get("/icons", response_model=list[IconAssetOut])
def get_icons(db: Session = Depends(get_db)) -> list[IconAssetOut]:
    return service.list_icon_assets(db)


@router.post("/icons", response_model=IconAssetOut, status_code=status.HTTP_201_CREATED)
async def post_upload_icon(
    name: str = Form(...),
    remove_bg: bool = Form(default=False),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
) -> IconAssetOut:
    raw = await file.read()
    return await service.upload_icon_asset(db, name=name, raw_bytes=raw, remove_bg=remove_bg)


@router.get("/icons/{icon_id}/image")
def get_icon_image(
    icon_id: int,
    v: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> FileResponse:
    path = service.get_icon_image_path(db, icon_id)
    cache_header = "private, max-age=31536000, immutable" if v else "no-cache"
    return FileResponse(path=str(path), media_type="image/png", headers={"Cache-Control": cache_header})


@router.delete("/icons/{icon_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_icon(icon_id: int, db: Session = Depends(get_db)) -> Response:
    service.delete_icon_asset(db, icon_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Video Outro Library ---


@router.get("/outros", response_model=list[OutroAssetOut])
def get_outros(db: Session = Depends(get_db)) -> list[OutroAssetOut]:
    return service.list_outro_assets(db)


@router.post("/outros", response_model=OutroAssetOut, status_code=status.HTTP_201_CREATED)
async def post_upload_outro(
    name: str = Form(default=""),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
) -> OutroAssetOut:
    raw = await file.read()
    return service.upload_outro_asset(
        db,
        name=name,
        original_filename=file.filename or "outro.mp4",
        raw_bytes=raw,
    )


@router.post("/outros/from-path", response_model=OutroAssetOut, status_code=status.HTTP_201_CREATED)
def post_import_outro_from_path(
    payload: OutroFromPathRequest,
    db: Session = Depends(get_db),
) -> OutroAssetOut:
    return service.import_outro_from_path(
        db,
        name=payload.name,
        file_path=payload.file_path,
    )


@router.delete("/outros/{outro_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_outro(outro_id: int, db: Session = Depends(get_db)) -> Response:
    service.delete_outro_asset(db, outro_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Studio Presets & Test Render ---


@router.get("/presets", response_model=list[StudioPresetOut])
def get_presets(db: Session = Depends(get_db)) -> list[StudioPresetOut]:
    return service.list_presets(db)


@router.post("/presets", response_model=StudioPresetOut, status_code=status.HTTP_201_CREATED)
def post_create_preset(
    payload: StudioPresetCreate, db: Session = Depends(get_db)
) -> StudioPresetOut:
    return service.create_preset(db, payload)


@router.get("/presets/{preset_id}", response_model=StudioPresetOut)
def get_preset(preset_id: int, db: Session = Depends(get_db)) -> StudioPresetOut:
    return service.get_preset_out(db, preset_id)


@router.patch("/presets/{preset_id}", response_model=StudioPresetOut)
def patch_preset(
    preset_id: int, payload: StudioPresetUpdate, db: Session = Depends(get_db)
) -> StudioPresetOut:
    return service.update_preset(db, preset_id, payload)


@router.post("/presets/{preset_id}/duplicate", response_model=StudioPresetOut, status_code=status.HTTP_201_CREATED)
def post_duplicate_preset(preset_id: int, db: Session = Depends(get_db)) -> StudioPresetOut:
    return service.duplicate_preset(db, preset_id)


@router.delete("/presets/{preset_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_preset(preset_id: int, db: Session = Depends(get_db)) -> Response:
    service.delete_preset(db, preset_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/presets/{preset_id}/test-render", response_model=PresetTestRenderOut)
async def post_test_render_preset(
    preset_id: int,
    payload: PresetTestRenderRequest,
    db: Session = Depends(get_db),
) -> PresetTestRenderOut:
    return await service.test_render_preset(db, preset_id, payload)


@router.post(
    "/presets/{preset_id}/test-render-jobs",
    response_model=TestRenderJobOut,
    status_code=status.HTTP_202_ACCEPTED,
)
async def post_start_test_render_job(
    preset_id: int,
    payload: PresetTestRenderRequest,
    inline: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> TestRenderJobOut:
    return await service.start_test_render_job(db, preset_id, payload, inline=inline)


@router.get("/test-render-jobs/{job_id}", response_model=TestRenderJobOut)
def get_test_render_job(job_id: str) -> TestRenderJobOut:
    return service.get_test_render_job(job_id)


# --- Option 1: Batch Preset Production Jobs (Full Mode Only) ---

_FULL_FEATURE_DEPS = [Depends(require_full_features_license)]


@router.get("/jobs/batch", response_model=list[BatchRenderJobOut], dependencies=_FULL_FEATURE_DEPS)
def get_batch_jobs(
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> list[BatchRenderJobOut]:
    return pipeline.list_batch_jobs(db, limit=limit)


@router.post(
    "/jobs/batch",
    response_model=BatchRenderJobOut,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=_FULL_FEATURE_DEPS,
)
async def post_start_batch_job(
    payload: BatchRenderCreateRequest,
    inline: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> BatchRenderJobOut:
    return await pipeline.start_batch_render_job(db, payload, inline=inline)


@router.get(
    "/jobs/batch/{job_id}",
    response_model=BatchRenderJobOut,
    dependencies=_FULL_FEATURE_DEPS,
)
def get_batch_job_detail(
    job_id: int,
    db: Session = Depends(get_db),
) -> BatchRenderJobOut:
    return pipeline.get_batch_job(db, job_id)


@router.post(
    "/jobs/batch/{job_id}/cancel",
    response_model=BatchRenderJobOut,
    dependencies=_FULL_FEATURE_DEPS,
)
def post_cancel_batch_job(
    job_id: int,
    db: Session = Depends(get_db),
) -> BatchRenderJobOut:
    return pipeline.cancel_batch_render_job(db, job_id)


@router.delete(
    "/jobs/batch/{job_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=_FULL_FEATURE_DEPS,
)
def remove_batch_job(
    job_id: int,
    db: Session = Depends(get_db),
) -> Response:
    pipeline.delete_batch_job(db, job_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Option 2: Full Automation Pipeline (Reels -> Story -> Presets -> Content) ---


@router.get("/jobs/auto-pipeline", response_model=list[AutoPipelineJobOut])
def get_auto_pipeline_jobs(
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> list[AutoPipelineJobOut]:
    return auto_pipeline.list_auto_jobs(db, limit=limit)


@router.post(
    "/jobs/auto-pipeline",
    response_model=AutoPipelineJobOut,
    status_code=status.HTTP_202_ACCEPTED,
)
async def post_start_auto_pipeline_job(
    payload: AutoPipelineCreateRequest,
    inline: bool = Query(default=False),
    db: Session = Depends(get_db),
    downloader: VideoDownloader = Depends(get_video_downloader),
    fetcher: StoryHttpFetcher = Depends(get_story_fetcher),
    cms_client: CmsApiClient = Depends(get_cms_client),
) -> AutoPipelineJobOut:
    return await auto_pipeline.start_auto_pipeline_job(
        db,
        payload,
        inline=inline,
        downloader=downloader,
        fetcher=fetcher,
        cms_client=cms_client,
    )


@router.get("/jobs/auto-pipeline/{job_id}", response_model=AutoPipelineJobOut)
def get_auto_pipeline_job_detail(
    job_id: int,
    db: Session = Depends(get_db),
) -> AutoPipelineJobOut:
    return auto_pipeline.get_auto_job(db, job_id)


@router.post("/jobs/auto-pipeline/{job_id}/pause", response_model=AutoPipelineJobOut)
def post_pause_auto_pipeline_job(
    job_id: int,
    db: Session = Depends(get_db),
) -> AutoPipelineJobOut:
    return auto_pipeline.pause_auto_pipeline_job(db, job_id)


@router.post("/jobs/auto-pipeline/{job_id}/resume", response_model=AutoPipelineJobOut)
async def post_resume_auto_pipeline_job(
    job_id: int,
    payload: AutoPipelineJobResumeRequest | None = None,
    inline: bool = Query(default=False),
    db: Session = Depends(get_db),
    downloader: VideoDownloader = Depends(get_video_downloader),
    fetcher: StoryHttpFetcher = Depends(get_story_fetcher),
    cms_client: CmsApiClient = Depends(get_cms_client),
) -> AutoPipelineJobOut:
    return await auto_pipeline.resume_auto_pipeline_job(
        db,
        job_id,
        payload,
        inline=inline,
        downloader=downloader,
        fetcher=fetcher,
        cms_client=cms_client,
    )


@router.post("/jobs/auto-pipeline/{job_id}/cancel", response_model=AutoPipelineJobOut)
def post_cancel_auto_pipeline_job(
    job_id: int,
    db: Session = Depends(get_db),
) -> AutoPipelineJobOut:
    return auto_pipeline.cancel_auto_pipeline_job(db, job_id)


@router.get("/jobs/auto-pipeline/{job_id}/export-excel")
def get_export_auto_pipeline_excel(
    job_id: int,
    db: Session = Depends(get_db),
) -> Response:
    data, filename = auto_pipeline.export_auto_job_excel_bytes(db, job_id)
    encoded = quote(filename)
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f"attachment; filename=\"{filename}\"; filename*=UTF-8''{encoded}",
        },
    )


@router.post(
    "/jobs/auto-pipeline/{job_id}/export-bundle",
    response_model=ContentBundleExportResponse,
)
def post_export_auto_pipeline_bundle(
    job_id: int,
    payload: AutoPipelineBundleExportRequest,
    db: Session = Depends(get_db),
) -> ContentBundleExportResponse:
    return auto_pipeline.export_auto_job_bundle(db, job_id, payload)


@router.post(
    "/jobs/auto-pipeline/items/{item_id}/resume",
    response_model=AutoPipelineItemOut,
)
async def post_resume_auto_pipeline_item(
    item_id: int,
    payload: AutoPipelineResumeRequest,
    inline: bool = Query(default=False),
    db: Session = Depends(get_db),
    downloader: VideoDownloader = Depends(get_video_downloader),
    fetcher: StoryHttpFetcher = Depends(get_story_fetcher),
    cms_client: CmsApiClient = Depends(get_cms_client),
) -> AutoPipelineItemOut:
    return await auto_pipeline.resume_auto_pipeline_item(
        db,
        item_id,
        payload,
        inline=inline,
        downloader=downloader,
        fetcher=fetcher,
        cms_client=cms_client,
    )


@router.get("/jobs/active", response_model=ActiveStudioJobOut)
def get_active_job_status(db: Session = Depends(get_db)) -> ActiveStudioJobOut:
    info = job_guard.get_active_studio_job(db)
    if info is None:
        return ActiveStudioJobOut(active=False)
    return ActiveStudioJobOut(**info)


@router.post("/internal/electron-bridge", status_code=status.HTTP_204_NO_CONTENT)
def post_register_electron_bridge(payload: ElectronBridgeRegisterRequest) -> Response:
    set_electron_bridge_credentials(payload.url, payload.token)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/jobs/auto-pipeline/items/{item_id}/scan-comment",
    response_model=CommentScanOut,
)
async def post_scan_auto_pipeline_item_comments(
    item_id: int,
    db: Session = Depends(get_db),
) -> CommentScanOut:
    data = await auto_pipeline.scan_auto_item_comments(db, item_id)
    return CommentScanOut(**data)


@router.delete("/jobs/auto-pipeline/{job_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_auto_pipeline_job(
    job_id: int,
    db: Session = Depends(get_db),
) -> Response:
    auto_pipeline.delete_auto_job(db, job_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- AI Video Automation (TTD Ripper 1-part -> Dopie AI Muse 2) ---


@router.get("/ai-video/settings", response_model=AiVideoSettingsOut)
def get_ai_video_settings(db: Session = Depends(get_db)) -> AiVideoSettingsOut:
    return ai_video_service.get_ai_video_settings(db)


@router.put("/ai-video/settings", response_model=AiVideoSettingsOut)
def put_ai_video_settings(
    payload: AiVideoSettingsUpdate, db: Session = Depends(get_db)
) -> AiVideoSettingsOut:
    return ai_video_service.update_ai_video_settings(db, payload)


@router.get("/ai-video/dopie/status", response_model=DopieStatusOut)
async def get_dopie_status(
    refresh: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> DopieStatusOut:
    return await ai_video_service.fetch_dopie_status(db, force_refresh=refresh)


@router.post("/ai-video/dopie/estimate", response_model=DopieEstimateOut)
async def post_dopie_estimate(
    payload: DopieEstimateRequest, db: Session = Depends(get_db)
) -> DopieEstimateOut:
    return await ai_video_service.estimate_dopie_cost(db, payload)


@router.get("/ai-video/ttd/status", response_model=TtdSessionStatusOut)
async def get_ttd_status(db: Session = Depends(get_db)) -> TtdSessionStatusOut:
    return await ai_video_service.fetch_ttd_status(db)

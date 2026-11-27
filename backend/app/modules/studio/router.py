from pathlib import Path
from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.modules.studio import service
from app.modules.studio.schemas import (
    CapcutScanResultOut,
    ColorFilterOut,
    StudioSettingsOut,
    StudioSettingsUpdate,
)

router = APIRouter(prefix="/studio", tags=["Video Studio & Filters"])


@router.get("/settings", response_model=StudioSettingsOut)
def get_studio_settings(db: Session = Depends(get_db)) -> StudioSettingsOut:
    return service.get_studio_settings_out(db)


@router.patch("/settings", response_model=StudioSettingsOut)
def patch_studio_settings(
    payload: StudioSettingsUpdate, db: Session = Depends(get_db)
) -> StudioSettingsOut:
    return service.update_studio_settings(db, payload)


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

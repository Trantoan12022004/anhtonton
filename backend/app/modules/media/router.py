import asyncio
from pathlib import Path
from typing import Iterator
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy.orm import Session, sessionmaker

from app.core.database import get_db
from app.modules.media import service
from app.modules.media.downloader import VideoDownloader, get_video_downloader
from app.modules.media.schemas import (
    DownloadCreateRequest,
    DownloadJobOut,
    MediaFolderCreate,
    MediaFolderOut,
    MediaSettingsOut,
    MediaSettingsUpdate,
    VideoDeleteRequest,
    VideoDeleteResponse,
    VideoFileOut,
    VideoListResponse,
    VideoRenameRequest,
)
from app.modules.media.video_utils import guess_video_mime

router = APIRouter(prefix="/media", tags=["Media Studio"])

CHUNK_SIZE = 64 * 1024
_bg_tasks: set[asyncio.Task] = set()


def _iter_file_range(path: Path, start: int, end: int) -> Iterator[bytes]:
    with path.open("rb") as f:
        f.seek(start)
        remaining = end - start + 1
        while remaining > 0:
            chunk = f.read(min(CHUNK_SIZE, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
            yield chunk


# --- Settings ---


@router.get("/settings", response_model=MediaSettingsOut)
def get_settings(db: Session = Depends(get_db)) -> MediaSettingsOut:
    return service.get_media_settings(db)


@router.patch("/settings", response_model=MediaSettingsOut)
def patch_settings(
    payload: MediaSettingsUpdate, db: Session = Depends(get_db)
) -> MediaSettingsOut:
    return service.update_media_settings(db, payload)


# --- Folders ---


@router.get("/folders", response_model=list[MediaFolderOut])
def get_folders(db: Session = Depends(get_db)) -> list[MediaFolderOut]:
    return service.list_folders(db)


@router.post("/folders", response_model=MediaFolderOut, status_code=status.HTTP_201_CREATED)
def post_folder(payload: MediaFolderCreate, db: Session = Depends(get_db)) -> MediaFolderOut:
    return service.create_folder_bookmark(db, payload)


@router.delete("/folders/{folder_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_folder(folder_id: int, db: Session = Depends(get_db)) -> Response:
    service.delete_folder_bookmark(db, folder_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Videos ---


@router.get("/videos", response_model=VideoListResponse)
def get_videos(
    folder_id: int | None = Query(default=None),
    folder_slug: str | None = Query(default=None),
    dir_path: str | None = Query(default=None),
    search: str | None = Query(default=None),
    sort_by: str = Query(default="newest", pattern="^(newest|name|size|duration)$"),
    include_subfolders: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> VideoListResponse:
    return service.list_videos(
        db,
        folder_id=folder_id,
        folder_slug=folder_slug,
        dir_path=dir_path,
        search=search,
        sort_by=sort_by,
        include_subfolders=include_subfolders,
    )


@router.get("/videos/thumbnail")
def get_video_thumbnail(
    path: str = Query(..., min_length=1),
    v: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> FileResponse:
    thumb_path = service.get_video_thumbnail_path(db, path)
    cache_header = (
        "private, max-age=31536000, immutable" if v else "no-store, no-cache, must-revalidate"
    )
    return FileResponse(
        path=str(thumb_path),
        media_type="image/jpeg",
        headers={"Cache-Control": cache_header},
    )


@router.get("/videos/stream")
def stream_video(
    request: Request,
    path: str = Query(..., min_length=1),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    video_path = service.resolve_authorized_video_path(db, path)
    file_size = video_path.stat().st_size
    mime_type = guess_video_mime(video_path)
    range_header = request.headers.get("range")

    if range_header and range_header.lower().startswith("bytes="):
        spec = range_header[6:].split(",", 1)[0].strip()
        start_str, _, end_str = spec.partition("-")
        try:
            if start_str == "":
                suffix_len = int(end_str)
                start = max(0, file_size - suffix_len)
                end = file_size - 1
            else:
                start = int(start_str)
                end = int(end_str) if end_str else file_size - 1
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_416_REQUESTED_RANGE_NOT_SATISFIABLE,
                detail="Range header không hợp lệ.",
            ) from exc

        if start < 0 or start >= file_size or end < start:
            raise HTTPException(
                status_code=status.HTTP_416_REQUESTED_RANGE_NOT_SATISFIABLE,
                detail="Range vượt quá kích thước file.",
                headers={"Content-Range": f"bytes */{file_size}"},
            )
        end = min(end, file_size - 1)
        content_length = end - start + 1
        return StreamingResponse(
            _iter_file_range(video_path, start, end),
            status_code=status.HTTP_206_PARTIAL_CONTENT,
            media_type=mime_type,
            headers={
                "Content-Range": f"bytes {start}-{end}/{file_size}",
                "Accept-Ranges": "bytes",
                "Content-Length": str(content_length),
            },
        )

    return StreamingResponse(
        _iter_file_range(video_path, 0, max(0, file_size - 1)),
        status_code=status.HTTP_200_OK,
        media_type=mime_type,
        headers={
            "Accept-Ranges": "bytes",
            "Content-Length": str(file_size),
        },
    )


@router.patch("/videos/rename", response_model=VideoFileOut)
def patch_rename_video(
    payload: VideoRenameRequest, db: Session = Depends(get_db)
) -> VideoFileOut:
    return service.rename_video(db, payload.path, payload.new_name)


@router.post("/videos/delete", response_model=VideoDeleteResponse)
def post_delete_videos(
    payload: VideoDeleteRequest, db: Session = Depends(get_db)
) -> VideoDeleteResponse:
    return service.delete_videos(db, payload.paths)


# --- Shared Video Download API ---


@router.post("/downloads", response_model=DownloadJobOut, status_code=status.HTTP_202_ACCEPTED)
async def post_download_videos(
    payload: DownloadCreateRequest,
    inline: bool = Query(default=False),
    db: Session = Depends(get_db),
    downloader: VideoDownloader = Depends(get_video_downloader),
) -> DownloadJobOut:
    job = service.create_download_job(db, payload)
    job_id = job.id

    if inline:
        inline_factory = sessionmaker(bind=db.get_bind(), autoflush=False, autocommit=False)
        await service.run_download_job_by_id(job_id, downloader, session_factory=inline_factory)
        db.expire_all()
        return service.get_download_job(db, job_id)

    task = asyncio.create_task(service.run_download_job_by_id(job_id, downloader))
    _bg_tasks.add(task)
    task.add_done_callback(_bg_tasks.discard)
    return service.get_download_job(db, job_id)


@router.get("/downloads", response_model=list[DownloadJobOut])
def get_download_jobs(
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> list[DownloadJobOut]:
    return service.list_download_jobs(db, limit=limit)


@router.get("/downloads/{job_id}", response_model=DownloadJobOut)
def get_download_job(job_id: int, db: Session = Depends(get_db)) -> DownloadJobOut:
    return service.get_download_job(db, job_id)

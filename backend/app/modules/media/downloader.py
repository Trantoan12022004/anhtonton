import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
import shutil
import threading
from typing import Any

from app.core.config import get_settings
from app.modules.media.video_utils import VIDEO_EXTENSIONS


class VideoDownloadError(Exception):
    pass


class VideoDownloadCancelledError(VideoDownloadError):
    pass


@dataclass
class DownloadResult:
    saved_path: Path
    title: str | None = None
    caption: str | None = None
    source_id: str | None = None


ProgressCallback = Callable[[float, int, int], None]


class VideoDownloader:
    def __init__(self, ffmpeg_path: str | None = None) -> None:
        settings = get_settings()
        self.ffmpeg_path = ffmpeg_path or settings.ffmpeg_path

    def _resolve_ffmpeg_location(self) -> str | None:
        found = shutil.which(self.ffmpeg_path)
        if found:
            return str(Path(found).parent)
        p = Path(self.ffmpeg_path)
        if p.exists():
            return str(p.parent if p.is_file() else p)
        return None

    def _download_sync(
        self,
        url: str,
        output_dir: Path,
        stem_name: str,
        on_progress: ProgressCallback | None = None,
        cancel_event: threading.Event | None = None,
    ) -> DownloadResult:
        if cancel_event is not None and cancel_event.is_set():
            raise VideoDownloadCancelledError("Tiến trình tải video đã bị hủy.")
        try:
            import yt_dlp  # type: ignore[import-untyped]
        except ImportError as exc:
            raise VideoDownloadError(
                "Chưa cài đặt thư viện yt-dlp trong backend/.venv. Hãy chạy: pip install yt-dlp"
            ) from exc

        output_dir.mkdir(parents=True, exist_ok=True)
        last_reported_pct = -1.0

        def _hook(d: dict[str, Any]) -> None:
            nonlocal last_reported_pct
            if cancel_event is not None and cancel_event.is_set():
                raise VideoDownloadCancelledError("Tiến trình tải video đã bị hủy.")
            if on_progress is None:
                return
            st = d.get("status")
            if st == "downloading":
                downloaded = int(d.get("downloaded_bytes") or 0)
                total = int(d.get("total_bytes") or d.get("total_bytes_estimate") or 0)
                pct = (downloaded / total * 100.0) if total > 0 else 0.0
                pct = min(99.0, max(0.0, round(pct, 1)))
                if pct - last_reported_pct >= 4.0 or last_reported_pct < 0:
                    last_reported_pct = pct
                    on_progress(pct, downloaded, total)
            elif st == "finished":
                downloaded = int(d.get("downloaded_bytes") or d.get("total_bytes") or 0)
                on_progress(99.0, downloaded, downloaded)

        ydl_opts: dict[str, Any] = {
            "format": "bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo+bestaudio/best",
            "merge_output_format": "mp4",
            "outtmpl": str(output_dir / f"{stem_name}.%(ext)s"),
            "overwrites": True,
            "noplaylist": True,
            "quiet": True,
            "no_warnings": True,
            "retries": 3,
            "fragment_retries": 3,
            "socket_timeout": 30,
            "progress_hooks": [_hook],
        }
        ffmpeg_loc = self._resolve_ffmpeg_location()
        if ffmpeg_loc:
            ydl_opts["ffmpeg_location"] = ffmpeg_loc

        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=True)
                if info is None:
                    raise VideoDownloadError("Không thể trích xuất thông tin video từ link đã nhập.")

                expected_mp4 = output_dir / f"{stem_name}.mp4"
                saved_path: Path | None = expected_mp4 if expected_mp4.is_file() else None

                if saved_path is None:
                    req_downloads = info.get("requested_downloads") or []
                    for rd in req_downloads:
                        fp = rd.get("filepath") if isinstance(rd, dict) else None
                        if fp and Path(fp).is_file():
                            saved_path = Path(fp)
                            break

                if saved_path is None:
                    for candidate in sorted(output_dir.glob(f"{stem_name}.*")):
                        if candidate.is_file() and candidate.suffix.lower() in VIDEO_EXTENSIONS:
                            saved_path = candidate
                            break

                if saved_path is None or not saved_path.is_file():
                    raise VideoDownloadError("Tải xong nhưng không tìm thấy file video đầu ra.")

                raw_title = info.get("title")
                raw_desc = info.get("description")
                title = raw_title or raw_desc
                full_caption = raw_desc or raw_title
                source_id = info.get("id")
                return DownloadResult(
                    saved_path=saved_path.resolve(),
                    title=str(title).strip()[:300] if title else None,
                    caption=str(full_caption).strip() if full_caption else None,
                    source_id=str(source_id) if source_id else None,
                )
        except VideoDownloadCancelledError:
            for partial in output_dir.glob(f"{stem_name}.*"):
                try:
                    if partial.is_file():
                        partial.unlink(missing_ok=True)
                except OSError:
                    pass
            raise
        except VideoDownloadError:
            raise
        except Exception as exc:
            if cancel_event is not None and cancel_event.is_set():
                for partial in output_dir.glob(f"{stem_name}.*"):
                    try:
                        if partial.is_file():
                            partial.unlink(missing_ok=True)
                    except OSError:
                        pass
                raise VideoDownloadCancelledError("Tiến trình tải video đã bị hủy.") from exc
            raise VideoDownloadError(f"Lỗi tải video: {exc}") from exc

    async def download_highest_quality(
        self,
        url: str,
        output_dir: Path,
        stem_name: str,
        on_progress: ProgressCallback | None = None,
        cancel_event: threading.Event | None = None,
    ) -> DownloadResult:
        return await asyncio.to_thread(
            self._download_sync, url, output_dir, stem_name, on_progress, cancel_event
        )


def get_video_downloader() -> VideoDownloader:
    return VideoDownloader()

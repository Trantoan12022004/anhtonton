import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
import re
import shutil
import tempfile
import threading
from typing import Any
from urllib.parse import urlparse, urlunparse
import httpx

from app.core.config import get_electron_bridge_credentials, get_settings
from app.core.error_guidance import format_user_actionable_error, looks_like_story_article_url
from app.modules.media.video_utils import VIDEO_EXTENSIONS

FB_REEL_ID_RE = re.compile(r"/reels?/(\d+)", re.IGNORECASE)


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
    comments: list[str] | None = None


ProgressCallback = Callable[[float, int, int], None]


def normalize_video_download_url(raw_url: str) -> str:
    """Normalize Facebook mobile/web subdomains to www.facebook.com for better yt-dlp compatibility."""
    cleaned = (raw_url or "").strip()
    try:
        parsed = urlparse(cleaned)
    except Exception:
        return cleaned
    host = (parsed.netloc or "").lower()
    if host in ("web.facebook.com", "m.facebook.com", "mbasic.facebook.com", "touch.facebook.com"):
        return urlunparse(
            (parsed.scheme or "https", "www.facebook.com", parsed.path, parsed.params, parsed.query, "")
        )
    return cleaned


def _build_facebook_watch_fallback_url(url: str) -> str | None:
    try:
        parsed = urlparse(url)
    except Exception:
        return None
    host = (parsed.netloc or "").lower()
    if not (host == "facebook.com" or host.endswith(".facebook.com")):
        return None
    m = FB_REEL_ID_RE.search(parsed.path or "")
    if m:
        return f"https://www.facebook.com/watch/?v={m.group(1)}"
    return None


def _fetch_electron_facebook_cookies_netscape() -> str | None:
    """Fetch logged-in Facebook Netscape cookies from Electron in-app browser bridge if available."""
    bridge_url, bridge_token = get_electron_bridge_credentials()
    if not bridge_url or not bridge_token:
        return None
    try:
        resp = httpx.get(
            f"{bridge_url.rstrip('/')}/fb-cookies",
            headers={"X-Bridge-Token": bridge_token},
            timeout=5.0,
        )
        if resp.status_code != 200:
            return None
        data = resp.json()
        if isinstance(data, dict) and data.get("logged_in") and data.get("netscape_cookies"):
            return str(data["netscape_cookies"])
    except Exception:
        return None
    return None


def _translate_ytdlp_error(raw_err: str, url: str) -> str:
    msg = (raw_err or "").strip()
    low = msg.lower()

    if "unsupported url" in low:
        return format_user_actionable_error(
            f"Đường dẫn không phải link video được hỗ trợ ({url})",
            "Có thể bạn đã dán nhầm link bài viết/truyện vào ô link video. Nếu chỉ muốn cào truyện hãy dùng tab 'Cào & Đăng Truyện'; còn ở đây hãy dán link Facebook Reels (dạng https://www.facebook.com/reel/...).",
        )

    if "cannot parse data" in low or "login required" in low or "registered users" in low:
        return format_user_actionable_error(
            "Facebook không trả về dữ liệu video cho link Reels này (Reels có thể đã bị xóa, để chế độ riêng tư/giới hạn vùng, hoặc yêu cầu đăng nhập Facebook)",
            "Hãy bấm vào link để kiểm tra xem video còn xem được không, hoặc bấm nút 'Đăng nhập Facebook' trong ứng dụng (trình duyệt tích hợp) rồi bấm Chạy lại.",
        )

    if "private video" in low or "this video is unavailable" in low or "video unavailable" in low:
        return format_user_actionable_error(
            "Video không khả dụng hoặc đang ở chế độ riêng tư",
            "Kiểm tra lại xem đường dẫn video có còn tồn tại công khai không.",
        )

    return f"Lỗi tải video: {msg}"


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

    def _run_ytdlp_once(
        self,
        yt_dlp: Any,
        *,
        target_url: str,
        output_dir: Path,
        stem_name: str,
        progress_hook: Callable[[dict[str, Any]], None],
        cookiefile_path: Path | None = None,
    ) -> DownloadResult:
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
            "progress_hooks": [progress_hook],
        }
        ffmpeg_loc = self._resolve_ffmpeg_location()
        if ffmpeg_loc:
            ydl_opts["ffmpeg_location"] = ffmpeg_loc
        if cookiefile_path is not None and cookiefile_path.is_file():
            ydl_opts["cookiefile"] = str(cookiefile_path)

        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(target_url, download=True)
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
            raw_comments = info.get("comments") or []
            extracted_comments: list[str] = []
            if isinstance(raw_comments, list):
                for c in raw_comments[:20]:
                    if isinstance(c, dict) and c.get("text"):
                        extracted_comments.append(str(c["text"]).strip())
                    elif isinstance(c, str) and c.strip():
                        extracted_comments.append(c.strip())

            return DownloadResult(
                saved_path=saved_path.resolve(),
                title=str(title).strip()[:300] if title else None,
                caption=str(full_caption).strip() if full_caption else None,
                source_id=str(source_id) if source_id else None,
                comments=extracted_comments or None,
            )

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

        if looks_like_story_article_url(url):
            raise VideoDownloadError(
                format_user_actionable_error(
                    f"Link '{url}' là trang bài viết/truyện, không phải link video",
                    "Nếu bạn muốn cào truyện hãy dùng tab 'Cào & Đăng Truyện'; còn ở đây hãy dán link Facebook Reels (dạng https://www.facebook.com/reel/...).",
                )
            )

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

        normalized_url = normalize_video_download_url(url)
        candidate_urls = [normalized_url]
        fb_watch_alt = _build_facebook_watch_fallback_url(normalized_url)
        if fb_watch_alt and fb_watch_alt not in candidate_urls:
            candidate_urls.append(fb_watch_alt)

        tmp_cookie_file: Path | None = None
        last_raw_err = ""
        try:
            # Pass 1: try anonymous download across candidate URLs
            for cand_idx, cand_url in enumerate(candidate_urls):
                try:
                    return self._run_ytdlp_once(
                        yt_dlp,
                        target_url=cand_url,
                        output_dir=output_dir,
                        stem_name=stem_name,
                        progress_hook=_hook,
                    )
                except VideoDownloadCancelledError:
                    raise
                except Exception as exc:
                    if cancel_event is not None and cancel_event.is_set():
                        raise VideoDownloadCancelledError("Tiến trình tải video đã bị hủy.") from exc
                    last_raw_err = str(exc)
                    # Only try /watch/?v= fallback if it looks like a Facebook parse/format issue
                    if cand_idx == 0 and len(candidate_urls) > 1 and (
                        "cannot parse data" in last_raw_err.lower() or "no video formats" in last_raw_err.lower()
                    ):
                        continue
                    break

            # Pass 2: if Facebook login/parse error and user logged into Facebook in Electron in-app browser, retry with cookies
            low_err = last_raw_err.lower()
            if fb_watch_alt is not None and (
                "cannot parse data" in low_err or "login" in low_err or "registered users" in low_err
            ):
                cookies_txt = _fetch_electron_facebook_cookies_netscape()
                if cookies_txt:
                    with tempfile.NamedTemporaryFile(
                        mode="w",
                        encoding="utf-8",
                        prefix="fb_cookies_",
                        suffix=".txt",
                        delete=False,
                    ) as fh:
                        fh.write(cookies_txt)
                        tmp_cookie_file = Path(fh.name)
                    try:
                        return self._run_ytdlp_once(
                            yt_dlp,
                            target_url=normalized_url,
                            output_dir=output_dir,
                            stem_name=stem_name,
                            progress_hook=_hook,
                            cookiefile_path=tmp_cookie_file,
                        )
                    except VideoDownloadCancelledError:
                        raise
                    except Exception as exc2:
                        if cancel_event is not None and cancel_event.is_set():
                            raise VideoDownloadCancelledError("Tiến trình tải video đã bị hủy.") from exc2
                        last_raw_err = str(exc2)

            raise VideoDownloadError(_translate_ytdlp_error(last_raw_err, url))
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
        finally:
            if tmp_cookie_file is not None:
                try:
                    tmp_cookie_file.unlink(missing_ok=True)
                except OSError:
                    pass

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

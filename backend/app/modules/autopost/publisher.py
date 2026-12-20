import asyncio
from dataclasses import dataclass
from pathlib import Path
import time
from typing import Any, Callable, Literal
import httpx

from app.core.config import get_settings
from app.core.meta_rate_guard import (
    AUTH_FATAL_ERROR_CODES,
    CIRCUIT_BREAKER_ERROR_CODES,
    ensure_token_ready,
    inspect_response_usage,
    is_action_block_368,
    is_circuit_breaker_error,
    is_page_impersonation_denied_error,
    is_page_suspended_or_inaccessible_error,
    record_meta_error,
)
from app.core.proxy import (
    ProxyConfigurationError,
    build_meta_httpx_kwargs,
    format_meta_proxy_network_error,
)
from app.modules.facebook.graph_client import MetaGraphError, format_meta_http_error


TOKEN_ERROR_CODES = {190, 102, 10, 200, 4, 17, 32, 368, 613}
PAGE_ERROR_CODES = {1346001, 1363030, 1363047, 1373001, 2069019}
TRANSIENT_HTTP_STATUS_CODES = frozenset({500, 502, 503, 504})
DEFAULT_UPLOAD_RETRY_DELAYS: tuple[float, ...] = (5.0, 10.0)


@dataclass
class PublishedReelResult:
    fb_reel_id: str
    permalink_url: str
    fb_post_id: str | None = None


def is_meta_368_error(exc: MetaGraphError) -> bool:
    """Return True if the error is specifically Meta #368 (may be page/content-level or token-level)."""
    return is_action_block_368(exc)


def should_halt_campaign(exc: MetaGraphError) -> bool:
    """Return True when Meta returns #368 / rate-limit / usage cooldown / fatal auth errors.

    Never halts the campaign for Page-specific suspended/inaccessible or single-page impersonation errors.
    """
    if is_page_suspended_or_inaccessible_error(exc) or is_page_impersonation_denied_error(exc):
        return False
    if is_circuit_breaker_error(exc):
        return True
    if exc.code in AUTH_FATAL_ERROR_CODES:
        return True
    return False


def classify_publish_error(
    exc: MetaGraphError,
) -> Literal["token_error", "page_suspended", "page_access_lost", "page_error", "transient"]:
    """Classify Meta Graph API publishing failures into Token-level, Page-suspended, Page-access-lost, Page-level, or transient errors."""
    msg = (exc.message or "").lower()
    err_type = (exc.error_type or "").lower()

    # Check Page-specific suspended/inaccessible & impersonation-denied FIRST (Meta reuses code #190 for these!)
    if is_page_suspended_or_inaccessible_error(exc):
        return "page_suspended"
    if is_page_impersonation_denied_error(exc):
        return "page_access_lost"

    if is_circuit_breaker_error(exc):
        return "token_error"

    if exc.code in TOKEN_ERROR_CODES or "oauthexception" in err_type:
        if exc.code in {190, 102, 463, 467} or "access token" in msg or "session has expired" in msg:
            return "token_error"
        if exc.code in {10, 200}:
            if "page" in msg and ("restricted" in msg or "blocked" in msg):
                return "page_error"
            return "token_error"

    if (
        exc.code in PAGE_ERROR_CODES
        or "community standards" in msg
        or "page is restricted" in msg
        or "policy" in msg
        or "cannot post" in msg
    ):
        return "page_error"

    if exc.status_code is not None and exc.status_code >= 500:
        return "transient"
    if "timeout" in msg or "lỗi mạng" in msg or "connection" in msg or "proxy" in msg:
        return "transient"

    if exc.code is not None:
        return "page_error"
    return "transient"


class MetaReelsPublisher:
    """Official Meta Graph API Reels Publishing (3-phase) + First Comment client with Rate Guard."""

    def __init__(
        self,
        graph_version: str | None = None,
        timeout: float = 240.0,
        *,
        retry_delays: tuple[float, ...] = DEFAULT_UPLOAD_RETRY_DELAYS,
    ) -> None:
        settings = get_settings()
        self.graph_version = (graph_version or settings.meta_reels_graph_api_version).strip()
        self.base_url = f"https://graph.facebook.com/{self.graph_version}"
        self.rupload_base = f"https://rupload.facebook.com/video-upload/{self.graph_version}"
        self.timeout = timeout
        self.retry_delays = tuple(retry_delays)
        self._client: httpx.AsyncClient | None = None
        self._client_proxy_gen: int | None = None
        self._active_proxy_label: str | None = None

    def _build_timeout(self) -> httpx.Timeout:
        rw_timeout = max(5.0, float(self.timeout))
        connect_timeout = min(30.0, rw_timeout)
        return httpx.Timeout(
            connect=connect_timeout,
            read=rw_timeout,
            write=rw_timeout,
            pool=connect_timeout,
        )

    def _get_client(self) -> httpx.AsyncClient:
        try:
            proxy_kwargs, proxy_gen, proxy_label = build_meta_httpx_kwargs()
        except ProxyConfigurationError as exc:
            raise MetaGraphError(str(exc)) from exc

        needs_recreate = (
            self._client is None
            or self._client.is_closed
            or (self._client_proxy_gen is not None and self._client_proxy_gen != proxy_gen)
            or (bool(proxy_kwargs) and self._client_proxy_gen != proxy_gen)
        )
        if needs_recreate:
            self._client = httpx.AsyncClient(timeout=self._build_timeout(), **proxy_kwargs)
            self._client_proxy_gen = proxy_gen
            self._active_proxy_label = proxy_label
        else:
            self._active_proxy_label = proxy_label
        return self._client

    async def aclose(self) -> None:
        if self._client is not None and not self._client.is_closed:
            await self._client.aclose()
        self._client = None
        self._client_proxy_gen = None
        self._active_proxy_label = None

    def _parse(self, response: httpx.Response) -> dict[str, Any]:
        try:
            payload = response.json()
        except ValueError:
            payload = {}
        if isinstance(payload, dict) and "error" in payload:
            err = payload["error"]
            if isinstance(err, dict):
                raise MetaGraphError(
                    message=str(err.get("message") or "Meta Reels API error"),
                    code=err.get("code"),
                    subcode=err.get("error_subcode"),
                    error_type=err.get("type"),
                    status_code=response.status_code,
                )
            raise MetaGraphError(message=str(err), status_code=response.status_code)
        if response.is_error:
            raise MetaGraphError(
                message=format_meta_http_error(response.status_code, response.text),
                status_code=response.status_code,
            )
        return payload if isinstance(payload, dict) else {"data": payload}

    async def publish_reel(
        self,
        page_access_token: str,
        fb_page_id: str,
        video_path: Path,
        description: str,
        *,
        is_ai_generated: bool = False,
        defer_368_breaker: bool = False,
        on_progress: Callable[[str, int, float | None, str], None] | None = None,
    ) -> PublishedReelResult:
        if not video_path.is_file():
            raise MetaGraphError(f"Không tìm thấy file video trên ổ đĩa: {video_path}")

        file_size = video_path.stat().st_size
        if file_size <= 0:
            raise MetaGraphError(f"File video rỗng (0 bytes): {video_path}")

        def _emit(stage: str, pct: int, eta: float | None, label: str) -> None:
            if on_progress is not None:
                try:
                    on_progress(stage, max(0, min(100, int(pct))), eta, label)
                except Exception:
                    pass

        ensure_token_ready(page_access_token)
        auth_headers = {"Authorization": f"Bearer {page_access_token}"}

        def _is_retryable_network_exc(exc: Exception) -> bool:
            low = str(exc).lower()
            if "407" in low or "proxy authentication" in low:
                return False
            return True

        def _is_retryable_meta_exc(exc: MetaGraphError) -> bool:
            if is_circuit_breaker_error(exc) or exc.is_auth_error:
                return False
            return exc.status_code in TRANSIENT_HTTP_STATUS_CODES

        # Read video bytes once before entering start+upload retry loop
        video_bytes = await asyncio.to_thread(video_path.read_bytes)
        total_mb = file_size / (1024 * 1024)

        # Phase 1 (Start) + Phase 2 (Upload Binary): safe to retry fresh on network / 5xx errors
        # because the Reel is NOT published on the Page until Phase 3 (finish).
        max_upload_attempts = 1 + len(self.retry_delays)
        video_id = ""
        for attempt in range(max_upload_attempts):
            if attempt > 0:
                wait_s = self.retry_delays[min(attempt - 1, len(self.retry_delays) - 1)]
                _emit(
                    "uploading_binary",
                    8,
                    wait_s,
                    f"Meta tạm bận / lỗi mạng — tự thử lại lần {attempt + 1}/{max_upload_attempts} sau {int(round(wait_s))}s...",
                )
                if self._client_proxy_gen is not None:
                    await self.aclose()
                if wait_s > 0:
                    await asyncio.sleep(wait_s)

            ensure_token_ready(page_access_token)
            client = self._get_client()

            # Phase 1: Start Reels upload session
            _emit(
                "start",
                8,
                None,
                "Khởi tạo phiên tải Reels..."
                if attempt == 0
                else f"Khởi tạo lại phiên tải Reels (lần {attempt + 1}/{max_upload_attempts})...",
            )
            try:
                r_start = await client.post(
                    f"{self.base_url}/{fb_page_id}/video_reels",
                    headers=auth_headers,
                    data={"upload_phase": "start"},
                )
            except (httpx.TimeoutException, httpx.HTTPError) as exc:
                err = MetaGraphError(
                    format_meta_proxy_network_error(
                        exc, self._active_proxy_label, "khởi tạo phiên tải Reels"
                    )
                )
                if attempt + 1 < max_upload_attempts and _is_retryable_network_exc(exc):
                    continue
                raise err from exc

            inspect_response_usage(page_access_token, r_start.headers)
            try:
                start_data = self._parse(r_start)
            except MetaGraphError as exc:
                record_meta_error(page_access_token, exc, trip_on_368=not defer_368_breaker)
                if attempt + 1 < max_upload_attempts and _is_retryable_meta_exc(exc):
                    continue
                raise

            video_id = str(start_data.get("video_id") or "").strip()
            upload_url = (
                str(start_data.get("upload_url") or "").strip() or f"{self.rupload_base}/{video_id}"
            )
            if not video_id:
                raise MetaGraphError("Meta không trả về video_id khi khởi tạo upload Reels.")

            # Phase 2: Stream binary chunks to rupload.facebook.com with explicit Content-Length
            upload_t0 = time.monotonic()
            _emit("uploading_binary", 12, None, f"Đang tải video (0.0/{total_mb:.1f} MB)")

            async def _stream_video_chunks():
                chunk_size = 256 * 1024
                sent = 0
                view = memoryview(video_bytes)
                while sent < file_size:
                    end = min(sent + chunk_size, file_size)
                    chunk = bytes(view[sent:end])
                    sent = end
                    elapsed = max(0.05, time.monotonic() - upload_t0)
                    bps = sent / elapsed
                    rem_upload_s = max(0.0, (file_size - sent) / bps) if bps > 0 else None
                    eta_total = (rem_upload_s + 5.0) if rem_upload_s is not None else None
                    pct = 12 + int((sent / file_size) * 73)
                    _emit(
                        "uploading_binary",
                        min(85, pct),
                        eta_total,
                        f"Đang tải video ({sent / (1024 * 1024):.1f}/{total_mb:.1f} MB)",
                    )
                    yield chunk

            try:
                r_upload = await client.post(
                    upload_url,
                    headers={
                        "Authorization": f"OAuth {page_access_token}",
                        "offset": "0",
                        "file_size": str(file_size),
                        "Content-Length": str(file_size),
                        "Content-Type": "application/octet-stream",
                    },
                    content=_stream_video_chunks(),
                )
            except (httpx.TimeoutException, httpx.HTTPError) as exc:
                err = MetaGraphError(
                    format_meta_proxy_network_error(
                        exc, self._active_proxy_label, "upload binary Reels lên Meta"
                    )
                )
                if attempt + 1 < max_upload_attempts and _is_retryable_network_exc(exc):
                    continue
                raise err from exc

            inspect_response_usage(page_access_token, r_upload.headers)
            try:
                upload_data = self._parse(r_upload)
            except MetaGraphError as exc:
                record_meta_error(page_access_token, exc, trip_on_368=not defer_368_breaker)
                if attempt + 1 < max_upload_attempts and _is_retryable_meta_exc(exc):
                    continue
                raise
            if upload_data.get("success") is False:
                raise MetaGraphError(f"Upload binary Reels thất bại: {upload_data}")
            break

        # Phase 3: Finish & Publish Reel (retry once only on explicit HTTP 502/503 edge overload)
        finish_payload: dict[str, str] = {
            "upload_phase": "finish",
            "video_id": video_id,
            "video_state": "PUBLISHED",
            "description": description or "",
        }
        if is_ai_generated:
            finish_payload["is_ai_generated"] = "true"

        max_finish_attempts = 2 if self.retry_delays else 1
        finish_data: dict[str, Any] = {}
        for f_attempt in range(max_finish_attempts):
            if f_attempt > 0:
                wait_s = self.retry_delays[0]
                _emit(
                    "publishing",
                    88,
                    wait_s + 5.0,
                    f"Server Meta tạm bận — đang xác nhận xuất bản lại sau {int(round(wait_s))}s...",
                )
                if wait_s > 0:
                    await asyncio.sleep(wait_s)
            else:
                _emit("publishing", 88, 5.0, "Đang xuất bản Reels lên Fanpage...")

            ensure_token_ready(page_access_token)
            client = self._get_client()
            try:
                r_finish = await client.post(
                    f"{self.base_url}/{fb_page_id}/video_reels",
                    headers=auth_headers,
                    data=finish_payload,
                )
            except (httpx.TimeoutException, httpx.HTTPError) as exc:
                raise MetaGraphError(
                    format_meta_proxy_network_error(
                        exc, self._active_proxy_label, "xác nhận xuất bản Reels"
                    )
                ) from exc

            inspect_response_usage(page_access_token, r_finish.headers)
            try:
                finish_data = self._parse(r_finish)
                break
            except MetaGraphError as exc:
                record_meta_error(page_access_token, exc, trip_on_368=not defer_368_breaker)
                if (
                    f_attempt + 1 < max_finish_attempts
                    and exc.status_code in {502, 503}
                    and not is_circuit_breaker_error(exc)
                ):
                    continue
                raise

        final_video_id = str(finish_data.get("video_id") or video_id).strip()
        raw_post_id = str(finish_data.get("post_id") or "").strip()
        full_post_id: str | None = None
        if raw_post_id:
            full_post_id = raw_post_id if "_" in raw_post_id else f"{fb_page_id}_{raw_post_id}"

        _emit("done", 100, 0.0, "Đã đăng thành công")
        return PublishedReelResult(
            fb_reel_id=final_video_id,
            permalink_url=f"https://www.facebook.com/reel/{final_video_id}",
            fb_post_id=full_post_id,
        )

    async def post_first_comment(
        self,
        page_access_token: str,
        fb_video_id: str,
        message: str,
        *,
        fb_page_id: str | None = None,
        fb_post_id: str | None = None,
        defer_368_breaker: bool = False,
        on_progress: Callable[[str, int, float | None, str], None] | None = None,
    ) -> str:
        """Post the first comment with at most 2 attempts (only retrying transient/processing errors)."""
        def _emit(stage: str, pct: int, eta: float | None, label: str) -> None:
            if on_progress is not None:
                try:
                    on_progress(stage, max(0, min(100, int(pct))), eta, label)
                except Exception:
                    pass

        ensure_token_ready(page_access_token)
        client = self._get_client()
        auth_headers = {"Authorization": f"Bearer {page_access_token}"}
        last_exc: Exception | None = None

        targets: list[str] = []
        if fb_video_id and fb_video_id.strip():
            targets.append(fb_video_id.strip())
        if fb_post_id and fb_post_id.strip():
            norm_post = (
                fb_post_id.strip()
                if ("_" in fb_post_id or not fb_page_id)
                else f"{fb_page_id}_{fb_post_id.strip()}"
            )
            if norm_post not in targets:
                targets.append(norm_post)
        if fb_page_id and fb_video_id and "_" not in fb_video_id:
            composite = f"{fb_page_id}_{fb_video_id.strip()}"
            if composite not in targets:
                targets.append(composite)

        max_attempts = 2
        for attempt in range(max_attempts):
            if attempt > 0:
                _emit("commenting_retry", 55, 7.0, "Đang chờ 5s thử gửi bình luận lại...")
                await asyncio.sleep(5.0)
            _emit(
                "commenting",
                25 if attempt == 0 else 75,
                3.0 if attempt == 0 else 2.0,
                "Đang gửi bình luận Chương 1..." if attempt == 0 else "Đang thử lại bình luận (lần 2)...",
            )
            for idx, target_id in enumerate(targets):
                ensure_token_ready(page_access_token)
                try:
                    resp = await client.post(
                        f"{self.base_url}/{target_id}/comments",
                        headers=auth_headers,
                        data={"message": message},
                    )
                    inspect_response_usage(page_access_token, resp.headers)
                    data = self._parse(resp)
                    cid = str(data.get("id") or "")
                    _emit("done", 100, 0.0, "Đã bình luận")
                    return cid or "ok"
                except MetaGraphError as exc:
                    record_meta_error(page_access_token, exc, trip_on_368=not defer_368_breaker)
                    last_exc = exc
                    # Code #12 means bare post_id hit deprecated statuses API -> fall back to composite target
                    if exc.code == 12 and idx + 1 < len(targets):
                        continue
                    # Immediately stop on hard auth, permission, policy, or circuit-breaker errors
                    if (
                        is_circuit_breaker_error(exc)
                        or exc.code in CIRCUIT_BREAKER_ERROR_CODES
                        or exc.code in AUTH_FATAL_ERROR_CODES
                        or exc.code in {10, 200}
                    ):
                        raise
                    # Only retry transient / processing errors on next attempt (avoid spamming all targets)
                    break
                except httpx.HTTPError as exc:
                    last_exc = MetaGraphError(
                        format_meta_proxy_network_error(exc, self._active_proxy_label, "gửi bình luận đầu tiên")
                    )
                    break

        if isinstance(last_exc, MetaGraphError):
            raise last_exc
        raise MetaGraphError("Không thể đăng bình luận đầu tiên sau 2 lần thử.")

    async def update_page_avatar(
        self,
        page_access_token: str,
        fb_page_id: str,
        image_path: Path,
    ) -> str | None:
        """Upload a local JPEG/PNG image as the Facebook Page profile picture via Graph API."""
        if not image_path.is_file():
            raise MetaGraphError(f"Không tìm thấy file ảnh Avatar trên ổ đĩa: {image_path}")
        image_bytes = await asyncio.to_thread(image_path.read_bytes)
        if not image_bytes:
            raise MetaGraphError("File ảnh Avatar rỗng (0 bytes).")

        ensure_token_ready(page_access_token)
        client = self._get_client()
        auth_headers = {"Authorization": f"Bearer {page_access_token}"}

        try:
            resp = await client.post(
                f"{self.base_url}/{fb_page_id}/picture",
                headers=auth_headers,
                files={"source": (image_path.name or "avatar.jpg", image_bytes, "image/jpeg")},
            )
        except (httpx.TimeoutException, httpx.HTTPError) as exc:
            raise MetaGraphError(
                format_meta_proxy_network_error(exc, self._active_proxy_label, "đổi ảnh đại diện Fanpage")
            ) from exc

        inspect_response_usage(page_access_token, resp.headers)
        try:
            data = self._parse(resp)
        except MetaGraphError as exc:
            record_meta_error(page_access_token, exc)
            raise

        if data.get("success") is False:
            raise MetaGraphError(f"Meta từ chối cập nhật ảnh đại diện Fanpage: {data}")

        # Best-effort fetch updated avatar URL so local UI refreshes immediately
        try:
            r_pic = await client.get(
                f"{self.base_url}/{fb_page_id}",
                headers=auth_headers,
                params={"fields": "picture.width(128).height(128){url}"},
            )
            inspect_response_usage(page_access_token, r_pic.headers)
            pic_data = self._parse(r_pic)
            pic_url = ((pic_data.get("picture") or {}).get("data") or {}).get("url")
            if isinstance(pic_url, str) and pic_url.strip():
                return pic_url.strip()
        except Exception:
            pass
        return None


def get_reels_publisher() -> MetaReelsPublisher:
    return MetaReelsPublisher()

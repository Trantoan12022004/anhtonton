import asyncio
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal
import httpx

from app.core.config import get_settings
from app.modules.facebook.graph_client import MetaGraphError


TOKEN_ERROR_CODES = {190, 102, 10, 200, 4, 17, 32, 613}
PAGE_ERROR_CODES = {368, 1346001, 1363030, 1363047, 1373001, 2069019}


@dataclass
class PublishedReelResult:
    fb_reel_id: str
    permalink_url: str
    fb_post_id: str | None = None


def classify_publish_error(exc: MetaGraphError) -> Literal["token_error", "page_error", "transient"]:
    """Classify Meta Graph API publishing failures into Token-level, Page-level, or transient errors."""
    msg = (exc.message or "").lower()
    err_type = (exc.error_type or "").lower()

    if exc.code in TOKEN_ERROR_CODES or "oauthexception" in err_type:
        # Distinguish page-specific restriction messages that also surface under OAuthException
        if exc.code == 368 or "temporarily blocked" in msg or "community standards" in msg:
            return "page_error"
        if exc.code in {190, 102, 4, 17, 32, 613} or "access token" in msg or "session has expired" in msg:
            return "token_error"
        if exc.code in {10, 200}:
            if "page" in msg and ("restricted" in msg or "blocked" in msg):
                return "page_error"
            return "token_error"

    if (
        exc.code in PAGE_ERROR_CODES
        or "temporarily blocked" in msg
        or "community standards" in msg
        or "page is restricted" in msg
        or "spam" in msg
        or "policy" in msg
        or "cannot post" in msg
    ):
        return "page_error"

    if exc.status_code is not None and exc.status_code >= 500:
        return "transient"
    if "timeout" in msg or "lỗi mạng" in msg or "connection" in msg:
        return "transient"

    # Non-5xx Graph error on a specific page upload/publish defaults to page_error so user can verify-unlock
    if exc.code is not None:
        return "page_error"
    return "transient"


class MetaReelsPublisher:
    """Official Meta Graph API Reels Publishing (3-phase) + First Comment client."""

    def __init__(self, graph_version: str | None = None, timeout: float = 120.0) -> None:
        settings = get_settings()
        self.graph_version = (graph_version or settings.meta_graph_api_version).strip()
        self.base_url = f"https://graph.facebook.com/{self.graph_version}"
        self.rupload_base = f"https://rupload.facebook.com/video-upload/{self.graph_version}"
        self.timeout = timeout
        self._client: httpx.AsyncClient | None = None

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(timeout=self.timeout)
        return self._client

    async def aclose(self) -> None:
        if self._client is not None and not self._client.is_closed:
            await self._client.aclose()
        self._client = None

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
                message=f"HTTP {response.status_code}: {response.text[:300]}",
                status_code=response.status_code,
            )
        return payload if isinstance(payload, dict) else {"data": payload}

    async def publish_reel(
        self,
        page_access_token: str,
        fb_page_id: str,
        video_path: Path,
        description: str,
    ) -> PublishedReelResult:
        if not video_path.is_file():
            raise MetaGraphError(f"Không tìm thấy file video trên ổ đĩa: {video_path}")

        file_size = video_path.stat().st_size
        if file_size <= 0:
            raise MetaGraphError(f"File video rỗng (0 bytes): {video_path}")

        client = self._get_client()
        auth_headers = {"Authorization": f"Bearer {page_access_token}"}

        # Phase 1: Start Reels upload session
        try:
            r_start = await client.post(
                f"{self.base_url}/{fb_page_id}/video_reels",
                headers=auth_headers,
                data={"upload_phase": "start"},
            )
        except httpx.TimeoutException as exc:
            raise MetaGraphError("Timeout khi khởi tạo phiên tải Reels lên Meta.") from exc
        except httpx.HTTPError as exc:
            raise MetaGraphError(f"Lỗi mạng khi khởi tạo phiên tải Reels: {exc}") from exc

        start_data = self._parse(r_start)
        video_id = str(start_data.get("video_id") or "").strip()
        upload_url = str(start_data.get("upload_url") or "").strip() or f"{self.rupload_base}/{video_id}"
        if not video_id:
            raise MetaGraphError("Meta không trả về video_id khi khởi tạo upload Reels.")

        # Phase 2: Upload binary to rupload.facebook.com
        video_bytes = await asyncio.to_thread(video_path.read_bytes)
        try:
            r_upload = await client.post(
                upload_url,
                headers={
                    "Authorization": f"OAuth {page_access_token}",
                    "offset": "0",
                    "file_size": str(file_size),
                    "Content-Type": "application/octet-stream",
                },
                content=video_bytes,
            )
        except httpx.TimeoutException as exc:
            raise MetaGraphError("Timeout khi tải file video lên máy chủ rupload của Meta.") from exc
        except httpx.HTTPError as exc:
            raise MetaGraphError(f"Lỗi mạng khi upload binary Reels: {exc}") from exc

        upload_data = self._parse(r_upload)
        if upload_data.get("success") is False:
            raise MetaGraphError(f"Upload binary Reels thất bại: {upload_data}")

        # Phase 3: Finish & Publish Reel
        try:
            r_finish = await client.post(
                f"{self.base_url}/{fb_page_id}/video_reels",
                headers=auth_headers,
                data={
                    "upload_phase": "finish",
                    "video_id": video_id,
                    "video_state": "PUBLISHED",
                    "description": description or "",
                },
            )
        except httpx.TimeoutException as exc:
            raise MetaGraphError("Timeout khi xác nhận xuất bản Reels trên Meta.") from exc
        except httpx.HTTPError as exc:
            raise MetaGraphError(f"Lỗi mạng khi xuất bản Reels: {exc}") from exc

        finish_data = self._parse(r_finish)
        # IMPORTANT: Always keep the real Reel video_id (from Phase 1 / finish.video_id).
        # Meta's finish endpoint often returns only {"success": true, "post_id": "<short_id>"}:
        # calling /{short_post_id}/comments fails with (#12) deprecated singular statuses API,
        # whereas /{video_id}/comments and /{fb_page_id}_{post_id}/comments both work!
        final_video_id = str(finish_data.get("video_id") or video_id).strip()
        raw_post_id = str(finish_data.get("post_id") or "").strip()
        full_post_id: str | None = None
        if raw_post_id:
            full_post_id = raw_post_id if "_" in raw_post_id else f"{fb_page_id}_{raw_post_id}"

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
    ) -> str:
        """Post the first comment (e.g. 'FULL STORY: <link>') with retries & Page Post ID fallback."""
        client = self._get_client()
        auth_headers = {"Authorization": f"Bearer {page_access_token}"}
        last_exc: Exception | None = None

        # Candidate target IDs:
        # 1) Real video_id (works for Reels directly)
        # 2) Full Page Post ID ({fb_page_id}_{post_id}) if provided by finish response
        # 3) Legacy fallback: if fb_video_id was actually a bare post_id (causes Meta #12), try {fb_page_id}_{fb_video_id}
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

        for attempt in range(3):
            if attempt > 0:
                await asyncio.sleep(3.0 * attempt)
            for target_id in targets:
                try:
                    resp = await client.post(
                        f"{self.base_url}/{target_id}/comments",
                        headers=auth_headers,
                        data={"message": message},
                    )
                    data = self._parse(resp)
                    cid = str(data.get("id") or "")
                    return cid or "ok"
                except MetaGraphError as exc:
                    last_exc = exc
                    # Code #12 means bare post_id hit deprecated statuses API -> immediately try next target ({page_id}_{post_id})
                    if exc.code == 12:
                        continue
                    # Don't retry hard auth/restriction errors
                    if exc.code in {190, 102, 200, 10, 368}:
                        raise
                    # For other transient/processing errors (e.g. Reel still finalizing), try next target then backoff
                    continue
                except httpx.HTTPError as exc:
                    last_exc = MetaGraphError(f"Lỗi mạng khi gửi bình luận đầu tiên: {exc}")

        if isinstance(last_exc, MetaGraphError):
            raise last_exc
        raise MetaGraphError("Không thể đăng bình luận đầu tiên sau 3 lần thử.")


def get_reels_publisher() -> MetaReelsPublisher:
    return MetaReelsPublisher()

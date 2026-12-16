from dataclasses import dataclass, field
from typing import Any
import httpx

from app.core.config import get_settings
from app.core.meta_rate_guard import (
    ensure_token_ready,
    inspect_response_usage,
    record_meta_error,
)
from app.core.proxy import (
    ProxyConfigurationError,
    build_meta_httpx_kwargs,
    format_meta_proxy_network_error,
)

CANDIDATE_INSIGHTS_METRICS = [
    "page_post_engagements",
    "page_views_total",
    "page_daily_follows_unique",
    "page_impressions_unique",
]

AUTH_OR_PERMISSION_ERROR_CODES = {10, 190, 200, 102, 463, 467}


def format_meta_http_error(status_code: int, body_text: str) -> str:
    """Format non-JSON HTTP error bodies (especially Meta HTML 502/503/504 pages) cleanly."""
    snippet = (body_text or "").strip()
    head = snippet[:250].lower()
    is_html = "<html" in head or "<!doctype" in head or "<head" in head or "<title" in head
    if is_html or status_code in (502, 503, 504):
        if status_code == 502:
            return "Server Meta tạm thời lỗi cổng kết nối (HTTP 502 Bad Gateway). Vui lòng thử lại sau ít phút."
        if status_code == 503:
            return "Server Meta tạm thời quá tải hoặc đang bảo trì (HTTP 503 Service Unavailable). Vui lòng thử lại sau ít phút."
        if status_code == 504:
            return "Server Meta phản hồi quá thời gian chờ (HTTP 504 Gateway Timeout). Vui lòng thử lại sau ít phút."
        if status_code >= 500:
            return f"Server Meta tạm thời gặp sự cố (HTTP {status_code}). Vui lòng thử lại sau ít phút."
        return f"Meta trả về trang lỗi HTTP {status_code} (không phải JSON)."
    if not snippet:
        return f"HTTP {status_code} (Meta trả về phản hồi rỗng)."
    return f"HTTP {status_code}: {snippet[:300]}"


class MetaGraphError(Exception):
    def __init__(
        self,
        message: str,
        code: int | None = None,
        subcode: int | None = None,
        error_type: str | None = None,
        status_code: int | None = None,
        *,
        is_rate_limit: bool = False,
        retry_after_seconds: int | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.subcode = subcode
        self.error_type = error_type
        self.status_code = status_code
        self.is_rate_limit = is_rate_limit
        self.retry_after_seconds = retry_after_seconds

    @property
    def is_auth_error(self) -> bool:
        return self.code in AUTH_OR_PERMISSION_ERROR_CODES or self.status_code in (401, 403)

    def format_short(self) -> str:
        prefix = f"[Meta #{self.code}] " if self.code is not None else "[Meta API] "
        return f"{prefix}{self.message}"


@dataclass
class MetaSystemUser:
    id: str
    name: str


@dataclass
class MetaManagedPage:
    fb_page_id: str
    name: str
    access_token: str
    category: str | None = None
    avatar_url: str | None = None
    followers_count: int = 0
    fan_count: int = 0
    tasks: list[str] = field(default_factory=list)


@dataclass
class MetaInsightsProbe:
    metrics_tested: list[str]
    sample_metrics: list[dict[str, Any]]


class MetaGraphClient:
    def __init__(self, api_version: str | None = None, timeout: float | None = None) -> None:
        settings = get_settings()
        self.api_version = api_version or settings.meta_graph_api_version
        self.timeout = timeout or settings.meta_graph_timeout_seconds
        self.base_url = f"https://graph.facebook.com/{self.api_version}"

    def _headers(self, token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {token}"}

    def _raise_for_meta_error(self, response: httpx.Response) -> dict[str, Any]:
        try:
            payload = response.json()
        except ValueError as exc:
            if response.is_error:
                raise MetaGraphError(
                    message=format_meta_http_error(response.status_code, response.text),
                    status_code=response.status_code,
                ) from exc
            raise MetaGraphError(message="Meta Graph API trả về dữ liệu không phải JSON.") from exc

        if isinstance(payload, dict) and "error" in payload:
            err = payload["error"]
            if isinstance(err, dict):
                raise MetaGraphError(
                    message=str(err.get("message") or "Meta Graph API error"),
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

    async def _request(
        self,
        method: str,
        url: str,
        token: str,
        *,
        params: dict[str, Any] | None = None,
        data: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        ensure_token_ready(token)
        try:
            proxy_kwargs, _proxy_gen, proxy_label = build_meta_httpx_kwargs()
        except ProxyConfigurationError as exc:
            raise MetaGraphError(str(exc)) from exc
        try:
            async with httpx.AsyncClient(timeout=self.timeout, **proxy_kwargs) as client:
                response = await client.request(
                    method,
                    url,
                    headers=self._headers(token),
                    params=params,
                    data=data,
                )
        except (httpx.TimeoutException, httpx.HTTPError) as exc:
            raise MetaGraphError(
                format_meta_proxy_network_error(exc, proxy_label, "gọi Meta Graph API")
            ) from exc

        inspect_response_usage(token, response.headers)
        try:
            return self._raise_for_meta_error(response)
        except MetaGraphError as exc:
            record_meta_error(token, exc)
            raise

    async def fetch_system_user(self, token: str) -> MetaSystemUser:
        payload = await self._request(
            "GET",
            f"{self.base_url}/me",
            token,
            params={"fields": "id,name"},
        )
        return MetaSystemUser(
            id=str(payload.get("id") or ""),
            name=str(payload.get("name") or "System User"),
        )

    async def fetch_permissions(self, token: str) -> list[str]:
        try:
            payload = await self._request("GET", f"{self.base_url}/me/permissions", token)
        except MetaGraphError:
            return []
        granted: list[str] = []
        for item in payload.get("data", []):
            if isinstance(item, dict) and item.get("status") == "granted" and item.get("permission"):
                granted.append(str(item["permission"]))
        return sorted(set(granted))

    async def fetch_managed_pages(self, token: str) -> list[MetaManagedPage]:
        pages: list[MetaManagedPage] = []
        next_url: str | None = f"{self.base_url}/me/accounts"
        params: dict[str, Any] | None = {
            "fields": "id,name,category,access_token,fan_count,followers_count,picture.width(128).height(128){url},tasks",
            "limit": 100,
        }
        seen_urls: set[str] = set()

        while next_url and next_url not in seen_urls:
            seen_urls.add(next_url)
            payload = await self._request("GET", next_url, token, params=params)
            params = None  # Subsequent paging.next URLs already contain query parameters

            for item in payload.get("data", []):
                if not isinstance(item, dict) or not item.get("id"):
                    continue
                picture_data = (item.get("picture") or {}).get("data") or {}
                pages.append(
                    MetaManagedPage(
                        fb_page_id=str(item["id"]),
                        name=str(item.get("name") or f"Page {item['id']}"),
                        access_token=str(item.get("access_token") or ""),
                        category=item.get("category"),
                        avatar_url=picture_data.get("url"),
                        followers_count=int(item.get("followers_count") or 0),
                        fan_count=int(item.get("fan_count") or 0),
                        tasks=[str(t) for t in (item.get("tasks") or [])],
                    )
                )

            paging = payload.get("paging") or {}
            next_url = paging.get("next") if isinstance(paging, dict) else None

        return pages

    async def publish_test_post(
        self,
        page_access_token: str,
        fb_page_id: str,
        message: str,
        *,
        published: bool = False,
    ) -> str:
        payload = await self._request(
            "POST",
            f"{self.base_url}/{fb_page_id}/feed",
            page_access_token,
            data={
                "message": message,
                "published": "true" if published else "false",
            },
        )
        post_id = payload.get("id")
        if not post_id:
            raise MetaGraphError("Meta API không trả về post_id sau khi gửi yêu cầu đăng bài.")
        return str(post_id)

    async def delete_post(self, page_access_token: str, post_id: str) -> bool:
        payload = await self._request(
            "DELETE",
            f"{self.base_url}/{post_id}",
            page_access_token,
        )
        return bool(payload.get("success", True))

    async def fetch_page_picture_url(
        self,
        page_access_token: str,
        fb_page_id: str,
    ) -> str | None:
        """Fetch the latest 128x128 profile picture URL for a Facebook Page."""
        payload = await self._request(
            "GET",
            f"{self.base_url}/{fb_page_id}",
            page_access_token,
            params={"fields": "picture.width(128).height(128){url}"},
        )
        pic = (payload.get("picture") or {}).get("data") or {}
        url = pic.get("url")
        return str(url).strip() if isinstance(url, str) and url.strip() else None

    async def probe_page_insights(self, page_access_token: str, fb_page_id: str) -> MetaInsightsProbe:
        metrics_tested: list[str] = []
        samples: list[dict[str, Any]] = []
        last_error: MetaGraphError | None = None

        for metric in CANDIDATE_INSIGHTS_METRICS:
            metrics_tested.append(metric)
            try:
                payload = await self._request(
                    "GET",
                    f"{self.base_url}/{fb_page_id}/insights",
                    page_access_token,
                    params={"metric": metric, "period": "day"},
                )
            except MetaGraphError as exc:
                last_error = exc
                if exc.is_auth_error:
                    raise
                continue

            data_items = payload.get("data") or []
            for item in data_items:
                if not isinstance(item, dict):
                    continue
                values = item.get("values") or []
                latest = values[-1] if values else {}
                samples.append(
                    {
                        "name": str(item.get("name") or metric),
                        "period": str(item.get("period") or "day"),
                        "value": latest.get("value") if isinstance(latest, dict) else None,
                        "end_time": latest.get("end_time") if isinstance(latest, dict) else None,
                    }
                )
            if samples:
                break

        if not samples:
            if last_error is not None:
                raise last_error
            raise MetaGraphError(
                "Meta Insights trả về danh sách rỗng (Page có thể chưa đủ dữ liệu hoặc chưa cấp quyền read_insights)."
            )

        return MetaInsightsProbe(metrics_tested=metrics_tested, sample_metrics=samples)


def get_graph_client() -> MetaGraphClient:
    return MetaGraphClient()

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
import httpx

from app.core.config import get_settings
from app.core.meta_rate_guard import (
    ensure_token_ready,
    inspect_response_usage,
    is_sync_abort_error,
    record_meta_error,
)
from app.core.proxy import (
    ProxyConfigurationError,
    build_meta_httpx_kwargs,
    format_meta_proxy_network_error,
)
from app.modules.facebook.graph_client import MetaGraphError

# Valid Reels video_insights metrics (post_impressions_unique was deprecated by Meta and caused 400 fallback loops)
FAST_REEL_INSIGHTS_METRICS = [
    "fb_reels_total_plays",
    "blue_reels_play_count",
    "post_video_social_actions",
]

REEL_INSIGHTS_METRICS = [
    "fb_reels_total_plays",
    "blue_reels_play_count",
    "fb_reels_replay_count",
    "post_video_avg_time_watched",
    "post_video_social_actions",
]

# Process-level cache of any metric Meta rejects with code 100 so we never re-probe it on every reel
_UNSUPPORTED_METRICS: set[str] = set()


@dataclass
class RemotePageStats:
    fb_page_id: str
    name: str
    category: str | None = None
    avatar_url: str | None = None
    followers_count: int = 0
    fan_count: int = 0


@dataclass
class RemoteReelItem:
    fb_reel_id: str
    description: str | None = None
    permalink_url: str | None = None
    thumbnail_url: str | None = None
    length_seconds: float | None = None
    published_at: datetime | None = None
    likes: int = 0
    comments: int = 0
    shares: int = 0
    views: int = 0
    plays: int = 0
    replays: int = 0
    reach: int = 0
    avg_watch_time_ms: int = 0
    insights_loaded: bool = False


def _parse_meta_datetime(raw: str | None) -> datetime | None:
    if not raw:
        return None
    cleaned = raw.strip()
    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1] + "+00:00"
    elif len(cleaned) >= 5 and (cleaned[-5] in ("+", "-")) and cleaned[-3] != ":":
        cleaned = f"{cleaned[:-2]}:{cleaned[-2:]}"
    try:
        dt = datetime.fromisoformat(cleaned)
        return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _normalize_permalink(raw: str | None, fb_reel_id: str) -> str:
    if not raw:
        return f"https://www.facebook.com/reel/{fb_reel_id}"
    text = raw.strip()
    if text.startswith("http://") or text.startswith("https://"):
        return text
    if text.startswith("/"):
        return f"https://www.facebook.com{text}"
    return f"https://www.facebook.com/{text}"


def _extract_thumbnail(item: dict[str, Any]) -> str | None:
    thumbs = (item.get("thumbnails") or {}).get("data")
    if isinstance(thumbs, list) and thumbs:
        preferred = next((t for t in thumbs if isinstance(t, dict) and t.get("is_preferred")), None)
        chosen = preferred or (thumbs[0] if isinstance(thumbs[0], dict) else None)
        if chosen and chosen.get("uri"):
            return str(chosen["uri"])
    if item.get("picture"):
        return str(item["picture"])
    return None


def _parse_insights_list(data_items: Any) -> dict[str, int]:
    metrics_map: dict[str, Any] = {}
    if isinstance(data_items, list):
        for item in data_items:
            if isinstance(item, dict) and item.get("name"):
                values = item.get("values") or []
                latest = values[-1] if values and isinstance(values[-1], dict) else {}
                metrics_map[str(item["name"])] = latest.get("value")

    def _int_metric(key: str) -> int:
        val = metrics_map.get(key)
        if isinstance(val, (int, float)):
            return max(0, int(val))
        return 0

    plays = _int_metric("blue_reels_play_count")
    total_plays = _int_metric("fb_reels_total_plays")
    views = max(total_plays, plays)
    replays = _int_metric("fb_reels_replay_count")
    reach = _int_metric("post_impressions_unique")
    avg_watch = _int_metric("post_video_avg_time_watched")

    social = metrics_map.get("post_video_social_actions")
    shares = 0
    likes_insight = 0
    comments_insight = 0
    if isinstance(social, dict):
        shares = int(social.get("SHARE") or social.get("share") or 0)
        likes_insight = int(social.get("LIKE") or social.get("like") or 0)
        comments_insight = int(social.get("COMMENT") or social.get("comment") or 0)

    return {
        "views": views,
        "plays": plays or views,
        "replays": replays,
        "reach": reach,
        "avg_watch_time_ms": avg_watch,
        "shares": shares,
        "likes": likes_insight,
        "comments": comments_insight,
    }


def _active_insights_metrics(sync_mode: str = "full") -> list[str]:
    base = FAST_REEL_INSIGHTS_METRICS if sync_mode == "fast" else REEL_INSIGHTS_METRICS
    valid = [m for m in base if m not in _UNSUPPORTED_METRICS]
    return valid or list(base)


def _parse_reels_list(raw_items: Any, *, nested_ok: bool) -> list[RemoteReelItem]:
    reels: list[RemoteReelItem] = []
    if not isinstance(raw_items, list):
        return reels
    for item in raw_items:
        if not isinstance(item, dict) or not item.get("id"):
            continue
        rid = str(item["id"])
        likes_total = int(((item.get("likes") or {}).get("summary") or {}).get("total_count") or 0)
        comments_total = int(
            ((item.get("comments") or {}).get("summary") or {}).get("total_count") or 0
        )
        raw_desc = item.get("description") or item.get("title")
        length_val = item.get("length")

        reel_item = RemoteReelItem(
            fb_reel_id=rid,
            description=str(raw_desc).strip() if raw_desc else None,
            permalink_url=_normalize_permalink(item.get("permalink_url"), rid),
            thumbnail_url=_extract_thumbnail(item),
            length_seconds=float(length_val) if length_val is not None else None,
            published_at=_parse_meta_datetime(item.get("created_time")),
            likes=likes_total,
            comments=comments_total,
        )

        nested_ins = item.get("video_insights")
        if nested_ok and isinstance(nested_ins, dict) and isinstance(nested_ins.get("data"), list):
            ins = _parse_insights_list(nested_ins.get("data"))
            reel_item.views = max(reel_item.views, ins["views"])
            reel_item.plays = max(reel_item.plays, ins["plays"])
            reel_item.replays = max(reel_item.replays, ins["replays"])
            reel_item.reach = max(reel_item.reach, ins["reach"])
            reel_item.avg_watch_time_ms = max(reel_item.avg_watch_time_ms, ins["avg_watch_time_ms"])
            reel_item.shares = max(reel_item.shares, ins["shares"])
            reel_item.likes = max(reel_item.likes, ins["likes"])
            reel_item.comments = max(reel_item.comments, ins["comments"])
            reel_item.insights_loaded = True

        reels.append(reel_item)
    return reels


class MetaAnalyticsClient:
    def __init__(self, api_version: str | None = None, timeout: float | None = None) -> None:
        settings = get_settings()
        self.api_version = api_version or settings.meta_graph_api_version
        self.timeout = timeout or settings.meta_graph_timeout_seconds
        self.base_url = f"https://graph.facebook.com/{self.api_version}"
        self._client: httpx.AsyncClient | None = None
        self._client_proxy_gen: int | None = None
        self._active_proxy_label: str | None = None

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
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(self.timeout, connect=8.0),
                limits=httpx.Limits(
                    max_connections=24,
                    max_keepalive_connections=16,
                    keepalive_expiry=30.0,
                ),
                **proxy_kwargs,
            )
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

    def _headers(self, token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {token}"}

    def _parse_response(self, response: httpx.Response) -> dict[str, Any]:
        try:
            payload = response.json()
        except ValueError as exc:
            raise MetaGraphError(
                message=f"HTTP {response.status_code}: {response.text[:300]}",
                status_code=response.status_code,
            ) from exc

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
                message=f"HTTP {response.status_code}: {response.text[:300]}",
                status_code=response.status_code,
            )
        return payload if isinstance(payload, dict) else {"data": payload}

    async def _get(
        self,
        url: str,
        token: str,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        ensure_token_ready(token)
        client = self._get_client()
        try:
            response = await client.get(url, headers=self._headers(token), params=params)
        except (httpx.TimeoutException, httpx.HTTPError) as exc:
            raise MetaGraphError(
                format_meta_proxy_network_error(exc, self._active_proxy_label, "gọi Meta Graph API")
            ) from exc
        try:
            data = self._parse_response(response)
        except MetaGraphError as exc:
            record_meta_error(token, exc)
            raise
        inspect_response_usage(token, response.headers, raise_on_cooldown=True)
        return data

    async def fetch_page_basic_stats(
        self, page_access_token: str, fb_page_id: str
    ) -> RemotePageStats:
        payload = await self._get(
            f"{self.base_url}/{fb_page_id}",
            page_access_token,
            params={
                "fields": "id,name,category,followers_count,fan_count,picture.width(128).height(128){url}"
            },
        )
        pic = (payload.get("picture") or {}).get("data") or {}
        return RemotePageStats(
            fb_page_id=str(payload.get("id") or fb_page_id),
            name=str(payload.get("name") or f"Page {fb_page_id}"),
            category=payload.get("category"),
            avatar_url=pic.get("url"),
            followers_count=int(payload.get("followers_count") or 0),
            fan_count=int(payload.get("fan_count") or 0),
        )

    async def fetch_page_bundle_combined(
        self,
        page_access_token: str,
        fb_page_id: str,
        *,
        limit: int = 30,
        sync_mode: str = "fast",
        include_avatar: bool = False,
    ) -> tuple[RemotePageStats, list[RemoteReelItem]]:
        """Fetch Page stats + Reels + nested video_insights in ONE combined Graph API call.

        In `fast` mode, requests only essential metrics (views/plays, followers/fans, likes, comments, shares)
        and skips heavy fields (`thumbnails`, `length`, `category`, `replays`, `avg_watch_time`).
        Falls back gracefully to the 2-step flow if a Page does not support nested `video_reels`.
        """
        metrics_csv = ",".join(_active_insights_metrics(sync_mode))
        if sync_mode == "fast":
            page_fields = "id,name,followers_count,fan_count"
            if include_avatar:
                page_fields += ",picture.width(128).height(128){url}"
            reel_fields = (
                "id,description,created_time,permalink_url,"
                "likes.summary(true).limit(0),comments.summary(true).limit(0),"
                f"video_insights.metric({metrics_csv})"
            )
        else:
            page_fields = "id,name,category,followers_count,fan_count,picture.width(128).height(128){url}"
            reel_fields = (
                "id,description,created_time,length,permalink_url,thumbnails,"
                "likes.summary(true).limit(0),comments.summary(true).limit(0),"
                f"video_insights.metric({metrics_csv})"
            )

        combined_fields = f"{page_fields},video_reels.limit({limit}){{{reel_fields}}}"
        try:
            payload = await self._get(
                f"{self.base_url}/{fb_page_id}",
                page_access_token,
                params={"fields": combined_fields},
            )
            pic = (payload.get("picture") or {}).get("data") or {}
            stats = RemotePageStats(
                fb_page_id=str(payload.get("id") or fb_page_id),
                name=str(payload.get("name") or f"Page {fb_page_id}"),
                category=payload.get("category"),
                avatar_url=pic.get("url"),
                followers_count=int(payload.get("followers_count") or 0),
                fan_count=int(payload.get("fan_count") or 0),
            )
            vr_node = payload.get("video_reels")
            raw_reels = vr_node.get("data", []) if isinstance(vr_node, dict) else []
            reels = _parse_reels_list(raw_reels, nested_ok=True)
            return stats, reels
        except MetaGraphError as exc:
            if exc.is_auth_error or is_sync_abort_error(exc):
                raise
            # Fallback to 2-step fetch when nested video_reels on the Page node fails
            stats = await self.fetch_page_basic_stats(page_access_token, fb_page_id)
            reels = await self.fetch_page_reels(
                page_access_token, fb_page_id, limit=limit, sync_mode=sync_mode
            )
            return stats, reels

    async def fetch_page_reels(
        self,
        page_access_token: str,
        fb_page_id: str,
        limit: int = 30,
        *,
        sync_mode: str = "full",
    ) -> list[RemoteReelItem]:
        metrics_csv = ",".join(_active_insights_metrics(sync_mode))
        if sync_mode == "fast":
            base_fields = (
                "id,description,created_time,permalink_url,"
                "likes.summary(true).limit(0),comments.summary(true).limit(0)"
            )
        else:
            base_fields = (
                "id,description,created_time,length,permalink_url,thumbnails,"
                "likes.summary(true).limit(0),comments.summary(true).limit(0)"
            )
        nested_fields = f"{base_fields},video_insights.metric({metrics_csv})"

        nested_ok = False
        try:
            payload = await self._get(
                f"{self.base_url}/{fb_page_id}/video_reels",
                page_access_token,
                params={"fields": nested_fields, "limit": limit},
            )
            nested_ok = True
        except MetaGraphError as exc:
            if exc.is_auth_error or is_sync_abort_error(exc):
                raise
            # Retry /video_reels without nested video_insights, then fall back to /videos
            try:
                payload = await self._get(
                    f"{self.base_url}/{fb_page_id}/video_reels",
                    page_access_token,
                    params={"fields": base_fields, "limit": limit},
                )
            except MetaGraphError as exc2:
                if exc2.is_auth_error or is_sync_abort_error(exc2):
                    raise
                payload = await self._get(
                    f"{self.base_url}/{fb_page_id}/videos",
                    page_access_token,
                    params={
                        "fields": "id,description,title,created_time,length,permalink_url,picture,likes.summary(true).limit(0),comments.summary(true).limit(0)",
                        "limit": limit,
                    },
                )

        return _parse_reels_list(payload.get("data", []), nested_ok=nested_ok)

    async def fetch_reel_insights(
        self,
        page_access_token: str,
        fb_reel_id: str,
        *,
        sync_mode: str = "full",
    ) -> dict[str, int]:
        metrics = _active_insights_metrics(sync_mode)
        try:
            payload = await self._get(
                f"{self.base_url}/{fb_reel_id}/video_insights",
                page_access_token,
                params={"metric": ",".join(metrics)},
            )
            return _parse_insights_list(payload.get("data"))
        except MetaGraphError as exc:
            if exc.is_auth_error or is_sync_abort_error(exc):
                raise
            # Probe metrics individually only once and cache unsupported metrics globally
            collected: list[dict[str, Any]] = []
            for metric in metrics:
                try:
                    single = await self._get(
                        f"{self.base_url}/{fb_reel_id}/video_insights",
                        page_access_token,
                        params={"metric": metric},
                    )
                    for item in single.get("data", []):
                        if isinstance(item, dict):
                            collected.append(item)
                except MetaGraphError as single_exc:
                    if single_exc.is_auth_error or is_sync_abort_error(single_exc):
                        raise
                    if single_exc.code == 100 and "valid insights metric" in single_exc.message.lower():
                        _UNSUPPORTED_METRICS.add(metric)
                    continue
            return _parse_insights_list(collected)


def get_analytics_client() -> MetaAnalyticsClient:
    return MetaAnalyticsClient()

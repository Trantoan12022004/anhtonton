from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
import httpx

from app.core.config import get_settings
from app.modules.facebook.graph_client import MetaGraphError

REEL_INSIGHTS_METRICS = [
    "fb_reels_total_plays",
    "blue_reels_play_count",
    "fb_reels_replay_count",
    "post_impressions_unique",
    "post_video_avg_time_watched",
    "post_video_social_actions",
]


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


class MetaAnalyticsClient:
    def __init__(self, api_version: str | None = None, timeout: float | None = None) -> None:
        settings = get_settings()
        self.api_version = api_version or settings.meta_graph_api_version
        self.timeout = timeout or settings.meta_graph_timeout_seconds
        self.base_url = f"https://graph.facebook.com/{self.api_version}"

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
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.get(url, headers=self._headers(token), params=params)
        except httpx.TimeoutException as exc:
            raise MetaGraphError("Hết thời gian kết nối tới Meta Graph API (timeout).") from exc
        except httpx.HTTPError as exc:
            raise MetaGraphError(f"Lỗi mạng khi gọi Meta Graph API: {exc}") from exc
        return self._parse_response(response)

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

    async def fetch_page_reels(
        self, page_access_token: str, fb_page_id: str, limit: int = 30
    ) -> list[RemoteReelItem]:
        fields = (
            "id,description,created_time,length,permalink_url,thumbnails,"
            "likes.summary(true),comments.summary(true)"
        )
        try:
            payload = await self._get(
                f"{self.base_url}/{fb_page_id}/video_reels",
                page_access_token,
                params={"fields": fields, "limit": limit},
            )
        except MetaGraphError as exc:
            if exc.is_auth_error:
                raise
            # Graceful fallback to /videos when /video_reels edge is unavailable on a Page
            payload = await self._get(
                f"{self.base_url}/{fb_page_id}/videos",
                page_access_token,
                params={
                    "fields": "id,description,title,created_time,length,permalink_url,picture,likes.summary(true),comments.summary(true)",
                    "limit": limit,
                },
            )

        reels: list[RemoteReelItem] = []
        for item in payload.get("data", []):
            if not isinstance(item, dict) or not item.get("id"):
                continue
            rid = str(item["id"])
            likes_total = int(((item.get("likes") or {}).get("summary") or {}).get("total_count") or 0)
            comments_total = int(
                ((item.get("comments") or {}).get("summary") or {}).get("total_count") or 0
            )
            raw_desc = item.get("description") or item.get("title")
            length_val = item.get("length")
            reels.append(
                RemoteReelItem(
                    fb_reel_id=rid,
                    description=str(raw_desc).strip() if raw_desc else None,
                    permalink_url=_normalize_permalink(item.get("permalink_url"), rid),
                    thumbnail_url=_extract_thumbnail(item),
                    length_seconds=float(length_val) if length_val is not None else None,
                    published_at=_parse_meta_datetime(item.get("created_time")),
                    likes=likes_total,
                    comments=comments_total,
                )
            )
        return reels

    async def fetch_reel_insights(
        self, page_access_token: str, fb_reel_id: str
    ) -> dict[str, int]:
        metrics_map: dict[str, Any] = {}
        try:
            payload = await self._get(
                f"{self.base_url}/{fb_reel_id}/video_insights",
                page_access_token,
                params={"metric": ",".join(REEL_INSIGHTS_METRICS)},
            )
            for item in payload.get("data", []):
                if isinstance(item, dict) and item.get("name"):
                    values = item.get("values") or []
                    latest = values[-1] if values and isinstance(values[-1], dict) else {}
                    metrics_map[str(item["name"])] = latest.get("value")
        except MetaGraphError as exc:
            if exc.is_auth_error:
                raise
            # Probe metrics individually when batch contains an unsupported metric
            for metric in REEL_INSIGHTS_METRICS:
                try:
                    single = await self._get(
                        f"{self.base_url}/{fb_reel_id}/video_insights",
                        page_access_token,
                        params={"metric": metric},
                    )
                    for item in single.get("data", []):
                        if isinstance(item, dict) and item.get("name"):
                            values = item.get("values") or []
                            latest = values[-1] if values and isinstance(values[-1], dict) else {}
                            metrics_map[str(item["name"])] = latest.get("value")
                except MetaGraphError:
                    continue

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


def get_analytics_client() -> MetaAnalyticsClient:
    return MetaAnalyticsClient()

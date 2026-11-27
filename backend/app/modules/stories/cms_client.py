import asyncio
import html
from pathlib import Path
import re
from typing import Any
import unicodedata
from urllib.parse import urlparse
import httpx

from app.core.config import get_settings
from app.modules.stories.parsers import format_cms_chapter_marker, slugify


class CmsApiError(Exception):
    def __init__(self, message: str, status_code: int | None = None, uncertain: bool = False) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.uncertain = uncertain


def _normalize_compare(text: str) -> str:
    norm = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", " ", norm.lower()).strip()


def normalize_api_base_url(raw_url: str) -> str:
    cleaned = (raw_url or "").strip().rstrip("/")
    parsed = urlparse(cleaned)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise CmsApiError("API URL phải là đường dẫn HTTP/HTTPS hợp lệ.")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise CmsApiError("API URL không được chứa username, password, query hoặc hash.")
    if not parsed.path:
        return f"{parsed.scheme}://{parsed.netloc}/api"
    if parsed.path.rstrip("/") == "/api":
        return f"{parsed.scheme}://{parsed.netloc}/api"
    return cleaned


def clean_bearer_token(raw_token: str) -> str:
    t = (raw_token or "").strip()
    if t.lower().startswith("bearer "):
        t = t[7:].strip()
    return t


def _format_inline_markdown(text: str) -> str:
    escaped = html.escape(text, quote=True)
    escaped = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", escaped)
    escaped = re.sub(r"\*(.+?)\*", r"<em>\1</em>", escaped)
    escaped = re.sub(r"~~(.+?)~~", r"<del>\1</del>", escaped)
    return escaped


def build_chapter_batch_html(
    chapters: list[dict[str, Any]],
    *,
    intro_description: str | None = None,
    url_overrides: dict[str, str] | None = None,
) -> str:
    overrides = url_overrides or {}
    parts: list[str] = []
    if intro_description:
        parts.append(f"<p>{_format_inline_markdown(intro_description)}</p>")

    for ch in chapters:
        num = ch["chapter_number"]
        marker = html.escape(format_cms_chapter_marker(num, str(ch.get("title") or "")), quote=True)
        parts.append(f"<h2>{marker}</h2>")
        seen_imgs: set[str] = set()
        for el in ch.get("elements") or []:
            etype = el.get("type")
            if etype == "heading" and el.get("text"):
                parts.append(f"<h3>{_format_inline_markdown(str(el['text']))}</h3>")
            elif etype == "quote" and el.get("text"):
                parts.append(f"<blockquote><p>{_format_inline_markdown(str(el['text']))}</p></blockquote>")
            elif etype == "image":
                src = el.get("url") or ""
                local_p = el.get("local_path") or ""
                final_url = overrides.get(local_p) or overrides.get(src) or src
                if final_url and final_url.startswith(("http://", "https://")) and final_url not in seen_imgs:
                    seen_imgs.add(final_url)
                    alt = html.escape(str(el.get("alt") or ""), quote=True)
                    safe_u = html.escape(final_url, quote=True)
                    parts.append(f'<p><img src="{safe_u}" alt="{alt}" /></p>')
            elif el.get("text"):
                parts.append(f"<p>{_format_inline_markdown(str(el['text']))}</p>")

    return "\n".join(parts)


def build_seo_metadata(title: str, chapters: list[dict[str, Any]]) -> dict[str, str]:
    teaser = ""
    if chapters:
        for el in chapters[0].get("elements") or []:
            if el.get("type") == "text" and el.get("text"):
                teaser = str(el["text"]).strip()
                break
    seo_title = title[:160]
    seo_desc = (teaser[:155] + "...") if len(teaser) > 158 else (teaser or f"Read {title} full chapters online.")
    words = [w for w in re.findall(r"[a-zA-Z0-9]+", title.lower()) if len(w) >= 4]
    keywords = ", ".join(dict.fromkeys(words[:8])) or "story, chapter, novel"
    return {
        "seo_title": seo_title,
        "seo_description": seo_desc,
        "seokeyword": keywords,
    }


def choose_unique_series_name_and_slug(
    desired_title: str,
    existing_series: list[dict[str, Any]],
) -> tuple[str, str]:
    existing_names = {_normalize_compare(str(s.get("name") or s.get("title") or "")) for s in existing_series}
    existing_slugs = {str(s.get("slug") or "").strip().lower() for s in existing_series if s.get("slug")}

    base_title = desired_title.strip() or "Untitled Story"
    base_slug = slugify(base_title)

    if _normalize_compare(base_title) not in existing_names and base_slug not in existing_slugs:
        return base_title, base_slug

    suffix = 2
    while True:
        cand_title = f"{base_title} ({suffix})"
        cand_slug = f"{base_slug}-{suffix}"
        if _normalize_compare(cand_title) not in existing_names and cand_slug not in existing_slugs:
            return cand_title, cand_slug
        suffix += 1


class CmsApiClient:
    def _headers(self, token: str) -> dict[str, str]:
        return {
            "Accept": "application/json",
            "Authorization": f"Bearer {clean_bearer_token(token)}",
        }

    def _parse_json(self, resp: httpx.Response, *, is_write: bool = False) -> Any:
        try:
            data = resp.json()
        except ValueError:
            data = None

        if resp.status_code in (401, 403):
            msg = (data.get("message") if isinstance(data, dict) else None) or "API Token sai hoặc không đủ quyền."
            raise CmsApiError(f"HTTP {resp.status_code}: {msg}", status_code=resp.status_code)
        if resp.status_code == 422:
            msg = (data.get("message") if isinstance(data, dict) else None) or resp.text[:300]
            raise CmsApiError(
                f"HTTP 422 dữ liệu bị CMS từ chối (kiểm tra tiêu đề/category/tags/series): {msg}",
                status_code=422,
            )
        if resp.status_code >= 500:
            raise CmsApiError(
                f"CMS trả lỗi server HTTP {resp.status_code}: {resp.text[:240]}",
                status_code=resp.status_code,
                uncertain=is_write,
            )
        if resp.is_error:
            msg = (data.get("message") if isinstance(data, dict) else None) or resp.text[:240]
            raise CmsApiError(f"HTTP {resp.status_code}: {msg}", status_code=resp.status_code)
        return data

    async def _fetch_all_pages(
        self,
        api_base_url: str,
        token: str,
        endpoint: str,
        params: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        base = normalize_api_base_url(api_base_url)
        items: list[dict[str, Any]] = []
        page = 1
        max_pages = 30
        async with httpx.AsyncClient(timeout=25.0, headers=self._headers(token)) as client:
            while page <= max_pages:
                q = dict(params or {})
                q["page"] = page
                try:
                    resp = await client.get(f"{base}/{endpoint.lstrip('/')}", params=q)
                except httpx.HTTPError as exc:
                    raise CmsApiError(f"Lỗi mạng khi gọi GET /{endpoint}: {exc}") from exc
                data = self._parse_json(resp)
                if isinstance(data, list):
                    items.extend([x for x in data if isinstance(x, dict)])
                    break
                if isinstance(data, dict):
                    batch = data.get("data") or []
                    if isinstance(batch, list):
                        items.extend([x for x in batch if isinstance(x, dict)])
                    last_page = int(data.get("last_page") or 1)
                    if page >= last_page or not batch:
                        break
                    page += 1
                else:
                    break
        return items

    async def fetch_metadata(
        self, api_base_url: str, token: str, *, author: str | None = None
    ) -> dict[str, list[dict[str, Any]]]:
        series_params = {"author": author.strip()} if author and author.strip() else None
        cats, tags, series = await asyncio.gather(
            self._fetch_all_pages(api_base_url, token, "categories"),
            self._fetch_all_pages(api_base_url, token, "tags"),
            self._fetch_all_pages(api_base_url, token, "series", params=series_params),
        )
        return {"categories": cats, "tags": tags, "series": series}

    async def search_series(
        self, api_base_url: str, token: str, query_text: str | None = None
    ) -> list[dict[str, Any]]:
        params = {"search": query_text.strip()} if query_text and query_text.strip() else None
        return await self._fetch_all_pages(api_base_url, token, "series", params=params)

    async def create_series(
        self, api_base_url: str, token: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        base = normalize_api_base_url(api_base_url)
        try:
            async with httpx.AsyncClient(timeout=30.0, headers=self._headers(token)) as client:
                resp = await client.post(f"{base}/series", json=payload)
        except httpx.HTTPError as exc:
            raise CmsApiError(f"Lỗi mạng khi tạo Series (POST /series): {exc}", uncertain=True) from exc
        data = self._parse_json(resp, is_write=True)
        if not isinstance(data, dict) or not data.get("id"):
            raise CmsApiError("CMS không trả về ID Series sau khi gọi POST /series.", uncertain=True)
        return data

    async def create_chapter_posts(
        self, api_base_url: str, token: str, payload: dict[str, Any]
    ) -> list[dict[str, Any]]:
        base = normalize_api_base_url(api_base_url)
        try:
            async with httpx.AsyncClient(timeout=60.0, headers=self._headers(token)) as client:
                resp = await client.post(f"{base}/posts", json=payload)
        except httpx.HTTPError as exc:
            raise CmsApiError(
                f"Lỗi mạng / timeout khi gọi POST /posts (trạng thái ghi chưa rõ): {exc}",
                uncertain=True,
            ) from exc
        data = self._parse_json(resp, is_write=True)

        if isinstance(data, list):
            return [x for x in data if isinstance(x, dict)]
        if isinstance(data, dict):
            for key in ("posts", "chapters", "data", "items"):
                if isinstance(data.get(key), list):
                    return [x for x in data[key] if isinstance(x, dict)]
            if data.get("postId") or data.get("id") or data.get("slug"):
                return [data]
        raise CmsApiError("Phản hồi POST /posts không chứa danh sách bài đã tạo.", uncertain=True)

    async def fetch_post_by_slug(
        self, api_base_url: str, token: str, slug: str
    ) -> dict[str, Any]:
        base = normalize_api_base_url(api_base_url)
        try:
            async with httpx.AsyncClient(timeout=20.0, headers=self._headers(token)) as client:
                resp = await client.get(f"{base}/posts/{slug}")
        except httpx.HTTPError as exc:
            raise CmsApiError(f"Lỗi mạng khi xác minh bài '{slug}': {exc}") from exc
        data = self._parse_json(resp)
        if not isinstance(data, dict):
            raise CmsApiError(f"GET /posts/{slug} trả về dữ liệu không hợp lệ.")
        return data

    async def delete_post(self, api_base_url: str, token: str, post_id: int) -> None:
        base = normalize_api_base_url(api_base_url)
        try:
            async with httpx.AsyncClient(timeout=20.0, headers=self._headers(token)) as client:
                resp = await client.request("DELETE", f"{base}/posts", json={"id": post_id})
        except httpx.HTTPError as exc:
            raise CmsApiError(f"Lỗi mạng khi xóa bài #{post_id}: {exc}") from exc
        self._parse_json(resp)

    async def upload_media_file(
        self,
        local_path: Path,
        upload_token: str,
        website: str,
        *,
        upload_url: str | None = None,
    ) -> str:
        target_url = upload_url or get_settings().story_upload_api_url
        mime = "image/jpeg"
        suf = local_path.suffix.lower()
        if suf == ".png":
            mime = "image/png"
        elif suf == ".webp":
            mime = "image/webp"
        elif suf == ".gif":
            mime = "image/gif"

        try:
            async with httpx.AsyncClient(
                timeout=45.0,
                headers={
                    "Accept": "application/json",
                    "Authorization": f"Bearer {clean_bearer_token(upload_token)}",
                },
            ) as client:
                with local_path.open("rb") as fh:
                    resp = await client.post(
                        target_url,
                        data={"provider": "blog", "website": website},
                        files={"file": (local_path.name, fh, mime)},
                    )
        except httpx.HTTPError as exc:
            raise CmsApiError(f"Lỗi mạng khi upload ảnh lên CDN: {exc}") from exc

        if resp.status_code == 413:
            raise CmsApiError(
                "Hết dung lượng lưu trữ trên CDN (HTTP 413 quota_exceeded). Hãy xóa bớt tệp trong Store.",
                status_code=413,
            )
        data = self._parse_json(resp)
        if not isinstance(data, dict) or not data.get("url"):
            raise CmsApiError("CDN không trả về URL công khai sau khi upload.")
        return str(data["url"])


def get_cms_client() -> CmsApiClient:
    return CmsApiClient()

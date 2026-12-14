import asyncio
import html
import io
from pathlib import Path
import re
from typing import Any
import unicodedata
from urllib.parse import urlparse
import httpx

from app.core.config import get_settings
from app.core.error_guidance import (
    TRANSIENT_RETRY_STATUSES,
    compute_rate_limit_wait_seconds,
    format_http_error,
)
from app.modules.stories.parsers import format_cms_chapter_marker, slugify

CMS_MAX_FIELD_LEN = 255
CMS_MAX_SEARCH_LEN = 200
CMS_MAX_TITLE_LEN = 240
CMS_MAX_SEO_TITLE_LEN = 160
CMS_MAX_SLUG_LEN = 200
CMS_MAX_COVER_IMAGE_BYTES = 10 * 1024 * 1024  # 10 MB
CMS_MAX_429_RETRIES = 4
CMS_TRANSIENT_BACKOFFS = (1.2, 3.0, 6.0)

_SUPPORTED_WEB_IMAGE_EXTS: dict[str, tuple[str, str]] = {
    ".jpg": ("image/jpeg", ".jpg"),
    ".jpeg": ("image/jpeg", ".jpg"),
    ".jfif": ("image/jpeg", ".jpg"),
    ".png": ("image/png", ".png"),
    ".webp": ("image/webp", ".webp"),
    ".gif": ("image/gif", ".gif"),
}


def detect_image_mime_and_ext(raw_bytes: bytes) -> tuple[str, str] | None:
    """Detect supported web image (MIME, extension) from magic bytes.

    Avoids Windows mimetypes.guess_type(), which returns (None, None) for .webp on Python 3.10.
    """
    if not raw_bytes:
        return None
    if raw_bytes.startswith(b"\xff\xd8\xff"):
        return ("image/jpeg", ".jpg")
    if raw_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        return ("image/png", ".png")
    if raw_bytes.startswith((b"GIF87a", b"GIF89a")):
        return ("image/gif", ".gif")
    if len(raw_bytes) >= 12 and raw_bytes[:4] == b"RIFF" and raw_bytes[8:12] == b"WEBP":
        return ("image/webp", ".webp")
    return None


def looks_like_markup_or_text(raw_bytes: bytes) -> bool:
    """Return True if raw_bytes clearly starts with HTML/XML/SVG markup instead of binary image data."""
    head = raw_bytes[:256].lstrip().lower()
    return head.startswith((b"<!doctype", b"<html", b"<head", b"<body", b"<svg", b"<?xml"))


def prepare_upload_image_bytes(
    raw_bytes: bytes,
    *,
    stem: str = "cover",
    original_name: str | None = None,
    original_suffix: str = "",
    max_bytes: int = CMS_MAX_COVER_IMAGE_BYTES,
    force_jpeg: bool = False,
) -> tuple[str, bytes, str] | None:
    """Return (filename, bytes, mime_type) guaranteed to be a valid web image within max_bytes, or None."""
    if not raw_bytes or looks_like_markup_or_text(raw_bytes):
        return None

    clean_stem = (stem or "cover").strip() or "cover"
    detected = detect_image_mime_and_ext(raw_bytes)
    if (
        not force_jpeg
        and detected is not None
        and len(raw_bytes) <= max_bytes
    ):
        mime, ext = detected
        suffix_info = _SUPPORTED_WEB_IMAGE_EXTS.get(original_suffix.lower())
        upload_name = (
            original_name
            if original_name and suffix_info and suffix_info[0] == mime
            else f"{clean_stem}{ext}"
        )
        return (upload_name, raw_bytes, mime)

    if force_jpeg and detected == ("image/jpeg", ".jpg") and len(raw_bytes) <= max_bytes:
        return (f"{clean_stem}.jpg", raw_bytes, "image/jpeg")

    # Unsupported format (e.g. AVIF/BMP/TIFF), forced JPEG re-encode, or oversized (> max_bytes)
    try:
        from PIL import Image
    except ImportError:
        return None

    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            has_alpha = img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info)
            if not force_jpeg and has_alpha and len(raw_bytes) <= max_bytes:
                out_png = io.BytesIO()
                img.convert("RGBA").save(out_png, format="PNG", optimize=True)
                converted_png = out_png.getvalue()
                if len(converted_png) <= max_bytes:
                    return (f"{clean_stem}.png", converted_png, "image/png")

            rgb_img = img.convert("RGB")
            for quality in (88, 78, 68):
                out_jpg = io.BytesIO()
                rgb_img.save(out_jpg, format="JPEG", quality=quality, optimize=True)
                converted_jpg = out_jpg.getvalue()
                if len(converted_jpg) <= max_bytes:
                    return (f"{clean_stem}.jpg", converted_jpg, "image/jpeg")

            rgb_img.thumbnail((2048, 2048))
            out_jpg = io.BytesIO()
            rgb_img.save(out_jpg, format="JPEG", quality=80, optimize=True)
            converted_jpg = out_jpg.getvalue()
            if len(converted_jpg) <= max_bytes:
                return (f"{clean_stem}.jpg", converted_jpg, "image/jpeg")
    except Exception:
        return None
    return None


def prepare_upload_image(
    local_path: str | Path | None,
    *,
    max_bytes: int = CMS_MAX_COVER_IMAGE_BYTES,
    force_jpeg: bool = False,
) -> tuple[str, bytes, str] | None:
    """Return (filename, bytes, mime_type) guaranteed to be JPEG/PNG/WebP/GIF within max_bytes, or None.

    - Sniffs real format via magic bytes so .webp always sends 'image/webp' (even on Windows)
      and mismatched extensions (e.g. WebP bytes saved as .jpg) get matching filename & MIME.
    - Converts other Pillow-readable formats (e.g. AVIF/BMP/TIFF) or oversized images to JPEG/PNG.
    - When force_jpeg=True, always outputs standard JPEG (fallback for CMS endpoints rejecting WebP/GIF).
    - Returns None for missing, empty, HTML error pages, or unreadable files so callers can fall back.
    """
    if not local_path:
        return None
    path = Path(local_path)
    if not path.is_file():
        return None
    try:
        raw_bytes = path.read_bytes()
    except OSError:
        return None
    return prepare_upload_image_bytes(
        raw_bytes,
        stem=path.stem or "cover",
        original_name=path.name,
        original_suffix=path.suffix,
        max_bytes=max_bytes,
        force_jpeg=force_jpeg,
    )


class CmsApiError(Exception):
    def __init__(self, message: str, status_code: int | None = None, uncertain: bool = False) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.uncertain = uncertain


def truncate_cms_text(text: str | None, max_len: int) -> str:
    """Safely trim CMS text fields on word boundaries so Laravel max:255 rules never fail."""
    cleaned = re.sub(r"\s+", " ", (text or "").strip())
    if max_len <= 0 or len(cleaned) <= max_len:
        return cleaned
    cut = cleaned[:max_len]
    # Prefer breaking on a whitespace boundary if it preserves most of the text
    last_space = cut.rfind(" ")
    if last_space >= int(max_len * 0.6):
        cut = cut[:last_space]
    cut = cut.rstrip(" ,;:-–—|")
    return cut or cleaned[:max_len].strip()


def _sanitize_cms_payload_lengths(payload: dict[str, Any]) -> dict[str, Any]:
    out = dict(payload)
    if isinstance(out.get("title"), str):
        out["title"] = truncate_cms_text(out["title"], CMS_MAX_FIELD_LEN)
    if isinstance(out.get("name"), str):
        out["name"] = truncate_cms_text(out["name"], CMS_MAX_FIELD_LEN)
    if isinstance(out.get("slug"), str):
        out["slug"] = out["slug"].strip()[:CMS_MAX_SLUG_LEN].strip("-")
    if isinstance(out.get("permalink"), str):
        out["permalink"] = out["permalink"].strip()[:CMS_MAX_SLUG_LEN].strip("-")
    if isinstance(out.get("seo_title"), str):
        out["seo_title"] = truncate_cms_text(out["seo_title"], CMS_MAX_SEO_TITLE_LEN)
    if isinstance(out.get("seo_description"), str):
        out["seo_description"] = truncate_cms_text(out["seo_description"], CMS_MAX_FIELD_LEN)
    if isinstance(out.get("seokeyword"), str):
        out["seokeyword"] = truncate_cms_text(out["seokeyword"], CMS_MAX_FIELD_LEN)
    return out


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
    seo_title = truncate_cms_text(title, CMS_MAX_SEO_TITLE_LEN)
    seo_desc = (
        (teaser[:155] + "...")
        if len(teaser) > 158
        else (teaser or truncate_cms_text(f"Read {seo_title} full chapters online.", 200))
    )
    words = [w for w in re.findall(r"[a-zA-Z0-9]+", title.lower()) if len(w) >= 4]
    keywords = truncate_cms_text(", ".join(dict.fromkeys(words[:8])) or "story, chapter, novel", CMS_MAX_FIELD_LEN)
    return {
        "seo_title": seo_title,
        "seo_description": seo_desc,
        "seokeyword": keywords,
    }


def build_suffixed_slug(base_slug: str, suffix_tag: str) -> str:
    """Append a collision suffix while respecting CMS_MAX_SLUG_LEN so truncation never drops the suffix."""
    clean_base = re.sub(r"[^a-z0-9-]+", "-", (base_slug or "").lower()).strip("-") or "story"
    clean_tag = re.sub(r"[^a-z0-9-]+", "-", (suffix_tag or "").lower()).strip("-") or "2"
    suffix = f"-{clean_tag}"
    max_base = max(8, CMS_MAX_SLUG_LEN - len(suffix))
    trimmed = clean_base[:max_base].strip("-") or "story"
    return f"{trimmed}{suffix}"[:CMS_MAX_SLUG_LEN].strip("-")


def choose_unique_series_name_and_slug(
    desired_title: str,
    existing_series: list[dict[str, Any]],
) -> tuple[str, str]:
    existing_names = {_normalize_compare(str(s.get("name") or s.get("title") or "")) for s in existing_series}
    existing_slugs = {str(s.get("slug") or "").strip().lower() for s in existing_series if s.get("slug")}

    base_title = truncate_cms_text(desired_title, CMS_MAX_TITLE_LEN) or "Untitled Story"
    base_slug = slugify(base_title)[:CMS_MAX_SLUG_LEN].strip("-") or "story"

    name_taken = _normalize_compare(base_title) in existing_names
    slug_taken = base_slug in existing_slugs
    if not name_taken and not slug_taken:
        return base_title, base_slug

    suffix = 2
    while True:
        if name_taken:
            suffix_text = f" ({suffix})"
            trimmed_base = truncate_cms_text(base_title, CMS_MAX_FIELD_LEN - len(suffix_text))
            cand_title = f"{trimmed_base}{suffix_text}"
        else:
            cand_title = base_title
        cand_slug = build_suffixed_slug(base_slug, str(suffix))
        title_ok = (not name_taken) or (_normalize_compare(cand_title) not in existing_names)
        if title_ok and cand_slug not in existing_slugs:
            return cand_title, cand_slug
        suffix += 1


def classify_cms_collision(exc: CmsApiError) -> tuple[bool, bool]:
    """Return (is_slug_collision, is_title_collision) for HTTP 422 duplicate errors."""
    if exc.status_code != 422:
        return False, False
    msg = (exc.message or "").lower()
    has_dup_word = any(
        kw in msg
        for kw in (
            "already been taken",
            "duplicate",
            "tồn tại",
            "unique",
            "trùng",
            "đã có",
            "exists",
        )
    )
    mentions_slug = "slug" in msg or "permalink" in msg
    mentions_title = ("title:" in msg or "name:" in msg or "title " in msg or "name " in msg)
    is_slug = mentions_slug or (has_dup_word and not mentions_title)
    is_title = mentions_title and (has_dup_word or mentions_slug or True)
    # If message explicitly complains only about slug/permalink, don't force title change
    if mentions_slug and not mentions_title:
        is_title = False
    return is_slug, is_title


class CmsApiClient:
    def _headers(self, token: str) -> dict[str, str]:
        return {
            "Accept": "application/json",
            "Authorization": f"Bearer {clean_bearer_token(token)}",
        }

    async def _request_with_retry(
        self,
        client: httpx.AsyncClient,
        method: str,
        url: str,
        *,
        is_write: bool = False,
        **kwargs: Any,
    ) -> httpx.Response:
        """Send an HTTP request with automatic Retry-After backoff on HTTP 429 (Too Many Attempts).

        - HTTP 429 is always retried (up to CMS_MAX_429_RETRIES) even for POST writes, because
          rate-limit middleware rejects before controller execution (zero duplicate writes).
        - Transient 408/502/503/504 and network errors are retried automatically for read/idempotent calls.
        """
        rl_retries = 0
        transient_retries = 0
        while True:
            try:
                resp = await client.request(method, url, **kwargs)
            except httpx.HTTPError:
                if not is_write and transient_retries < len(CMS_TRANSIENT_BACKOFFS):
                    await asyncio.sleep(CMS_TRANSIENT_BACKOFFS[transient_retries])
                    transient_retries += 1
                    continue
                raise

            if resp.status_code == 429 and rl_retries < CMS_MAX_429_RETRIES:
                wait_sec = compute_rate_limit_wait_seconds(resp.headers, rl_retries)
                await asyncio.sleep(wait_sec)
                rl_retries += 1
                continue

            if (
                not is_write
                and resp.status_code in TRANSIENT_RETRY_STATUSES
                and resp.status_code != 429
                and transient_retries < len(CMS_TRANSIENT_BACKOFFS)
            ):
                await asyncio.sleep(CMS_TRANSIENT_BACKOFFS[transient_retries])
                transient_retries += 1
                continue

            return resp

    def _parse_json(self, resp: httpx.Response, *, is_write: bool = False) -> Any:
        try:
            data = resp.json()
        except ValueError:
            data = None

        if resp.status_code in (401, 403):
            msg = (data.get("message") if isinstance(data, dict) else None) or "API Token sai hoặc không đủ quyền."
            raise CmsApiError(f"HTTP {resp.status_code}: {msg}", status_code=resp.status_code)
        if resp.status_code == 429:
            msg = (data.get("message") if isinstance(data, dict) else None) or resp.text[:240] or "Too Many Attempts."
            raise CmsApiError(
                f"HTTP 429: {msg} (CMS đang giới hạn tần suất gửi yêu cầu; hệ thống đã tự chờ và thử lại nhưng máy chủ vẫn bận. Vui lòng đợi 1 phút rồi thử lại.)",
                status_code=429,
            )
        if resp.status_code == 422:
            msg = (data.get("message") if isinstance(data, dict) else None) or resp.text[:300]
            if isinstance(data, dict) and isinstance(data.get("errors"), dict):
                field_details: list[str] = []
                for field_name, errs in data["errors"].items():
                    if isinstance(errs, list) and errs:
                        field_details.append(f"{field_name}: {errs[0]}")
                    elif isinstance(errs, str):
                        field_details.append(f"{field_name}: {errs}")
                if field_details:
                    detail_joined = "; ".join(field_details[:3])
                    if detail_joined not in str(msg):
                        msg = f"{msg} ({detail_joined})"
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
                    resp = await self._request_with_retry(
                        client, "GET", f"{base}/{endpoint.lstrip('/')}", params=q, is_write=False
                    )
                except httpx.HTTPError as exc:
                    raise CmsApiError(f"Lỗi mạng khi gọi GET /{endpoint}: {format_http_error(exc)}") from exc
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
        cats = await self._fetch_all_pages(api_base_url, token, "categories")
        tags = await self._fetch_all_pages(api_base_url, token, "tags")
        series = await self._fetch_all_pages(api_base_url, token, "series", params=series_params)
        return {"categories": cats, "tags": tags, "series": series}

    async def search_series(
        self, api_base_url: str, token: str, query_text: str | None = None
    ) -> list[dict[str, Any]]:
        safe_q = truncate_cms_text(query_text, CMS_MAX_SEARCH_LEN) if query_text and query_text.strip() else ""
        params = {"search": safe_q} if safe_q else None
        return await self._fetch_all_pages(api_base_url, token, "series", params=params)

    async def create_series(
        self, api_base_url: str, token: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        base = normalize_api_base_url(api_base_url)
        safe_payload = _sanitize_cms_payload_lengths(payload)
        try:
            async with httpx.AsyncClient(timeout=30.0, headers=self._headers(token)) as client:
                resp = await self._request_with_retry(
                    client, "POST", f"{base}/series", json=safe_payload, is_write=True
                )
        except httpx.HTTPError as exc:
            raise CmsApiError(f"Lỗi mạng khi tạo Series (POST /series): {format_http_error(exc)}", uncertain=True) from exc
        data = self._parse_json(resp, is_write=True)
        if not isinstance(data, dict) or not data.get("id"):
            raise CmsApiError("CMS không trả về ID Series sau khi gọi POST /series.", uncertain=True)
        return data

    async def create_chapter_posts(
        self, api_base_url: str, token: str, payload: dict[str, Any]
    ) -> list[dict[str, Any]]:
        base = normalize_api_base_url(api_base_url)
        safe_payload = _sanitize_cms_payload_lengths(payload)
        try:
            async with httpx.AsyncClient(timeout=60.0, headers=self._headers(token)) as client:
                resp = await self._request_with_retry(
                    client, "POST", f"{base}/posts", json=safe_payload, is_write=True
                )
        except httpx.HTTPError as exc:
            raise CmsApiError(
                f"Lỗi mạng / timeout khi gọi POST /posts (trạng thái ghi chưa rõ): {format_http_error(exc)}",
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
                resp = await self._request_with_retry(
                    client, "GET", f"{base}/posts/{slug}", is_write=False
                )
        except httpx.HTTPError as exc:
            raise CmsApiError(f"Lỗi mạng khi xác minh bài '{slug}': {format_http_error(exc)}") from exc
        data = self._parse_json(resp)
        if not isinstance(data, dict):
            raise CmsApiError(f"GET /posts/{slug} trả về dữ liệu không hợp lệ.")
        return data

    async def delete_post(self, api_base_url: str, token: str, post_id: int) -> None:
        base = normalize_api_base_url(api_base_url)
        try:
            async with httpx.AsyncClient(timeout=20.0, headers=self._headers(token)) as client:
                resp = await self._request_with_retry(
                    client, "DELETE", f"{base}/posts", json={"id": post_id}, is_write=False
                )
        except httpx.HTTPError as exc:
            raise CmsApiError(f"Lỗi mạng khi xóa bài #{post_id}: {format_http_error(exc)}") from exc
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

        raw_bytes = local_path.read_bytes()
        try:
            async with httpx.AsyncClient(
                timeout=45.0,
                headers={
                    "Accept": "application/json",
                    "Authorization": f"Bearer {clean_bearer_token(upload_token)}",
                },
            ) as client:
                resp = await self._request_with_retry(
                    client,
                    "POST",
                    target_url,
                    is_write=False,
                    data={"provider": "blog", "website": website},
                    files={"file": (local_path.name, raw_bytes, mime)},
                )
        except httpx.HTTPError as exc:
            raise CmsApiError(f"Lỗi mạng khi upload ảnh lên CDN: {format_http_error(exc)}") from exc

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

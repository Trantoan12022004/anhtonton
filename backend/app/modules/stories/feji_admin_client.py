import asyncio
import html
import mimetypes
from pathlib import Path
import re
import secrets
from typing import Any
from urllib.parse import urlparse
from bs4 import BeautifulSoup
import httpx

from app.core.error_guidance import (
    TRANSIENT_RETRY_STATUSES,
    compute_rate_limit_wait_seconds,
    format_http_error,
    format_user_actionable_error,
)
from app.modules.stories.cms_client import (
    CMS_MAX_FIELD_LEN,
    CMS_MAX_SEO_TITLE_LEN,
    CMS_MAX_SLUG_LEN,
    CmsApiError,
    _format_inline_markdown,
    build_seo_metadata,
    build_suffixed_slug,
    prepare_upload_image,
    truncate_cms_text,
)
from app.modules.stories.parsers import format_cms_chapter_marker, slugify

FEJI_ADMIN_MAX_TITLE_LEN = CMS_MAX_FIELD_LEN
FEJI_ADMIN_MAX_SLUG_LEN = CMS_MAX_SLUG_LEN
FEJI_HTTP_TIMEOUT = httpx.Timeout(connect=15.0, read=90.0, write=30.0, pool=15.0)
FEJI_RETRY_BACKOFFS = (1.2, 3.0, 6.0)
FEJI_MAX_429_RETRIES = 4
FEJI_CHAPTER_PACE_SECONDS = 0.25


async def _feji_request_with_retry(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    allow_transient_retry: bool = True,
    **kwargs: Any,
) -> httpx.Response:
    """Execute a Feji HTTP call with Retry-After backoff on HTTP 429 and transient retries."""
    rl_retries = 0
    transient_retries = 0
    while True:
        try:
            resp = await client.request(method, url, **kwargs)
        except httpx.HTTPError:
            if allow_transient_retry and transient_retries < len(FEJI_RETRY_BACKOFFS):
                await asyncio.sleep(FEJI_RETRY_BACKOFFS[transient_retries])
                transient_retries += 1
                continue
            raise

        if resp.status_code == 429 and rl_retries < FEJI_MAX_429_RETRIES:
            wait_sec = compute_rate_limit_wait_seconds(resp.headers, rl_retries)
            await asyncio.sleep(wait_sec)
            rl_retries += 1
            continue

        if (
            allow_transient_retry
            and resp.status_code in TRANSIENT_RETRY_STATUSES
            and resp.status_code != 429
            and transient_retries < len(FEJI_RETRY_BACKOFFS)
        ):
            await asyncio.sleep(FEJI_RETRY_BACKOFFS[transient_retries])
            transient_retries += 1
            continue

        return resp


def normalize_feji_origin(raw_url: str) -> str:
    """Normalize any Feji site URL (/api, /admin, /login, etc.) down to scheme://host."""
    cleaned = (raw_url or "").strip().rstrip("/")
    if not cleaned:
        raise CmsApiError("URL Site Feji không được để trống.")
    if "://" not in cleaned:
        cleaned = f"https://{cleaned}"
    parsed = urlparse(cleaned)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise CmsApiError("URL Site Feji phải là đường dẫn HTTP/HTTPS hợp lệ.")
    if parsed.username or parsed.password:
        raise CmsApiError("URL Site Feji không được chứa username hoặc password.")
    return f"{parsed.scheme}://{parsed.netloc}"


def _extract_login_token(html_text: str) -> str | None:
    soup = BeautifulSoup(html_text, "html.parser")
    inp = soup.find("input", {"name": "_token"})
    if inp and inp.get("value"):
        return str(inp["value"]).strip()
    meta = soup.find("meta", {"name": "csrf-token"})
    if meta and meta.get("content"):
        return str(meta["content"]).strip()
    return None


def _extract_meta_csrf(html_text: str) -> str | None:
    soup = BeautifulSoup(html_text, "html.parser")
    meta = soup.find("meta", {"name": "csrf-token"})
    if meta and meta.get("content"):
        return str(meta["content"]).strip()
    inp = soup.find("input", {"name": "_token"})
    if inp and inp.get("value"):
        return str(inp["value"]).strip()
    return None


def _extract_api_error_message(resp: httpx.Response) -> str:
    try:
        data = resp.json()
    except ValueError:
        data = None
    if isinstance(data, dict):
        msg = str(data.get("message") or data.get("error") or "").strip()
        errors = data.get("errors")
        if isinstance(errors, dict):
            details: list[str] = []
            for field_name, errs in errors.items():
                if isinstance(errs, list) and errs:
                    details.append(f"{field_name}: {errs[0]}")
                elif isinstance(errs, str):
                    details.append(f"{field_name}: {errs}")
            if details:
                joined = "; ".join(details[:3])
                msg = f"{msg} ({joined})" if msg and joined not in msg else joined
        if msg:
            return msg
    return resp.text[:300].strip() or f"HTTP {resp.status_code}"


def _is_slug_collision_error(status_code: int, message: str) -> bool:
    if status_code != 422:
        return False
    low = (message or "").lower()
    return any(
        kw in low
        for kw in (
            "slug",
            "permalink",
            "already been taken",
            "already exists",
            "duplicate",
            "unique",
            "tồn tại",
            "trùng",
        )
    )


def render_single_chapter_html(
    chapter: dict[str, Any],
    *,
    include_heading: bool = False,
    url_overrides: dict[str, str] | None = None,
) -> tuple[str, str]:
    """Render one Story chapter into clean HTML and plain text for Feji /admin/api/v1/posts."""
    overrides = url_overrides or {}
    html_parts: list[str] = []
    text_parts: list[str] = []

    if include_heading:
        ch_num = int(chapter.get("chapter_number") or 1)
        marker = format_cms_chapter_marker(ch_num, str(chapter.get("title") or ""))
        html_parts.append(f"<h2>{html.escape(marker, quote=True)}</h2>")

    seen_imgs: set[str] = set()
    for el in chapter.get("elements") or []:
        etype = el.get("type") or "text"
        if etype == "image":
            src = str(el.get("url") or "").strip()
            local_p = str(el.get("local_path") or "").strip()
            final_url = overrides.get(local_p) or overrides.get(src) or src
            if final_url and final_url.startswith(("http://", "https://")) and final_url not in seen_imgs:
                seen_imgs.add(final_url)
                alt = html.escape(str(el.get("alt") or ""), quote=True)
                safe_u = html.escape(final_url, quote=True)
                html_parts.append(f'<p><img src="{safe_u}" alt="{alt}" /></p>')
            continue

        raw_text = str(el.get("text") or "").strip()
        if not raw_text:
            continue
        inline_html = _format_inline_markdown(raw_text)
        if etype == "heading":
            html_parts.append(f"<h3>{inline_html}</h3>")
        elif etype == "quote":
            html_parts.append(f"<blockquote><p>{inline_html}</p></blockquote>")
        else:
            html_parts.append(f"<p>{inline_html}</p>")
        text_parts.append(raw_text)

    return "\n".join(html_parts).strip(), "\n\n".join(text_parts).strip()


def build_chapter_navigation_html(
    *,
    prev_url: str | None = None,
    prev_label: str = "Previous Chapter",
    next_url: str | None = None,
    next_label: str = "Next Chapter",
) -> str:
    """Build an inline-styled Previous / Next chapter navigation bar preserved by Feji's HTML sanitizer.

    Required because Feji themes like Inkitt Editorial ignore `prev_chapter` / `next_chapter`
    when posts are published standalone without a Series (`series_id = null`).
    """
    if not prev_url and not next_url:
        return ""

    buttons: list[str] = []
    if prev_url:
        safe_prev = html.escape(prev_url, quote=True)
        safe_plabel = html.escape(prev_label, quote=True)
        buttons.append(
            f'<a href="{safe_prev}" '
            f'style="display:inline-flex;align-items:center;gap:8px;padding:12px 20px;'
            f"background:#f3f4f6;color:#1f2937;border:1px solid #d1d5db;font-weight:600;"
            f'font-size:15px;border-radius:10px;text-decoration:none;line-height:1.2;">'
            f"&larr; {safe_plabel}</a>"
        )

    if next_url:
        safe_next = html.escape(next_url, quote=True)
        safe_nlabel = html.escape(next_label, quote=True)
        buttons.append(
            f'<a href="{safe_next}" '
            f'style="display:inline-flex;align-items:center;gap:8px;padding:12px 24px;'
            f"background:#178e82;color:#ffffff;font-weight:700;font-size:15px;"
            f'border-radius:10px;text-decoration:none;line-height:1.2;margin-left:auto;">'
            f"{safe_nlabel} &rarr;</a>"
        )

    justify = (
        "space-between"
        if (prev_url and next_url)
        else ("flex-end" if next_url else "flex-start")
    )
    return (
        f'<div style="margin-top:32px;padding-top:20px;border-top:1px solid #e5e7eb;'
        f'display:flex;flex-wrap:wrap;justify-content:{justify};align-items:center;gap:12px;">'
        + "".join(buttons)
        + "</div>"
    )


def _build_chapter_title_and_slug(
    story_title: str,
    base_story_slug: str,
    chapter_number: int,
    *,
    is_multi: bool,
) -> tuple[str, str]:
    clean_story = truncate_cms_text(story_title, FEJI_ADMIN_MAX_TITLE_LEN) or "Untitled Story"
    if not is_multi:
        return clean_story, base_story_slug[:FEJI_ADMIN_MAX_SLUG_LEN].strip("-") or "story"

    prefix = f"Chapter {chapter_number} — "
    max_tail = max(20, FEJI_ADMIN_MAX_TITLE_LEN - len(prefix))
    ch_title = f"{prefix}{truncate_cms_text(clean_story, max_tail)}"
    ch_slug = f"chapter-{chapter_number}-{base_story_slug}"[:FEJI_ADMIN_MAX_SLUG_LEN].strip("-")
    if not ch_slug:
        ch_slug = f"chapter-{chapter_number}-story"
    return ch_title, ch_slug


def _detect_ttc_platform_on_feji_login(login_page: httpx.Response, origin: str) -> str | None:
    soup = BeautifulSoup(login_page.text, "html.parser")
    has_laravel_token = soup.find("input", {"name": "_token"}) is not None
    has_ttc_csrf = soup.find("input", {"name": "csrf_token"}) is not None
    title_text = (soup.title.get_text(" ", strip=True) if soup.title else "").lower()
    host = (urlparse(str(login_page.url) or origin).netloc or "").lower()
    if not has_laravel_token and (has_ttc_csrf or "cms network" in title_text or "ttcnetwork.site" in host):
        suggested = "TTC Studio (cms.ttcnetwork.site)" if "ttcnetwork.site" in host else "TTC CMS Site con"
        return format_user_actionable_error(
            f"Trang {origin} sử dụng nền tảng {suggested}, không phải Feji Admin",
            f"Mở Cài đặt CMS → đổi Loại CMS sang '{suggested}', sau đó lưu và thử lại.",
        )
    return None


async def feji_admin_login_with_origin(
    client: httpx.AsyncClient,
    origin: str,
    username: str,
    password: str,
) -> tuple[str, str]:
    """Authenticate against a Feji site via Laravel /login form and return (csrf_token, effective_origin).

    Automatically adopts the final redirected origin (e.g. http:// -> https://) so Secure session cookies
    and POST bodies are never dropped during HTTP->HTTPS redirects.
    """
    try:
        login_page = await _feji_request_with_retry(client, "GET", f"{origin}/login")
    except httpx.HTTPError as exc:
        raise CmsApiError(
            f"Không kết nối được tới {origin}/login: {format_http_error(exc)}"
        ) from exc

    final_get_parsed = urlparse(str(login_page.url))
    effective_origin = (
        f"{final_get_parsed.scheme}://{final_get_parsed.netloc}"
        if final_get_parsed.scheme in ("http", "https") and final_get_parsed.netloc
        else origin
    )

    if login_page.status_code >= 400:
        raise CmsApiError(
            f"Trang đăng nhập {effective_origin}/login trả HTTP {login_page.status_code}.",
            status_code=login_page.status_code,
        )

    wrong_platform_msg = _detect_ttc_platform_on_feji_login(login_page, effective_origin)
    if wrong_platform_msg:
        raise CmsApiError(wrong_platform_msg, status_code=400)

    login_token = _extract_login_token(login_page.text)
    if not login_token:
        raise CmsApiError(
            format_user_actionable_error(
                f"Không tìm thấy CSRF _token trên trang {effective_origin}/login",
                "Kiểm tra lại URL Site Feji có đúng không và có chọn đúng loại CMS không.",
            )
        )

    payload = {
        "_token": login_token,
        "email": (username or "").strip(),
        "password": password or "",
        "remember": "on",
    }
    try:
        resp = await _feji_request_with_retry(
            client,
            "POST",
            f"{effective_origin}/login",
            data=payload,
            headers={"Referer": f"{effective_origin}/login", "Origin": effective_origin},
        )
    except httpx.HTTPError as exc:
        raise CmsApiError(
            f"Lỗi mạng khi đăng nhập {effective_origin}/login: {format_http_error(exc)}"
        ) from exc

    final_post_parsed = urlparse(str(resp.url))
    if final_post_parsed.scheme in ("http", "https") and final_post_parsed.netloc:
        effective_origin = f"{final_post_parsed.scheme}://{final_post_parsed.netloc}"
    final_path = final_post_parsed.path.rstrip("/").lower()
    if resp.status_code == 429:
        raise CmsApiError(
            f"HTTP 429: Too Many Attempts khi đăng nhập {effective_origin}. Vui lòng đợi 1 phút rồi thử lại.",
            status_code=429,
        )
    if resp.status_code >= 500:
        raise CmsApiError(
            f"Máy chủ {effective_origin} trả lỗi HTTP {resp.status_code} khi đăng nhập. Vui lòng thử lại sau ít phút.",
            status_code=resp.status_code,
        )
    if resp.status_code >= 400 or final_path.endswith("/login"):
        raise CmsApiError(
            format_user_actionable_error(
                f"Đăng nhập {effective_origin} thất bại — kiểm tra lại Tài khoản/Email hoặc Mật khẩu",
                "Đảm bảo URL bắt đầu bằng https://, nhập đúng Tài khoản/Email & Mật khẩu đăng nhập /admin của site này.",
            ),
            status_code=401,
        )

    csrf = _extract_meta_csrf(resp.text)
    if not csrf or "/admin" not in final_path:
        try:
            dash_resp = await _feji_request_with_retry(
                client, "GET", f"{effective_origin}/admin/dashboard"
            )
        except httpx.HTTPError as exc:
            raise CmsApiError(
                f"Lỗi mạng khi mở {effective_origin}/admin/dashboard: {format_http_error(exc)}"
            ) from exc
        dash_path = urlparse(str(dash_resp.url)).path.rstrip("/").lower()
        if dash_resp.status_code >= 400 or dash_path.endswith("/login"):
            raise CmsApiError(
                format_user_actionable_error(
                    f"Đăng nhập {effective_origin} thất bại hoặc tài khoản không có quyền truy cập /admin",
                    "Kiểm tra lại Tài khoản/Email, Mật khẩu và quyền Admin/Editor trên site Feji.",
                ),
                status_code=401,
            )
        csrf = _extract_meta_csrf(dash_resp.text)

    if not csrf:
        raise CmsApiError(f"Không tìm thấy meta csrf-token sau khi đăng nhập {effective_origin}/admin/dashboard.")
    return csrf, effective_origin


async def feji_admin_login(
    client: httpx.AsyncClient,
    origin: str,
    username: str,
    password: str,
) -> str:
    """Authenticate against a Feji site via Laravel /login form and return the Admin SPA CSRF token."""
    csrf, _effective_origin = await feji_admin_login_with_origin(client, origin, username, password)
    return csrf


class FejiAdminClient:
    """Async web-session client for Feji CMS (/login + /admin/api/v1/*) without needing an API token."""

    chapter_pace_seconds: float = FEJI_CHAPTER_PACE_SECONDS

    def _api_headers(self, origin: str, csrf: str, *, json_body: bool = False) -> dict[str, str]:
        headers = {
            "Accept": "application/json",
            "X-Requested-With": "XMLHttpRequest",
            "X-CSRF-TOKEN": csrf,
            "Origin": origin,
            "Referer": f"{origin}/admin/dashboard",
        }
        if json_body:
            headers["Content-Type"] = "application/json"
        return headers

    async def _refresh_csrf(self, client: httpx.AsyncClient, origin: str) -> str:
        dash = await client.get(f"{origin}/admin/dashboard")
        csrf = _extract_meta_csrf(dash.text)
        if not csrf:
            raise CmsApiError("Phiên đăng nhập Feji đã hết hạn (không lấy lại được CSRF token).", status_code=401)
        return csrf

    async def _fetch_taxonomy_all_pages(
        self,
        client: httpx.AsyncClient,
        origin: str,
        csrf: str,
        taxonomy: str,
    ) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        page = 1
        max_pages = 30
        headers = self._api_headers(origin, csrf)
        while page <= max_pages:
            try:
                resp = await _feji_request_with_retry(
                    client,
                    "GET",
                    f"{origin}/admin/api/v1/taxonomies/{taxonomy}",
                    params={"per_page": 100, "page": page},
                    headers=headers,
                )
            except httpx.HTTPError as exc:
                raise CmsApiError(
                    f"Lỗi mạng khi tải danh sách {taxonomy} từ Feji /admin: {format_http_error(exc)}"
                ) from exc

            if resp.status_code in (401, 403):
                raise CmsApiError(
                    f"Không có quyền tải {taxonomy} trên {origin} (HTTP {resp.status_code}).",
                    status_code=resp.status_code,
                )
            if resp.status_code >= 400:
                # Non-fatal for tags if role lacks tag permission
                if taxonomy == "tags":
                    break
                raise CmsApiError(
                    f"Lỗi tải {taxonomy} từ Feji /admin: {_extract_api_error_message(resp)}",
                    status_code=resp.status_code,
                )

            try:
                payload = resp.json()
            except ValueError:
                break

            data_box = payload.get("data") if isinstance(payload, dict) else None
            batch: list[Any] = []
            last_page = 1
            if isinstance(data_box, dict):
                raw_batch = data_box.get("data")
                if isinstance(raw_batch, list):
                    batch = raw_batch
                last_page = int(data_box.get("last_page") or 1)
            elif isinstance(data_box, list):
                batch = data_box

            for row in batch:
                if not isinstance(row, dict) or row.get("id") is None:
                    continue
                label = str(row.get("title") or row.get("name") or f"#{row['id']}").strip()
                items.append({"id": int(row["id"]), "name": label})

            if page >= last_page or not batch:
                break
            page += 1
        return items

    async def fetch_metadata(
        self,
        site_url: str,
        username: str,
        password: str,
    ) -> dict[str, Any]:
        origin = normalize_feji_origin(site_url)
        async with httpx.AsyncClient(
            timeout=FEJI_HTTP_TIMEOUT, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0"}
        ) as client:
            csrf, origin = await feji_admin_login_with_origin(client, origin, username, password)
            me_resp = await client.get(
                f"{origin}/admin/api/v1/me",
                headers=self._api_headers(origin, csrf),
            )
            if me_resp.status_code in (401, 403):
                raise CmsApiError(
                    "Đăng nhập Feji không hợp lệ hoặc phiên bị từ chối.",
                    status_code=me_resp.status_code,
                )
            cats, tags = await asyncio.gather(
                self._fetch_taxonomy_all_pages(client, origin, csrf, "categories"),
                self._fetch_taxonomy_all_pages(client, origin, csrf, "tags"),
            )
        return {
            "categories": cats,
            "tags": tags,
            "series": [],
            "sites": [],
        }

    async def _upload_image_via_session(
        self,
        client: httpx.AsyncClient,
        origin: str,
        csrf: str,
        local_path: Path,
        *,
        is_editor: bool = False,
    ) -> str:
        prepared = prepare_upload_image(local_path)
        if prepared is not None:
            upload_name, raw_bytes, content_type = prepared
        else:
            raw_bytes = local_path.read_bytes()
            mime, _ = mimetypes.guess_type(local_path.name)
            upload_name = local_path.name
            content_type = mime or "image/jpeg"
        presign_payload = {
            "fileName": upload_name,
            "contentType": content_type,
            "size": len(raw_bytes),
            "auditContext": {
                "record_type": "RichTextEditor" if is_editor else "Post",
                "action_label": "upload inline editor image" if is_editor else "upload featured image",
            },
        }
        try:
            presign_resp = await _feji_request_with_retry(
                client,
                "POST",
                f"{origin}/admin/api/v1/uploads/presigned-image-url",
                json=presign_payload,
                headers=self._api_headers(origin, csrf, json_body=True),
            )
        except httpx.HTTPError as exc:
            raise CmsApiError(
                f"Lỗi mạng khi xin URL upload ảnh trên Feji /admin: {format_http_error(exc)}"
            ) from exc

        if presign_resp.status_code >= 400:
            raise CmsApiError(
                f"Feji /admin từ chối tạo presigned URL upload ảnh: {_extract_api_error_message(presign_resp)}",
                status_code=presign_resp.status_code,
            )

        try:
            body = presign_resp.json()
        except ValueError as exc:
            raise CmsApiError("Phản hồi presigned-image-url không phải JSON hợp lệ.") from exc

        data = body.get("data") if isinstance(body, dict) else None
        upload_info = data.get("upload") if isinstance(data, dict) else None
        upload_url = upload_info.get("url") if isinstance(upload_info, dict) else None
        file_url = data.get("fileUrl") if isinstance(data, dict) else None
        if not upload_url or not file_url:
            raise CmsApiError("Feji /admin không trả về presigned upload URL hoặc fileUrl.")

        put_headers: dict[str, str] = {}
        raw_headers = upload_info.get("headers") if isinstance(upload_info, dict) else None
        if isinstance(raw_headers, dict):
            for k, v in raw_headers.items():
                if str(k).lower() in ("content-length", "host"):
                    continue
                put_headers[str(k)] = str(v)
        if not any(k.lower() == "content-type" for k in put_headers):
            put_headers["Content-Type"] = content_type

        method = str(upload_info.get("method") or "PUT").upper()
        try:
            async with httpx.AsyncClient(timeout=45.0) as upload_client:
                put_resp = await upload_client.request(
                    method,
                    str(upload_url),
                    content=raw_bytes,
                    headers=put_headers,
                )
        except httpx.HTTPError as exc:
            raise CmsApiError(
                f"Lỗi mạng khi tải ảnh lên storage Feji: {format_http_error(exc)}"
            ) from exc

        if put_resp.status_code >= 400:
            raise CmsApiError(
                f"Upload ảnh lên storage Feji thất bại (HTTP {put_resp.status_code}).",
                status_code=put_resp.status_code,
            )
        return str(file_url)

    async def _lookup_existing_post_by_slug(
        self,
        client: httpx.AsyncClient,
        origin: str,
        csrf: str,
        candidate_slug: str,
        payload_snapshot: dict[str, Any],
    ) -> dict[str, Any] | None:
        """Check whether a timed-out POST /admin/api/v1/posts actually succeeded on Feji before retrying."""
        try:
            r = await client.get(
                f"{origin}/admin/api/v1/posts",
                params={"search": candidate_slug, "per_page": 10},
                headers=self._api_headers(origin, csrf),
            )
            if r.status_code != 200:
                return None
            body = r.json()
        except Exception:
            return None

        data_box = body.get("data") if isinstance(body, dict) else None
        rows: list[Any] = []
        if isinstance(data_box, dict) and isinstance(data_box.get("data"), list):
            rows = data_box["data"]
        elif isinstance(data_box, list):
            rows = data_box
        for row in rows:
            if not isinstance(row, dict) or not row.get("id"):
                continue
            r_slug = str(row.get("slug") or "").strip()
            if r_slug == candidate_slug:
                permalink = str(row.get("permalink") or "").strip()
                if not permalink or not permalink.startswith(("http://", "https://")):
                    permalink = f"{origin}/blog/{r_slug}"
                return {
                    "postId": int(row["id"]),
                    "title": str(row.get("title") or payload_snapshot.get("title") or ""),
                    "slug": r_slug,
                    "link": permalink,
                    "version": str(row.get("version") or "1"),
                    "payload_snapshot": payload_snapshot,
                }
        return None

    async def _create_single_post(
        self,
        client: httpx.AsyncClient,
        origin: str,
        csrf: str,
        *,
        title: str,
        base_slug: str,
        description_html: str,
        image_url: str | None,
        category_id: int | None,
        tag_ids: list[int],
        seo_title: str,
        seo_description: str,
        seo_keywords: str,
        is_published: bool,
        prev_chapter_slug: str | None,
    ) -> tuple[dict[str, Any], str]:
        candidate_slug = base_slug[:FEJI_ADMIN_MAX_SLUG_LEN].strip("-") or "story"
        active_csrf = csrf
        last_err = ""
        rl_retries = 0
        transient_retries = 0
        slug_retries = 0

        for _attempt in range(14):
            payload: dict[str, Any] = {
                "title": truncate_cms_text(title, FEJI_ADMIN_MAX_TITLE_LEN) or "Untitled Chapter",
                "slug": candidate_slug,
                "image": (image_url or "").strip(),
                "description": description_html or f"<p>{html.escape(title)}</p>",
                "seo_title": truncate_cms_text(seo_title, CMS_MAX_SEO_TITLE_LEN),
                "seo_description": truncate_cms_text(seo_description, CMS_MAX_FIELD_LEN),
                "seo_keywords": truncate_cms_text(seo_keywords, CMS_MAX_FIELD_LEN),
                "selected_categories": [int(category_id)] if category_id is not None else [],
                "selected_tags": [int(t) for t in tag_ids],
                "is_active": bool(is_published),
                "is_home": bool(is_published),
                "is_top": bool(is_published),
                "series_id": None,
                "prev_chapter": prev_chapter_slug,
                "next_chapter": None,
            }

            try:
                resp = await client.post(
                    f"{origin}/admin/api/v1/posts",
                    json=payload,
                    headers=self._api_headers(origin, active_csrf, json_body=True),
                )
            except httpx.HTTPError as exc:
                existing = await self._lookup_existing_post_by_slug(
                    client, origin, active_csrf, candidate_slug, payload
                )
                if existing is not None:
                    return existing, active_csrf
                if transient_retries < len(FEJI_RETRY_BACKOFFS):
                    await asyncio.sleep(FEJI_RETRY_BACKOFFS[transient_retries])
                    transient_retries += 1
                    continue
                raise CmsApiError(
                    f"Lỗi mạng / timeout khi gọi POST /admin/api/v1/posts (trạng thái ghi chưa rõ): {format_http_error(exc)}",
                    uncertain=True,
                ) from exc

            if resp.status_code == 419:
                active_csrf = await self._refresh_csrf(client, origin)
                continue

            if resp.status_code == 429:
                # Laravel ThrottleRequests rejects before controller execution -> safe to wait & retry directly
                if rl_retries < FEJI_MAX_429_RETRIES:
                    wait_sec = compute_rate_limit_wait_seconds(resp.headers, rl_retries)
                    await asyncio.sleep(wait_sec)
                    rl_retries += 1
                    continue
                raise CmsApiError(
                    f"HTTP 429: {_extract_api_error_message(resp)} (Feji đang giới hạn tần suất gửi yêu cầu; hệ thống đã tự chờ và thử lại nhưng máy chủ vẫn bận. Vui lòng đợi 1 phút rồi thử lại.)",
                    status_code=429,
                )

            if resp.status_code in TRANSIENT_RETRY_STATUSES:
                existing = await self._lookup_existing_post_by_slug(
                    client, origin, active_csrf, candidate_slug, payload
                )
                if existing is not None:
                    return existing, active_csrf
                if transient_retries < len(FEJI_RETRY_BACKOFFS):
                    await asyncio.sleep(FEJI_RETRY_BACKOFFS[transient_retries])
                    transient_retries += 1
                    continue
                raise CmsApiError(
                    f"Feji /admin trả lỗi server HTTP {resp.status_code}: {resp.text[:240]}",
                    status_code=resp.status_code,
                    uncertain=True,
                )

            if resp.status_code >= 500:
                raise CmsApiError(
                    f"Feji /admin trả lỗi server HTTP {resp.status_code}: {resp.text[:240]}",
                    status_code=resp.status_code,
                    uncertain=True,
                )

            if resp.status_code in (401, 403):
                raise CmsApiError(
                    f"Feji /admin từ chối quyền tạo bài (HTTP {resp.status_code}): {_extract_api_error_message(resp)}",
                    status_code=resp.status_code,
                )

            if resp.status_code >= 400:
                last_err = _extract_api_error_message(resp)
                if _is_slug_collision_error(resp.status_code, last_err) and slug_retries < 4:
                    slug_retries += 1
                    tag = str(slug_retries + 1) if slug_retries < 4 else secrets.token_hex(2)
                    candidate_slug = build_suffixed_slug(base_slug, tag)[:FEJI_ADMIN_MAX_SLUG_LEN].strip("-")
                    continue
                raise CmsApiError(
                    f"Feji /admin từ chối tạo bài '{title}' (HTTP {resp.status_code}): {last_err}",
                    status_code=resp.status_code,
                )

            try:
                body = resp.json()
            except ValueError as exc:
                raise CmsApiError("Phản hồi POST /admin/api/v1/posts không phải JSON hợp lệ.", uncertain=True) from exc

            data = body.get("data") if isinstance(body, dict) else None
            if not isinstance(data, dict) or not data.get("id"):
                raise CmsApiError("Feji /admin không trả về ID bài viết sau khi tạo.", uncertain=True)

            actual_slug = str(data.get("slug") or candidate_slug).strip()
            permalink = str(data.get("permalink") or "").strip()
            if not permalink or not permalink.startswith(("http://", "https://")):
                permalink = f"{origin}/blog/{actual_slug}"

            return (
                {
                    "postId": int(data["id"]),
                    "title": str(data.get("title") or payload["title"]),
                    "slug": actual_slug,
                    "link": permalink,
                    "version": str(data.get("version") or "1"),
                    "payload_snapshot": payload,
                },
                active_csrf,
            )

        raise CmsApiError(f"Feji /admin không tạo được bài '{title}': {last_err}")

    async def _ensure_chapter_links(
        self,
        client: httpx.AsyncClient,
        origin: str,
        csrf: str,
        created_posts: list[dict[str, Any]],
    ) -> tuple[bool, str | None]:
        """Inject clickable Previous/Next Chapter buttons into each chapter's HTML and sync Feji's
        prev_chapter / next_chapter metadata (with series_id=None for standalone per-chapter posts).
        """
        if len(created_posts) < 2:
            return True, None

        active_csrf = csrf
        warnings: list[str] = []

        # Chapters 0..N-2 need Next Chapter button (and Previous Chapter for 1..N-2) + next_chapter metadata.
        # Last chapter (N-1) already receives its Previous Chapter button and prev_chapter during creation.
        for idx in range(len(created_posts) - 1):
            cur = created_posts[idx]
            nxt = created_posts[idx + 1]
            prv = created_posts[idx - 1] if idx > 0 else None

            nxt_slug = str(nxt.get("slug") or "").strip()
            nxt_url = str(nxt.get("link") or "").strip() or (f"{origin}/blog/{nxt_slug}" if nxt_slug else "")
            prv_slug = str(prv.get("slug") or "").strip() if prv else None
            prv_url = (
                str(prv.get("link") or "").strip() or (f"{origin}/blog/{prv_slug}" if prv_slug else None)
                if prv
                else None
            )
            if not nxt_slug or not nxt_url:
                continue

            nxt_ch_num = int(nxt.get("chapter_number") or (idx + 2))
            prv_ch_num = int(prv.get("chapter_number") or idx) if prv else None
            nav_html = build_chapter_navigation_html(
                prev_url=prv_url,
                prev_label=f"Previous Chapter (Chapter {prv_ch_num})" if prv_ch_num else "Previous Chapter",
                next_url=nxt_url,
                next_label=f"Next Chapter (Chapter {nxt_ch_num})",
            )

            try:
                get_resp = await _feji_request_with_retry(
                    client,
                    "GET",
                    f"{origin}/admin/api/v1/posts/{cur['postId']}",
                    headers=self._api_headers(origin, active_csrf),
                )
                if get_resp.status_code != 200:
                    warnings.append(f"Không đọc được bài #{cur['postId']} để gắn nút Next Chapter.")
                    continue
                cur_data = (get_resp.json() or {}).get("data") or {}
                snap = dict(cur.get("payload_snapshot") or {})

                base_html = str(
                    cur.get("base_description_html")
                    or cur_data.get("description")
                    or snap.get("description")
                    or ""
                ).strip()
                if nxt_url in base_html:
                    updated_desc = base_html
                else:
                    updated_desc = f"{base_html}\n{nav_html}".strip() if base_html else nav_html

                cur_next_meta = str(cur_data.get("next_chapter") or "").strip()
                cur_desc_remote = str(cur_data.get("description") or "")
                if cur_next_meta == nxt_slug and nxt_url in cur_desc_remote:
                    continue

                put_payload: dict[str, Any] = {
                    "title": cur_data.get("title") or snap.get("title") or cur["title"],
                    "slug": cur_data.get("slug") or cur["slug"],
                    "image": cur_data.get("image") or snap.get("image") or "",
                    "description": updated_desc,
                    "seo_title": cur_data.get("seo_title") or snap.get("seo_title") or "",
                    "seo_description": cur_data.get("seo_description") or snap.get("seo_description") or "",
                    "seo_keywords": cur_data.get("seo_keywords") or snap.get("seo_keywords") or "",
                    "selected_categories": cur_data.get("selected_categories")
                    if isinstance(cur_data.get("selected_categories"), list)
                    else snap.get("selected_categories", []),
                    "selected_tags": cur_data.get("selected_tags")
                    if isinstance(cur_data.get("selected_tags"), list)
                    else snap.get("selected_tags", []),
                    "is_active": bool(cur_data.get("is_active", snap.get("is_active", True))),
                    "is_home": bool(cur_data.get("is_home", snap.get("is_home", True))),
                    "is_top": bool(cur_data.get("is_top", snap.get("is_top", True))),
                    "series_id": None,
                    "prev_chapter": prv_slug,
                    "next_chapter": nxt_slug,
                    "version": str(cur_data.get("version") or cur.get("version") or "1"),
                }
                put_resp = await _feji_request_with_retry(
                    client,
                    "PUT",
                    f"{origin}/admin/api/v1/posts/{cur['postId']}",
                    json=put_payload,
                    headers=self._api_headers(origin, active_csrf, json_body=True),
                )
                if put_resp.status_code == 419:
                    active_csrf = await self._refresh_csrf(client, origin)
                    put_resp = await _feji_request_with_retry(
                        client,
                        "PUT",
                        f"{origin}/admin/api/v1/posts/{cur['postId']}",
                        json=put_payload,
                        headers=self._api_headers(origin, active_csrf, json_body=True),
                    )
                if put_resp.status_code >= 400:
                    warnings.append(
                        f"Không gắn được nút Next Chapter cho bài #{cur['postId']} (HTTP {put_resp.status_code})."
                    )
            except Exception as exc:
                warnings.append(f"Lỗi gắn nút Next Chapter cho bài #{cur['postId']}: {format_http_error(exc)}")

        if warnings:
            return False, " | ".join(warnings[:3])
        return True, None

    async def publish_story(
        self,
        site_url: str,
        username: str,
        password: str,
        *,
        story_title: str,
        chapters: list[dict[str, Any]],
        category_id: int | None = None,
        tag_ids: list[int] | None = None,
        status_value: str = "published",
        apply_image_to_all: bool = True,
        upload_images_to_cdn: bool = True,
        cover_local_path: str | None = None,
        cover_image_url: str | None = None,
    ) -> dict[str, Any]:
        if not chapters:
            raise CmsApiError("Truyện chưa có chương nào để đăng.")

        origin = normalize_feji_origin(site_url)
        clean_story_title = (story_title or "").strip() or "Untitled Story"
        base_story_slug = slugify(clean_story_title)[:150].strip("-") or "story"
        is_published = str(status_value).strip().lower() != "draft"
        is_multi = len(chapters) > 1
        safe_tag_ids = [int(t) for t in (tag_ids or [])]

        async with httpx.AsyncClient(
            timeout=FEJI_HTTP_TIMEOUT, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0"}
        ) as client:
            csrf, origin = await feji_admin_login_with_origin(client, origin, username, password)

            # 1. Optional direct presigned upload via admin session (no bsu_ upload token required)
            url_overrides: dict[str, str] = {}
            uploaded_count = 0
            final_cover_url = (cover_image_url or "").strip() or None

            if upload_images_to_cdn:
                seen_local: set[str] = set()
                if cover_local_path and Path(cover_local_path).is_file():
                    seen_local.add(cover_local_path)
                    try:
                        hosted_cover = await self._upload_image_via_session(
                            client, origin, csrf, Path(cover_local_path), is_editor=False
                        )
                        final_cover_url = hosted_cover
                        url_overrides[cover_local_path] = hosted_cover
                        if cover_image_url:
                            url_overrides[cover_image_url] = hosted_cover
                        uploaded_count += 1
                    except CmsApiError:
                        # Fall back gracefully to existing cover_image_url
                        pass

                for ch in chapters:
                    for el in ch.get("elements") or []:
                        if el.get("type") == "image" and el.get("local_path"):
                            lp = str(el["local_path"])
                            if lp not in seen_local and Path(lp).is_file():
                                seen_local.add(lp)
                                try:
                                    hosted_img = await self._upload_image_via_session(
                                        client, origin, csrf, Path(lp), is_editor=True
                                    )
                                    url_overrides[lp] = hosted_img
                                    if el.get("url"):
                                        url_overrides[str(el["url"])] = hosted_img
                                    uploaded_count += 1
                                except CmsApiError:
                                    pass

            # 2. Publish each chapter as its own standalone post (no Series), passing prev_chapter = previous slug
            created_posts_raw: list[dict[str, Any]] = []
            prev_slug: str | None = None
            prev_link: str | None = None
            prev_ch_num: int | None = None
            total_chapters = len(chapters)

            for idx, ch in enumerate(chapters, start=1):
                if total_chapters >= 10 and idx > 1 and self.chapter_pace_seconds > 0:
                    await asyncio.sleep(self.chapter_pace_seconds)
                ch_num = int(ch.get("chapter_number") or idx)
                ch_title, ch_slug = _build_chapter_title_and_slug(
                    clean_story_title, base_story_slug, ch_num, is_multi=is_multi
                )
                ch_html, _ch_text = render_single_chapter_html(
                    ch, include_heading=is_multi, url_overrides=url_overrides
                )
                seo = build_seo_metadata(ch_title, [ch])
                ch_cover = final_cover_url if (idx == 1 or apply_image_to_all) else None

                # For the final chapter of a multi-chapter story, attach Previous Chapter button immediately
                initial_desc_html = ch_html
                if is_multi and idx == total_chapters and prev_link:
                    tail_nav = build_chapter_navigation_html(
                        prev_url=prev_link,
                        prev_label=f"Previous Chapter (Chapter {prev_ch_num})" if prev_ch_num else "Previous Chapter",
                    )
                    initial_desc_html = f"{ch_html}\n{tail_nav}".strip() if ch_html else tail_nav

                rec, csrf = await self._create_single_post(
                    client,
                    origin,
                    csrf,
                    title=ch_title,
                    base_slug=ch_slug,
                    description_html=initial_desc_html,
                    image_url=ch_cover,
                    category_id=category_id,
                    tag_ids=safe_tag_ids,
                    seo_title=seo["seo_title"],
                    seo_description=seo["seo_description"],
                    seo_keywords=seo["seokeyword"],
                    is_published=is_published,
                    prev_chapter_slug=prev_slug,
                )
                rec["chapter_number"] = ch_num
                rec["base_description_html"] = ch_html
                created_posts_raw.append(rec)
                prev_slug = rec["slug"]
                prev_link = rec["link"]
                prev_ch_num = ch_num

            # 3. Guarantee reciprocal next_chapter links across all consecutive chapters
            linked_ok, link_warning = await self._ensure_chapter_links(
                client, origin, csrf, created_posts_raw
            )

            created_posts = [
                {
                    "postId": rec["postId"],
                    "title": rec["title"],
                    "slug": rec["slug"],
                    "link": rec["link"],
                }
                for rec in created_posts_raw
            ]
            first_url = created_posts[0]["link"] if created_posts else None
            return {
                "posts": created_posts,
                "first_chapter_url": first_url,
                "cover_image_url": final_cover_url,
                "uploaded_images_count": uploaded_count,
                "linked_chapters": linked_ok if is_multi else True,
                "link_warning": link_warning,
            }

    async def verify_posts(
        self,
        site_url: str,
        username: str,
        password: str,
        *,
        posts: list[dict[str, Any]],
        expect_published: bool = True,
    ) -> tuple[bool, list[str]]:
        origin = normalize_feji_origin(site_url)
        errors: list[str] = []
        if not posts:
            return False, ["Chưa có bài viết nào để xác minh trên Feji /admin."]

        # Check all posts for <= 20 chapters; for very large stories verify head + tail
        if len(posts) <= 20:
            check_indices = list(range(len(posts)))
        else:
            check_indices = sorted(set(list(range(5)) + list(range(len(posts) - 3, len(posts)))))

        async with httpx.AsyncClient(
            timeout=FEJI_HTTP_TIMEOUT, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0"}
        ) as client:
            csrf, origin = await feji_admin_login_with_origin(client, origin, username, password)
            headers = self._api_headers(origin, csrf)
            sem = asyncio.Semaphore(4)

            async def _fetch_post(pid: int) -> tuple[int, dict[str, Any] | None, str | None]:
                async with sem:
                    try:
                        r = await client.get(f"{origin}/admin/api/v1/posts/{pid}", headers=headers)
                        if r.status_code != 200:
                            return pid, None, f"Không đọc lại được bài #{pid} trên Feji /admin (HTTP {r.status_code})."
                        data = (r.json() or {}).get("data")
                        if not isinstance(data, dict):
                            return pid, None, f"Dữ liệu bài #{pid} trả về không hợp lệ."
                        return pid, data, None
                    except Exception as exc:
                        return pid, None, f"Lỗi kiểm tra bài #{pid}: {format_http_error(exc)}"

            fetched_by_idx: dict[int, dict[str, Any]] = {}
            valid_pairs: list[tuple[int, int]] = []
            for idx in check_indices:
                pid = posts[idx].get("postId") or posts[idx].get("id")
                if not pid:
                    errors.append(f"Chương #{idx + 1} thiếu postId.")
                else:
                    valid_pairs.append((idx, int(pid)))

            results = await asyncio.gather(*(_fetch_post(pid) for _idx, pid in valid_pairs))
            for (idx, _pid), (_rpid, data, err) in zip(valid_pairs, results):
                if err:
                    errors.append(err)
                    continue
                assert data is not None
                fetched_by_idx[idx] = data
                desc_html = str(data.get("description") or "").strip()
                if not desc_html:
                    errors.append(f"Bài #{data.get('id')} ({data.get('slug')}) có nội dung rỗng trên Feji.")

            # Verify next_chapter / prev_chapter chain + inline Next Chapter button across checked chapters
            for idx in check_indices:
                if idx not in fetched_by_idx:
                    continue
                cur_data = fetched_by_idx[idx]
                desc_html = str(cur_data.get("description") or "")
                if idx + 1 < len(posts):
                    expected_next_slug = str(posts[idx + 1].get("slug") or "").strip()
                    actual_next = str(cur_data.get("next_chapter") or "").strip()
                    if expected_next_slug and expected_next_slug not in actual_next:
                        errors.append(
                            f"Chương {idx + 1} chưa có liên kết Next Chapter trỏ tới '{expected_next_slug}'."
                        )
                    if expected_next_slug and expected_next_slug not in desc_html:
                        errors.append(
                            f"Chương {idx + 1} chưa có nút Next Chapter trỏ tới '{expected_next_slug}' trong nội dung bài."
                        )
                if idx > 0:
                    expected_prev_slug = str(posts[idx - 1].get("slug") or "").strip()
                    actual_prev = str(cur_data.get("prev_chapter") or "").strip()
                    if expected_prev_slug and expected_prev_slug not in actual_prev:
                        errors.append(
                            f"Chương {idx + 1} chưa có liên kết Prev Chapter trỏ tới '{expected_prev_slug}'."
                        )

            first_link = posts[0].get("link")
            if expect_published and isinstance(first_link, str) and first_link.startswith("http"):
                try:
                    pub_resp = await client.get(first_link)
                    if pub_resp.status_code != 200:
                        errors.append(f"Link công khai {first_link} trả HTTP {pub_resp.status_code}.")
                    elif len(posts) >= 2:
                        ch2_slug = str(posts[1].get("slug") or "").strip()
                        if ch2_slug and ch2_slug not in pub_resp.text:
                            errors.append(
                                f"Trang công khai Chương 1 ({first_link}) chưa hiển thị nút Next sang Chương 2 ('{ch2_slug}')."
                            )
                except httpx.HTTPError as exc:
                    errors.append(f"Không kiểm tra được link công khai {first_link}: {format_http_error(exc)}")

        return len(errors) == 0, errors

    async def delete_posts(
        self,
        site_url: str,
        username: str,
        password: str,
        post_ids: list[int],
    ) -> int:
        if not post_ids:
            return 0
        origin = normalize_feji_origin(site_url)
        deleted = 0
        async with httpx.AsyncClient(
            timeout=FEJI_HTTP_TIMEOUT, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0"}
        ) as client:
            csrf, origin = await feji_admin_login_with_origin(client, origin, username, password)
            headers = self._api_headers(origin, csrf)
            for pid in post_ids:
                try:
                    resp = await client.delete(f"{origin}/admin/api/v1/posts/{int(pid)}", headers=headers)
                    if resp.status_code == 419:
                        csrf = await self._refresh_csrf(client, origin)
                        headers = self._api_headers(origin, csrf)
                        resp = await client.delete(f"{origin}/admin/api/v1/posts/{int(pid)}", headers=headers)
                    if resp.status_code < 400:
                        deleted += 1
                except httpx.HTTPError:
                    pass
        return deleted


def get_feji_admin_client() -> FejiAdminClient:
    return FejiAdminClient()

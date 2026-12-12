import asyncio
import html
import re
from typing import Any
from urllib.parse import urlparse
from bs4 import BeautifulSoup
import httpx

from app.core.error_guidance import (
    TRANSIENT_RETRY_STATUSES,
    format_http_error,
    format_user_actionable_error,
)
from app.modules.stories.cms_client import (
    CmsApiError,
    _format_inline_markdown,
    build_suffixed_slug,
    prepare_upload_image,
    prepare_upload_image_bytes,
    truncate_cms_text,
)
from app.modules.stories.parsers import slugify

TTC_CMS_MAX_TITLE_LEN = 220
TTC_CMS_MAX_SLUG_LEN = 180
TTC_CMS_MAX_EXCERPT_WORDS = 420
TTC_CMS_MAX_BODY_HTML_LEN = 1_500_000
TTC_CMS_MAX_BODY_TEXT_LEN = 1_000_000

TTC_HTTP_TIMEOUT = httpx.Timeout(connect=15.0, read=90.0, write=30.0, pool=15.0)
TTC_HTTP_LIMITS = httpx.Limits(max_connections=6, max_keepalive_connections=4)
TTC_LOGIN_RETRY_BACKOFFS = (1.0, 2.5)
TTC_REQUEST_RETRY_BACKOFFS = (1.5, 3.5, 7.0)

_IMAGE_FORMAT_ERROR_RE = re.compile(
    r"(định dạng ảnh|image\s*(format|type|file|invalid|unsupported)|invalid\s+image|unsupported\s+image|"
    r"file\s+type|mime\s*type|chỉ hỗ trợ ảnh|ảnh không hợp lệ|featured_file)",
    re.IGNORECASE,
)


def normalize_site_origin(raw_url: str) -> str:
    """Normalize a TTC CMS or TTC Studio base URL down to scheme://host (no /api or /admin suffix)."""
    cleaned = (raw_url or "").strip().rstrip("/")
    if not cleaned:
        raise CmsApiError("URL CMS không được để trống.")
    if "://" not in cleaned:
        cleaned = f"https://{cleaned}"
    parsed = urlparse(cleaned)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise CmsApiError("URL CMS phải là đường dẫn HTTP/HTTPS hợp lệ.")
    if parsed.username or parsed.password:
        raise CmsApiError("URL CMS không được chứa username hoặc password.")
    return f"{parsed.scheme}://{parsed.netloc}"


def extract_csrf_token(html_text: str) -> str | None:
    soup = BeautifulSoup(html_text, "html.parser")
    inp = soup.find("input", {"name": "csrf_token"})
    if inp and inp.get("value"):
        return str(inp["value"]).strip()
    return None


def extract_clean_html_error(html_text: str, *, max_len: int = 300) -> str:
    """Extract the actual form/alert error from TTC HTML pages without sidebar/navbar noise."""
    if not html_text:
        return ""
    soup = BeautifulSoup(html_text, "html.parser")
    for sel in (
        ".alert-danger",
        ".alert-error",
        ".yield-warning",
        ".flash-error",
        ".form-error",
        ".invalid-feedback",
        "[role='alert']",
        ".error",
        ".alert",
    ):
        el = soup.select_one(sel)
        if el is not None:
            txt = re.sub(r"\s+", " ", el.get_text(" ", strip=True)).strip()
            if txt and len(txt) >= 4:
                return txt[:max_len]

    for junk in soup.select("script, style, nav, aside, header, footer, .sidebar, .topbar"):
        junk.decompose()
    main = soup.select_one("main, form, .content") or soup
    txt = re.sub(r"\s+", " ", main.get_text(" ", strip=True)).strip()
    return txt[:max_len]


def is_image_format_error(message: str) -> bool:
    return bool(_IMAGE_FORMAT_ERROR_RE.search(message or ""))


def _build_multipart_files(
    cover_local_path: str | None,
    *,
    prepared: tuple[str, bytes, str] | None = None,
) -> dict[str, Any]:
    """Always submit multipart/form-data cleanly; attach validated image bytes with accurate MIME type."""
    upload_img = prepared if prepared is not None else prepare_upload_image(cover_local_path)
    if upload_img is not None:
        upload_name, raw_bytes, mime = upload_img
        return {
            "featured_file": (
                upload_name,
                raw_bytes,
                mime,
            )
        }
    return {"featured_file": ("", b"", "application/octet-stream")}


def _detect_feji_platform_on_ttc_login(
    login_page: httpx.Response,
    origin: str,
    client_cookies: Any,
) -> str | None:
    """Detect when a user accidentally points TTC CMS / TTC Studio at a Feji (Laravel/Blogbio) site."""
    soup = BeautifulSoup(login_page.text, "html.parser")
    has_laravel_token = soup.find("input", {"name": "_token"}) is not None
    has_ttc_csrf = soup.find("input", {"name": "csrf_token"}) is not None
    title_text = (soup.title.get_text(" ", strip=True) if soup.title else "").lower()
    host = (urlparse(str(login_page.url) or origin).netloc or "").lower()
    cookie_names = {str(k).lower() for k in getattr(login_page.cookies, "keys", lambda: [])()}
    cookie_names.update(str(k).lower() for k in getattr(client_cookies, "keys", lambda: [])())

    is_feji = (
        (has_laravel_token and not has_ttc_csrf)
        or "xsrf-token" in cookie_names
        or "blogbio" in title_text
        or host.endswith(".feji.io")
    )
    if is_feji:
        return format_user_actionable_error(
            f"Trang {origin} sử dụng nền tảng Feji (Laravel/Blogbio), không phải TTC CMS",
            "Mở Cài đặt CMS → đổi Loại CMS sang 'Feji' và chọn phương thức 'Đăng nhập tài khoản (/admin)', sau đó lưu và thử lại.",
        )
    return None


async def ttc_login(
    client: httpx.AsyncClient,
    origin: str,
    email: str,
    password: str,
) -> str:
    """Authenticate against a TTC CMS Network site using email/password and treeiq_session cookie.

    Adopts the final redirected origin (e.g. http:// -> https://) and retries transient network/5xx blips.
    Returns the effective authenticated origin.
    """
    login_page: httpx.Response | None = None
    last_get_err: Exception | None = None
    for attempt in range(len(TTC_LOGIN_RETRY_BACKOFFS) + 1):
        try:
            resp_get = await client.get(f"{origin}/login")
            if resp_get.status_code in TRANSIENT_RETRY_STATUSES and attempt < len(TTC_LOGIN_RETRY_BACKOFFS):
                await asyncio.sleep(TTC_LOGIN_RETRY_BACKOFFS[attempt])
                continue
            login_page = resp_get
            break
        except httpx.HTTPError as exc:
            last_get_err = exc
            if attempt < len(TTC_LOGIN_RETRY_BACKOFFS):
                await asyncio.sleep(TTC_LOGIN_RETRY_BACKOFFS[attempt])
                continue
            raise CmsApiError(
                f"Không kết nối được tới {origin}/login: {format_http_error(exc)}"
            ) from exc

    if login_page is None:
        raise CmsApiError(
            f"Không kết nối được tới {origin}/login: {format_http_error(last_get_err or RuntimeError('unknown'))}"
        )

    final_get_parsed = urlparse(str(login_page.url))
    effective_origin = (
        f"{final_get_parsed.scheme}://{final_get_parsed.netloc}"
        if final_get_parsed.scheme in ("http", "https") and final_get_parsed.netloc
        else origin
    )

    if login_page.status_code >= 500:
        raise CmsApiError(
            f"Trang đăng nhập {effective_origin}/login đang lỗi máy chủ (HTTP {login_page.status_code}). "
            "Vui lòng chờ 1–2 phút rồi thử lại.",
            status_code=login_page.status_code,
        )

    wrong_platform_msg = _detect_feji_platform_on_ttc_login(login_page, effective_origin, client.cookies)
    if wrong_platform_msg:
        raise CmsApiError(wrong_platform_msg, status_code=400)

    soup = BeautifulSoup(login_page.text, "html.parser")
    payload: dict[str, str] = {
        "email": (email or "").strip(),
        "password": password or "",
    }
    form = soup.find("form")
    if form:
        for inp in form.find_all("input"):
            name = inp.get("name")
            if name and name not in payload and inp.get("type") == "hidden":
                payload[str(name)] = str(inp.get("value") or "")

    resp: httpx.Response | None = None
    for attempt in range(len(TTC_LOGIN_RETRY_BACKOFFS) + 1):
        try:
            resp_post = await client.post(
                f"{effective_origin}/login",
                data=payload,
                headers={"Referer": f"{effective_origin}/login", "Origin": effective_origin},
            )
            if resp_post.status_code in TRANSIENT_RETRY_STATUSES and attempt < len(TTC_LOGIN_RETRY_BACKOFFS):
                await asyncio.sleep(TTC_LOGIN_RETRY_BACKOFFS[attempt])
                continue
            resp = resp_post
            break
        except httpx.HTTPError as exc:
            if attempt < len(TTC_LOGIN_RETRY_BACKOFFS):
                await asyncio.sleep(TTC_LOGIN_RETRY_BACKOFFS[attempt])
                continue
            raise CmsApiError(
                f"Lỗi mạng khi đăng nhập {effective_origin}: {format_http_error(exc)}"
            ) from exc

    assert resp is not None
    if resp.status_code >= 500:
        raise CmsApiError(
            f"Máy chủ {effective_origin} trả lỗi HTTP {resp.status_code} khi đăng nhập. Vui lòng thử lại sau ít phút.",
            status_code=resp.status_code,
        )

    final_path = urlparse(str(resp.url)).path.rstrip("/").lower()
    if resp.status_code >= 400 or final_path.endswith("/login"):
        raise CmsApiError(
            format_user_actionable_error(
                f"Đăng nhập {effective_origin} thất bại",
                "Kiểm tra lại Email, Mật khẩu và đảm bảo bạn đã chọn đúng loại CMS (TTC CMS Site con vs TTC Studio).",
            ),
            status_code=401,
        )
    if "treeiq_session" not in client.cookies:
        wrong_after = _detect_feji_platform_on_ttc_login(resp, effective_origin, client.cookies)
        if wrong_after:
            raise CmsApiError(wrong_after, status_code=400)
        raise CmsApiError(
            format_user_actionable_error(
                f"Đăng nhập {effective_origin} không nhận được cookie phiên làm việc (treeiq_session)",
                "Kiểm tra lại xem trang này có đúng là TTC CMS/TTC Studio không (nếu là site .feji.io hãy đổi Loại CMS sang Feji · Đăng nhập /admin).",
            ),
            status_code=401,
        )
    return effective_origin


def render_elements_to_ttc_html(elements: list[dict[str, Any]]) -> tuple[str, list[str]]:
    """Render structured Story elements into clean HTML + plain-text paragraphs for TTC CMS."""
    html_parts: list[str] = []
    text_parts: list[str] = []
    for el in elements:
        el_type = el.get("type") or "text"
        if el_type == "image":
            img_url = (el.get("url") or "").strip()
            if img_url.startswith("https://"):
                alt_escaped = html.escape((el.get("alt") or "").strip(), quote=True)
                url_escaped = html.escape(img_url, quote=True)
                html_parts.append(
                    f'<p><img src="{url_escaped}" alt="{alt_escaped}" loading="lazy" decoding="async"></p>'
                )
            continue
        raw_text = (el.get("text") or "").strip()
        if not raw_text:
            continue
        inline_html = _format_inline_markdown(raw_text)
        if el_type == "heading":
            html_parts.append(f"<h3>{inline_html}</h3>")
        elif el_type == "quote":
            html_parts.append(f"<blockquote>{inline_html}</blockquote>")
        else:
            html_parts.append(f"<p>{inline_html}</p>")
        text_parts.append(raw_text)
    return "\n".join(html_parts), text_parts


def build_ttc_cms_body(
    chapters: list[dict[str, Any]],
    story_title: str,
) -> tuple[str, str, str]:
    """Merge all chapters into TTC CMS single-post format (body_html, body_text, excerpt <= 420w)."""
    html_blocks: list[str] = []
    text_blocks: list[str] = []
    multi = len(chapters) > 1

    for idx, ch in enumerate(chapters, start=1):
        ch_num = int(ch.get("chapter_number") or idx)
        raw_ch_title = (ch.get("title") or "").strip()
        if raw_ch_title and f"chapter {ch_num}" in raw_ch_title.lower():
            heading_text = raw_ch_title
        elif raw_ch_title and raw_ch_title.lower() != (story_title or "").strip().lower():
            heading_text = f"CHAPTER {ch_num} — {raw_ch_title}"
        else:
            heading_text = f"CHAPTER {ch_num}"

        ch_html, ch_text_parts = render_elements_to_ttc_html(ch.get("elements") or [])
        if multi or heading_text:
            html_blocks.append(f"<h2>{html.escape(heading_text)}</h2>")
            text_blocks.append(heading_text)
        if ch_html:
            html_blocks.append(ch_html)
        if ch_text_parts:
            text_blocks.append("\n\n".join(ch_text_parts))

    body_html = "\n".join(html_blocks).strip()
    body_text = "\n\n".join(text_blocks).strip()
    if not body_html and not body_text:
        raise CmsApiError("Nội dung truyện trống, không thể đăng lên TTC CMS.")
    if len(body_html) > TTC_CMS_MAX_BODY_HTML_LEN or len(body_text) > TTC_CMS_MAX_BODY_TEXT_LEN:
        raise CmsApiError(
            "Tổng nội dung vượt quá giới hạn TTC CMS (1.500.000 ký tự HTML / 1.000.000 ký tự chữ)."
        )

    words = re.sub(r"\s+", " ", body_text).strip().split(" ")
    excerpt = " ".join([w for w in words if w][:TTC_CMS_MAX_EXCERPT_WORDS])
    return body_html, body_text, excerpt


class TtcCmsClient:
    """Async web-session client for TTC CMS Network sub-sites (/login + /admin/posts)."""

    async def _load_new_post_form(
        self, client: httpx.AsyncClient, origin: str
    ) -> tuple[str, list[dict[str, Any]]]:
        resp: httpx.Response | None = None
        for attempt in range(len(TTC_LOGIN_RETRY_BACKOFFS) + 1):
            try:
                r = await client.get(f"{origin}/admin/posts/new")
                if r.status_code in TRANSIENT_RETRY_STATUSES and attempt < len(TTC_LOGIN_RETRY_BACKOFFS):
                    await asyncio.sleep(TTC_LOGIN_RETRY_BACKOFFS[attempt])
                    continue
                resp = r
                break
            except httpx.HTTPError as exc:
                if attempt < len(TTC_LOGIN_RETRY_BACKOFFS):
                    await asyncio.sleep(TTC_LOGIN_RETRY_BACKOFFS[attempt])
                    continue
                raise CmsApiError(
                    f"Lỗi mạng khi mở /admin/posts/new: {format_http_error(exc)}"
                ) from exc

        assert resp is not None
        if resp.status_code >= 400 or "/login" in urlparse(str(resp.url)).path.lower():
            raise CmsApiError(
                format_user_actionable_error(
                    "Không mở được trang tạo bài /admin/posts/new",
                    "Kiểm tra lại quyền tài khoản trên TTC CMS (cần quyền EDITOR/ADMIN).",
                )
            )

        csrf = extract_csrf_token(resp.text)
        if not csrf:
            raise CmsApiError("Không tìm thấy csrf_token trên trang /admin/posts/new.")

        soup = BeautifulSoup(resp.text, "html.parser")
        categories: list[dict[str, Any]] = []
        cat_select = soup.find("select", {"name": "category_id"})
        if cat_select:
            for opt in cat_select.find_all("option"):
                val = str(opt.get("value") or "").strip()
                label = opt.get_text(" ", strip=True)
                if val.isdigit():
                    categories.append({"id": int(val), "name": label})
        return csrf, categories

    async def _lookup_existing_post(
        self, client: httpx.AsyncClient, origin: str, clean_title: str
    ) -> tuple[int | None, str | None]:
        try:
            search_resp = await client.get(
                f"{origin}/admin/posts", params={"q": clean_title[:120], "per_page": "20"}
            )
            if search_resp.status_code != 200:
                return None, None
            s_soup = BeautifulSoup(search_resp.text, "html.parser")
            for a in s_soup.select('a[href^="/admin/posts/"]'):
                m2 = re.match(r"^/admin/posts/(\d+)$", str(a.get("href") or ""))
                if m2:
                    pid = int(m2.group(1))
                    edit_resp = await client.get(f"{origin}/admin/posts/{pid}")
                    e_soup = BeautifulSoup(edit_resp.text, "html.parser")
                    s_inp = e_soup.find("input", {"name": "slug"})
                    slug_val = str(s_inp["value"]).strip() if s_inp and s_inp.get("value") else None
                    return pid, slug_val
        except httpx.HTTPError:
            pass
        return None, None

    async def _download_remote_cover_as_jpeg(
        self, client: httpx.AsyncClient, cover_image_url: str
    ) -> tuple[str, bytes, str] | None:
        try:
            r = await client.get(cover_image_url, timeout=20.0)
            if r.status_code == 200 and r.content:
                return prepare_upload_image_bytes(r.content, stem="cover", force_jpeg=True)
        except Exception:
            pass
        return None

    async def fetch_metadata(
        self, site_url: str, email: str, password: str
    ) -> dict[str, list[dict[str, Any]]]:
        origin = normalize_site_origin(site_url)
        async with httpx.AsyncClient(
            timeout=TTC_HTTP_TIMEOUT,
            limits=TTC_HTTP_LIMITS,
            follow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0"},
        ) as client:
            origin = await ttc_login(client, origin, email, password)
            _csrf, categories = await self._load_new_post_form(client, origin)
        return {"categories": categories, "tags": [], "series": [], "sites": []}

    async def create_story_post(
        self,
        site_url: str,
        email: str,
        password: str,
        *,
        title: str,
        slug: str | None = None,
        category_id: int | None = None,
        status_value: str = "published",
        excerpt: str,
        body_html: str,
        body_text: str,
        cover_local_path: str | None = None,
        cover_image_url: str | None = None,
    ) -> dict[str, Any]:
        origin = normalize_site_origin(site_url)
        clean_title = truncate_cms_text(title, TTC_CMS_MAX_TITLE_LEN) or "Untitled Story"
        base_slug = (slug or slugify(clean_title))[:TTC_CMS_MAX_SLUG_LEN].strip("-") or "story"
        cms_status = "DRAFT" if str(status_value).strip().lower() == "draft" else "PUBLISHED"

        async with httpx.AsyncClient(
            timeout=TTC_HTTP_TIMEOUT,
            limits=TTC_HTTP_LIMITS,
            follow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0"},
        ) as client:
            origin = await ttc_login(client, origin, email, password)
            csrf, categories = await self._load_new_post_form(client, origin)

            valid_cat_ids = {str(c["id"]) for c in categories}
            chosen_cat = str(category_id) if category_id is not None and str(category_id) in valid_cat_ids else ""
            if not chosen_cat and categories:
                chosen_cat = str(categories[0]["id"])

            candidate_slug = base_slug
            created_post_id: int | None = None
            actual_slug = base_slug
            last_error = ""

            prepared_cover = prepare_upload_image(cover_local_path)
            effective_cover_url = (
                cover_image_url.strip()
                if (cover_image_url and cover_image_url.strip().startswith("https://"))
                else ""
            )
            retried_jpeg_fallback = False
            transient_retries = 0

            for attempt in range(6):
                form_data: dict[str, Any] = {
                    "csrf_token": csrf,
                    "cover_media_id": "",
                    "remove_featured": "0",
                    "body_edited": "1",
                    "title": clean_title,
                    "slug": candidate_slug,
                    "category_id": chosen_cat,
                    "status": cms_status,
                    "excerpt": excerpt,
                    "body_html": body_html,
                    "body_text": body_text,
                    "featured_image_url": (
                        effective_cover_url if (effective_cover_url and prepared_cover is None) else ""
                    ),
                }
                if chosen_cat:
                    form_data["category_ids"] = [chosen_cat]

                files = _build_multipart_files(None, prepared=prepared_cover)
                try:
                    resp = await client.post(f"{origin}/admin/posts", data=form_data, files=files)
                except httpx.HTTPError as exc:
                    # Idempotent check before retrying a transient network error
                    found_id, found_slug = await self._lookup_existing_post(client, origin, clean_title)
                    if found_id is not None:
                        created_post_id = found_id
                        if found_slug:
                            actual_slug = found_slug
                        break
                    if transient_retries < len(TTC_LOGIN_RETRY_BACKOFFS):
                        await asyncio.sleep(TTC_LOGIN_RETRY_BACKOFFS[transient_retries])
                        transient_retries += 1
                        continue
                    raise CmsApiError(
                        f"Lỗi mạng / timeout khi gửi POST /admin/posts (trạng thái ghi chưa rõ): {format_http_error(exc)}",
                        uncertain=True,
                    ) from exc

                final_path = urlparse(str(resp.url)).path
                match = re.search(r"/admin/posts/(\d+)$", final_path)
                if match:
                    created_post_id = int(match.group(1))
                    soup = BeautifulSoup(resp.text, "html.parser")
                    slug_input = soup.find("input", {"name": "slug"})
                    if slug_input and slug_input.get("value"):
                        actual_slug = str(slug_input["value"]).strip()
                    break

                # If redirected to list page /admin/posts without ID (and not a re-rendered form with validation error), try lookup by title
                err_preview = extract_clean_html_error(resp.text, max_len=300)
                looks_like_form_error = bool(
                    resp.status_code == 200
                    and (
                        is_image_format_error(err_preview)
                        or "csrf" in err_preview.lower()
                        or bool(BeautifulSoup(resp.text, "html.parser").select_one(".alert-danger, .alert-error, .flash-error, .form-error, [role='alert']"))
                    )
                )
                if final_path.rstrip("/") == "/admin/posts" and not looks_like_form_error:
                    found_id, found_slug = await self._lookup_existing_post(client, origin, clean_title)
                    if found_id is not None:
                        created_post_id = found_id
                        if found_slug:
                            actual_slug = found_slug
                        break

                last_error = err_preview
                if resp.status_code in TRANSIENT_RETRY_STATUSES:
                    found_id, found_slug = await self._lookup_existing_post(client, origin, clean_title)
                    if found_id is not None:
                        created_post_id = found_id
                        if found_slug:
                            actual_slug = found_slug
                        break
                    if transient_retries < len(TTC_LOGIN_RETRY_BACKOFFS):
                        await asyncio.sleep(TTC_LOGIN_RETRY_BACKOFFS[transient_retries])
                        transient_retries += 1
                        continue
                    raise CmsApiError(
                        f"TTC CMS trả lỗi server HTTP {resp.status_code}: {last_error or 'Máy chủ đang bận'}",
                        status_code=resp.status_code,
                        uncertain=True,
                    )
                if resp.status_code >= 500:
                    raise CmsApiError(
                        f"TTC CMS trả lỗi server HTTP {resp.status_code}: {last_error}",
                        status_code=resp.status_code,
                        uncertain=True,
                    )

                if is_image_format_error(last_error) and not retried_jpeg_fallback:
                    retried_jpeg_fallback = True
                    jpeg_cover = prepare_upload_image(cover_local_path, force_jpeg=True)
                    if jpeg_cover is None and effective_cover_url:
                        jpeg_cover = await self._download_remote_cover_as_jpeg(client, effective_cover_url)
                    prepared_cover = jpeg_cover
                    if prepared_cover is None:
                        effective_cover_url = ""
                    new_csrf = extract_csrf_token(resp.text)
                    if new_csrf:
                        csrf = new_csrf
                    continue

                if "slug" in last_error.lower() or "already" in last_error.lower() or "tồn tại" in last_error.lower():
                    candidate_slug = build_suffixed_slug(base_slug, str(attempt + 2))[:TTC_CMS_MAX_SLUG_LEN].strip("-")
                    new_csrf = extract_csrf_token(resp.text)
                    if new_csrf:
                        csrf = new_csrf
                    continue

                if "csrf" in last_error.lower() or "token" in last_error.lower():
                    csrf, _ = await self._load_new_post_form(client, origin)
                    continue

                raise CmsApiError(f"TTC CMS không tạo được bài viết: {last_error or resp.status_code}")

            if created_post_id is None:
                raise CmsApiError(f"TTC CMS không trả về ID bài viết sau khi submit: {last_error}")

            return {
                "postId": created_post_id,
                "slug": actual_slug,
                "link": f"{origin}/story/{actual_slug}",
                "status": cms_status,
            }

    async def verify_post(
        self,
        site_url: str,
        email: str,
        password: str,
        post_id: int,
        public_url: str,
        *,
        expect_published: bool = True,
    ) -> tuple[bool, list[str]]:
        origin = normalize_site_origin(site_url)
        errors: list[str] = []
        async with httpx.AsyncClient(
            timeout=TTC_HTTP_TIMEOUT,
            limits=TTC_HTTP_LIMITS,
            follow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0"},
        ) as client:
            origin = await ttc_login(client, origin, email, password)
            try:
                edit_resp = await client.get(f"{origin}/admin/posts/{post_id}")
                if edit_resp.status_code != 200:
                    errors.append(f"Không đọc lại được bài #{post_id} trong /admin/posts.")
                else:
                    soup = BeautifulSoup(edit_resp.text, "html.parser")
                    body_el = soup.find("textarea", {"id": "body-html"})
                    if not body_el or not body_el.get_text().strip():
                        errors.append(f"Bài #{post_id} có nội dung rỗng trên TTC CMS.")
            except httpx.HTTPError as exc:
                errors.append(f"Lỗi mạng khi đọc lại bài #{post_id}: {format_http_error(exc)}")

            if expect_published and public_url:
                try:
                    pub_resp = await client.get(public_url)
                    if pub_resp.status_code != 200:
                        errors.append(f"Link công khai {public_url} trả HTTP {pub_resp.status_code}.")
                except httpx.HTTPError as exc:
                    errors.append(f"Không kiểm tra được link công khai {public_url}: {format_http_error(exc)}")
        return len(errors) == 0, errors

    async def delete_post(self, site_url: str, email: str, password: str, post_id: int) -> None:
        origin = normalize_site_origin(site_url)
        async with httpx.AsyncClient(
            timeout=TTC_HTTP_TIMEOUT,
            limits=TTC_HTTP_LIMITS,
            follow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0"},
        ) as client:
            origin = await ttc_login(client, origin, email, password)
            list_resp = await client.get(f"{origin}/admin/posts")
            csrf = extract_csrf_token(list_resp.text)
            if not csrf:
                raise CmsApiError("Không lấy được csrf_token để xóa bài trên TTC CMS.")
            resp = await client.post(
                f"{origin}/admin/posts/action",
                data={"csrf_token": csrf, "post_id": str(post_id), "action": "delete"},
            )
            if resp.status_code >= 400:
                raise CmsApiError(f"Xóa bài #{post_id} trên TTC CMS thất bại (HTTP {resp.status_code}).")


def get_ttc_cms_client() -> TtcCmsClient:
    return TtcCmsClient()

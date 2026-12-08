import html
import re
from typing import Any
from urllib.parse import urlparse
from bs4 import BeautifulSoup
import httpx

from app.modules.stories.cms_client import (
    CmsApiError,
    _format_inline_markdown,
    build_suffixed_slug,
    prepare_upload_image,
    truncate_cms_text,
)
from app.modules.stories.parsers import slugify

TTC_CMS_MAX_TITLE_LEN = 220
TTC_CMS_MAX_SLUG_LEN = 180
TTC_CMS_MAX_EXCERPT_WORDS = 420
TTC_CMS_MAX_BODY_HTML_LEN = 1_500_000
TTC_CMS_MAX_BODY_TEXT_LEN = 1_000_000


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


async def ttc_login(
    client: httpx.AsyncClient,
    origin: str,
    email: str,
    password: str,
) -> None:
    """Authenticate against a TTC CMS Network site using email/password and treeiq_session cookie."""
    try:
        login_page = await client.get(f"{origin}/login")
    except httpx.HTTPError as exc:
        raise CmsApiError(f"Không kết nối được tới {origin}/login: {exc}") from exc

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

    try:
        resp = await client.post(f"{origin}/login", data=payload)
    except httpx.HTTPError as exc:
        raise CmsApiError(f"Lỗi mạng khi đăng nhập {origin}: {exc}") from exc

    final_path = urlparse(str(resp.url)).path.rstrip("/").lower()
    if resp.status_code >= 400 or final_path.endswith("/login"):
        raise CmsApiError(
            f"Đăng nhập {origin} thất bại — kiểm tra lại Email hoặc Mật khẩu.",
            status_code=401,
        )
    if "treeiq_session" not in client.cookies:
        raise CmsApiError(
            f"Đăng nhập {origin} không nhận được cookie phiên làm việc (treeiq_session).",
            status_code=401,
        )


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
        try:
            resp = await client.get(f"{origin}/admin/posts/new")
        except httpx.HTTPError as exc:
            raise CmsApiError(f"Lỗi mạng khi mở /admin/posts/new: {exc}") from exc

        if resp.status_code >= 400 or "/login" in urlparse(str(resp.url)).path.lower():
            raise CmsApiError("Không mở được trang tạo bài /admin/posts/new (kiểm tra quyền tài khoản).")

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

    async def fetch_metadata(
        self, site_url: str, email: str, password: str
    ) -> dict[str, list[dict[str, Any]]]:
        origin = normalize_site_origin(site_url)
        async with httpx.AsyncClient(
            timeout=25.0, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0"}
        ) as client:
            await ttc_login(client, origin, email, password)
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
            timeout=60.0, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0"}
        ) as client:
            await ttc_login(client, origin, email, password)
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

            for attempt in range(4):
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
                        cover_image_url.strip()
                        if (
                            cover_image_url
                            and cover_image_url.strip().startswith("https://")
                            and prepared_cover is None
                        )
                        else ""
                    ),
                }
                if chosen_cat:
                    form_data["category_ids"] = [chosen_cat]

                files = _build_multipart_files(None, prepared=prepared_cover)
                try:
                    resp = await client.post(f"{origin}/admin/posts", data=form_data, files=files)
                except httpx.HTTPError as exc:
                    raise CmsApiError(
                        f"Lỗi mạng / timeout khi gửi POST /admin/posts (trạng thái ghi chưa rõ): {exc}",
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

                # If redirected to list page /admin/posts without ID, try lookup by title
                if final_path.rstrip("/") == "/admin/posts":
                    search_resp = await client.get(
                        f"{origin}/admin/posts", params={"q": clean_title[:120], "per_page": "20"}
                    )
                    s_soup = BeautifulSoup(search_resp.text, "html.parser")
                    for a in s_soup.select('a[href^="/admin/posts/"]'):
                        m2 = re.match(r"^/admin/posts/(\d+)$", str(a.get("href") or ""))
                        if m2:
                            created_post_id = int(m2.group(1))
                            edit_resp = await client.get(f"{origin}/admin/posts/{created_post_id}")
                            e_soup = BeautifulSoup(edit_resp.text, "html.parser")
                            s_inp = e_soup.find("input", {"name": "slug"})
                            if s_inp and s_inp.get("value"):
                                actual_slug = str(s_inp["value"]).strip()
                            break
                    if created_post_id is not None:
                        break

                err_soup = BeautifulSoup(resp.text, "html.parser")
                err_text = err_soup.get_text(" ", strip=True)
                last_error = err_text[:300]
                if resp.status_code >= 500:
                    raise CmsApiError(
                        f"TTC CMS trả lỗi server HTTP {resp.status_code}: {last_error}",
                        status_code=resp.status_code,
                        uncertain=True,
                    )
                if "slug" in last_error.lower() or "already" in last_error.lower() or "tồn tại" in last_error.lower():
                    candidate_slug = build_suffixed_slug(base_slug, str(attempt + 2))[:TTC_CMS_MAX_SLUG_LEN].strip("-")
                    new_csrf = extract_csrf_token(resp.text)
                    if new_csrf:
                        csrf = new_csrf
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
            timeout=25.0, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0"}
        ) as client:
            await ttc_login(client, origin, email, password)
            edit_resp = await client.get(f"{origin}/admin/posts/{post_id}")
            if edit_resp.status_code != 200:
                errors.append(f"Không đọc lại được bài #{post_id} trong /admin/posts.")
            else:
                soup = BeautifulSoup(edit_resp.text, "html.parser")
                body_el = soup.find("textarea", {"id": "body-html"})
                if not body_el or not body_el.get_text().strip():
                    errors.append(f"Bài #{post_id} có nội dung rỗng trên TTC CMS.")

            if expect_published and public_url:
                pub_resp = await client.get(public_url)
                if pub_resp.status_code != 200:
                    errors.append(f"Link công khai {public_url} trả HTTP {pub_resp.status_code}.")
        return len(errors) == 0, errors

    async def delete_post(self, site_url: str, email: str, password: str, post_id: int) -> None:
        origin = normalize_site_origin(site_url)
        async with httpx.AsyncClient(
            timeout=25.0, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0"}
        ) as client:
            await ttc_login(client, origin, email, password)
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

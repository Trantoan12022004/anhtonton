from pathlib import Path
import re
from typing import Any
from urllib.parse import parse_qs, urlparse
from bs4 import BeautifulSoup
import httpx

from app.modules.stories.cms_client import (
    CmsApiError,
    build_suffixed_slug,
    truncate_cms_text,
)
from app.modules.stories.parsers import slugify
from app.modules.stories.ttc_cms_client import (
    _build_multipart_files,
    extract_csrf_token,
    normalize_site_origin,
    render_elements_to_ttc_html,
    ttc_login,
)

TTC_STUDIO_MAX_TITLE_LEN = 250
TTC_STUDIO_MAX_SLUG_LEN = 180
TTC_STUDIO_MAX_BODY_LEN = 195_000


def _extract_host_from_label(label: str) -> str | None:
    if "·" in label:
        tail = label.split("·")[-1].strip()
        if "." in tail and " " not in tail:
            return tail.lower()
    return None


class TtcStudioClient:
    """Async web-session client for TTC Studio (/partner/yield/*) managing multiple sub-websites."""

    def _parse_sites_and_csrf(self, html_text: str) -> tuple[str, list[dict[str, Any]]]:
        csrf = extract_csrf_token(html_text)
        if not csrf:
            raise CmsApiError("Không tìm thấy csrf_token trên trang TTC Studio.")
        soup = BeautifulSoup(html_text, "html.parser")
        sites: list[dict[str, Any]] = []
        sel = soup.find("select", {"name": "domain"})
        if sel:
            for opt in sel.find_all("option"):
                val = str(opt.get("value") or "").strip()
                label = opt.get_text(" ", strip=True)
                if not val or val == "all":
                    continue
                sites.append(
                    {
                        "id": val,
                        "name": label,
                        "domain": _extract_host_from_label(label),
                    }
                )
        return csrf, sites

    async def _fetch_categories_for_site(
        self, client: httpx.AsyncClient, origin: str, domain_id: str
    ) -> list[dict[str, Any]]:
        resp = await client.get(
            f"{origin}/partner/yield/categories/data",
            params={"domain": domain_id},
        )
        if resp.status_code != 200:
            return []
        try:
            payload = resp.json()
        except ValueError:
            return []
        raw_cats = payload.get("categories") or []
        return [
            {"id": int(c["id"]), "name": str(c.get("name") or "")}
            for c in raw_cats
            if isinstance(c, dict) and str(c.get("id") or "").isdigit()
        ]

    def _parse_article_rows(self, html_text: str, target_host: str | None) -> list[dict[str, Any]]:
        soup = BeautifulSoup(html_text, "html.parser")
        rows: list[dict[str, Any]] = []
        for tr in soup.select("tr[data-yield-article-row]"):
            aid_raw = str(tr.get("data-article-id") or "").strip()
            if not aid_raw.isdigit():
                continue
            aid = int(aid_raw)
            title_el = tr.find("strong")
            title = title_el.get_text(" ", strip=True) if title_el else ""
            view_link: str | None = None
            for a in tr.find_all("a"):
                href = str(a.get("href") or "").strip()
                if href.startswith("https://") or href.startswith("http://"):
                    view_link = href
                    break
            slug = ""
            if view_link:
                path_part = urlparse(view_link).path.strip("/")
                if path_part.startswith(f"{aid}-"):
                    slug = path_part[len(f"{aid}-") :]
                else:
                    slug = path_part
            rows.append(
                {
                    "postId": aid,
                    "title": title,
                    "slug": slug,
                    "link": view_link
                    or (f"https://{target_host}/{aid}-{slug}" if target_host and slug else None),
                }
            )
        return rows

    async def fetch_metadata(
        self,
        portal_url: str,
        email: str,
        password: str,
        *,
        target_site_id: str | None = None,
    ) -> dict[str, Any]:
        origin = normalize_site_origin(portal_url)
        async with httpx.AsyncClient(
            timeout=25.0, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0"}
        ) as client:
            await ttc_login(client, origin, email, password)
            new_resp = await client.get(f"{origin}/partner/yield/new")
            if new_resp.status_code >= 400 or "/login" in urlparse(str(new_resp.url)).path.lower():
                raise CmsApiError("Không truy cập được /partner/yield/new trên TTC Studio.")
            _csrf, sites = self._parse_sites_and_csrf(new_resp.text)
            valid_ids = {s["id"] for s in sites}
            active_id = (
                target_site_id
                if target_site_id and target_site_id in valid_ids
                else (sites[0]["id"] if sites else None)
            )
            cats = (
                await self._fetch_categories_for_site(client, origin, active_id)
                if active_id
                else []
            )
        return {
            "categories": cats,
            "tags": [],
            "series": [],
            "sites": sites,
            "selected_site_id": active_id,
        }

    async def _create_single_article(
        self,
        client: httpx.AsyncClient,
        origin: str,
        *,
        domain_id: str,
        target_host: str | None,
        title: str,
        slug: str,
        author_name: str,
        body_html: str,
        category_id: int | None,
        tags_csv: str,
        status_value: str,
        cover_local_path: str | None,
        cover_image_url: str | None,
        meta_description: str,
    ) -> dict[str, Any]:
        clean_title = truncate_cms_text(title, TTC_STUDIO_MAX_TITLE_LEN) or "Untitled Chapter"
        if len(clean_title) < 4:
            clean_title = f"{clean_title} Story"
        base_slug = slug[:TTC_STUDIO_MAX_SLUG_LEN].strip("-") or "story"
        studio_status = "draft" if str(status_value).strip().lower() == "draft" else "published"

        before_resp = await client.get(
            f"{origin}/partner/yield", params={"domain": domain_id, "per_page": "20"}
        )
        before_ids = {
            r["postId"] for r in self._parse_article_rows(before_resp.text, target_host)
        }

        new_resp = await client.get(f"{origin}/partner/yield/new", params={"domain": domain_id})
        csrf = extract_csrf_token(new_resp.text)
        if not csrf:
            raise CmsApiError("Không lấy được csrf_token trên /partner/yield/new.")

        use_local_cover = bool(cover_local_path and Path(cover_local_path).is_file())
        use_remote_cover = (
            not use_local_cover
            and bool(cover_image_url and cover_image_url.strip().startswith("https://"))
        )

        candidate_slug = base_slug
        for attempt in range(4):
            form_data: list[tuple[str, str]] = [
                ("csrf_token", csrf),
                ("domain", domain_id),
                ("title", clean_title),
                ("slug", candidate_slug),
                ("author_name", (author_name or "")[:120]),
                ("body", body_html),
                ("category_id", str(category_id) if category_id is not None else ""),
                ("tags", tags_csv[:1000]),
                ("featured_image_url", cover_image_url.strip() if use_remote_cover and cover_image_url else ""),
                ("layout_preset_override", ""),
                ("schema_page_type", "Article"),
                ("meta_title", clean_title),
                ("meta_description", truncate_cms_text(meta_description, 550)),
                ("status", studio_status),
            ]
            if use_remote_cover:
                form_data.append(("host_cover_url", "1"))

            files = _build_multipart_files(cover_local_path if use_local_cover else None)
            try:
                resp = await client.post(
                    f"{origin}/partner/yield/create",
                    data=form_data,
                    files=files,
                )
            except httpx.HTTPError as exc:
                raise CmsApiError(
                    f"Lỗi mạng / timeout khi gọi POST /partner/yield/create (trạng thái ghi chưa rõ): {exc}",
                    uncertain=True,
                ) from exc

            if resp.status_code >= 500:
                raise CmsApiError(
                    f"TTC Studio trả lỗi server HTTP {resp.status_code}: {resp.text[:240]}",
                    status_code=resp.status_code,
                    uncertain=True,
                )

            parsed_url = urlparse(str(resp.url))
            q_article = parse_qs(parsed_url.query).get("article")
            if parsed_url.path.rstrip("/") == "/partner/yield/edit" and q_article and q_article[0].isdigit():
                aid = int(q_article[0])
                list_resp = await client.get(
                    f"{origin}/partner/yield",
                    params={"domain": domain_id, "per_page": "20"},
                )
                for row in self._parse_article_rows(list_resp.text, target_host):
                    if row["postId"] == aid:
                        return row
                return {
                    "postId": aid,
                    "title": clean_title,
                    "slug": candidate_slug,
                    "link": f"https://{target_host}/{aid}-{candidate_slug}" if target_host else None,
                }

            if "/partner/yield/create" not in parsed_url.path:
                list_resp = await client.get(
                    f"{origin}/partner/yield", params={"domain": domain_id, "per_page": "20"}
                )
                rows = self._parse_article_rows(list_resp.text, target_host)
                for row in rows:
                    if row["postId"] not in before_ids:
                        return row
                for row in rows:
                    if candidate_slug in (row.get("slug") or "") or row.get("title") == clean_title:
                        return row

            err_text = BeautifulSoup(resp.text, "html.parser").get_text(" ", strip=True)[:300]
            if "slug" in err_text.lower() or "already" in err_text.lower() or "duplicate" in err_text.lower():
                candidate_slug = build_suffixed_slug(base_slug, str(attempt + 2))[:TTC_STUDIO_MAX_SLUG_LEN].strip("-")
                new_csrf = extract_csrf_token(resp.text)
                if new_csrf:
                    csrf = new_csrf
                continue
            raise CmsApiError(f"TTC Studio từ chối tạo bài '{clean_title}': {err_text}")

        raise CmsApiError(f"TTC Studio không xác nhận được bài vừa tạo '{clean_title}'.", uncertain=True)

    async def _link_chapters_series(
        self,
        client: httpx.AsyncClient,
        origin: str,
        *,
        domain_id: str,
        series_title: str,
        article_ids: list[int],
    ) -> tuple[bool, str | None]:
        series_page = await client.get(
            f"{origin}/partner/yield/series", params={"domain": domain_id}
        )
        csrf = extract_csrf_token(series_page.text)
        if not csrf:
            return False, "Không lấy được csrf_token trên /partner/yield/series."

        preview_data: list[tuple[str, str]] = [
            ("csrf_token", csrf),
            ("domain", domain_id),
            ("series_title", truncate_cms_text(series_title, 140) or "Story"),
        ]
        for order_idx, aid in enumerate(article_ids, start=1):
            preview_data.append(("articles", str(aid)))
            preview_data.append((f"order_{aid}", str(order_idx)))

        preview_resp = await client.post(
            f"{origin}/partner/yield/series/preview",
            data=preview_data,
        )
        p_soup = BeautifulSoup(preview_resp.text, "html.parser")
        batch_input = p_soup.find("input", {"name": "batch"})
        batch_id = str(batch_input.get("value") or "").strip() if batch_input else ""
        apply_csrf = extract_csrf_token(preview_resp.text) or csrf
        if not batch_id:
            return False, "TTC Studio không trả về batch ID khi preview Chapter Links."

        for _step in range(12):
            chunk_resp = await client.post(
                f"{origin}/partner/yield/series/apply-chunk",
                data={"csrf_token": apply_csrf, "domain": domain_id, "batch": batch_id},
                headers={"Accept": "application/json"},
            )
            try:
                chunk_data = chunk_resp.json()
            except ValueError:
                return False, "Phản hồi apply-chunk không phải JSON hợp lệ."
            if chunk_resp.status_code >= 400 or not chunk_data.get("ok"):
                return False, str(chunk_data.get("error") or "Lỗi apply Chapter Links.")
            if chunk_data.get("done"):
                if chunk_data.get("partial"):
                    return True, str(chunk_data.get("warning") or "Một phần chapter link chưa hoàn tất.")
                return True, None
        return False, "Quá số lượt apply-chunk trên TTC Studio."

    async def publish_story(
        self,
        portal_url: str,
        email: str,
        password: str,
        *,
        domain_id: str,
        story_title: str,
        chapters: list[dict[str, Any]],
        category_id: int | None = None,
        author_name: str = "",
        status_value: str = "published",
        chapter_mode: str = "per_chapter_linked",
        cover_local_path: str | None = None,
        cover_image_url: str | None = None,
    ) -> dict[str, Any]:
        origin = normalize_site_origin(portal_url)
        clean_story_title = (story_title or "").strip() or "Untitled Story"
        base_story_slug = slugify(clean_story_title)[:150].strip("-") or "story"

        async with httpx.AsyncClient(
            timeout=60.0, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0"}
        ) as client:
            await ttc_login(client, origin, email, password)
            new_resp = await client.get(f"{origin}/partner/yield/new", params={"domain": domain_id})
            _csrf, sites = self._parse_sites_and_csrf(new_resp.text)
            site_map = {s["id"]: s for s in sites}
            if domain_id not in site_map:
                raise CmsApiError(
                    f"Website ID '{domain_id}' không nằm trong danh sách TTC Studio được cấp quyền."
                )
            target_host = site_map[domain_id].get("domain")

            rendered_chapters: list[tuple[int, str, str, str]] = []
            for idx, ch in enumerate(chapters, start=1):
                ch_num = int(ch.get("chapter_number") or idx)
                ch_html, ch_text_parts = render_elements_to_ttc_html(ch.get("elements") or [])
                ch_text = "\n\n".join(ch_text_parts).strip()
                rendered_chapters.append((ch_num, str(ch.get("title") or "").strip(), ch_html, ch_text))

            merged_html_len = sum(len(x[2]) for x in rendered_chapters)
            use_per_chapter = (
                chapter_mode != "single_post"
                or len(rendered_chapters) > 1 and merged_html_len > (TTC_STUDIO_MAX_BODY_LEN - 10_000)
            )

            created_posts: list[dict[str, Any]] = []
            linked_chapters = False
            link_warning: str | None = None

            if not use_per_chapter:
                blocks: list[str] = []
                text_blocks: list[str] = []
                for ch_num, raw_t, ch_html, ch_text in rendered_chapters:
                    if len(rendered_chapters) > 1:
                        h = raw_t if raw_t and f"chapter {ch_num}" in raw_t.lower() else f"Chapter {ch_num}"
                        blocks.append(f"<h2>{h}</h2>")
                    blocks.append(ch_html)
                    if ch_text:
                        text_blocks.append(ch_text)
                body_html = "\n".join(blocks).strip()
                if len(body_html) > TTC_STUDIO_MAX_BODY_LEN:
                    raise CmsApiError("Bài gộp vượt quá 195.000 ký tự trên TTC Studio. Hãy chuyển sang chế độ 1 bài / 1 chương.")
                excerpt = truncate_cms_text(" ".join(text_blocks), 500)
                rec = await self._create_single_article(
                    client,
                    origin,
                    domain_id=domain_id,
                    target_host=target_host,
                    title=clean_story_title,
                    slug=base_story_slug,
                    author_name=author_name,
                    body_html=body_html,
                    category_id=category_id,
                    tags_csv="",
                    status_value=status_value,
                    cover_local_path=cover_local_path,
                    cover_image_url=cover_image_url,
                    meta_description=excerpt,
                )
                created_posts.append(rec)
            else:
                multi = len(rendered_chapters) > 1
                for idx, (ch_num, _raw_t, ch_html, ch_text) in enumerate(rendered_chapters, start=1):
                    if len(ch_html) > TTC_STUDIO_MAX_BODY_LEN:
                        raise CmsApiError(
                            f"Chương {ch_num} vượt giới hạn 195.000 ký tự của TTC Studio."
                        )
                    ch_title = (
                        f"Chapter {ch_num} — {clean_story_title}" if multi else clean_story_title
                    )
                    ch_slug = (
                        f"chapter-{ch_num}-{base_story_slug}"[:TTC_STUDIO_MAX_SLUG_LEN].strip("-")
                        if multi
                        else base_story_slug
                    )
                    meta_desc = truncate_cms_text(ch_text, 450)
                    rec = await self._create_single_article(
                        client,
                        origin,
                        domain_id=domain_id,
                        target_host=target_host,
                        title=ch_title,
                        slug=ch_slug,
                        author_name=author_name,
                        body_html=ch_html or f"<p>{ch_title}</p>",
                        category_id=category_id,
                        tags_csv="",
                        status_value=status_value,
                        cover_local_path=cover_local_path if idx == 1 else None,
                        cover_image_url=cover_image_url,
                        meta_description=meta_desc,
                    )
                    created_posts.append(rec)

                if len(created_posts) >= 2:
                    article_ids = [int(p["postId"]) for p in created_posts if p.get("postId")]
                    linked_chapters, link_warning = await self._link_chapters_series(
                        client,
                        origin,
                        domain_id=domain_id,
                        series_title=clean_story_title,
                        article_ids=article_ids,
                    )

            first_url = created_posts[0].get("link") if created_posts else None
            return {
                "posts": created_posts,
                "first_chapter_url": first_url,
                "target_host": target_host,
                "linked_chapters": linked_chapters,
                "link_warning": link_warning,
            }

    async def verify_articles(
        self,
        portal_url: str,
        email: str,
        password: str,
        *,
        domain_id: str,
        posts: list[dict[str, Any]],
        expect_published: bool = True,
    ) -> tuple[bool, list[str]]:
        origin = normalize_site_origin(portal_url)
        errors: list[str] = []
        if not posts:
            return False, ["Chưa có bài viết nào để kiểm tra."]
        to_check = posts if len(posts) <= 6 else [posts[0], posts[-1]]

        async with httpx.AsyncClient(
            timeout=25.0, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0"}
        ) as client:
            await ttc_login(client, origin, email, password)
            for item in to_check:
                aid = item.get("postId")
                if not aid:
                    errors.append("Thiếu article ID TTC Studio.")
                    continue
                resp = await client.get(
                    f"{origin}/partner/yield/edit",
                    params={"domain": domain_id, "article": str(aid)},
                )
                if resp.status_code != 200:
                    errors.append(f"Không đọc lại được bài #{aid} trên TTC Studio.")
                    continue
                soup = BeautifulSoup(resp.text, "html.parser")
                body_el = soup.find("textarea", {"id": "yield-body-html"})
                if not body_el or not body_el.get_text().strip():
                    errors.append(f"Bài #{aid} có nội dung rỗng trên TTC Studio.")

            first_link = posts[0].get("link")
            if expect_published and isinstance(first_link, str) and first_link.startswith("http"):
                pub_resp = await client.get(first_link)
                if pub_resp.status_code != 200:
                    errors.append(f"Link công khai {first_link} trả HTTP {pub_resp.status_code}.")

        return len(errors) == 0, errors

    async def delete_articles(
        self,
        portal_url: str,
        email: str,
        password: str,
        *,
        domain_id: str,
        article_ids: list[int],
    ) -> int:
        origin = normalize_site_origin(portal_url)
        deleted = 0
        async with httpx.AsyncClient(
            timeout=25.0, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0"}
        ) as client:
            await ttc_login(client, origin, email, password)
            list_resp = await client.get(
                f"{origin}/partner/yield", params={"domain": domain_id}
            )
            csrf = extract_csrf_token(list_resp.text)
            if not csrf:
                raise CmsApiError("Không lấy được csrf_token để xóa bài trên TTC Studio.")
            for aid in article_ids:
                resp = await client.post(
                    f"{origin}/partner/yield/delete",
                    data={"csrf_token": csrf, "domain": domain_id, "article": str(aid)},
                )
                if resp.status_code < 400:
                    deleted += 1
                    new_csrf = extract_csrf_token(resp.text)
                    if new_csrf:
                        csrf = new_csrf
        return deleted


def get_ttc_studio_client() -> TtcStudioClient:
    return TtcStudioClient()

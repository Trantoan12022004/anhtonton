import asyncio
import re
from typing import Any
from urllib.parse import parse_qs, urlparse
from bs4 import BeautifulSoup
import httpx

from app.core.error_guidance import (
    TRANSIENT_RETRY_STATUSES,
    format_http_error,
    format_user_actionable_error,
)
from app.modules.stories.cms_client import (
    CmsApiError,
    build_suffixed_slug,
    prepare_upload_image,
    prepare_upload_image_bytes,
    truncate_cms_text,
)
from app.modules.stories.parsers import slugify
from app.modules.stories.ttc_cms_client import (
    TTC_HTTP_LIMITS,
    TTC_HTTP_TIMEOUT,
    TTC_REQUEST_RETRY_BACKOFFS,
    _build_multipart_files,
    extract_clean_html_error,
    extract_csrf_token,
    is_image_format_error,
    normalize_site_origin,
    render_elements_to_ttc_html,
    ttc_login,
)

TTC_STUDIO_MAX_TITLE_LEN = 250
TTC_STUDIO_MAX_SLUG_LEN = 180
TTC_STUDIO_MAX_BODY_LEN = 195_000
TTC_STUDIO_CREATE_CONCURRENCY = 2
TTC_STUDIO_PACING_DELAY_SECONDS = 0.25


def _extract_host_from_label(label: str) -> str | None:
    if "·" in label:
        tail = label.split("·")[-1].strip()
        if "." in tail and " " not in tail:
            return tail.lower()
    return None


def _resolve_authorized_site(
    requested_site: str, sites: list[dict[str, Any]]
) -> dict[str, Any] | None:
    """Resolve user-provided site ID or domain (e.g. '34' or 'dailydramaca.zaply.live') against authorized sites."""
    raw = (requested_site or "").strip()
    if not raw:
        return None
    # Strip scheme/path if user pasted full URL like https://dailydramaca.zaply.live/
    if "://" in raw:
        raw_host = (urlparse(raw).netloc or raw).strip().lower()
    else:
        raw_host = raw.strip("/").lower()

    for s in sites:
        if str(s.get("id") or "").strip() == raw:
            return s
    for s in sites:
        if str(s.get("id") or "").strip().lower() == raw_host:
            return s
    for s in sites:
        dom = str(s.get("domain") or "").strip().lower()
        if dom and dom == raw_host:
            return s
    for s in sites:
        name_low = str(s.get("name") or "").strip().lower()
        if raw_host and raw_host in name_low:
            return s
    return None


class TtcStudioClient:
    """Async web-session client for TTC Studio (/partner/yield/*) managing multiple sub-websites."""

    async def _request_with_retry(
        self,
        client: httpx.AsyncClient,
        method: str,
        url: str,
        *,
        retry_backoffs: tuple[float, ...] = TTC_REQUEST_RETRY_BACKOFFS,
        **kwargs: Any,
    ) -> httpx.Response:
        last_exc: Exception | None = None
        for attempt in range(len(retry_backoffs) + 1):
            try:
                resp = await client.request(method, url, **kwargs)
                if resp.status_code in TRANSIENT_RETRY_STATUSES and attempt < len(retry_backoffs):
                    await asyncio.sleep(retry_backoffs[attempt])
                    continue
                return resp
            except httpx.HTTPError as exc:
                last_exc = exc
                if attempt < len(retry_backoffs):
                    await asyncio.sleep(retry_backoffs[attempt])
                    continue
                raise
        if last_exc is not None:
            raise last_exc
        raise httpx.HTTPError("Unexpected empty retry outcome")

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
        try:
            resp = await self._request_with_retry(
                client,
                "GET",
                f"{origin}/partner/yield/categories/data",
                params={"domain": domain_id},
            )
        except httpx.HTTPError:
            return []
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

    async def _lookup_existing_article(
        self,
        client: httpx.AsyncClient,
        origin: str,
        *,
        domain_id: str,
        target_host: str | None,
        candidate_slug: str,
        clean_title: str,
        fetch_hosted_cover: bool = False,
    ) -> dict[str, Any] | None:
        try:
            list_resp = await self._request_with_retry(
                client,
                "GET",
                f"{origin}/partner/yield",
                params={"domain": domain_id, "per_page": "30"},
                retry_backoffs=(0.8, 1.8),
            )
            if list_resp.status_code != 200:
                return None
            rows = self._parse_article_rows(list_resp.text, target_host)
            matched_row = next(
                (
                    row
                    for row in rows
                    if (candidate_slug and candidate_slug in (row.get("slug") or ""))
                    or (clean_title and row.get("title") == clean_title)
                ),
                None,
            )
            if matched_row is not None and fetch_hosted_cover and matched_row.get("postId"):
                try:
                    edit_resp = await self._request_with_retry(
                        client,
                        "GET",
                        f"{origin}/partner/yield/edit",
                        params={"domain": domain_id, "article": str(matched_row["postId"])},
                        retry_backoffs=(0.8,),
                    )
                    if edit_resp.status_code == 200:
                        edit_soup = BeautifulSoup(edit_resp.text, "html.parser")
                        cover_input = edit_soup.find("input", {"name": "featured_image_url"})
                        hosted_val = (
                            str(cover_input.get("value") or "").strip() if cover_input else ""
                        )
                        if hosted_val:
                            matched_row = {**matched_row, "hosted_cover_url": hosted_val}
                except httpx.HTTPError:
                    pass
            return matched_row
        except httpx.HTTPError:
            return None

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
        self,
        portal_url: str,
        email: str,
        password: str,
        *,
        target_site_id: str | None = None,
    ) -> dict[str, Any]:
        origin = normalize_site_origin(portal_url)
        async with httpx.AsyncClient(
            timeout=TTC_HTTP_TIMEOUT,
            limits=TTC_HTTP_LIMITS,
            follow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0"},
        ) as client:
            origin = await ttc_login(client, origin, email, password)
            try:
                new_resp = await self._request_with_retry(client, "GET", f"{origin}/partner/yield/new")
            except httpx.HTTPError as exc:
                raise CmsApiError(
                    f"Lỗi mạng khi mở /partner/yield/new trên TTC Studio: {format_http_error(exc)}"
                ) from exc
            if new_resp.status_code >= 400 or "/login" in urlparse(str(new_resp.url)).path.lower():
                raise CmsApiError(
                    format_user_actionable_error(
                        "Không truy cập được /partner/yield/new trên TTC Studio",
                        "Kiểm tra lại tài khoản có quyền TTC Studio không hoặc URL có đúng https://cms.ttcnetwork.site không.",
                    )
                )
            _csrf, sites = self._parse_sites_and_csrf(new_resp.text)
            matched_site = _resolve_authorized_site(target_site_id or "", sites) if target_site_id else None
            active_id = (
                matched_site["id"]
                if matched_site is not None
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
        csrf_token: str | None = None,
        skip_host_cover: bool = False,
        fetch_hosted_cover: bool = False,
    ) -> dict[str, Any]:
        clean_title = truncate_cms_text(title, TTC_STUDIO_MAX_TITLE_LEN) or "Untitled Chapter"
        if len(clean_title) < 4:
            clean_title = f"{clean_title} Story"
        base_slug = slug[:TTC_STUDIO_MAX_SLUG_LEN].strip("-") or "story"
        studio_status = "draft" if str(status_value).strip().lower() == "draft" else "published"

        csrf = (csrf_token or "").strip()
        if not csrf:
            try:
                new_resp = await self._request_with_retry(
                    client, "GET", f"{origin}/partner/yield/new", params={"domain": domain_id}
                )
            except httpx.HTTPError as exc:
                raise CmsApiError(
                    f"Lỗi mạng khi mở /partner/yield/new: {format_http_error(exc)}"
                ) from exc
            csrf = extract_csrf_token(new_resp.text)
            if not csrf:
                raise CmsApiError("Không lấy được csrf_token trên /partner/yield/new.")

        prepared_cover = prepare_upload_image(cover_local_path)
        effective_cover_url = (
            cover_image_url.strip()
            if (cover_image_url and cover_image_url.strip().startswith("https://"))
            else ""
        )
        retried_jpeg_fallback = False
        transient_retries = 0
        slug_retries = 0
        candidate_slug = base_slug

        for _attempt in range(8):
            use_local_cover = prepared_cover is not None
            has_remote_cover = (not use_local_cover) and bool(effective_cover_url)
            use_host_cover_flag = has_remote_cover and not skip_host_cover

            form_data: dict[str, Any] = {
                "csrf_token": csrf,
                "domain": domain_id,
                "title": clean_title,
                "slug": candidate_slug,
                "author_name": (author_name or "")[:120],
                "body": body_html,
                "category_id": str(category_id) if category_id is not None else "",
                "tags": tags_csv[:1000],
                "featured_image_url": effective_cover_url if has_remote_cover else "",
                "layout_preset_override": "",
                "schema_page_type": "Article",
                "meta_title": clean_title,
                "meta_description": truncate_cms_text(meta_description, 550),
                "status": studio_status,
            }
            if use_host_cover_flag:
                form_data["host_cover_url"] = "1"

            files = _build_multipart_files(None, prepared=prepared_cover)
            try:
                resp = await client.post(
                    f"{origin}/partner/yield/create",
                    data=form_data,
                    files=files,
                )
            except httpx.HTTPError as exc:
                # Idempotent check: verify whether the server actually committed this article before retrying
                existing = await self._lookup_existing_article(
                    client,
                    origin,
                    domain_id=domain_id,
                    target_host=target_host,
                    candidate_slug=candidate_slug,
                    clean_title=clean_title,
                    fetch_hosted_cover=fetch_hosted_cover,
                )
                if existing is not None:
                    return existing
                if transient_retries < len(TTC_REQUEST_RETRY_BACKOFFS):
                    await asyncio.sleep(TTC_REQUEST_RETRY_BACKOFFS[transient_retries])
                    transient_retries += 1
                    continue
                raise CmsApiError(
                    f"Lỗi mạng / timeout khi gọi POST /partner/yield/create (trạng thái ghi chưa rõ): {format_http_error(exc)}",
                    uncertain=True,
                ) from exc

            if resp.status_code in TRANSIENT_RETRY_STATUSES:
                existing = await self._lookup_existing_article(
                    client,
                    origin,
                    domain_id=domain_id,
                    target_host=target_host,
                    candidate_slug=candidate_slug,
                    clean_title=clean_title,
                    fetch_hosted_cover=fetch_hosted_cover,
                )
                if existing is not None:
                    return existing
                if transient_retries < len(TTC_REQUEST_RETRY_BACKOFFS):
                    await asyncio.sleep(TTC_REQUEST_RETRY_BACKOFFS[transient_retries])
                    transient_retries += 1
                    continue
                clean_err = extract_clean_html_error(resp.text, max_len=240)
                raise CmsApiError(
                    f"TTC Studio trả lỗi server HTTP {resp.status_code}: {clean_err or 'Máy chủ tạm quá tải'}",
                    status_code=resp.status_code,
                    uncertain=True,
                )

            if resp.status_code >= 500:
                clean_err = extract_clean_html_error(resp.text, max_len=240)
                raise CmsApiError(
                    f"TTC Studio trả lỗi server HTTP {resp.status_code}: {clean_err or resp.text[:240]}",
                    status_code=resp.status_code,
                    uncertain=True,
                )

            parsed_url = urlparse(str(resp.url))
            q_article = parse_qs(parsed_url.query).get("article")
            if parsed_url.path.rstrip("/") == "/partner/yield/edit" and q_article and q_article[0].isdigit():
                aid = int(q_article[0])
                edit_soup = BeautifulSoup(resp.text, "html.parser")
                slug_input = edit_soup.find("input", {"name": "slug"})
                actual_slug = (
                    str(slug_input.get("value") or "").strip() if slug_input else ""
                ) or candidate_slug
                cover_input = edit_soup.find("input", {"name": "featured_image_url"})
                hosted_cover_url = (
                    str(cover_input.get("value") or "").strip() if cover_input else ""
                ) or None
                return {
                    "postId": aid,
                    "title": clean_title,
                    "slug": actual_slug,
                    "link": f"https://{target_host}/{aid}-{actual_slug}" if target_host else None,
                    "hosted_cover_url": hosted_cover_url,
                }

            if "/partner/yield/create" not in parsed_url.path:
                rows = self._parse_article_rows(resp.text, target_host)
                matched_row = next(
                    (
                        row
                        for row in rows
                        if candidate_slug in (row.get("slug") or "") or row.get("title") == clean_title
                    ),
                    None,
                )
                if matched_row is None:
                    matched_row = await self._lookup_existing_article(
                        client,
                        origin,
                        domain_id=domain_id,
                        target_host=target_host,
                        candidate_slug=candidate_slug,
                        clean_title=clean_title,
                        fetch_hosted_cover=fetch_hosted_cover,
                    )
                elif fetch_hosted_cover and matched_row.get("postId"):
                    try:
                        edit_resp = await self._request_with_retry(
                            client,
                            "GET",
                            f"{origin}/partner/yield/edit",
                            params={"domain": domain_id, "article": str(matched_row["postId"])},
                            retry_backoffs=(0.8,),
                        )
                        if edit_resp.status_code == 200:
                            edit_soup = BeautifulSoup(edit_resp.text, "html.parser")
                            cover_input = edit_soup.find("input", {"name": "featured_image_url"})
                            hosted_val = (
                                str(cover_input.get("value") or "").strip() if cover_input else ""
                            )
                            if hosted_val:
                                matched_row = {**matched_row, "hosted_cover_url": hosted_val}
                    except httpx.HTTPError:
                        pass
                if matched_row is not None:
                    return matched_row

            err_text = extract_clean_html_error(resp.text, max_len=300)
            if is_image_format_error(err_text) and not retried_jpeg_fallback:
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

            if ("slug" in err_text.lower() or "already" in err_text.lower() or "duplicate" in err_text.lower()) and slug_retries < 3:
                slug_retries += 1
                candidate_slug = build_suffixed_slug(base_slug, str(slug_retries + 1))[:TTC_STUDIO_MAX_SLUG_LEN].strip("-")
                new_csrf = extract_csrf_token(resp.text)
                if new_csrf:
                    csrf = new_csrf
                continue

            if "csrf" in err_text.lower() or "token" in err_text.lower():
                new_resp = await self._request_with_retry(
                    client, "GET", f"{origin}/partner/yield/new", params={"domain": domain_id}
                )
                refreshed = extract_csrf_token(new_resp.text)
                if refreshed:
                    csrf = refreshed
                    continue

            raise CmsApiError(f"TTC Studio từ chối tạo bài '{clean_title}': {err_text or resp.status_code}")

        raise CmsApiError(f"TTC Studio không xác nhận được bài vừa tạo '{clean_title}'.", uncertain=True)

    @staticmethod
    def _build_series_multipart(
        csrf_val: str,
        dom_id: str,
        title_val: str,
        aids: list[int],
    ) -> list[tuple[str, tuple[None, str]]]:
        """Build multipart/form-data field tuples matching browser FormData for TTC Studio series endpoints."""
        fields: list[tuple[str, tuple[None, str]]] = [
            ("csrf_token", (None, csrf_val)),
            ("domain", (None, dom_id)),
            ("series_title", (None, title_val)),
        ]
        for order_idx, aid in enumerate(aids, start=1):
            fields.append(("articles", (None, str(aid))))
            fields.append((f"order_{aid}", (None, str(order_idx))))
        return fields

    async def _run_series_apply_chunks(
        self,
        client: httpx.AsyncClient,
        origin: str,
        *,
        csrf_val: str,
        domain_id: str,
        batch_id: str,
        total_articles: int,
    ) -> tuple[bool, str | None]:
        max_steps = max(16, (total_articles // 5) + 4)
        for _step in range(max_steps):
            try:
                chunk_resp = await self._request_with_retry(
                    client,
                    "POST",
                    f"{origin}/partner/yield/series/apply-chunk",
                    files=[
                        ("csrf_token", (None, csrf_val)),
                        ("domain", (None, domain_id)),
                        ("batch", (None, batch_id)),
                    ],
                    headers={"Accept": "application/json"},
                )
            except httpx.HTTPError as exc:
                return False, f"Lỗi mạng khi gắn Chapter Links (apply-chunk): {format_http_error(exc)}"
            try:
                chunk_data = chunk_resp.json()
            except ValueError:
                return False, f"Phản hồi apply-chunk không phải JSON hợp lệ (HTTP {chunk_resp.status_code})."
            if chunk_resp.status_code >= 400 or not chunk_data.get("ok"):
                return False, str(chunk_data.get("error") or "Lỗi apply Chapter Links.")
            if chunk_data.get("done"):
                if chunk_data.get("partial"):
                    return True, str(chunk_data.get("warning") or "Một phần chapter link chưa hoàn tất.")
                return True, None
        return False, "Quá số lượt apply-chunk trên TTC Studio."

    async def _link_chapters_series(
        self,
        client: httpx.AsyncClient,
        origin: str,
        *,
        domain_id: str,
        series_title: str,
        article_ids: list[int],
        csrf_token: str | None = None,
    ) -> tuple[bool, str | None]:
        clean_series_title = truncate_cms_text(series_title, 140) or "Story"
        csrf = (csrf_token or "").strip()
        if not csrf:
            try:
                series_page = await self._request_with_retry(
                    client, "GET", f"{origin}/partner/yield/series", params={"domain": domain_id}
                )
                csrf = extract_csrf_token(series_page.text)
            except httpx.HTTPError as exc:
                return False, f"Lỗi mạng khi mở /partner/yield/series: {format_http_error(exc)}"
        if not csrf:
            return False, "Không lấy được csrf_token trên /partner/yield/series."

        def _make_form_dict(token_val: str) -> dict[str, Any]:
            payload: dict[str, Any] = {
                "csrf_token": token_val,
                "domain": domain_id,
                "series_title": clean_series_title,
                "articles": [str(aid) for aid in article_ids],
            }
            for order_idx, aid in enumerate(article_ids, start=1):
                payload[f"order_{aid}"] = str(order_idx)
            return payload

        try:
            preview_resp = await self._request_with_retry(
                client,
                "POST",
                f"{origin}/partner/yield/series/preview",
                data=_make_form_dict(csrf),
            )
        except httpx.HTTPError as exc:
            return False, f"Lỗi mạng khi gọi /partner/yield/series/preview: {format_http_error(exc)}"

        p_soup = BeautifulSoup(preview_resp.text, "html.parser")
        apply_form = p_soup.find("form", attrs={"action": re.compile(r"/partner/yield/series/apply")})
        batch_input = p_soup.find("input", {"name": "batch"})

        # If caller supplied a cached CSRF that expired/failed preview, refresh once from /series page
        if csrf_token and (preview_resp.status_code >= 400 or (apply_form is None and batch_input is None)):
            try:
                series_page = await self._request_with_retry(
                    client, "GET", f"{origin}/partner/yield/series", params={"domain": domain_id}
                )
                refreshed = extract_csrf_token(series_page.text)
                if refreshed:
                    csrf = refreshed
                    preview_resp = await self._request_with_retry(
                        client,
                        "POST",
                        f"{origin}/partner/yield/series/preview",
                        data=_make_form_dict(csrf),
                    )
                    p_soup = BeautifulSoup(preview_resp.text, "html.parser")
                    apply_form = p_soup.find(
                        "form", attrs={"action": re.compile(r"/partner/yield/series/apply")}
                    )
                    batch_input = p_soup.find("input", {"name": "batch"})
            except httpx.HTTPError as exc:
                return False, f"Lỗi mạng khi làm mới /partner/yield/series: {format_http_error(exc)}"

        apply_csrf = (
            extract_csrf_token(str(apply_form)) if apply_form is not None else ""
        ) or extract_csrf_token(preview_resp.text) or csrf

        # Case A: Large batch (>10 articles) -> data-series-large-apply -> /prepare -> /apply-chunk loop
        if apply_form is not None and apply_form.has_attr("data-series-large-apply"):
            try:
                prep_resp = await self._request_with_retry(
                    client,
                    "POST",
                    f"{origin}/partner/yield/series/prepare",
                    files=self._build_series_multipart(
                        apply_csrf, domain_id, clean_series_title, article_ids
                    ),
                    headers={"Accept": "application/json"},
                )
            except httpx.HTTPError as exc:
                return False, f"Lỗi mạng khi gọi /series/prepare: {format_http_error(exc)}"
            try:
                prep_data = prep_resp.json()
            except ValueError:
                return False, f"Phản hồi /series/prepare không phải JSON hợp lệ (HTTP {prep_resp.status_code})."
            batch_id = str(prep_data.get("batch") or "").strip()
            if prep_resp.status_code >= 400 or not prep_data.get("ok") or not batch_id:
                return False, str(
                    prep_data.get("error")
                    or f"TTC Studio /series/prepare thất bại (HTTP {prep_resp.status_code})."
                )
            return await self._run_series_apply_chunks(
                client,
                origin,
                csrf_val=apply_csrf,
                domain_id=domain_id,
                batch_id=batch_id,
                total_articles=len(article_ids),
            )

        # Case B: Small batch (2..10 articles) -> direct POST /partner/yield/series/apply
        if apply_form is not None:
            try:
                apply_resp = await self._request_with_retry(
                    client,
                    "POST",
                    f"{origin}/partner/yield/series/apply",
                    data=_make_form_dict(apply_csrf),
                )
            except httpx.HTTPError as exc:
                return False, f"Lỗi mạng khi gọi /series/apply: {format_http_error(exc)}"
            if apply_resp.status_code >= 400:
                return False, f"TTC Studio /series/apply trả HTTP {apply_resp.status_code}."
            final_path = urlparse(str(apply_resp.url)).path.rstrip("/").lower()
            if final_path.endswith("/series/apply") or final_path.endswith("/series/preview"):
                a_soup = BeautifulSoup(apply_resp.text, "html.parser")
                warn_el = a_soup.select_one(".yield-warning, .error, [role='alert']")
                if warn_el:
                    err_txt = warn_el.get_text(" ", strip=True)[:240]
                    if err_txt:
                        return False, err_txt
            return True, None

        # Case C: Legacy preview returning hidden <input name="batch"> directly
        batch_id = str(batch_input.get("value") or "").strip() if batch_input else ""
        if batch_id:
            return await self._run_series_apply_chunks(
                client,
                origin,
                csrf_val=apply_csrf,
                domain_id=domain_id,
                batch_id=batch_id,
                total_articles=len(article_ids),
            )

        # Case D: Preview returned error / unexpected HTML
        hint_el = p_soup.select_one(".yield-warning, .error, [role='alert']")
        err_hint = hint_el.get_text(" ", strip=True)[:240] if hint_el else ""
        return (
            False,
            f"TTC Studio không trả về form Apply Chapter Links: {err_hint}"
            if err_hint
            else "TTC Studio không trả về form Apply Chapter Links.",
        )

    async def link_existing_articles(
        self,
        portal_url: str,
        email: str,
        password: str,
        *,
        domain_id: str,
        series_title: str,
        article_ids: list[int],
    ) -> tuple[bool, str | None]:
        """Link previously created chapter articles on TTC Studio via /partner/yield/series."""
        if len(article_ids) < 2:
            return True, None
        origin = normalize_site_origin(portal_url)
        async with httpx.AsyncClient(
            timeout=TTC_HTTP_TIMEOUT,
            limits=TTC_HTTP_LIMITS,
            follow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0"},
        ) as client:
            origin = await ttc_login(client, origin, email, password)
            return await self._link_chapters_series(
                client,
                origin,
                domain_id=domain_id,
                series_title=series_title,
                article_ids=article_ids,
            )

    async def _verify_articles_with_client(
        self,
        client: httpx.AsyncClient,
        origin: str,
        *,
        domain_id: str,
        posts: list[dict[str, Any]],
        expect_published: bool = True,
        expect_linked: bool = False,
    ) -> tuple[bool, list[str]]:
        errors: list[str] = []
        if not posts:
            return False, ["Chưa có bài viết nào để kiểm tra."]
        to_check = posts if len(posts) <= 6 else [posts[0], posts[-1]]

        async def _fetch_edit(aid: int) -> httpx.Response:
            return await self._request_with_retry(
                client,
                "GET",
                f"{origin}/partner/yield/edit",
                params={"domain": domain_id, "article": str(aid)},
                retry_backoffs=(1.0, 2.5),
            )

        valid_items: list[tuple[int, int]] = []
        for idx_item, item in enumerate(to_check):
            aid = item.get("postId")
            if not aid:
                errors.append("Thiếu article ID TTC Studio.")
            else:
                valid_items.append((idx_item, int(aid)))

        first_link = posts[0].get("link")
        check_pub_link = bool(
            expect_published and isinstance(first_link, str) and first_link.startswith("http")
        )

        tasks: list[Any] = [_fetch_edit(aid) for _idx, aid in valid_items]
        if check_pub_link:
            tasks.append(
                self._request_with_retry(
                    client,
                    "GET",
                    str(first_link),
                    retry_backoffs=(1.0, 2.5),
                )
            )
        responses = await asyncio.gather(*tasks, return_exceptions=True)

        edit_responses = responses[: len(valid_items)]
        for (idx_item, aid), resp in zip(valid_items, edit_responses):
            if isinstance(resp, Exception) or resp.status_code != 200:
                reason = format_http_error(resp) if isinstance(resp, Exception) else f"HTTP {resp.status_code}"
                errors.append(f"Không đọc lại được bài #{aid} trên TTC Studio ({reason}).")
                continue
            soup = BeautifulSoup(resp.text, "html.parser")
            body_el = soup.find("textarea", {"id": "yield-body-html"})
            body_text = body_el.get_text().strip() if body_el else ""
            if not body_text:
                errors.append(f"Bài #{aid} có nội dung rỗng trên TTC Studio.")
            elif idx_item == 0 and expect_linked and len(posts) >= 2:
                second_id = str(posts[1].get("postId") or "")
                low_body = body_text.lower()
                if (
                    (not second_id or second_id not in body_text)
                    and "next chapter" not in low_body
                    and "/chapter-2" not in low_body
                ):
                    errors.append(
                        "Chương 1 chưa có nút Next Chapter trỏ sang Chương 2 trên TTC Studio."
                    )

        if check_pub_link:
            pub_resp = responses[-1]
            if isinstance(pub_resp, Exception):
                errors.append(f"Không kiểm tra được link công khai {first_link}: {format_http_error(pub_resp)}")
            elif pub_resp.status_code != 200:
                errors.append(f"Link công khai {first_link} trả HTTP {pub_resp.status_code}.")

        return len(errors) == 0, errors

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
        verify_inline: bool = False,
    ) -> dict[str, Any]:
        origin = normalize_site_origin(portal_url)
        clean_story_title = (story_title or "").strip() or "Untitled Story"
        base_story_slug = slugify(clean_story_title)[:150].strip("-") or "story"

        async with httpx.AsyncClient(
            timeout=TTC_HTTP_TIMEOUT,
            limits=TTC_HTTP_LIMITS,
            follow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0"},
        ) as client:
            origin = await ttc_login(client, origin, email, password)
            try:
                new_resp = await self._request_with_retry(
                    client, "GET", f"{origin}/partner/yield/new", params={"domain": domain_id}
                )
            except httpx.HTTPError as exc:
                raise CmsApiError(
                    f"Lỗi mạng khi mở /partner/yield/new trên TTC Studio: {format_http_error(exc)}"
                ) from exc
            if new_resp.status_code >= 500:
                raise CmsApiError(
                    f"TTC Studio trả lỗi server HTTP {new_resp.status_code} khi tải form đăng bài.",
                    status_code=new_resp.status_code,
                )

            session_csrf, sites = self._parse_sites_and_csrf(new_resp.text)
            matched_site = _resolve_authorized_site(domain_id, sites)
            if matched_site is None:
                avail_preview = ", ".join(
                    f"{s['id']} ({s['domain'] or s['name']})" for s in sites[:6]
                )
                avail_note = (
                    f"Các site được cấp quyền cho tài khoản này: {avail_preview}."
                    if avail_preview
                    else "Tài khoản này chưa được cấp quyền site nào trên TTC Studio."
                )
                raise CmsApiError(
                    format_user_actionable_error(
                        f"Website ID '{domain_id}' không nằm trong danh sách TTC Studio được cấp quyền",
                        f"{avail_note} Hãy mở Cài đặt CMS → bấm 'Kết nối' lại → chọn đúng Website đích rồi bấm Lưu.",
                    ),
                    status_code=400,
                )
            resolved_domain_id = str(matched_site["id"])
            target_host = matched_site.get("domain")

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
                    domain_id=resolved_domain_id,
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
                    csrf_token=session_csrf,
                )
                rec.pop("hosted_cover_url", None)
                created_posts.append(rec)
            else:
                multi = len(rendered_chapters) > 1
                chapter_specs: list[tuple[str, str, str, str]] = []
                for ch_num, _raw_t, ch_html, ch_text in rendered_chapters:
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
                    chapter_specs.append(
                        (ch_title, ch_slug, ch_html or f"<p>{ch_title}</p>", meta_desc)
                    )

                # Create Chapter 1 first so any remote/local cover is hosted ONCE on Yield CDN
                t1, s1, h1, m1 = chapter_specs[0]
                first_rec = await self._create_single_article(
                    client,
                    origin,
                    domain_id=resolved_domain_id,
                    target_host=target_host,
                    title=t1,
                    slug=s1,
                    author_name=author_name,
                    body_html=h1,
                    category_id=category_id,
                    tags_csv="",
                    status_value=status_value,
                    cover_local_path=cover_local_path,
                    cover_image_url=cover_image_url,
                    meta_description=m1,
                    csrf_token=session_csrf,
                    skip_host_cover=False,
                    fetch_hosted_cover=bool(len(chapter_specs) > 1 and (cover_local_path or cover_image_url)),
                )
                hosted_cover = first_rec.pop("hosted_cover_url", None)
                reused_cover = (
                    hosted_cover
                    if isinstance(hosted_cover, str) and hosted_cover.startswith("https://")
                    else cover_image_url
                )
                reuse_skip_host = bool(
                    isinstance(hosted_cover, str) and hosted_cover.startswith("https://")
                )
                created_posts.append(first_rec)

                # Create Chapters 2..N gently with bounded concurrency (2) + short pacing to avoid HTTP 502 spikes
                if len(chapter_specs) > 1:
                    sem = asyncio.Semaphore(TTC_STUDIO_CREATE_CONCURRENCY)

                    async def _create_rest_chapter(idx_offset: int, spec: tuple[str, str, str, str]) -> dict[str, Any]:
                        ct, cs, ch_body, cm = spec
                        async with sem:
                            if TTC_STUDIO_PACING_DELAY_SECONDS > 0 and idx_offset > 0:
                                await asyncio.sleep(TTC_STUDIO_PACING_DELAY_SECONDS)
                            rec_n = await self._create_single_article(
                                client,
                                origin,
                                domain_id=resolved_domain_id,
                                target_host=target_host,
                                title=ct,
                                slug=cs,
                                author_name=author_name,
                                body_html=ch_body,
                                category_id=category_id,
                                tags_csv="",
                                status_value=status_value,
                                cover_local_path=None,
                                cover_image_url=reused_cover,
                                meta_description=cm,
                                csrf_token=session_csrf,
                                skip_host_cover=reuse_skip_host,
                            )
                            rec_n.pop("hosted_cover_url", None)
                            return rec_n

                    rest_recs = await asyncio.gather(
                        *(_create_rest_chapter(i, spec) for i, spec in enumerate(chapter_specs[1:]))
                    )
                    created_posts.extend(rest_recs)

                if len(created_posts) >= 2:
                    article_ids = [int(p["postId"]) for p in created_posts if p.get("postId")]
                    linked_chapters, link_warning = await self._link_chapters_series(
                        client,
                        origin,
                        domain_id=resolved_domain_id,
                        series_title=clean_story_title,
                        article_ids=article_ids,
                        csrf_token=session_csrf,
                    )

            first_url = created_posts[0].get("link") if created_posts else None
            result: dict[str, Any] = {
                "posts": created_posts,
                "first_chapter_url": first_url,
                "target_host": target_host,
                "resolved_domain_id": resolved_domain_id,
                "linked_chapters": linked_chapters,
                "link_warning": link_warning,
            }
            if verify_inline:
                expect_linked = len(created_posts) >= 2 and chapter_mode != "single_post"
                v_ok, v_errs = await self._verify_articles_with_client(
                    client,
                    origin,
                    domain_id=resolved_domain_id,
                    posts=created_posts,
                    expect_published=(str(status_value).strip().lower() != "draft"),
                    expect_linked=expect_linked,
                )
                result["inline_verified"] = v_ok
                result["inline_verify_errors"] = v_errs
            return result

    async def verify_articles(
        self,
        portal_url: str,
        email: str,
        password: str,
        *,
        domain_id: str,
        posts: list[dict[str, Any]],
        expect_published: bool = True,
        expect_linked: bool = False,
    ) -> tuple[bool, list[str]]:
        origin = normalize_site_origin(portal_url)
        if not posts:
            return False, ["Chưa có bài viết nào để kiểm tra."]
        async with httpx.AsyncClient(
            timeout=TTC_HTTP_TIMEOUT,
            limits=TTC_HTTP_LIMITS,
            follow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0"},
        ) as client:
            origin = await ttc_login(client, origin, email, password)
            return await self._verify_articles_with_client(
                client,
                origin,
                domain_id=domain_id,
                posts=posts,
                expect_published=expect_published,
                expect_linked=expect_linked,
            )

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
            timeout=TTC_HTTP_TIMEOUT,
            limits=TTC_HTTP_LIMITS,
            follow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0"},
        ) as client:
            origin = await ttc_login(client, origin, email, password)
            list_resp = await self._request_with_retry(
                client, "GET", f"{origin}/partner/yield", params={"domain": domain_id}
            )
            csrf = extract_csrf_token(list_resp.text)
            if not csrf:
                raise CmsApiError("Không lấy được csrf_token để xóa bài trên TTC Studio.")
            for aid in article_ids:
                try:
                    resp = await self._request_with_retry(
                        client,
                        "POST",
                        f"{origin}/partner/yield/delete",
                        data={"csrf_token": csrf, "domain": domain_id, "article": str(aid)},
                        retry_backoffs=(1.0,),
                    )
                    if resp.status_code < 400:
                        deleted += 1
                        new_csrf = extract_csrf_token(resp.text)
                        if new_csrf:
                            csrf = new_csrf
                except httpx.HTTPError:
                    pass
        return deleted


def get_ttc_studio_client() -> TtcStudioClient:
    return TtcStudioClient()

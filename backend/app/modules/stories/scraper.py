import asyncio
import hashlib
import json
from pathlib import Path
import re
from typing import Any, Callable
from urllib.parse import urljoin, urlparse
import httpx
from bs4 import BeautifulSoup

from app.core.error_guidance import TRANSIENT_RETRY_STATUSES, format_http_error
from app.modules.stories.cms_client import (
    detect_image_mime_and_ext,
    looks_like_markup_or_text,
)
from app.modules.stories.language import detect_language, translate_batch_to_english
from app.modules.stories.parsers import (
    ContentElement,
    ParsedChapter,
    clean_entry_url,
    extract_page_story_title_signature,
    extract_yieldstudio_sitemap_chapters,
    format_chapter_display_title,
    parse_chapter_page,
    parse_story_entry,
    slugify,
    split_single_page_parts,
    titles_belong_to_same_story,
)

CHROME_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

CHALLENGE_PATTERNS = re.compile(
    r"(just a moment\.\.\.|challenge-form|cf-browser-verification|attention required! \| cloudflare)",
    re.IGNORECASE,
)

MAX_CHAPTERS_SAFETY = 250


class StoryFetchError(Exception):
    pass


class StoryHttpFetcher:
    async def fetch_html_with_final_url(
        self, url: str, *, retries: int = 3, delay_seconds: float = 0.4
    ) -> tuple[str, str]:
        last_err: Exception | None = None
        for attempt in range(1, retries + 1):
            try:
                async with httpx.AsyncClient(
                    timeout=30.0,
                    follow_redirects=True,
                    headers={
                        "User-Agent": CHROME_UA,
                        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                        "Accept-Language": "en-US,en;q=0.9,vi;q=0.8",
                    },
                ) as client:
                    resp = await client.get(url)
                if resp.status_code >= 400:
                    err = StoryFetchError(f"HTTP {resp.status_code} khi tải {url}")
                    if resp.status_code in TRANSIENT_RETRY_STATUSES and attempt < retries:
                        last_err = err
                        if delay_seconds > 0:
                            await asyncio.sleep(min(4.5, max(0.4, delay_seconds * (2 ** attempt))))
                        continue
                    raise err
                html = resp.text
                if CHALLENGE_PATTERNS.search(html[:4000]):
                    raise StoryFetchError(
                        "Trang nguồn đang bật màn hình kiểm tra Cloudflare/Anti-bot nên không thể tải tự động."
                    )
                return html, str(resp.url)
            except StoryFetchError as exc:
                last_err = exc
                if "Cloudflare" in str(exc):
                    raise
            except httpx.HTTPError as exc:
                last_err = StoryFetchError(f"Lỗi kết nối tới {url}: {format_http_error(exc)}")

            if attempt < retries and delay_seconds > 0:
                await asyncio.sleep(min(4.5, max(0.4, delay_seconds * (2 ** attempt))))

        raise last_err or StoryFetchError(f"Không thể tải HTML từ {url}")

    async def fetch_html(self, url: str, *, retries: int = 3, delay_seconds: float = 0.4) -> str:
        html, _final_url = await self.fetch_html_with_final_url(
            url, retries=retries, delay_seconds=delay_seconds
        )
        return html

    async def download_image(self, url: str, dest_dir: Path, stem: str) -> Path | None:
        try:
            async with httpx.AsyncClient(
                timeout=20.0,
                follow_redirects=True,
                headers={"User-Agent": CHROME_UA},
            ) as client:
                resp = await client.get(url)
            if resp.status_code != 200 or not resp.content:
                return None
            ctype = (resp.headers.get("content-type") or "").lower()
            detected = detect_image_mime_and_ext(resp.content)
            if detected is not None:
                ext = detected[1]
            else:
                if (
                    "text/html" in ctype
                    or "application/json" in ctype
                    or "text/plain" in ctype
                    or looks_like_markup_or_text(resp.content)
                ):
                    return None
                ext = ".jpg"
                if "png" in ctype or url.lower().endswith(".png"):
                    ext = ".png"
                elif "webp" in ctype or url.lower().endswith(".webp"):
                    ext = ".webp"
                elif "gif" in ctype or url.lower().endswith(".gif"):
                    ext = ".gif"
                elif "avif" in ctype or url.lower().endswith(".avif"):
                    ext = ".avif"
            dest_dir.mkdir(parents=True, exist_ok=True)
            out = (dest_dir / f"{stem}{ext}").resolve()
            out.write_bytes(resp.content)
            return out
        except Exception:
            return None


def get_story_fetcher() -> StoryHttpFetcher:
    return StoryHttpFetcher()


def _chapter_content_hash(title: str, elements: list[ContentElement]) -> str:
    text_blob = "\n".join(
        (e.text or "").strip() for e in elements if e.type in ("text", "heading", "quote")
    )
    digest_src = f"{title.strip().lower()}||{text_blob.strip().lower()}"
    return hashlib.sha256(digest_src.encode("utf-8")).hexdigest()


def _word_count(elements: list[ContentElement]) -> int:
    total = 0
    for e in elements:
        if e.type in ("text", "heading", "quote") and e.text:
            total += len(e.text.split())
    return total


def _chapter_to_markdown(ch: ParsedChapter) -> str:
    lines: list[str] = [f"# {ch.title}", ""]
    for el in ch.elements:
        if el.type == "heading" and el.text:
            lines.append(f"### {el.text}")
            lines.append("")
        elif el.type == "quote" and el.text:
            lines.append(f"> {el.text}")
            lines.append("")
        elif el.type == "image" and el.url:
            alt = el.alt or "Image"
            lines.append(f"![{alt}]({el.url})")
            lines.append("")
        elif el.text:
            lines.append(el.text)
            lines.append("")
    return "\n".join(lines).strip() + "\n"


def save_story_files_to_disk(
    output_dir: Path,
    *,
    title: str,
    slug: str,
    source_url: str,
    parser_used: str,
    detected_language: str,
    was_translated: bool,
    cover_image_url: str | None,
    cover_local_path: str | None,
    chapters: list[ParsedChapter],
) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    full_lines: list[str] = [f"# {title}", ""]

    for ch in chapters:
        ch_dir = output_dir / f"chapter_{ch.chapter_number:02d}"
        ch_dir.mkdir(parents=True, exist_ok=True)
        (ch_dir / "title.md").write_text(ch.title + "\n", encoding="utf-8")
        ch_md = _chapter_to_markdown(ch)
        (ch_dir / "content.md").write_text(ch_md, encoding="utf-8")

        full_lines.append(f"## {format_chapter_display_title(ch.chapter_number, ch.title)}")
        full_lines.append("")
        for el in ch.elements:
            if el.type == "heading" and el.text:
                full_lines.append(f"### {el.text}")
            elif el.type == "quote" and el.text:
                full_lines.append(f"> {el.text}")
            elif el.type == "image" and el.url:
                full_lines.append(f"![{el.alt or 'Image'}]({el.url})")
            elif el.text:
                full_lines.append(el.text)
            full_lines.append("")

    (output_dir / "full_story.md").write_text("\n".join(full_lines).strip() + "\n", encoding="utf-8")

    source_snapshot = {
        "title": title,
        "slug": slug,
        "source_url": source_url,
        "parser_used": parser_used,
        "detected_language": detected_language,
        "was_translated": was_translated,
        "cover_image_url": cover_image_url,
        "cover_local_path": cover_local_path,
        "total_chapters": len(chapters),
        "chapters": [
            {
                "chapter_number": ch.chapter_number,
                "title": ch.title,
                "source_url": ch.source_url,
                "featured_image_url": ch.featured_image_url,
                "elements": [e.to_dict() for e in ch.elements],
            }
            for ch in chapters
        ],
    }
    (output_dir / "story-source.json").write_text(
        json.dumps(source_snapshot, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


_JS_REDIRECT_RE = re.compile(
    r"""(?:window\.)?location(?:\.href)?\s*=\s*['"]([^'"]+)['"]"""
    r"""|(?:window\.)?location\.(?:replace|assign)\(\s*['"]([^'"]+)['"]\s*\)""",
    re.IGNORECASE,
)
_META_REFRESH_RE = re.compile(
    r"""<meta[^>]+http-equiv\s*=\s*['"]?refresh['"]?[^>]+content\s*=\s*['"][^'"]*url\s*=\s*([^'">\s]+)""",
    re.IGNORECASE,
)
_GENERIC_SLUG_SEGMENTS = {"blog", "story", "stories", "posts", "post", "chapter", "chapters", "read", "article"}
_STOPWORD_SLUG_TOKENS = {"the", "and", "for", "with", "that", "this", "from", "was", "are", "his", "her"}


async def _fetch_html_and_url(
    fetcher: StoryHttpFetcher,
    url: str,
    *,
    retries: int = 3,
    delay_seconds: float = 0.4,
) -> tuple[str, str]:
    fn = getattr(fetcher, "fetch_html_with_final_url", None)
    if callable(fn):
        return await fn(url, retries=retries, delay_seconds=delay_seconds)
    html = await fetcher.fetch_html(url, retries=retries, delay_seconds=delay_seconds)
    return html, url


def _extract_js_or_meta_redirect(html: str, base_url: str) -> str | None:
    """Detect lightweight JS/meta redirect shims (e.g. window.location.href='...') on thin pages."""
    if not html or len(html) >= 8000:
        return None
    soup = BeautifulSoup(html, "lxml")
    for tag in soup.find_all(["script", "style", "noscript"]):
        tag.decompose()
    visible_text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))
    if len(visible_text) >= 120:
        return None

    candidate: str | None = None
    m_js = _JS_REDIRECT_RE.search(html)
    if m_js:
        candidate = (m_js.group(1) or m_js.group(2) or "").strip()
    if not candidate:
        m_meta = _META_REFRESH_RE.search(html)
        if m_meta:
            candidate = m_meta.group(1).strip()
    if not candidate:
        return None

    resolved = urljoin(base_url, candidate)
    parsed = urlparse(resolved)
    if parsed.scheme in ("http", "https") and parsed.netloc and resolved != base_url:
        return resolved
    return None


def _extract_slug_fragment_from_url(url: str) -> str:
    path = urlparse(url).path or ""
    raw_segments = [seg.strip() for seg in path.split("/") if seg.strip()]
    cleaned_segments: list[str] = []
    for seg in raw_segments:
        s = re.sub(r"(\.\.\.|…)+", "", seg).strip("-_ .")
        if not s or s.lower() in _GENERIC_SLUG_SEGMENTS:
            continue
        cleaned_segments.append(s.lower())
    if not cleaned_segments:
        return ""
    frag = cleaned_segments[-1]
    alnum_count = len(re.sub(r"[^a-z0-9]", "", frag))
    return frag if alnum_count >= 6 else ""


def _score_sitemap_url_against_slug(candidate_url: str, frag: str) -> int:
    path = (urlparse(candidate_url).path or "").rstrip("/")
    if not path:
        return 0
    cand_slug = path.rsplit("/", 1)[-1].lower()
    if not cand_slug:
        return 0
    if cand_slug == frag:
        return 100
    if cand_slug.startswith(frag + "-") or cand_slug.startswith(frag):
        return 90
    if frag in cand_slug:
        return 75
    frag_tokens = [t for t in frag.split("-") if len(t) >= 3 and t not in _STOPWORD_SLUG_TOKENS]
    cand_tokens = set(cand_slug.split("-"))
    if len(frag_tokens) >= 3:
        hits = sum(1 for t in frag_tokens if t in cand_tokens)
        if hits / len(frag_tokens) >= 0.75:
            return 65
    return 0


async def _resolve_truncated_url_via_sitemap(
    url: str,
    fetcher: StoryHttpFetcher,
    *,
    delay_seconds: float = 0.4,
) -> str | None:
    """Resolve Facebook-truncated URLs (e.g. /.../her-dance-silenced) using robots.txt & XML sitemaps."""
    frag = _extract_slug_fragment_from_url(url)
    if not frag:
        return None

    parsed = urlparse(url)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    sitemap_queue: list[str] = []
    seen_sitemaps: set[str] = set()

    # 1. Probe robots.txt for Sitemap directives
    try:
        robots_txt, robots_final = await _fetch_html_and_url(
            fetcher, f"{origin}/robots.txt", retries=1, delay_seconds=delay_seconds
        )
        for m in re.finditer(r"(?im)^\s*Sitemap:\s*(\S+)", robots_txt):
            sm_url = urljoin(robots_final, m.group(1).strip())
            if sm_url not in sitemap_queue:
                sitemap_queue.append(sm_url)
    except StoryFetchError:
        pass

    for fallback_path in ("/sitemap.xml", "/sitemap_index.xml", "/sitemap-posts.xml", "/post-sitemap.xml"):
        cand = f"{origin}{fallback_path}"
        if cand not in sitemap_queue:
            sitemap_queue.append(cand)

    best_score = 0
    best_url: str | None = None
    best_slug_len = 10**9
    child_fetches = 0

    while sitemap_queue:
        sm_url = sitemap_queue.pop(0)
        if sm_url in seen_sitemaps:
            continue
        seen_sitemaps.add(sm_url)
        try:
            xml_text, _ = await _fetch_html_and_url(
                fetcher, sm_url, retries=1, delay_seconds=delay_seconds
            )
        except StoryFetchError:
            continue

        locs = [loc.strip() for loc in re.findall(r"<loc>\s*([^<]+?)\s*</loc>", xml_text, re.IGNORECASE)]
        if not locs:
            continue

        if "<sitemapindex" in xml_text.lower():
            prioritized = sorted(
                locs,
                key=lambda u: (
                    0 if any(k in u.lower() for k in ("post", "blog", "story", "article")) else 1,
                    u,
                ),
            )
            for child in prioritized:
                if child not in seen_sitemaps and child not in sitemap_queue and child_fetches < 6:
                    sitemap_queue.append(child)
                    child_fetches += 1
            continue

        for cand_loc in locs:
            score = _score_sitemap_url_against_slug(cand_loc, frag)
            if score < 65:
                continue
            cand_slug_len = len((urlparse(cand_loc).path or "").rstrip("/").rsplit("/", 1)[-1])
            if score > best_score or (score == best_score and cand_slug_len < best_slug_len):
                best_score = score
                best_url = cand_loc
                best_slug_len = cand_slug_len

        if best_score >= 90:
            break

    return best_url


async def scrape_full_story(
    *,
    url: str,
    story_root_dir: Path,
    fetcher: StoryHttpFetcher,
    existing_recipe: dict[str, Any] | None = None,
    download_images: bool = True,
    translate_to_en: bool = True,
    delay_seconds: float = 0.4,
    max_chapters: int | None = None,
    cancel_event: asyncio.Event | None = None,
    on_progress: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    effective_max_chapters = (
        min(max(1, int(max_chapters)), MAX_CHAPTERS_SAFETY)
        if (max_chapters is not None and int(max_chapters) > 0)
        else MAX_CHAPTERS_SAFETY
    )
    has_user_chapter_limit = max_chapters is not None and int(max_chapters) > 0
    reached_chapter_limit = False
    def _report(msg: str) -> None:
        if on_progress:
            on_progress(msg)

    _report("Đang tải trang nguồn ban đầu...")
    raw_path = urlparse(url).path or ""
    looks_truncated = "..." in raw_path or "…" in raw_path
    effective_url = url
    first_html = ""
    fetch_err: StoryFetchError | None = None

    try:
        first_html, final_url = await _fetch_html_and_url(
            fetcher, url, delay_seconds=delay_seconds
        )
        effective_url = final_url or url
    except StoryFetchError as exc:
        fetch_err = exc

    redirected_to_root = (
        fetch_err is None
        and bool(raw_path.strip("/"))
        and urlparse(effective_url).path.strip("/") == ""
    )
    is_recoverable_http_err = fetch_err is not None and any(
        code in str(fetch_err) for code in ("HTTP 403", "HTTP 404", "HTTP 410", "404:")
    )

    if looks_truncated or is_recoverable_http_err or redirected_to_root:
        _report("Link bị rút gọn hoặc lỗi — đang dò tìm URL gốc trong sitemap của site...")
        resolved = await _resolve_truncated_url_via_sitemap(
            url, fetcher, delay_seconds=delay_seconds
        )
        if resolved:
            _report(f"Đã tìm thấy URL đầy đủ: {resolved}")
            first_html, final_resolved = await _fetch_html_and_url(
                fetcher, resolved, delay_seconds=delay_seconds
            )
            effective_url = final_resolved or resolved
            fetch_err = None

    if fetch_err is not None:
        raise fetch_err

    # Follow thin JS / meta-refresh redirect shims (e.g. lifestoriesai.net -> feji.io)
    for _ in range(2):
        js_next = _extract_js_or_meta_redirect(first_html, effective_url)
        if not js_next:
            break
        _report(f"Đang chuyển tiếp tới trang đích ({js_next})...")
        first_html, final_js = await _fetch_html_and_url(
            fetcher, js_next, delay_seconds=delay_seconds
        )
        effective_url = final_js or js_next

    cleaned_url = clean_entry_url(effective_url)
    html_cache: dict[str, str] = {
        url: first_html,
        effective_url: first_html,
        cleaned_url: first_html,
    }

    recipe = existing_recipe

    # Prefer dedicated built-in parsers over stale saved recipes for supported CMS templates
    if recipe is not None:
        builtin_meta = parse_story_entry(effective_url, first_html, recipe=None)
        if builtin_meta.parser_name != "universal":
            recipe = None

    meta = parse_story_entry(effective_url, first_html, recipe=recipe)
    if meta.canonical_url:
        html_cache[meta.canonical_url] = first_html

    # If the site stores the full chapter TOC on a separate public index (e.g. BRPro /book/<id> or Yield Studio /sitemap.xml), fetch it once
    if meta.toc_url and len(meta.chapter_urls) <= 1 and not meta.cached_chapters:
        _report(f"Đang tải mục lục truyện từ {meta.toc_url}...")
        try:
            toc_html = await fetcher.fetch_html(meta.toc_url, delay_seconds=delay_seconds)
            if meta.parser_name == "yieldstudio" and meta.toc_url.lower().endswith("/sitemap.xml"):
                ys_chapters = extract_yieldstudio_sitemap_chapters(toc_html, cleaned_url)
                if ys_chapters:
                    meta.chapter_urls = [u for _, u in ys_chapters]
                    meta.first_chapter_url = meta.chapter_urls[0]
                    meta.total_chapters = len(meta.chapter_urls)
                    meta.is_single_page = False
            else:
                toc_meta = parse_story_entry(meta.toc_url, toc_html, recipe=recipe)
                if toc_meta.chapter_urls:
                    meta.chapter_urls = toc_meta.chapter_urls
                    meta.first_chapter_url = toc_meta.first_chapter_url
                    meta.total_chapters = toc_meta.total_chapters or len(toc_meta.chapter_urls)
                    meta.is_single_page = False
                if toc_meta.title and toc_meta.title != "Untitled Story":
                    meta.title = toc_meta.title
                    meta.slug = slugify(toc_meta.title)
                if not meta.cover_image_url and toc_meta.cover_image_url:
                    meta.cover_image_url = toc_meta.cover_image_url
        except StoryFetchError:
            pass

    # Walk backward to Chapter 1 if user pasted a middle chapter without TOC
    if not meta.cached_chapters and len(meta.chapter_urls) <= 1:
        cur_url = meta.first_chapter_url
        if cur_url not in html_cache:
            try:
                html_cache[cur_url] = await fetcher.fetch_html(cur_url, delay_seconds=delay_seconds)
            except StoryFetchError:
                cur_url = url
        walk_visited = {cur_url}
        for _ in range(30):
            if cancel_event and cancel_event.is_set():
                raise asyncio.CancelledError("Người dùng đã dừng cào.")
            ch_probe = parse_chapter_page(cur_url, html_cache[cur_url], 1, recipe=recipe)
            if not ch_probe.prev_url or ch_probe.prev_url in walk_visited:
                break
            _report(f"Đang lần ngược về Chương 1 ({ch_probe.prev_url})...")
            try:
                prev_html = await fetcher.fetch_html(ch_probe.prev_url, delay_seconds=delay_seconds)
                html_cache[ch_probe.prev_url] = prev_html
                walk_visited.add(ch_probe.prev_url)
                cur_url = ch_probe.prev_url
            except StoryFetchError:
                break
        if cur_url != meta.first_chapter_url:
            meta.first_chapter_url = cur_url
            meta.chapter_urls = [cur_url]

    chapters: list[ParsedChapter] = []
    seen_hashes: set[str] = set()
    visited_urls: set[str] = set()

    if meta.cached_chapters:
        if len(meta.cached_chapters) > effective_max_chapters:
            reached_chapter_limit = has_user_chapter_limit
        chapters = list(meta.cached_chapters[:effective_max_chapters])
    else:
        queue_urls = list(meta.chapter_urls) if meta.chapter_urls else [meta.first_chapter_url]
        idx_in_queue = 0
        next_url: str | None = queue_urls[0]
        consecutive_errors = 0
        chapter_num = 1

        while next_url and chapter_num <= effective_max_chapters:
            if cancel_event and cancel_event.is_set():
                raise asyncio.CancelledError("Người dùng đã dừng cào.")
            if next_url in visited_urls:
                break
            visited_urls.add(next_url)

            limit_label = f"/{effective_max_chapters}" if has_user_chapter_limit else ""
            _report(f"Đang cào Chương {chapter_num}{limit_label}...")
            try:
                if next_url in html_cache:
                    ch_html = html_cache[next_url]
                else:
                    ch_html = await fetcher.fetch_html(next_url, delay_seconds=delay_seconds)
                    if delay_seconds > 0:
                        await asyncio.sleep(delay_seconds)
                consecutive_errors = 0
            except StoryFetchError:
                consecutive_errors += 1
                if consecutive_errors >= 2:
                    break
                idx_in_queue += 1
                next_url = queue_urls[idx_in_queue] if idx_in_queue < len(queue_urls) else None
                continue

            # On Yield Studio (sitemap-clustered sites), verify og:title belongs to the exact same story
            if meta.parser_name == "yieldstudio" and next_url != cleaned_url and next_url != url:
                ch_story_sig = extract_page_story_title_signature(ch_html)
                if ch_story_sig and not titles_belong_to_same_story(meta.title, ch_story_sig):
                    idx_in_queue += 1
                    next_url = queue_urls[idx_in_queue] if idx_in_queue < len(queue_urls) else None
                    continue

            parsed_ch = parse_chapter_page(next_url, ch_html, chapter_num, recipe=recipe)

            text_els = [e for e in parsed_ch.elements if e.type in ("text", "quote")]
            if parsed_ch.is_paywalled and not text_els:
                if chapter_num == 1:
                    raise StoryFetchError("Chương 1 đang bị khóa VIP/trả phí trên trang nguồn.")
                _report(
                    f"Chương {chapter_num} trở đi yêu cầu VIP/trả phí trên trang nguồn — dừng ở {len(chapters)} chương công khai."
                )
                break

            if not text_els:
                if chapter_num == 1:
                    raise StoryFetchError("Không bóc được nội dung Chương 1 từ trang nguồn.")
                break

            # Single-page multi-part split (PART 1 / CHAPTER 2...)
            if chapter_num == 1 and meta.is_single_page:
                split_parts = split_single_page_parts(parsed_ch.elements, next_url, meta.title)
                if split_parts:
                    if len(split_parts) > effective_max_chapters:
                        reached_chapter_limit = has_user_chapter_limit
                    chapters.extend(split_parts[:effective_max_chapters])
                    break

            ch_hash = _chapter_content_hash(parsed_ch.title, parsed_ch.elements)
            if ch_hash in seen_hashes:
                # Duplicate content detected globally -> stop to avoid loop
                break
            seen_hashes.add(ch_hash)
            chapters.append(parsed_ch)
            chapter_num += 1

            # Decide next URL: prefer discovered TOC queue, else follow verified same-story Next link
            idx_in_queue += 1
            if idx_in_queue < len(queue_urls):
                next_url = queue_urls[idx_in_queue]
            elif (
                parsed_ch.next_url
                and not parsed_ch.next_disabled
                and parsed_ch.next_url not in visited_urls
                and not (
                    meta.parser_name in ("wp_chsp", "feji_inkitt", "feji_series", "brpro", "yieldstudio")
                    and len(queue_urls) >= 2
                )
                and not (
                    meta.parser_name in ("treeiq", "ahcms")
                    and len(queue_urls) >= 2
                    and not parsed_ch.next_url.startswith(meta.base_url.rstrip("/") + "/")
                )
            ):
                next_url = parsed_ch.next_url
            else:
                next_url = None

        if has_user_chapter_limit and len(chapters) >= effective_max_chapters and next_url is not None:
            reached_chapter_limit = True
            _report(
                f"Đã cào đủ giới hạn {effective_max_chapters} chương (dừng theo cấu hình)."
            )

    if not chapters:
        raise StoryFetchError("Không cào được chương nào từ đường dẫn đã nhập.")

    # Re-index cleanly 1..N
    for i, ch in enumerate(chapters, start=1):
        ch.chapter_number = i

    # Detect language on first 2 chapters -> ONLY translate if language != "en"
    sample_text = meta.title + "\n" + "\n".join(
        (e.text or "")
        for ch in chapters[:2]
        for e in ch.elements[:12]
        if e.type in ("text", "heading", "quote")
    )
    detected_lang = detect_language(sample_text)
    was_translated = False

    if translate_to_en and detected_lang != "en":
        _report(f"Phát hiện ngôn ngữ '{detected_lang}' (khác Tiếng Anh) — đang dịch sang Tiếng Anh...")
        title_tr = await translate_batch_to_english([meta.title])
        if title_tr:
            meta.title = title_tr[0]
            meta.slug = slugify(meta.title)

        for ch in chapters:
            if cancel_event and cancel_event.is_set():
                raise asyncio.CancelledError("Người dùng đã dừng cào.")
            text_indices: list[int] = []
            batch: list[str] = [ch.title]
            for idx_e, el in enumerate(ch.elements):
                if el.type in ("text", "heading", "quote") and el.text:
                    text_indices.append(idx_e)
                    batch.append(el.text)
            translated = await translate_batch_to_english(batch)
            if len(translated) == len(batch):
                ch.title = translated[0]
                for pos, el_idx in enumerate(text_indices, start=1):
                    ch.elements[el_idx].text = translated[pos]
        was_translated = True
    else:
        _report(f"Phát hiện ngôn ngữ: {detected_lang} — giữ nguyên bản gốc.")

    # Choose cover image fallback if metadata had none
    cover_url = meta.cover_image_url or next(
        (ch.featured_image_url for ch in chapters if ch.featured_image_url),
        None,
    )

    story_slug = meta.slug or slugify(meta.title)
    story_dir = (story_root_dir / story_slug).resolve()
    images_dir = story_dir / "images"
    cover_local_path: str | None = None

    if download_images:
        _report("Đang tải ảnh bìa và ảnh minh họa về máy...")
        if cover_url:
            saved_cover = await fetcher.download_image(cover_url, story_dir, "cover")
            if saved_cover:
                cover_local_path = str(saved_cover)
        for ch in chapters:
            img_idx = 0
            for el in ch.elements:
                if el.type == "image" and el.url:
                    img_idx += 1
                    saved = await fetcher.download_image(
                        el.url, images_dir, f"chapter-{ch.chapter_number:02d}-img-{img_idx:02d}"
                    )
                    if saved:
                        el.local_path = str(saved)

    _report("Đang lưu file truyện vào media/story...")
    save_story_files_to_disk(
        story_dir,
        title=meta.title,
        slug=story_slug,
        source_url=url,
        parser_used=meta.parser_name,
        detected_language=detected_lang,
        was_translated=was_translated,
        cover_image_url=cover_url,
        cover_local_path=cover_local_path,
        chapters=chapters,
    )

    return {
        "title": meta.title,
        "slug": story_slug,
        "source_domain": urlparse(url).netloc.lower(),
        "parser_used": meta.parser_name,
        "detected_language": detected_lang,
        "was_translated": was_translated,
        "cover_image_url": cover_url,
        "cover_local_path": cover_local_path,
        "output_dir": str(story_dir),
        "ai_assisted": False,
        "learned_recipe": None,
        "reached_chapter_limit": reached_chapter_limit,
        "max_chapters_applied": effective_max_chapters if has_user_chapter_limit else None,
        "chapters": [
            {
                "chapter_number": ch.chapter_number,
                "title": ch.title,
                "source_url": ch.source_url,
                "featured_image_url": ch.featured_image_url,
                "elements": [e.to_dict() for e in ch.elements],
                "content_hash": _chapter_content_hash(ch.title, ch.elements),
                "word_count": _word_count(ch.elements),
            }
            for ch in chapters
        ],
    }

import asyncio
import hashlib
import json
from pathlib import Path
import re
from typing import Any, Callable
from urllib.parse import urlparse
import httpx

from app.modules.stories.agy_helper import AgyCliHelper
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
    async def fetch_html(self, url: str, *, retries: int = 3, delay_seconds: float = 0.4) -> str:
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
                    raise StoryFetchError(f"HTTP {resp.status_code} khi tải {url}")
                html = resp.text
                if CHALLENGE_PATTERNS.search(html[:4000]):
                    raise StoryFetchError(
                        "Trang nguồn đang bật màn hình kiểm tra Cloudflare/Anti-bot nên không thể tải tự động."
                    )
                return html
            except StoryFetchError as exc:
                last_err = exc
                if "Cloudflare" in str(exc):
                    raise
            except httpx.HTTPError as exc:
                last_err = StoryFetchError(f"Lỗi kết nối tới {url}: {exc}")

            if attempt < retries:
                await asyncio.sleep(max(0.2, delay_seconds * attempt))

        raise last_err or StoryFetchError(f"Không thể tải HTML từ {url}")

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
            ext = ".jpg"
            if "png" in ctype or url.lower().endswith(".png"):
                ext = ".png"
            elif "webp" in ctype or url.lower().endswith(".webp"):
                ext = ".webp"
            elif "gif" in ctype or url.lower().endswith(".gif"):
                ext = ".gif"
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


async def scrape_full_story(
    *,
    url: str,
    story_root_dir: Path,
    fetcher: StoryHttpFetcher,
    agy_helper: AgyCliHelper,
    existing_recipe: dict[str, Any] | None = None,
    use_ai: bool = True,
    force_relearn: bool = False,
    download_images: bool = True,
    translate_to_en: bool = True,
    agy_model: str | None = None,
    delay_seconds: float = 0.4,
    cancel_event: asyncio.Event | None = None,
    on_progress: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    def _report(msg: str) -> None:
        if on_progress:
            on_progress(msg)

    _report("Đang tải trang nguồn ban đầu...")
    first_html = await fetcher.fetch_html(url, delay_seconds=delay_seconds)
    cleaned_url = clean_entry_url(url)
    html_cache: dict[str, str] = {url: first_html, cleaned_url: first_html}

    recipe = None if force_relearn else existing_recipe
    ai_assisted = False
    learned_recipe: dict[str, Any] | None = None

    # Prefer dedicated built-in parsers over stale auto-learned AI recipes for supported CMS templates
    if recipe is not None and not force_relearn:
        builtin_meta = parse_story_entry(url, first_html, recipe=None)
        if builtin_meta.parser_name != "universal":
            recipe = None

    meta = parse_story_entry(url, first_html, recipe=recipe)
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

    # Probe current page content quality to decide if AI should learn a Site Recipe
    probe_ch = parse_chapter_page(url, first_html, 1, recipe=recipe)
    probe_text_count = sum(1 for e in probe_ch.elements if e.type in ("text", "quote"))
    needs_ai_recipe = force_relearn or (
        meta.parser_name == "universal"
        and recipe is None
        and not meta.cached_chapters
        and (probe_text_count < 2 or (not meta.chapter_urls and not probe_ch.next_url and not probe_ch.prev_url))
    )

    if needs_ai_recipe and use_ai:
        _report("Domain mới / cấu trúc lạ — đang gọi Antigravity CLI (agy) học công thức trang...")
        learned = await agy_helper.learn_site_recipe(url, first_html, model=agy_model)
        if learned and isinstance(learned, dict):
            recipe = learned
            learned_recipe = learned
            ai_assisted = True
            meta = parse_story_entry(url, first_html, recipe=recipe)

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
        chapters = meta.cached_chapters
    else:
        queue_urls = list(meta.chapter_urls) if meta.chapter_urls else [meta.first_chapter_url]
        idx_in_queue = 0
        next_url: str | None = queue_urls[0]
        consecutive_errors = 0
        chapter_num = 1

        while next_url and chapter_num <= MAX_CHAPTERS_SAFETY:
            if cancel_event and cancel_event.is_set():
                raise asyncio.CancelledError("Người dùng đã dừng cào.")
            if next_url in visited_urls:
                break
            visited_urls.add(next_url)

            _report(f"Đang cào Chương {chapter_num}...")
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

            # AI chapter fallback if chapter body looks empty (never bypass explicit VIP/paywall locks)
            text_els = [e for e in parsed_ch.elements if e.type in ("text", "quote")]
            if parsed_ch.is_paywalled and not text_els:
                if chapter_num == 1:
                    raise StoryFetchError("Chương 1 đang bị khóa VIP/trả phí trên trang nguồn.")
                _report(
                    f"Chương {chapter_num} trở đi yêu cầu VIP/trả phí trên trang nguồn — dừng ở {len(chapters)} chương công khai."
                )
                break

            if not text_els and use_ai:
                _report(f"Chương {chapter_num} bị rỗng — gọi agy fallback bóc sạch...")
                ai_ch = await agy_helper.extract_chapter_fallback(next_url, ch_html, model=agy_model)
                if ai_ch and ai_ch.get("paragraphs"):
                    ai_assisted = True
                    recovered: list[ContentElement] = []
                    for img_u in ai_ch.get("image_urls") or []:
                        if isinstance(img_u, str) and img_u.startswith(("http://", "https://")):
                            recovered.append(ContentElement(type="image", url=img_u))
                    for para in ai_ch.get("paragraphs") or []:
                        if isinstance(para, str) and para.strip():
                            recovered.append(ContentElement(type="text", text=para.strip()))
                    parsed_ch.elements = recovered
                    if ai_ch.get("title"):
                        parsed_ch.title = str(ai_ch["title"]).strip()
                    if ai_ch.get("next_url") and not parsed_ch.next_url:
                        parsed_ch.next_url = str(ai_ch["next_url"]).strip()
                    text_els = [e for e in parsed_ch.elements if e.type in ("text", "quote")]

            if not text_els:
                if chapter_num == 1:
                    raise StoryFetchError("Không bóc được nội dung Chương 1 từ trang nguồn.")
                break

            # Single-page multi-part split (PART 1 / CHAPTER 2...)
            if chapter_num == 1 and meta.is_single_page:
                split_parts = split_single_page_parts(parsed_ch.elements, next_url, meta.title)
                if split_parts:
                    chapters.extend(split_parts)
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
        title_tr = await translate_batch_to_english(
            [meta.title], agy_helper=agy_helper, use_ai=use_ai, model=agy_model
        )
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
            translated = await translate_batch_to_english(
                batch, agy_helper=agy_helper, use_ai=use_ai, model=agy_model
            )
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
        "ai_assisted": ai_assisted,
        "learned_recipe": learned_recipe,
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

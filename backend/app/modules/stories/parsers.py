from dataclasses import dataclass, field
import re
from typing import Any
import unicodedata
from urllib.parse import urljoin, urlparse
from bs4 import BeautifulSoup, Tag

DEFAULT_CONTENT_SELECTORS = [
    "article.story-article",
    ".v5-prose",
    ".story-content",
    ".chapter-content",
    ".entry-content",
    ".post-content",
    ".article-content",
    ".reading-content",
    ".story-body",
    ".chapter-body",
    ".post-body",
    ".article-body",
    ".prose",
    "article",
    "main",
]

DEFAULT_REMOVE_SELECTORS = [
    "script",
    "style",
    "noscript",
    "iframe",
    "svg",
    "nav",
    "header",
    "footer",
    "aside",
    "form",
    "button",
    "[data-clone-skip]",
    "[data-may-you-like]",
    "[data-next-chapters]",
    "[data-related]",
    "[data-recommend]",
    "[data-share]",
    ".not-prose",
    ".ads",
    ".advertisement",
    ".ad-container",
    ".social-share",
    ".share-buttons",
    ".share-box",
    ".share-bar",
    ".post-share",
    ".related-posts",
    ".related-stories",
    ".related-articles",
    ".may-you-like",
    ".you-may-like",
    ".also-like",
    ".more-stories",
    ".recommended",
    ".recommended-posts",
    ".author-box",
    ".post-tags",
    ".tag-list",
    ".comments",
    "#comments",
    ".breadcrumb",
    ".breadcrumbs",
    ".chapter-nav",
    ".post-navigation",
    ".pagination",
]

JUNK_WIDGET_HEADINGS_RE = re.compile(
    r"^(?:"
    r"may\s+you\s+like|you\s+may\s+(?:also\s+)?like|you\s+might\s+(?:also\s+)?like|"
    r"related\s+(?:stories|posts|articles|chapters|reads|news)|"
    r"recommended(?:\s+for\s+you|\s+stories|\s+posts)?|"
    r"more\s+(?:stories|from\s+us|to\s+read|articles)|"
    r"popular\s+(?:stories|posts)|trending(?:\s+now|\s+stories)?|"
    r"also\s+read|read\s+also|read\s+next|don['’]t\s+miss|"
    r"share(?:\s+this(?:\s+(?:story|article|post))?)?|"
    r"next\s+chapters?|previous\s+chapter|next\s+chapter|table\s+of\s+contents|"
    r"leave\s+a\s+(?:reply|comment)|comments?|"
    r"advertisement|sponsored(?:\s+content)?"
    r")[\s:!.\-–—]*$",
    re.IGNORECASE,
)

CHAPTER_PREFIX_RE = re.compile(
    r"^\s*(?:chapter|chương|chap|part|episode|cap[ií]tulo)\s*(\d+)\b\s*(?:[:\-–—|]\s*)?(.*)$",
    re.IGNORECASE,
)

IMAGE_EXT_RE = re.compile(r"\.(?:jpe?g|png|webp|gif|avif|bmp)(?:\?|$)", re.IGNORECASE)

JUNK_IMAGE_PATTERNS = re.compile(
    r"(logo|avatar|icon|favicon|emoji|spinner|loader|pixel|badge|banner|ads?|share|gravatar)",
    re.IGNORECASE,
)

PART_MARKER_RE = re.compile(
    r"^\s*(?:CHAPTER|PART|CAP[IÍ]TULO|CHƯƠNG|EPISODE)\s+(\d+)\b[:\-\s]*(.*)$",
    re.IGNORECASE,
)

CHAPTER_NUM_IN_URL_RE = re.compile(
    r"(?:chapter|chap|part|ch)[-_/](?P<num>\d+)(?:/|$|\?)",
    re.IGNORECASE,
)

STORY_ID_CH_RE = re.compile(r"/story/(?P<sid>\d+)/(?P<num>\d+)(?:/|$|\?)", re.IGNORECASE)


@dataclass
class ContentElement:
    type: str  # "text" | "heading" | "quote" | "image"
    text: str | None = None
    url: str | None = None
    local_path: str | None = None
    alt: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": self.type,
            "text": self.text,
            "url": self.url,
            "local_path": self.local_path,
            "alt": self.alt,
        }


@dataclass
class ParsedChapter:
    chapter_number: int
    title: str
    source_url: str
    elements: list[ContentElement] = field(default_factory=list)
    featured_image_url: str | None = None
    next_url: str | None = None
    next_disabled: bool = False
    prev_url: str | None = None


@dataclass
class ParsedStoryMeta:
    title: str
    slug: str
    base_url: str
    first_chapter_url: str
    chapter_urls: list[str] = field(default_factory=list)
    total_chapters: int | None = None
    cover_image_url: str | None = None
    is_single_page: bool = False
    parser_name: str = "universal"
    cached_chapters: list[ParsedChapter] = field(default_factory=list)


def fix_mojibake(text: str) -> str:
    replacements = {
        "â€™": "’",
        "â€˜": "‘",
        "â€œ": "“",
        "â€\x9d": "”",
        "â€”": "—",
        "â€“": "–",
        "â€¦": "…",
        "Â ": " ",
    }
    out = text
    for bad, good in replacements.items():
        if bad in out:
            out = out.replace(bad, good)
    return out


def slugify(text: str, max_len: int = 80) -> str:
    normalized = unicodedata.normalize("NFKD", text or "")
    ascii_str = normalized.encode("ascii", "ignore").decode("ascii").lower()
    ascii_str = re.sub(r"[^a-z0-9]+", "-", ascii_str).strip("-")
    if not ascii_str:
        ascii_str = "story"
    return ascii_str[:max_len].strip("-") or "story"


def normalize_url(base_url: str, raw: str | None) -> str | None:
    if not raw:
        return None
    cleaned = raw.strip()
    if not cleaned or cleaned.startswith(("javascript:", "mailto:", "tel:", "#", "data:")):
        return None
    joined = urljoin(base_url, cleaned)
    parsed = urlparse(joined)
    if parsed.scheme not in ("http", "https"):
        return None
    return joined.split("#", 1)[0]


def _extract_img_url(img: Tag, base_url: str) -> str | None:
    for attr in ("data-src", "data-lazy-src", "data-original", "src"):
        val = img.get(attr)
        if isinstance(val, str) and val.strip():
            url = normalize_url(base_url, val)
            if url and not JUNK_IMAGE_PATTERNS.search(url):
                return url
    return None


def _extract_cover_image(soup: BeautifulSoup, base_url: str) -> str | None:
    for meta_prop in ("og:image", "twitter:image"):
        tag = soup.find("meta", attrs={"property": meta_prop}) or soup.find(
            "meta", attrs={"name": meta_prop}
        )
        if isinstance(tag, Tag):
            url = normalize_url(base_url, tag.get("content") if isinstance(tag.get("content"), str) else None)
            if url and not JUNK_IMAGE_PATTERNS.search(url):
                return url
    for img in soup.find_all("img"):
        url = _extract_img_url(img, base_url)
        if url:
            return url
    return None


def _extract_title_generic(soup: BeautifulSoup) -> str:
    og = soup.find("meta", attrs={"property": "og:title"})
    if isinstance(og, Tag) and isinstance(og.get("content"), str) and og["content"].strip():
        return _clean_title(og["content"])
    h1 = soup.find("h1")
    if isinstance(h1, Tag) and h1.get_text(strip=True):
        return _clean_title(h1.get_text(" ", strip=True))
    if soup.title and soup.title.string:
        return _clean_title(soup.title.string)
    return "Untitled Story"


def _clean_title(raw: str) -> str:
    t = re.sub(r"\s+", " ", (raw or "").strip())
    # Drop trailing "| SiteName" or " - SiteName"
    t = re.split(r"\s+\|\s+", t, maxsplit=1)[0].strip()
    return t or "Untitled Story"


def format_chapter_display_title(chapter_number: int, raw_title: str | None) -> str:
    """Return a clean chapter title without duplicating 'Chapter N' if already present."""
    cleaned = re.sub(r"\s+", " ", (raw_title or "").strip())
    if not cleaned:
        return f"Chapter {chapter_number}"
    if CHAPTER_PREFIX_RE.match(cleaned):
        return cleaned
    return f"Chapter {chapter_number} - {cleaned}"


def format_cms_chapter_marker(chapter_number: int, raw_title: str | None) -> str:
    """Return the CMS batch marker 'CHAPTER N - <subtitle>' without repeating Chapter N twice."""
    cleaned = re.sub(r"\s+", " ", (raw_title or "").strip())
    m = CHAPTER_PREFIX_RE.match(cleaned)
    if m:
        subtitle = m.group(2).strip()
        if subtitle:
            return f"CHAPTER {chapter_number} - {subtitle}"
        return f"CHAPTER {chapter_number} - Part {chapter_number}"
    if cleaned:
        return f"CHAPTER {chapter_number} - {cleaned}"
    return f"CHAPTER {chapter_number} - Part {chapter_number}"


def _is_article_link_anchor(a_tag: Tag, base_url: str) -> bool:
    href = a_tag.get("href")
    if not isinstance(href, str) or not href.strip():
        return False
    norm = normalize_url(base_url, href)
    if not norm or norm == base_url.split("#", 1)[0]:
        return False
    # Clicking an image to view the full image file is legitimate, not a related-story card
    if IMAGE_EXT_RE.search(norm):
        return False
    return True


def _strip_junk_widgets(container: Tag, base_url: str) -> None:
    total_text_len = max(len(container.get_text(" ", strip=True)), 1)

    # 1. Remove nested sections/divs that start with or contain a junk widget heading
    #    (e.g. "May you like", "Related Stories", "Share", "Recommended", "Comments")
    candidates = [
        tag for tag in container.find_all(["section", "aside", "div"], recursive=True)
        if isinstance(tag, Tag) and tag is not container
    ]
    for block in candidates:
        if block.parent is None:
            continue
        block_text = re.sub(r"\s+", " ", block.get_text(" ", strip=True))
        if not block_text:
            continue

        # Never strip a wrapper that holds nearly the entire chapter body
        if len(block_text) > total_text_len * 0.65 and block.name == "div":
            continue

        first_heading = block.find(["h2", "h3", "h4", "h5", "p", "span", "strong"])
        heading_text = (
            re.sub(r"\s+", " ", first_heading.get_text(" ", strip=True))
            if isinstance(first_heading, Tag)
            else ""
        )
        if heading_text and JUNK_WIDGET_HEADINGS_RE.match(heading_text):
            # Confirm the matched heading is near the start of this block
            if block_text.lower().startswith(heading_text.lower()):
                links = [a for a in block.find_all("a", href=True) if isinstance(a, Tag)]
                if block.name in ("section", "aside") or len(links) >= 1 or len(block_text) <= 220:
                    block.decompose()
                    continue

        # 2. Remove embedded link-card grids (multiple links to other stories with almost all text inside <a>)
        article_links = [
            a for a in block.find_all("a", href=True)
            if isinstance(a, Tag) and _is_article_link_anchor(a, base_url)
        ]
        if len(article_links) >= 2 and len(block_text) <= total_text_len * 0.55:
            link_text_len = sum(len(a.get_text(" ", strip=True)) for a in article_links)
            has_card_imgs = any(a.find("img") is not None for a in article_links)
            if link_text_len >= len(block_text) * 0.72 and (has_card_imgs or len(article_links) >= 3):
                block.decompose()


def extract_content_elements(
    soup: BeautifulSoup,
    base_url: str,
    *,
    container_selectors: list[str] | None = None,
    remove_selectors: list[str] | None = None,
) -> tuple[list[ContentElement], str | None]:
    work = BeautifulSoup(str(soup), "lxml")

    container: Tag | None = None
    for sel in (container_selectors or DEFAULT_CONTENT_SELECTORS):
        if not sel:
            continue
        try:
            found = work.select_one(sel)
        except Exception:
            found = None
        if found is not None:
            p_count = len(found.find_all("p"))
            text_len = len(found.get_text(" ", strip=True))
            if p_count >= 2 or text_len >= 180:
                container = found
                break

    if container is None:
        container = work.body or work

    for sel in list(DEFAULT_REMOVE_SELECTORS) + list(remove_selectors or []):
        if not sel:
            continue
        try:
            for junk in container.select(sel):
                if junk is not container:
                    junk.decompose()
        except Exception:
            continue

    _strip_junk_widgets(container, base_url)

    elements: list[ContentElement] = []
    seen_img_urls: set[str] = set()
    featured_image: str | None = None

    for node in container.find_all(["h2", "h3", "h4", "p", "blockquote", "img"], recursive=True):
        if not isinstance(node, Tag):
            continue
        # Avoid double-processing nested <p> inside <blockquote>
        if node.name == "p" and node.find_parent("blockquote") is not None:
            continue

        # Skip elements wrapped inside a card link pointing to another article/story
        parent_a = node.find_parent("a", href=True)
        if isinstance(parent_a, Tag) and _is_article_link_anchor(parent_a, base_url):
            continue

        if node.name == "img":
            url = _extract_img_url(node, base_url)
            if url and url not in seen_img_urls:
                seen_img_urls.add(url)
                if featured_image is None:
                    featured_image = url
                elements.append(
                    ContentElement(
                        type="image",
                        url=url,
                        alt=str(node.get("alt") or "").strip() or None,
                    )
                )
            continue

        text = re.sub(r"\s+", " ", node.get_text(" ", strip=True)).strip()
        if not text:
            continue
        if JUNK_WIDGET_HEADINGS_RE.match(text):
            continue
        if node.name in ("h2", "h3", "h4"):
            elements.append(ContentElement(type="heading", text=text))
        elif node.name == "blockquote":
            elements.append(ContentElement(type="quote", text=text))
        else:
            # Skip short boilerplate navigation text
            if len(text) <= 2 and not text.isalnum():
                continue
            elements.append(ContentElement(type="text", text=text))

    return elements, featured_image


def split_single_page_parts(
    elements: list[ContentElement], source_url: str, fallback_title: str
) -> list[ParsedChapter] | None:
    split_indices: list[tuple[int, int, str]] = []
    for idx, el in enumerate(elements):
        if el.type in ("heading", "text") and el.text:
            m = PART_MARKER_RE.match(el.text)
            if m and len(el.text) <= 120:
                num = int(m.group(1))
                sub = m.group(2).strip()
                ch_title = f"Chapter {num}: {sub}" if sub else f"Chapter {num}"
                split_indices.append((idx, num, ch_title))

    if len(split_indices) < 2:
        return None

    chapters: list[ParsedChapter] = []
    for i, (start_idx, num, ch_title) in enumerate(split_indices):
        end_idx = split_indices[i + 1][0] if i + 1 < len(split_indices) else len(elements)
        body = elements[start_idx + 1 : end_idx]
        if not any(e.type in ("text", "quote", "heading") for e in body):
            continue
        feat = next((e.url for e in body if e.type == "image" and e.url), None)
        chapters.append(
            ParsedChapter(
                chapter_number=num,
                title=ch_title or fallback_title,
                source_url=source_url,
                elements=body,
                featured_image_url=feat,
            )
        )
    return chapters if len(chapters) >= 2 else None


def _extract_story_path_prefix(url: str) -> str:
    """Return story path prefix before a trailing chapter/part/numeric segment, or empty string."""
    parsed = urlparse(url)
    path = parsed.path
    stripped = re.sub(r"/(?:chapter|chap|part)[-_]?\d+/?$", "", path, flags=re.IGNORECASE)
    if stripped != path:
        return stripped.rstrip("/")
    m_st = STORY_ID_CH_RE.search(path)
    if m_st:
        return path[: m_st.start("num")].rstrip("/")
    stripped_num = re.sub(r"/\d+/?$", "", path)
    if stripped_num != path:
        return stripped_num.rstrip("/")
    return ""


def _is_inside_related_widget(tag: Tag) -> bool:
    for parent in tag.parents:
        if not isinstance(parent, Tag):
            continue
        if (
            parent.has_attr("data-may-you-like")
            or parent.has_attr("data-related")
            or parent.has_attr("data-recommend")
            or parent.has_attr("data-clone-skip")
        ):
            return True
        cls = " ".join(parent.get("class") or []).lower()
        if any(
            kw in cls
            for kw in (
                "may-you-like",
                "you-may-like",
                "related-stories",
                "related-posts",
                "related-articles",
                "more-stories",
                "recommended",
            )
        ):
            return True
    return False


def _is_same_story_chapter_url(candidate_url: str, base_url: str, story_prefix: str) -> bool:
    p_base = urlparse(base_url)
    p_cand = urlparse(candidate_url)
    if p_cand.scheme != p_base.scheme or p_cand.netloc.lower() != p_base.netloc.lower():
        return False
    if not story_prefix:
        return True
    cand_path = p_cand.path.rstrip("/")
    # Must stay strictly under the same story prefix (and not jump to a different /blog/<other-story>)
    return cand_path.startswith(story_prefix + "/")


def _find_next_prev_links(
    soup: BeautifulSoup,
    base_url: str,
    *,
    next_selector: str | None = None,
    prev_selector: str | None = None,
    next_disabled_selector: str | None = None,
) -> tuple[str | None, bool, str | None]:
    next_url: str | None = None
    prev_url: str | None = None
    next_disabled = False
    story_prefix = _extract_story_path_prefix(base_url)

    if next_disabled_selector:
        try:
            if soup.select_one(next_disabled_selector) is not None:
                next_disabled = True
        except Exception:
            pass

    if next_selector:
        try:
            el = soup.select_one(next_selector)
            if isinstance(el, Tag):
                classes = " ".join(el.get("class") or []).lower()
                if el.has_attr("disabled") or el.get("aria-disabled") == "true" or "disabled" in classes:
                    next_disabled = True
                else:
                    next_url = normalize_url(base_url, el.get("href") if isinstance(el.get("href"), str) else None)
        except Exception:
            pass

    if prev_selector:
        try:
            el = soup.select_one(prev_selector)
            if isinstance(el, Tag):
                prev_url = normalize_url(base_url, el.get("href") if isinstance(el.get("href"), str) else None)
        except Exception:
            pass

    next_label_re = re.compile(
        r"^(?:next(?:\s+(?:chapter|part|page|episode))?|chương\s+(?:sau|tiếp(?:\s+theo)?)|"
        r"tiếp\s+theo|siguiente)(?:\s*[→»>›]+)?$"
        r"|\bnext\s+(?:chapter|part|page|episode)\b",
        re.IGNORECASE,
    )
    prev_label_re = re.compile(
        r"^(?:[←«<‹]+\s*)?(?:prev(?:ious)?(?:\s+(?:chapter|part|page|episode))?|"
        r"chương\s+trước|quay\s+lại|trước)$"
        r"|\bprev(?:ious)?\s+(?:chapter|part|page|episode)\b",
        re.IGNORECASE,
    )

    if next_url is None and not next_disabled:
        for a in soup.find_all("a"):
            if not isinstance(a, Tag) or _is_inside_related_widget(a):
                continue
            rel = " ".join(a.get("rel") or []).lower()
            label = re.sub(r"\s+", " ", a.get_text(" ", strip=True)).lower()
            classes = " ".join(a.get("class") or []).lower()
            is_next_match = (
                "next" in rel
                or "next-chapter" in classes
                or (len(label) <= 50 and bool(next_label_re.search(label)))
            )
            if is_next_match:
                if a.has_attr("disabled") or a.get("aria-disabled") == "true" or "disabled" in classes:
                    next_disabled = True
                    break
                cand = normalize_url(base_url, a.get("href") if isinstance(a.get("href"), str) else None)
                if cand and cand != base_url and _is_same_story_chapter_url(cand, base_url, story_prefix):
                    next_url = cand
                    break

    if prev_url is None:
        for a in soup.find_all("a"):
            if not isinstance(a, Tag) or _is_inside_related_widget(a):
                continue
            rel = " ".join(a.get("rel") or []).lower()
            label = re.sub(r"\s+", " ", a.get_text(" ", strip=True)).lower()
            classes = " ".join(a.get("class") or []).lower()
            is_prev_match = (
                "prev" in rel
                or "prev-chapter" in classes
                or (len(label) <= 50 and bool(prev_label_re.search(label)))
            )
            if is_prev_match:
                cand = normalize_url(base_url, a.get("href") if isinstance(a.get("href"), str) else None)
                if cand and cand != base_url and _is_same_story_chapter_url(cand, base_url, story_prefix):
                    prev_url = cand
                    break

    return next_url, next_disabled, prev_url


def _collect_chapter_links(
    soup: BeautifulSoup,
    current_url: str,
    *,
    link_selector: str | None = None,
) -> list[tuple[int, str]]:
    parsed_cur = urlparse(current_url)
    origin = f"{parsed_cur.scheme}://{parsed_cur.netloc}"

    # Determine story path prefix (strip trailing /chapter-N or /N)
    base_path = re.sub(r"/(?:chapter|chap|part)[-_]?\d+/?$", "", parsed_cur.path, flags=re.IGNORECASE)
    base_path = re.sub(r"/\d+/?$", "", base_path).rstrip("/")

    candidates: list[Tag] = []
    if link_selector:
        try:
            candidates = [a for a in soup.select(link_selector) if isinstance(a, Tag)]
        except Exception:
            candidates = []

    if not candidates:
        for toc_sel in (".chapter-list a", ".toc-list a", ".table-of-contents a", ".chapters a"):
            found = [a for a in soup.select(toc_sel) if isinstance(a, Tag)]
            if len(found) >= 2:
                candidates = found
                break

    if not candidates:
        candidates = [a for a in soup.find_all("a", href=True) if isinstance(a, Tag)]

    by_num: dict[int, str] = {}
    url_matched_nums: set[int] = set()
    for a in candidates:
        if not link_selector and _is_inside_related_widget(a):
            continue
        href = a.get("href")
        if not isinstance(href, str):
            continue
        full = normalize_url(current_url, href)
        if not full or not full.startswith(origin):
            continue
        p = urlparse(full)
        cand_path = p.path.rstrip("/")

        if base_path:
            # Never treat the bare story root link (e.g. breadcrumb whose title contains "Part 2") as a chapter!
            if cand_path == base_path:
                continue
            if not cand_path.startswith(base_path + "/"):
                continue

        # Search only the suffix after base_path so slugs like "/blog/part-2-the-maid-..." never false-match!
        rel_path = cand_path[len(base_path) :] if (base_path and cand_path.startswith(base_path)) else cand_path
        m_ch = CHAPTER_NUM_IN_URL_RE.search(rel_path)
        m_st = STORY_ID_CH_RE.search(p.path)
        num: int | None = None
        matched_from_url = False
        if m_ch:
            num = int(m_ch.group("num"))
            matched_from_url = True
        elif m_st:
            num = int(m_st.group("num"))
            matched_from_url = True
        else:
            label = a.get_text(" ", strip=True)
            m_lbl = re.search(r"(?:chapter|part|chương)\s*(\d+)", label, re.IGNORECASE)
            if m_lbl:
                num = int(m_lbl.group(1))

        if num is not None and num >= 1:
            if matched_from_url:
                if num not in url_matched_nums:
                    by_num[num] = full
                    url_matched_nums.add(num)
            elif num not in by_num:
                by_num[num] = full

    return sorted(by_num.items(), key=lambda x: x[0])


def _try_parse_dailyshort_nextpage(html: str, url: str) -> ParsedStoryMeta | None:
    if "{{nextpage}}" not in html:
        return None
    soup = BeautifulSoup(html, "lxml")
    title = _extract_title_generic(soup)
    cover = _extract_cover_image(soup, url)

    # Extract raw text/HTML chunk containing {{nextpage}} from body or RSC scripts
    body_html = str(soup.body or soup)
    if "{{nextpage}}" not in body_html:
        # Look inside Next.js RSC script payloads
        chunks = [s.string for s in soup.find_all("script") if s.string and "{{nextpage}}" in s.string]
        if not chunks:
            return None
        raw = chunks[0].replace('\\"', '"').replace("\\n", "\n")
    else:
        raw = body_html

    parts = [p.strip() for p in raw.split("{{nextpage}}") if p.strip()]
    if len(parts) < 2:
        return None

    cached: list[ParsedChapter] = []
    for idx, part_html in enumerate(parts, start=1):
        psoup = BeautifulSoup(part_html, "lxml")
        h = psoup.find(["h1", "h2", "h3"])
        ch_title = h.get_text(" ", strip=True) if isinstance(h, Tag) else f"Chapter {idx}"
        elements, feat = extract_content_elements(psoup, url, container_selectors=["body"])
        if not elements:
            continue
        cached.append(
            ParsedChapter(
                chapter_number=idx,
                title=ch_title,
                source_url=url,
                elements=elements,
                featured_image_url=feat,
            )
        )

    if not cached:
        return None

    return ParsedStoryMeta(
        title=title,
        slug=slugify(title),
        base_url=url,
        first_chapter_url=url,
        chapter_urls=[url],
        total_chapters=len(cached),
        cover_image_url=cover or cached[0].featured_image_url,
        is_single_page=False,
        parser_name="dailyshort",
        cached_chapters=cached,
    )


def select_builtin_parser_name(url: str) -> str:
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    path = parsed.path.lower()

    if (
        any(h in host for h in ("alltopicdaily", "buzzforfun", "quizfoto", "gamelexi"))
        or "/story-start/" in path
        or re.search(r"/story/\d+", path)
    ):
        return "reader"
    if "treeiq.biz" in host:
        return "treeiq"
    if "fast2tricks.com" in host:
        return "ahcms"
    if "dailyshort" in host:
        return "dailyshort"
    return "universal"


def parse_story_entry(
    url: str,
    html: str,
    *,
    recipe: dict[str, Any] | None = None,
) -> ParsedStoryMeta:
    cleaned_html = fix_mojibake(html)
    # Auto-detect DailyShort {{nextpage}} format on any site
    daily = _try_parse_dailyshort_nextpage(cleaned_html, url)
    if daily is not None:
        return daily

    soup = BeautifulSoup(cleaned_html, "lxml")
    parser_name = "ai_recipe" if recipe else select_builtin_parser_name(url)
    parsed_url = urlparse(url)
    origin = f"{parsed_url.scheme}://{parsed_url.netloc}"

    # 1. Story title
    title = ""
    if recipe and recipe.get("story_title_selector"):
        try:
            el = soup.select_one(recipe["story_title_selector"])
            if el:
                title = _clean_title(el.get_text(" ", strip=True))
        except Exception:
            pass

    if not title and parser_name == "treeiq":
        base_path = re.sub(r"/chapter-\d+/?$", "", parsed_url.path, flags=re.IGNORECASE).rstrip("/")
        for a in soup.select(".breadcrumb a, .breadcrumbs a, nav[aria-label*='breadcrumb' i] a"):
            href = normalize_url(url, a.get("href") if isinstance(a.get("href"), str) else None)
            if href and urlparse(href).path.rstrip("/") == base_path and a.get_text(strip=True):
                title = _clean_title(a.get_text(" ", strip=True))
                break

    if not title:
        title = _extract_title_generic(soup)
    # Strip trailing " - Chapter N" if title came from a chapter page
    title = re.sub(r"\s*[-:|]\s*(?:chapter|chương|part)\s*\d+.*$", "", title, flags=re.IGNORECASE).strip() or title

    cover = _extract_cover_image(soup, url)

    # 2. Discover chapter links & resolve Chapter 1
    link_sel = recipe.get("chapter_link_selector") if recipe else None
    found_links = _collect_chapter_links(soup, url, link_selector=link_sel)

    # Synthesize /chapter-1..N sequence if TreeIQ / AHCMS / recipe pattern detected
    base_url = re.sub(r"/(?:chapter|chap|part)[-_]?\d+/?$", "", url, flags=re.IGNORECASE).rstrip("/")
    chapter_urls: list[str] = []
    first_chapter_url = url

    if found_links:
        max_num = max(num for num, _ in found_links)
        link_map = dict(found_links)
        if parser_name in ("treeiq", "ahcms") and max_num >= 2:
            # Fill complete 1..max_num URLs even if pagination omitted middle numbers
            for n in range(1, max_num + 1):
                chapter_urls.append(link_map.get(n) or f"{base_url}/chapter-{n}")
        else:
            chapter_urls = [u for _, u in found_links]
        first_chapter_url = chapter_urls[0]
    elif recipe and recipe.get("first_chapter_url"):
        resolved_first = normalize_url(url, recipe["first_chapter_url"])
        if resolved_first:
            first_chapter_url = resolved_first
            chapter_urls = [resolved_first]
    elif CHAPTER_NUM_IN_URL_RE.search(parsed_url.path):
        # User pasted e.g. /chapter-4 without visible TOC -> step back to chapter-1
        m = CHAPTER_NUM_IN_URL_RE.search(parsed_url.path)
        if m and int(m.group("num")) > 1:
            first_path = (
                parsed_url.path[: m.start("num")] + "1" + parsed_url.path[m.end("num") :]
            )
            first_chapter_url = f"{origin}{first_path}"
            chapter_urls = [first_chapter_url]
    elif STORY_ID_CH_RE.search(parsed_url.path):
        m = STORY_ID_CH_RE.search(parsed_url.path)
        if m and int(m.group("num")) > 1:
            first_path = (
                parsed_url.path[: m.start("num")] + "1" + parsed_url.path[m.end("num") :]
            )
            first_chapter_url = f"{origin}{first_path}"
            chapter_urls = [first_chapter_url]

    # Check if there is a "Start Reading" button on a cover page
    if not chapter_urls:
        for a in soup.find_all("a", href=True):
            label = a.get_text(" ", strip=True).lower()
            if re.search(r"\b(start reading|read now|chapter 1|đọc từ đầu|bắt đầu đọc)\b", label):
                cand = normalize_url(url, a.get("href") if isinstance(a.get("href"), str) else None)
                if cand and cand.startswith(origin) and cand != url:
                    first_chapter_url = cand
                    chapter_urls = [cand]
                    break

    # Detect total chapters from "Chapter X of Y" or "N Parts" text
    total_chapters: int | None = len(chapter_urls) if len(chapter_urls) >= 2 else None
    page_text = soup.get_text(" ", strip=True)
    m_of = re.search(r"(?:chapter|page|part)\s+\d+\s*(?:of|/)\s*(\d+)", page_text, re.IGNORECASE)
    if m_of:
        detected = int(m_of.group(1))
        if detected >= 1:
            total_chapters = max(total_chapters or 0, detected)
            if parser_name in ("treeiq", "ahcms") and len(chapter_urls) < detected:
                chapter_urls = [f"{base_url}/chapter-{n}" for n in range(1, detected + 1)]
                first_chapter_url = chapter_urls[0]

    is_single_page = len(chapter_urls) == 0 and (total_chapters is None or total_chapters <= 1)

    return ParsedStoryMeta(
        title=title,
        slug=slugify(title),
        base_url=base_url,
        first_chapter_url=first_chapter_url,
        chapter_urls=chapter_urls,
        total_chapters=total_chapters,
        cover_image_url=cover,
        is_single_page=is_single_page,
        parser_name=parser_name,
    )


def parse_chapter_page(
    url: str,
    html: str,
    chapter_number: int,
    *,
    recipe: dict[str, Any] | None = None,
) -> ParsedChapter:
    cleaned_html = fix_mojibake(html)
    soup = BeautifulSoup(cleaned_html, "lxml")

    container_sels = (
        [recipe["content_container_selector"]] + DEFAULT_CONTENT_SELECTORS
        if recipe and recipe.get("content_container_selector")
        else DEFAULT_CONTENT_SELECTORS
    )
    remove_sels = list(recipe.get("remove_selectors") or []) if recipe else []

    elements, featured = extract_content_elements(
        soup, url, container_selectors=container_sels, remove_selectors=remove_sels
    )

    ch_title = ""
    if recipe and recipe.get("chapter_title_selector"):
        try:
            el = soup.select_one(recipe["chapter_title_selector"])
            if el:
                ch_title = el.get_text(" ", strip=True)
        except Exception:
            pass
    if not ch_title:
        h = soup.find(["h1", "h2"])
        ch_title = h.get_text(" ", strip=True) if isinstance(h, Tag) else f"Chapter {chapter_number}"
    ch_title = format_chapter_display_title(chapter_number, ch_title)

    # Drop leading heading element if it duplicates the chapter title
    if elements and elements[0].type == "heading" and elements[0].text:
        norm_first = re.sub(r"\W+", "", elements[0].text.lower())
        norm_title = re.sub(r"\W+", "", ch_title.lower())
        if norm_first and (norm_first == norm_title or norm_title.endswith(norm_first)):
            elements = elements[1:]

    next_url, next_disabled, prev_url = _find_next_prev_links(
        soup,
        url,
        next_selector=recipe.get("next_chapter_selector") if recipe else None,
        prev_selector=recipe.get("prev_chapter_selector") if recipe else None,
        next_disabled_selector=recipe.get("next_disabled_selector") if recipe else None,
    )

    return ParsedChapter(
        chapter_number=chapter_number,
        title=ch_title,
        source_url=url,
        elements=elements,
        featured_image_url=featured,
        next_url=next_url,
        next_disabled=next_disabled,
        prev_url=prev_url,
    )

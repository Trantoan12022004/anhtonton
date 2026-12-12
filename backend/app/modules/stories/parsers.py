from dataclasses import dataclass, field
import re
from typing import Any
import unicodedata
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse
from bs4 import BeautifulSoup, Tag

DEFAULT_CONTENT_SELECTORS = [
    "article.story-article",
    ".v5-prose",
    ".inkitt-reader__content",
    ".module-article-content__body",
    ".novelcontent",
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
    ".in-article-ad",
    ".social-share",
    ".share-buttons",
    ".share-box",
    ".share-bar",
    ".post-share",
    ".blog-share",
    ".related-posts",
    ".related-stories",
    ".related-articles",
    ".may-you-like",
    ".you-may-like",
    ".also-like",
    ".more-stories",
    ".recommended",
    ".recommended-posts",
    ".inkitt-reader__recommendations",
    ".inkitt-reader__chapter-navigation",
    ".chapter-picker",
    ".series-nav",
    ".series-chapter-modal",
    ".module-report-button",
    ".chsp-toc",
    ".chsp-pnnav",
    ".brpro-actions-bar",
    ".brpro-primary-action",
    ".ys-mgid-unit",
    ".readmore-fade-overlay",
    ".related-posts-section",
    ".author-box",
    ".post-tags",
    ".tag-list",
    ".comments",
    "#comments",
    ".comment-box",
    ".comments-section",
    ".breadcrumb",
    ".breadcrumbs",
    ".chapter-nav",
    ".post-navigation",
    ".pagination",
    ".page-links",
    ".post-page-numbers",
]

JUNK_WIDGET_HEADINGS_RE = re.compile(
    r"^(?:"
    r"may\s+you\s+like|you\s+may\s+(?:also\s+)?like|you\s+might\s+(?:also\s+)?like|"
    r"voc[eê]\s+pode\s+gostar|"
    r"related\s+(?:stories|posts|articles|chapters|reads|news)|"
    r"(?:further\s+)?recommend(?:ed|ations)(?:\s+for\s+you|\s+stories|\s+posts)?|"
    r"more\s+(?:stories|from\s+us|to\s+read|articles)|"
    r"popular\s+(?:stories|posts)|trending(?:\s+now|\s+stories)?|"
    r"also\s+read|read\s+also|read\s+next|don['’]t\s+miss|"
    r"share(?:\s+this(?:\s+(?:story|article|post))?)?|"
    r"next\s+chapters?|previous\s+chapter|next\s+chapter|table\s+of\s+contents|"
    r"leave\s+a\s+(?:reply|comment)|comments?|report(?:\s+this\s+article)?|"
    r"advertisement|publicidade|sponsored(?:\s+content)?|"
    r"carregando\s+conte[uú]do\.{0,3}|loading\s+content\.{0,3}"
    r")[\s:!.\-–—]*$",
    re.IGNORECASE,
)

TRACKING_QUERY_PARAMS = {
    "fbclid",
    "gclid",
    "dclid",
    "msclkid",
    "igshid",
    "mibextid",
    "fb_action_ids",
    "fb_action_types",
    "fb_source",
    "_ga",
    "_gl",
    "mc_cid",
    "mc_eid",
}

KNOWN_TOC_SELECTORS = (
    ".chsp-toc a",
    ".series-nav__dropdown-list a",
    ".chapter-picker__sheet-list a",
    ".inkitt-reader details ol a",
    "#chapterlist a",
    "ul.chaps-list a",
    ".chapter-list a",
    ".toc-list a",
    ".table-of-contents a",
    ".chapters a",
)

BLOCK_DESCENDANT_TAGS = frozenset(
    {
        "div",
        "p",
        "section",
        "article",
        "ul",
        "ol",
        "table",
        "blockquote",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "nav",
        "header",
        "footer",
        "aside",
        "form",
    }
)

CHAPTER_PREFIX_RE = re.compile(
    r"^\s*(?:chapter|chương|chap|part|episode|cap[ií]tulo)\s*(\d+)\b\s*(?:[:\-–—|]\s*)?(.*)$",
    re.IGNORECASE,
)

IMAGE_EXT_RE = re.compile(r"\.(?:jpe?g|png|webp|gif|avif|bmp)(?:\?|$)", re.IGNORECASE)

JUNK_IMAGE_PATTERNS = re.compile(
    r"(?:^|[^a-z])(?:logo|avatar|icon|favicon|emoji|spinner|loader|pixel|badge|banner|ads?|advert|share|gravatar)(?:[^a-z]|$)",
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

CHAPTER_NUM_IN_SLUG_RE = re.compile(
    r"(?:^|/)(?:chapter|chap|part)[-_/](?P<num>\d+)(?:[-_/]|$|\?)",
    re.IGNORECASE,
)

STORY_ID_CH_RE = re.compile(r"/story/(?P<sid>\d+)/(?P<num>\d+)(?:/|$|\?)", re.IGNORECASE)

BRPRO_BOOK_LINK_RE = re.compile(r"^/book/(\d+)/?$", re.IGNORECASE)
BRPRO_CHAPTER_LINK_RE = re.compile(r"/book/chapter/(\d+)/?$", re.IGNORECASE)
YIELDSTUDIO_POST_CH_RE = re.compile(r"^/(?P<pid>\d+)-(?:chapter|part)[-_](?P<num>\d+)\b", re.IGNORECASE)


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
    is_paywalled: bool = False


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
    toc_url: str | None = None
    canonical_url: str | None = None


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


def clean_entry_url(url: str) -> str:
    """Strip URL fragment and ad/social tracking query parameters (fbclid, utm_*, etc.)."""
    parsed = urlparse((url or "").strip())
    if parsed.scheme not in ("http", "https"):
        return url
    filtered_q = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=True)
        if k.lower() not in TRACKING_QUERY_PARAMS and not k.lower().startswith("utm_")
    ]
    return urlunparse(
        (
            parsed.scheme,
            parsed.netloc,
            parsed.path,
            parsed.params,
            urlencode(filtered_q),
            "",
        )
    )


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
    return clean_entry_url(joined)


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

    # 0. Remove embedded recommendation story blocks (e.g. Feji/Inkitt .recommended-thumbnail appended after THE END.)
    for thumb in list(container.select(".recommended-thumbnail")):
        if not isinstance(thumb, Tag) or thumb.parent is None:
            continue
        wrapper: Tag | None = None
        cur: Tag | None = thumb
        while cur is not None and cur is not container:
            parent = cur.parent if isinstance(cur.parent, Tag) else None
            if parent is container:
                wrapper = cur
                break
            if cur.name in ("section", "aside", "article"):
                wrapper = cur
                break
            if cur.name == "div" and (
                cur.find(["h1", "h2", "h3"]) is not None
                or "border-top" in str(cur.get("style") or "").lower()
            ):
                wrapper = cur
            cur = parent
        if wrapper is not None and wrapper is not container and wrapper.parent is not None:
            wrapper_len = len(re.sub(r"\s+", " ", wrapper.get_text(" ", strip=True)))
            if wrapper_len < total_text_len * 0.75:
                wrapper.decompose()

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


def _has_block_descendant(tag: Tag) -> bool:
    return tag.find(BLOCK_DESCENDANT_TAGS) is not None


def _is_brpro_paywalled_chapter(soup: BeautifulSoup) -> bool:
    nc = soup.select_one(".novelcontent")
    if not isinstance(nc, Tag):
        return False
    p_count = len(nc.find_all("p"))
    txt = re.sub(r"\s+", " ", nc.get_text(" ", strip=True))
    if p_count == 0 and (len(txt) < 80 or bool(re.search(r"carregando\s+conte[uú]do|loading\s+content", txt, re.I))):
        return True
    return False


def _collect_elements_from_container(
    container: Tag,
    base_url: str,
    *,
    include_leaf_divs: bool = False,
) -> tuple[list[ContentElement], str | None]:
    elements: list[ContentElement] = []
    seen_img_urls: set[str] = set()
    featured_image: str | None = None
    tag_names = ["h2", "h3", "h4", "p", "blockquote", "img"] + (["div"] if include_leaf_divs else [])

    for node in container.find_all(tag_names, recursive=True):
        if not isinstance(node, Tag):
            continue
        # Avoid double-processing nested <p> inside <blockquote>
        if node.name == "p" and node.find_parent("blockquote") is not None:
            continue
        if node.name == "div":
            if _has_block_descendant(node):
                continue
            if node.find_parent("blockquote") is not None:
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


def extract_content_elements(
    soup: BeautifulSoup,
    base_url: str,
    *,
    container_selectors: list[str] | None = None,
    remove_selectors: list[str] | None = None,
) -> tuple[list[ContentElement], str | None]:
    work = BeautifulSoup(str(soup), "lxml")

    if _is_brpro_paywalled_chapter(work):
        return [], None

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

    elements, featured_image = _collect_elements_from_container(
        container, base_url, include_leaf_divs=False
    )

    # Support blog themes (e.g. Feji/Idolsgift) that wrap every paragraph in <div> instead of <p>
    text_els = [e for e in elements if e.type in ("text", "quote")]
    extracted_chars = sum(len(e.text or "") for e in text_els)
    container_text_len = len(re.sub(r"\s+", " ", container.get_text(" ", strip=True)))
    if container_text_len >= 180 and (len(text_els) < 3 or extracted_chars < container_text_len * 0.30):
        div_elements, div_featured = _collect_elements_from_container(
            container, base_url, include_leaf_divs=True
        )
        div_text_chars = sum(len(e.text or "") for e in div_elements if e.type in ("text", "quote"))
        if div_text_chars > extracted_chars:
            elements = div_elements
            featured_image = div_featured or featured_image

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

    if not split_indices:
        return None

    first_marker_idx, first_marker_num, _ = split_indices[0]
    leading = elements[:first_marker_idx] if first_marker_idx > 0 else []
    leading_text_els = [e for e in leading if e.type in ("text", "quote") and e.text]
    leading_words = sum(len((e.text or "").split()) for e in leading_text_els)
    has_meaningful_leading = len(leading_text_els) >= 2 or leading_words >= 30

    if len(split_indices) == 1 and not (first_marker_num >= 2 and has_meaningful_leading):
        return None

    chapters: list[ParsedChapter] = []
    if has_meaningful_leading and (first_marker_num >= 2 or len(split_indices) >= 2):
        ch1_title = fallback_title or "Chapter 1"
        ch1_body = leading
        if leading and leading[0].type == "heading" and leading[0].text and len(leading) > 1:
            ch1_title = leading[0].text
            ch1_body = leading[1:]
        feat1 = next((e.url for e in ch1_body if e.type == "image" and e.url), None)
        chapters.append(
            ParsedChapter(
                chapter_number=1,
                title=format_chapter_display_title(1, ch1_title),
                source_url=source_url,
                elements=ch1_body,
                featured_image_url=feat1,
            )
        )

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
                "recommendation",
                "blog-share",
                "nlist",
                "widget_recent_entries",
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
    clean_base = clean_entry_url(base_url)
    next_url: str | None = None
    prev_url: str | None = None
    next_disabled = False
    story_prefix = _extract_story_path_prefix(clean_base)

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
                    next_url = normalize_url(clean_base, el.get("href") if isinstance(el.get("href"), str) else None)
        except Exception:
            pass

    if prev_selector:
        try:
            el = soup.select_one(prev_selector)
            if isinstance(el, Tag):
                prev_url = normalize_url(clean_base, el.get("href") if isinstance(el.get("href"), str) else None)
        except Exception:
            pass

    next_label_re = re.compile(
        r"^(?:next(?:\s+(?:chapter|part|page|episode))?|continue\s+reading|chương\s+(?:sau|tiếp(?:\s+theo)?)|"
        r"tiếp\s+theo|siguiente|pr[oó]ximo(?:\s+cap[ií]tulo)?)(?:\s*[→»>›]+)?$"
        r"|\bnext\s+(?:chapter|part|page|episode)\b"
        r"|\bcontinue\s+reading\b"
        r"|\bpr[oó]ximo\s+cap[ií]tulo\b",
        re.IGNORECASE,
    )
    prev_label_re = re.compile(
        r"^(?:[←«<‹]+\s*)?(?:prev(?:ious)?(?:\s+(?:chapter|part|page|episode))?|"
        r"chương\s+trước|quay\s+lại|trước|anterior|cap[ií]tulo\s+anterior)$"
        r"|\bprev(?:ious)?\s+(?:chapter|part|page|episode)\b",
        re.IGNORECASE,
    )

    explicit_next_classes = (
        "next-chapter",
        "chsp-pnnav__card--next",
        "series-nav__btn--next",
        "inkitt-reader__chapter-link--next",
    )
    explicit_prev_classes = (
        "prev-chapter",
        "chsp-pnnav__card--prev",
        "series-nav__btn--prev",
        "inkitt-reader__chapter-link--prev",
    )

    if next_url is None and not next_disabled:
        cur_path_clean = urlparse(clean_base).path.rstrip("/")
        for a in soup.find_all("a"):
            if not isinstance(a, Tag) or _is_inside_related_widget(a):
                continue
            rel = " ".join(a.get("rel") or []).lower()
            label = re.sub(r"\s+", " ", a.get_text(" ", strip=True)).lower()
            classes = " ".join(a.get("class") or []).lower()
            has_explicit_cls = any(c in classes for c in explicit_next_classes)
            is_continue_reading = "continue reading" in label and len(label) <= 40
            is_next_match = (
                "next" in rel
                or has_explicit_cls
                or (len(label) <= 50 and bool(next_label_re.search(label)))
                or (len(label) <= 120 and bool(re.match(r"^(?:next\s+(?:chapter|part)|pr[oó]ximo\s+cap[ií]tulo)\b", label)))
            )
            if is_next_match:
                if a.has_attr("disabled") or a.get("aria-disabled") == "true" or "disabled" in classes:
                    next_disabled = True
                    break
                cand = normalize_url(clean_base, a.get("href") if isinstance(a.get("href"), str) else None)
                if not cand or cand == clean_base:
                    continue
                if is_continue_reading and not story_prefix:
                    # Only follow "Continue Reading" on page 1 if it points directly to a subpage under this exact post
                    cand_p = urlparse(cand).path.rstrip("/")
                    if not (cur_path_clean and cand_p.startswith(cur_path_clean + "/")):
                        continue
                if has_explicit_cls or _is_same_story_chapter_url(cand, clean_base, story_prefix):
                    next_url = cand
                    break

    if prev_url is None:
        for a in soup.find_all("a"):
            if not isinstance(a, Tag) or _is_inside_related_widget(a):
                continue
            rel = " ".join(a.get("rel") or []).lower()
            label = re.sub(r"\s+", " ", a.get_text(" ", strip=True)).lower()
            classes = " ".join(a.get("class") or []).lower()
            has_explicit_cls = any(c in classes for c in explicit_prev_classes)
            is_prev_match = (
                "prev" in rel
                or has_explicit_cls
                or (len(label) <= 50 and bool(prev_label_re.search(label)))
                or (len(label) <= 120 and bool(re.match(r"^(?:[←«<‹]+\s*)?(?:prev(?:ious)?\s+(?:chapter|part)|cap[ií]tulo\s+anterior)\b", label)))
            )
            if is_prev_match:
                cand = normalize_url(clean_base, a.get("href") if isinstance(a.get("href"), str) else None)
                if cand and cand != clean_base and (has_explicit_cls or _is_same_story_chapter_url(cand, clean_base, story_prefix)):
                    prev_url = cand
                    break

    return next_url, next_disabled, prev_url


def _collect_chapter_links(
    soup: BeautifulSoup,
    current_url: str,
    *,
    link_selector: str | None = None,
) -> list[tuple[int, str]]:
    clean_cur = clean_entry_url(current_url)
    parsed_cur = urlparse(clean_cur)
    origin = f"{parsed_cur.scheme}://{parsed_cur.netloc}"

    # Determine story path prefix (strip trailing /chapter-N or /N)
    base_path = re.sub(r"/(?:chapter|chap|part)[-_]?\d+/?$", "", parsed_cur.path, flags=re.IGNORECASE)
    base_path = re.sub(r"/\d+/?$", "", base_path).rstrip("/")

    # WordPress multi-page post pagination (<!--nextpage-->: a.post-page-numbers / .page-links a)
    wp_page_links: dict[int, str] = {}
    if not link_selector and base_path:
        for a in soup.select("a.post-page-numbers, .page-links a"):
            if not isinstance(a, Tag) or _is_inside_related_widget(a):
                continue
            href = a.get("href")
            if not isinstance(href, str):
                continue
            full = normalize_url(clean_cur, href)
            if not full or not full.startswith(origin):
                continue
            cand_path = urlparse(full).path.rstrip("/")
            if cand_path == base_path:
                wp_page_links[1] = full
                continue
            if cand_path.startswith(base_path + "/"):
                tail = cand_path[len(base_path) + 1 :]
                if tail.isdigit():
                    pnum = int(tail)
                    if 1 <= pnum <= 250:
                        wp_page_links.setdefault(pnum, full)
        if wp_page_links and max(wp_page_links.keys()) >= 2:
            if 1 not in wp_page_links:
                page1_url = f"{origin}{base_path}/" if parsed_cur.path.endswith("/") else f"{origin}{base_path}"
                wp_page_links[1] = page1_url
            return sorted(wp_page_links.items(), key=lambda x: x[0])

    candidates: list[Tag] = []
    from_toc_container = False
    if link_selector:
        try:
            candidates = [a for a in soup.select(link_selector) if isinstance(a, Tag)]
            if candidates:
                from_toc_container = True
        except Exception:
            candidates = []

    if not candidates:
        for toc_sel in KNOWN_TOC_SELECTORS:
            found = [a for a in soup.select(toc_sel) if isinstance(a, Tag)]
            if len(found) >= 2:
                candidates = found
                from_toc_container = True
                break

    if not candidates:
        candidates = [a for a in soup.find_all("a", href=True) if isinstance(a, Tag)]

    by_num: dict[int, str] = {}
    url_matched_nums: set[int] = set()
    seen_toc_urls: set[str] = set()
    toc_seq = 0
    for a in candidates:
        if not from_toc_container and _is_inside_related_widget(a):
            continue
        href = a.get("href")
        if not isinstance(href, str):
            continue
        full = normalize_url(clean_cur, href)
        if not full or not full.startswith(origin):
            continue
        p = urlparse(full)
        cand_path = p.path.rstrip("/")

        if not from_toc_container and base_path:
            # Never treat the bare story root link (e.g. breadcrumb whose title contains "Part 2") as a chapter!
            if cand_path == base_path:
                continue
            if not cand_path.startswith(base_path + "/"):
                continue

        # Search only the suffix after base_path when not in an explicit TOC container
        rel_path = (
            cand_path[len(base_path) :]
            if (not from_toc_container and base_path and cand_path.startswith(base_path))
            else cand_path
        )
        m_ch = CHAPTER_NUM_IN_SLUG_RE.search(rel_path) if from_toc_container else CHAPTER_NUM_IN_URL_RE.search(rel_path)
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
            label = re.sub(r"\s+", " ", a.get_text(" ", strip=True))
            m_lbl = re.search(r"(?:chapter|part|chương|cap[ií]tulo)\s*(\d+)", label, re.IGNORECASE)
            if m_lbl:
                num = int(m_lbl.group(1))
            elif from_toc_container:
                m_lead = re.match(r"^\s*0?(\d+)(?:\s*[.|:\-–—]|\s+)", label)
                if m_lead:
                    num = int(m_lead.group(1))
                elif full not in seen_toc_urls:
                    toc_seq += 1
                    num = toc_seq

        if num is not None and num >= 1:
            seen_toc_urls.add(full)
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


def select_builtin_parser_name(url: str, soup: BeautifulSoup | None = None) -> str:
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
    if "hadu.io.vn" in host:
        return "wp_chsp"
    if "energy-myhealth.com" in host:
        return "brpro"
    if "zaply.live" in host:
        return "yieldstudio"
    if "idolsgift.com" in host:
        return "feji_series"
    if "feji.io" in host:
        if soup is not None and soup.select_one(".series-nav__dropdown-list"):
            return "feji_series"
        return "feji_inkitt"

    # Structural auto-detection for sister domains running the same CMS templates
    if soup is not None:
        if soup.select_one(".inkitt-reader__content, .chapter-picker__sheet-list"):
            return "feji_inkitt"
        if soup.select_one(".series-nav__dropdown-list") or (
            soup.select_one(".module-article-content__body") and soup.select_one(".series-nav")
        ):
            return "feji_series"
        if soup.select_one(".chsp-toc, .chsp-pnnav"):
            return "wp_chsp"
        if soup.select_one(".novelcontent, .novelread, #chapterlist.chaps-list"):
            return "brpro"
        if soup.select_one("#readmorePxContent, .post-content-readmore-px, .ys-mgid-unit") or soup.select_one(
            'a[href*="yieldstudio.com"]'
        ):
            return "yieldstudio"

    return "universal"


def extract_yieldstudio_sitemap_chapters(sitemap_xml: str, current_url: str) -> list[tuple[int, str]]:
    """Extract all chapter URLs belonging to the same Yield Studio (zaply.live) story cluster from /sitemap.xml.

    Yield Studio publishes every chapter as a standalone post `/<post_id>-chapter-<N>-<title>` with no
    inter-chapter links in the article HTML. All chapters of a story share a contiguous post-ID batch
    with unique chapter numbers (1..N).
    """
    clean_cur = clean_entry_url(current_url)
    parsed_cur = urlparse(clean_cur)
    origin = f"{parsed_cur.scheme}://{parsed_cur.netloc}"
    m_cur = YIELDSTUDIO_POST_CH_RE.match(parsed_cur.path)
    if not m_cur:
        return []
    cur_pid = int(m_cur.group("pid"))
    cur_ch = int(m_cur.group("num"))

    blocks = re.findall(
        r"<url>\s*<loc>([^<]+)</loc>(?:\s*<lastmod>([^<]+)</lastmod>)?",
        sitemap_xml,
        re.IGNORECASE,
    )
    entries: list[tuple[int, int, str]] = []
    seen_pids: set[int] = set()
    for loc, _lm in blocks:
        norm = normalize_url(origin, loc.strip())
        if not norm or not norm.startswith(origin):
            continue
        m = YIELDSTUDIO_POST_CH_RE.match(urlparse(norm).path)
        if not m:
            continue
        pid = int(m.group("pid"))
        ch_num = int(m.group("num"))
        if pid in seen_pids or ch_num < 1:
            continue
        seen_pids.add(pid)
        entries.append((pid, ch_num, norm))

    if not entries:
        return []
    entries.sort(key=lambda x: x[0])

    idx = next((i for i, e in enumerate(entries) if e[0] == cur_pid), None)
    if idx is None:
        return []

    cluster: list[tuple[int, int, str]] = [entries[idx]]
    seen_chs: set[int] = {cur_ch}

    # Walk forward FIRST (when user pastes Chapter 1, this fills 1..N so backward walk immediately stops at prior story!)
    last_pid = cur_pid
    for j in range(idx + 1, len(entries)):
        c_pid, c_ch, _c_url = entries[j]
        if c_pid - last_pid > 15 or c_ch in seen_chs:
            break
        cluster.append(entries[j])
        seen_chs.add(c_ch)
        last_pid = c_pid

    # Walk backward to catch chapters with lower PIDs (e.g. if user pasted Chapter 5 or Chapter 10)
    first_pid = cur_pid
    for j in range(idx - 1, -1, -1):
        c_pid, c_ch, _c_url = entries[j]
        if first_pid - c_pid > 15 or c_ch in seen_chs:
            break
        cluster.append(entries[j])
        seen_chs.add(c_ch)
        first_pid = c_pid

    return sorted([(c[1], c[2]) for c in cluster], key=lambda x: x[0])


def extract_page_story_title_signature(html: str) -> str:
    """Return normalized og:title (minus site suffix) for cross-chapter story verification."""
    soup = BeautifulSoup(fix_mojibake(html), "lxml")
    og = soup.find("meta", attrs={"property": "og:title"})
    if isinstance(og, Tag) and isinstance(og.get("content"), str) and og["content"].strip():
        return _strip_site_suffix(og["content"], soup)
    return ""


def titles_belong_to_same_story(title_a: str, title_b: str) -> bool:
    """Check whether two story title strings refer to the same story (robust to punctuation/truncation)."""
    a = re.sub(r"[^a-z0-9]+", " ", (title_a or "").lower()).strip()
    b = re.sub(r"[^a-z0-9]+", " ", (title_b or "").lower()).strip()
    if not a or not b:
        return True
    if a == b or a.startswith(b[:60]) or b.startswith(a[:60]):
        return True
    wa = set(a.split())
    wb = set(b.split())
    if not wa or not wb:
        return True
    overlap = len(wa & wb) / min(len(wa), len(wb))
    return overlap >= 0.65


def _strip_leading_chapter_prefix(title: str) -> str:
    cleaned = re.sub(
        r"^\s*(?:chapter|chương|cap[ií]tulo)\s*\d+\s*[:\-–—|]\s*(?:part\s*\d+\s*[:\-–—|]\s*)?",
        "",
        title or "",
        flags=re.IGNORECASE,
    ).strip()
    return cleaned if len(cleaned) >= 4 else title


def _strip_site_suffix(title: str, soup: BeautifulSoup) -> str:
    t = _clean_title(title)
    site_meta = soup.find("meta", attrs={"property": "og:site_name"})
    if isinstance(site_meta, Tag) and isinstance(site_meta.get("content"), str):
        site_name = site_meta["content"].strip()
        if site_name:
            t = re.sub(rf"\s*[-–—|]\s*{re.escape(site_name)}\s*$", "", t, flags=re.IGNORECASE).strip() or t
    # Also drop trailing "- Domain.tld" suffix (e.g. "- Magfeeds.net") when meaningful title remains
    stripped_dom = re.sub(
        r"\s*[-–—|]\s*[a-z0-9][a-z0-9.-]*\.(?:com|net|org|io|biz|live|site|info|co|vn|us|uk)\s*$",
        "",
        t,
        flags=re.IGNORECASE,
    ).strip()
    if stripped_dom and len(stripped_dom) >= 8:
        t = stripped_dom
    return t


def _extract_brpro_book_url(soup: BeautifulSoup, current_url: str) -> str | None:
    parsed_cur = urlparse(current_url)
    origin = f"{parsed_cur.scheme}://{parsed_cur.netloc}"
    # If already on /book/<id>, no redirect needed
    if BRPRO_BOOK_LINK_RE.match(parsed_cur.path):
        return None
    for a in soup.find_all("a", href=True):
        if not isinstance(a, Tag) or _is_inside_related_widget(a):
            continue
        href = a.get("href")
        if not isinstance(href, str):
            continue
        full = normalize_url(current_url, href)
        if not full or not full.startswith(origin):
            continue
        if BRPRO_BOOK_LINK_RE.match(urlparse(full).path):
            return full
    return None


def _extract_canonical_chapter_url(soup: BeautifulSoup, current_url: str) -> str | None:
    parsed_cur = urlparse(current_url)
    for attr_name, attr_val in (("property", "og:url"), ("name", "twitter:url")):
        tag = soup.find("meta", attrs={attr_name: attr_val})
        if isinstance(tag, Tag) and isinstance(tag.get("content"), str):
            cand = normalize_url(current_url, tag["content"])
            if cand:
                p_cand = urlparse(cand)
                if p_cand.netloc.lower() == parsed_cur.netloc.lower():
                    # Align scheme with entry URL (e.g. og:url http:// -> https://)
                    return urlunparse(
                        (parsed_cur.scheme, p_cand.netloc, p_cand.path, p_cand.params, p_cand.query, "")
                    )
    return None


def _extract_brpro_chapter_title(soup: BeautifulSoup, chapter_number: int) -> str:
    # 1. Breadcrumb span right after the /book/<id> link (e.g. "Capítulo 1 — A Carta Que Destruiu o Mafioso")
    for a in soup.find_all("a", href=True):
        if not isinstance(a, Tag) or _is_inside_related_widget(a):
            continue
        href = a.get("href")
        if isinstance(href, str) and BRPRO_BOOK_LINK_RE.match(urlparse(href).path):
            parent_span = a.parent
            if isinstance(parent_span, Tag) and parent_span.parent is not None:
                spans = [s.get_text(" ", strip=True) for s in parent_span.parent.find_all("span", recursive=False)]
                for sp in reversed(spans):
                    if re.search(r"\b(?:cap[ií]tulo|chapter|chương)\s*\d+", sp, re.IGNORECASE):
                        return sp

    # 2. <title>: "<Book Title> - Capítulo 1 — ..."
    if soup.title and soup.title.string:
        raw_t = re.sub(r"\s+", " ", soup.title.string).strip()
        m_cap = re.search(r"((?:cap[ií]tulo|chapter)\s*\d+.*)$", raw_t, re.IGNORECASE)
        if m_cap:
            return m_cap.group(1).strip()

    # 3. .novelread h2 stripping leading quoted book title
    h2 = soup.select_one(".novelread h2")
    if isinstance(h2, Tag):
        raw_h2 = re.sub(r"\s+", " ", h2.get_text(" ", strip=True))
        m_cap = re.search(r"((?:cap[ií]tulo|chapter)\s*\d+.*)$", raw_h2, re.IGNORECASE)
        if m_cap:
            return m_cap.group(1).strip()
        if raw_h2:
            return raw_h2

    return f"Chapter {chapter_number}"


def parse_story_entry(
    url: str,
    html: str,
    *,
    recipe: dict[str, Any] | None = None,
) -> ParsedStoryMeta:
    clean_url = clean_entry_url(url)
    cleaned_html = fix_mojibake(html)
    # Auto-detect DailyShort {{nextpage}} format on any site
    daily = _try_parse_dailyshort_nextpage(cleaned_html, clean_url)
    if daily is not None:
        return daily

    soup = BeautifulSoup(cleaned_html, "lxml")
    parser_name = "ai_recipe" if recipe else select_builtin_parser_name(clean_url, soup)
    parsed_url = urlparse(clean_url)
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
            href = normalize_url(clean_url, a.get("href") if isinstance(a.get("href"), str) else None)
            if href and urlparse(href).path.rstrip("/") == base_path and a.get_text(strip=True):
                title = _clean_title(a.get_text(" ", strip=True))
                break

    if not title and parser_name in ("feji_inkitt", "feji_series"):
        h1 = soup.select_one("h1.module-article-header__title, .inkitt-reader h1, h1")
        if isinstance(h1, Tag) and h1.get_text(strip=True):
            title = _strip_site_suffix(h1.get_text(" ", strip=True), soup)

    if not title and parser_name == "wp_chsp":
        h1 = soup.select_one("h1.entry-title, h1")
        if isinstance(h1, Tag) and h1.get_text(strip=True):
            title = _strip_leading_chapter_prefix(_strip_site_suffix(h1.get_text(" ", strip=True), soup))

    if not title and parser_name == "yieldstudio":
        og = soup.find("meta", attrs={"property": "og:title"})
        if isinstance(og, Tag) and isinstance(og.get("content"), str) and og["content"].strip():
            title = _strip_site_suffix(og["content"], soup)

    if not title and parser_name == "brpro":
        if BRPRO_BOOK_LINK_RE.match(parsed_url.path):
            h1 = soup.find("h1")
            if isinstance(h1, Tag) and h1.get_text(strip=True):
                title = _clean_title(h1.get_text(" ", strip=True))
        if not title:
            og = soup.find("meta", attrs={"property": "og:title"})
            if isinstance(og, Tag) and isinstance(og.get("content"), str) and og["content"].strip():
                title = _clean_title(og["content"])
        if not title:
            for a in soup.find_all("a", href=True):
                if isinstance(a, Tag) and not _is_inside_related_widget(a):
                    if BRPRO_BOOK_LINK_RE.match(urlparse(a["href"]).path) and len(a.get_text(strip=True)) >= 8:
                        title = _clean_title(a.get_text(" ", strip=True))
                        break

    if not title:
        raw_generic = _strip_site_suffix(_extract_title_generic(soup), soup)
        h1 = soup.find("h1")
        h1_text = _strip_site_suffix(h1.get_text(" ", strip=True), soup) if isinstance(h1, Tag) and h1.get_text(strip=True) else ""
        # If og:title is just "Chapter 1: ..." while <h1> holds the actual story title, prefer <h1>
        if h1_text and len(h1_text) >= 8 and CHAPTER_PREFIX_RE.match(raw_generic) and not CHAPTER_PREFIX_RE.match(h1_text):
            title = h1_text
        else:
            title = raw_generic

    # Strip trailing " - Chapter N" / " - Capítulo N" only if meaningful story title remains
    stripped_trailing = re.sub(
        r"\s*[-–—:|]\s*(?:chapter|chương|part|cap[ií]tulo)\s*\d+.*$",
        "",
        title,
        flags=re.IGNORECASE,
    ).strip()
    if stripped_trailing and not re.match(r"^(?:chapter|chương|part|cap[ií]tulo)\s*\d+$", stripped_trailing, re.IGNORECASE):
        title = stripped_trailing

    cover = _extract_cover_image(soup, clean_url)

    # 2. Discover chapter links & resolve Chapter 1
    link_sel = recipe.get("chapter_link_selector") if recipe else None
    found_links = _collect_chapter_links(soup, clean_url, link_selector=link_sel)

    # BRPro & Yield Studio discover full chapter lists via a secondary public index (/book/<id> or /sitemap.xml)
    toc_url: str | None = None
    canonical_url: str | None = None
    if parser_name == "brpro":
        if not found_links:
            toc_url = _extract_brpro_book_url(soup, clean_url)
        canonical_url = _extract_canonical_chapter_url(soup, clean_url)
    elif parser_name == "yieldstudio":
        if not found_links and YIELDSTUDIO_POST_CH_RE.match(parsed_url.path):
            toc_url = f"{origin}/sitemap.xml"
        canonical_url = _extract_canonical_chapter_url(soup, clean_url)

    # Synthesize /chapter-1..N sequence if TreeIQ / AHCMS / recipe pattern detected
    base_url = re.sub(r"/(?:chapter|chap|part)[-_]?\d+/?$", "", clean_url, flags=re.IGNORECASE).rstrip("/")
    chapter_urls: list[str] = []
    first_chapter_url = clean_url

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
        resolved_first = normalize_url(clean_url, recipe["first_chapter_url"])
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

    # Check if there is a "Start Reading" button on a cover page (skip recommendation/related widgets!)
    if not chapter_urls and not toc_url:
        for a in soup.find_all("a", href=True):
            if not isinstance(a, Tag) or _is_inside_related_widget(a):
                continue
            label = a.get_text(" ", strip=True).lower()
            cand = normalize_url(clean_url, a.get("href") if isinstance(a.get("href"), str) else None)
            is_start_btn = bool(
                re.search(r"\b(start reading|read now|leia agora|chapter 1|đọc từ đầu|bắt đầu đọc)\b", label)
            ) or (
                bool(re.fullmatch(r"start(?:\s+story)?", label))
                and cand is not None
                and bool(STORY_ID_CH_RE.search(urlparse(cand).path))
            )
            if is_start_btn:
                if cand and cand.startswith(origin) and cand != clean_url:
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

    is_single_page = len(chapter_urls) == 0 and toc_url is None and (total_chapters is None or total_chapters <= 1)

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
        toc_url=toc_url,
        canonical_url=canonical_url,
    )


def parse_chapter_page(
    url: str,
    html: str,
    chapter_number: int,
    *,
    recipe: dict[str, Any] | None = None,
) -> ParsedChapter:
    clean_url = clean_entry_url(url)
    cleaned_html = fix_mojibake(html)
    soup = BeautifulSoup(cleaned_html, "lxml")
    parser_name = "ai_recipe" if recipe else select_builtin_parser_name(clean_url, soup)

    is_paywalled = _is_brpro_paywalled_chapter(soup)

    container_sels = (
        [recipe["content_container_selector"]] + DEFAULT_CONTENT_SELECTORS
        if recipe and recipe.get("content_container_selector")
        else DEFAULT_CONTENT_SELECTORS
    )
    remove_sels = list(recipe.get("remove_selectors") or []) if recipe else []

    elements, featured = extract_content_elements(
        soup, clean_url, container_selectors=container_sels, remove_selectors=remove_sels
    )

    ch_title = ""
    if recipe and recipe.get("chapter_title_selector"):
        try:
            el = soup.select_one(recipe["chapter_title_selector"])
            if el:
                ch_title = el.get_text(" ", strip=True)
        except Exception:
            pass

    if not ch_title and parser_name == "feji_inkitt":
        ch_h = soup.select_one(".inkitt-reader__chapter-title")
        if isinstance(ch_h, Tag) and ch_h.get_text(strip=True):
            raw_t = re.sub(r"\s+", " ", ch_h.get_text(" ", strip=True))
            ch_title = re.sub(r"^\s*\d+\s*\|\s*", "", raw_t).strip()

    if not ch_title and parser_name == "feji_series":
        # Prefer leading "PART N: Subtitle" line inside body if present (clean chapter title!)
        if elements and elements[0].type in ("text", "heading") and elements[0].text and len(elements[0].text) <= 140:
            m_lead = PART_MARKER_RE.match(elements[0].text)
            if m_lead:
                sub = m_lead.group(2).strip(" :-–—")
                ch_title = f"Chapter {chapter_number} - {sub}" if sub else f"Chapter {chapter_number}"
                elements = elements[1:]
        if not ch_title:
            og = soup.find("meta", attrs={"property": "og:title"})
            if isinstance(og, Tag) and isinstance(og.get("content"), str) and og["content"].strip():
                ch_title = _clean_title(og["content"])

    if not ch_title and parser_name == "brpro":
        ch_title = _extract_brpro_chapter_title(soup, chapter_number)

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
        clean_url,
        next_selector=recipe.get("next_chapter_selector") if recipe else None,
        prev_selector=recipe.get("prev_chapter_selector") if recipe else None,
        next_disabled_selector=recipe.get("next_disabled_selector") if recipe else None,
    )

    return ParsedChapter(
        chapter_number=chapter_number,
        title=ch_title,
        source_url=clean_url,
        elements=elements,
        featured_image_url=featured,
        next_url=next_url,
        next_disabled=next_disabled,
        prev_url=prev_url,
        is_paywalled=is_paywalled,
    )

from dataclasses import dataclass
import html
import json
import re
from urllib.parse import parse_qs, unquote, urlparse
import httpx

from app.core.config import get_electron_bridge_credentials
from app.modules.media.downloader import normalize_video_download_url

URL_RE = re.compile(
    r"(?i)\b(?:https?://[^\s<>'\"()\[\]\\]+|www\.[a-z0-9.-]+\.[a-z]{2,}(?:/[^\s<>'\"()\[\]\\]*)?)"
)

FB_REELS_STATS_PREFIX_RE = re.compile(
    r"^\s*\d+(?:[.,]\d+)?\s*[KMB]?\s+views?\s*[·•|]\s*\d+(?:[.,]\d+)?\s*[KMB]?\s+reactions?\s*\|\s*",
    re.IGNORECASE,
)

IGNORED_SOCIAL_OR_CDN_SUFFIXES = (
    "facebook.com",
    "fb.com",
    "fb.watch",
    "fb.me",
    "m.me",
    "fbcdn.net",
    "fbsbx.com",
    "messenger.com",
    "instagram.com",
    "cdninstagram.com",
    "tiktok.com",
    "youtube.com",
    "youtu.be",
    "threads.net",
    "threads.com",
    "twitter.com",
    "x.com",
    "wa.me",
    "t.me",
    "googleapis.com",
    "gstatic.com",
    "googleusercontent.com",
    "w3.org",
    "schema.org",
    "apple.com",
    "play.google.com",
)

SHORTENER_HOSTS = {
    "bit.ly",
    "tinyurl.com",
    "t.co",
    "rb.gy",
    "cutt.ly",
    "shorturl.at",
    "rebrand.ly",
    "is.gd",
    "ow.ly",
    "s.id",
    "goo.gl",
    "tiny.cc",
}

STATIC_ASSET_EXT_RE = re.compile(
    r"\.(?:js|css|png|jpe?g|webp|gif|svg|ico|woff2?|ttf|eot|mp4|m4a|mp3|webm|avif|xml|json)(?:\?|$)",
    re.IGNORECASE,
)

_L_FACEBOOK_RAW_RE = re.compile(
    r"https?:\\?/\\?/l\.facebook\.com\\?/l\.php\?u=([^\"'\s<>\\&]+)",
    re.IGNORECASE,
)

_COMMENT_BODY_JSON_RE = re.compile(
    r'"(?:preferred_body|body)"\s*:\s*\{\s*"text"\s*:\s*"((?:\\.|[^"\\]){4,2000})"',
    re.IGNORECASE,
)


@dataclass
class CommentLinkResult:
    story_url: str | None = None
    source: str | None = None  # "ytdlp_comment" | "html_comment" | "browser_comment"
    comment_excerpt: str | None = None
    fb_logged_in: bool | None = None
    bridge_available: bool = False


def clean_facebook_reels_title(raw_title: str | None) -> str | None:
    """Strip noisy Facebook Reels view/reaction counter prefix like '410K views · 11K reactions | ...'."""
    if not raw_title:
        return None
    cleaned = FB_REELS_STATS_PREFIX_RE.sub("", raw_title).strip()
    return cleaned or raw_title.strip()


def is_ignored_social_or_cdn_host(host: str) -> bool:
    clean = (host or "").strip().lower().split(":")[0]
    if not clean or "." not in clean:
        return True
    return any(clean == s or clean.endswith(f".{s}") for s in IGNORED_SOCIAL_OR_CDN_SUFFIXES)


def clean_matched_url(raw: str) -> str:
    url = html.unescape((raw or "").strip()).rstrip(".,;:!?…\"'”’)")
    if url.lower().startswith("www."):
        url = f"https://{url}"
    return url


def unwrap_facebook_redirect(url: str) -> str:
    """Unwrap Facebook's outbound link shim: https://l.facebook.com/l.php?u=<encoded>."""
    try:
        parsed = urlparse(url)
        host = (parsed.netloc or "").lower()
        if (host == "l.facebook.com" or host.endswith(".facebook.com")) and parsed.path.startswith("/l.php"):
            qs = parse_qs(parsed.query)
            target = (qs.get("u") or [None])[0]
            if target:
                decoded = unquote(target).strip()
                if decoded.startswith(("http://", "https://")):
                    return decoded
    except Exception:
        pass
    return url


def is_valid_story_candidate_url(url: str) -> bool:
    try:
        parsed = urlparse(url)
    except Exception:
        return False
    if parsed.scheme not in ("http", "https"):
        return False
    host = (parsed.netloc or "").lower()
    if is_ignored_social_or_cdn_host(host):
        return False
    if STATIC_ASSET_EXT_RE.search(parsed.path or ""):
        return False
    return True


def extract_story_url_from_text(text: str | None) -> str | None:
    """Extract the most likely story URL from caption or comment text, filtering social/CDN links."""
    if not text or not text.strip():
        return None
    for raw in URL_RE.findall(text):
        cleaned = unwrap_facebook_redirect(clean_matched_url(raw))
        if is_valid_story_candidate_url(cleaned):
            return cleaned
    return None


def extract_story_url_from_facebook_html(html_text: str) -> tuple[str | None, str | None]:
    """Scan Facebook SSR HTML / Relay JSON payloads for outbound story links in comments."""
    if not html_text:
        return None, None

    # 1. Check Relay comment body JSON fields first (highest precision)
    for m in _COMMENT_BODY_JSON_RE.finditer(html_text):
        raw_body = m.group(1)
        try:
            decoded_body = json.loads(f'"{raw_body}"')
        except Exception:
            decoded_body = raw_body.replace("\\/", "/").replace("\\n", "\n")
        found = extract_story_url_from_text(decoded_body)
        if found:
            return found, decoded_body.strip()[:220]

    # 2. Check l.facebook.com/l.php?u=... outbound redirects embedded in page HTML/JSON
    for m in _L_FACEBOOK_RAW_RE.finditer(html_text):
        encoded_u = m.group(1)
        # Unescape JSON unicode escapes like \u0025 or \/
        clean_u = encoded_u.replace("\\/", "/").replace("\\u0025", "%").replace("\\u0026", "&")
        decoded = clean_matched_url(unquote(clean_u))
        if is_valid_story_candidate_url(decoded):
            return decoded, None

    return None, None


async def maybe_expand_short_url(url: str) -> str:
    try:
        host = (urlparse(url).netloc or "").lower().removeprefix("www.")
        if host not in SHORTENER_HOSTS:
            return url
        async with httpx.AsyncClient(follow_redirects=True, timeout=8.0) as client:
            resp = await client.head(url)
            final = str(resp.url)
            if final.startswith(("http://", "https://")) and is_valid_story_candidate_url(final):
                return final
    except Exception:
        pass
    return url


def _is_facebook_url(url: str) -> bool:
    try:
        host = (urlparse(url).netloc or "").lower()
    except Exception:
        return False
    return host == "facebook.com" or host.endswith(".facebook.com") or host == "fb.watch"


async def extract_story_url_from_facebook_comments(
    reels_url: str,
    *,
    dl_comments: list[str] | None = None,
    timeout_seconds: float = 22.0,
) -> CommentLinkResult:
    """2-tier extractor to find a story URL inside Facebook Reels/Post comments.

    Tier 1: yt-dlp comment metadata + fast SSR HTML/Relay JSON scan (zero browser overhead).
    Tier 2: Electron hidden Chromium window sharing 'persist:in-app-browser' session.
    """
    # Tier 1a: yt-dlp returned comments directly
    if dl_comments:
        for comment_text in dl_comments:
            found = extract_story_url_from_text(comment_text)
            if found:
                expanded = await maybe_expand_short_url(found)
                return CommentLinkResult(
                    story_url=expanded,
                    source="ytdlp_comment",
                    comment_excerpt=comment_text.strip()[:220],
                )

    if not _is_facebook_url(reels_url):
        return CommentLinkResult()

    normalized_url = normalize_video_download_url(reels_url)

    # Tier 1b: lightweight SSR HTML scan
    try:
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            ),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9,vi;q=0.8",
            "Sec-Fetch-Mode": "navigate",
        }
        async with httpx.AsyncClient(timeout=10.0, follow_redirects=True, headers=headers) as client:
            resp = await client.get(normalized_url)
            if resp.status_code == 200 and resp.text:
                html_url, excerpt = extract_story_url_from_facebook_html(resp.text)
                if html_url:
                    expanded = await maybe_expand_short_url(html_url)
                    return CommentLinkResult(
                        story_url=expanded,
                        source="html_comment",
                        comment_excerpt=excerpt,
                    )
    except Exception:
        pass

    # Tier 2: Electron Chromium bridge (renders JS comments & uses user's persist:in-app-browser session)
    bridge_url, bridge_token = get_electron_bridge_credentials()
    if not bridge_url or not bridge_token:
        return CommentLinkResult(bridge_available=False)

    try:
        async with httpx.AsyncClient(timeout=timeout_seconds + 5.0) as client:
            resp = await client.post(
                f"{bridge_url.rstrip('/')}/extract-fb-comment-link",
                json={
                    "url": normalized_url,
                    "timeout_ms": int(timeout_seconds * 1000),
                },
                headers={"X-Bridge-Token": bridge_token},
            )
            if resp.status_code == 200:
                data = resp.json()
                if isinstance(data, dict):
                    raw_found = str(data.get("story_url") or "").strip()
                    if raw_found:
                        cleaned = unwrap_facebook_redirect(clean_matched_url(raw_found))
                        if is_valid_story_candidate_url(cleaned):
                            expanded = await maybe_expand_short_url(cleaned)
                            return CommentLinkResult(
                                story_url=expanded,
                                source="browser_comment",
                                comment_excerpt=(str(data.get("comment_excerpt") or "").strip()[:220] or None),
                                fb_logged_in=bool(data.get("logged_in")),
                                bridge_available=True,
                            )
                    return CommentLinkResult(
                        story_url=None,
                        source=None,
                        fb_logged_in=bool(data.get("logged_in")),
                        bridge_available=True,
                    )
    except Exception:
        pass

    return CommentLinkResult(bridge_available=True)

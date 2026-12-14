from collections.abc import Mapping
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
import re
import time
from urllib.parse import urlparse
import httpx

TRANSIENT_HTTP_STATUSES = frozenset({408, 429, 500, 502, 503, 504})
TRANSIENT_RETRY_STATUSES = frozenset({408, 429, 502, 503, 504})
RATE_LIMIT_RETRY_BACKOFFS: tuple[float, ...] = (5.0, 15.0, 30.0, 45.0)


def compute_rate_limit_wait_seconds(
    headers: Mapping[str, str] | None,
    attempt: int,
    *,
    default_backoffs: tuple[float, ...] = RATE_LIMIT_RETRY_BACKOFFS,
    min_wait: float = 1.0,
    max_wait: float = 65.0,
) -> float:
    """Compute wait time (seconds) for an HTTP 429 response, honoring Retry-After and X-RateLimit-Reset.

    Laravel's ThrottleRequests middleware sends `Retry-After` (seconds until window reset)
    and/or `X-RateLimit-Reset` (Unix timestamp). Adds a small +0.5s buffer so the retry lands
    cleanly after the throttle window clears.
    """
    if headers:
        lowered = {str(k).lower(): str(v).strip() for k, v in headers.items() if v is not None}

        retry_after = lowered.get("retry-after")
        if retry_after:
            try:
                secs = float(retry_after)
                if secs > 0:
                    return max(min_wait, min(max_wait, secs + 0.5))
            except ValueError:
                try:
                    dt = parsedate_to_datetime(retry_after)
                    delta = dt.timestamp() - time.time()
                    if delta > 0:
                        return max(min_wait, min(max_wait, delta + 0.5))
                except (TypeError, ValueError, OverflowError):
                    pass

        reset_ts = lowered.get("x-ratelimit-reset")
        if reset_ts:
            try:
                delta = float(reset_ts) - time.time()
                if 0 < delta <= 300:
                    return max(min_wait, min(max_wait, delta + 0.5))
            except ValueError:
                pass

    idx = min(max(0, attempt), len(default_backoffs) - 1)
    return max(min_wait, min(max_wait, float(default_backoffs[idx])))

KNOWN_VIDEO_PLATFORM_SUFFIXES = (
    "facebook.com",
    "fb.com",
    "fb.watch",
    "fb.gg",
    "instagram.com",
    "tiktok.com",
    "vm.tiktok.com",
    "vt.tiktok.com",
    "youtube.com",
    "youtu.be",
    "vimeo.com",
    "dailymotion.com",
    "dai.ly",
    "twitter.com",
    "x.com",
    "threads.net",
    "threads.com",
    "twitch.tv",
    "bilibili.com",
    "douyin.com",
    "kuaishou.com",
    "kwai.com",
    "pinterest.com",
    "reddit.com",
    "redd.it",
    "snapchat.com",
    "streamable.com",
    "rumble.com",
    "ok.ru",
    "vk.com",
    "likee.video",
)

STORY_PATH_HINT_RE = re.compile(
    r"(?:/stories/|/story/|/blog/|/chapter[-_/]\d+|/part[-_/]\d+|/novel/|/book/|/post/)",
    re.IGNORECASE,
)

KNOWN_STORY_DOMAIN_SUFFIXES = (
    "treeiq.biz",
    "feji.io",
    "zaply.live",
    "teasy.live",
    "cotich.net",
    "magfeeds.net",
    "bilgireis.com",
    "tinyhousewow.com",
    "chosouthrussianovcharka.com",
    "germanycar.com.vn",
    "hadu.io.vn",
    "idolsgift.com",
    "fast2tricks.com",
    "energy-myhealth.com",
)


@dataclass(frozen=True)
class ErrorDiagnosis:
    category: str  # "user_input" | "transient" | "resource" | "cancelled" | "system"
    summary: str
    guidance: str | None = None
    reportable: bool = True


def format_http_error(exc: Exception) -> str:
    """Return a non-empty, human-readable Vietnamese description for any httpx/network error."""
    detail = str(exc).strip()
    exc_name = type(exc).__name__

    if isinstance(exc, httpx.ConnectTimeout):
        base = "Hết thời gian chờ kết nối tới máy chủ (ConnectTimeout)"
    elif isinstance(exc, httpx.ReadTimeout):
        base = "Máy chủ phản hồi quá chậm / quá thời gian chờ (ReadTimeout)"
    elif isinstance(exc, httpx.WriteTimeout):
        base = "Gửi dữ liệu lên máy chủ quá thời gian chờ (WriteTimeout)"
    elif isinstance(exc, httpx.PoolTimeout):
        base = "Hàng đợi kết nối mạng đang đầy (PoolTimeout)"
    elif isinstance(exc, httpx.ConnectError):
        base = "Không kết nối được tới máy chủ — kiểm tra mạng/DNS hoặc trang đích đang bảo trì (ConnectError)"
    elif isinstance(exc, httpx.RemoteProtocolError):
        base = "Máy chủ đóng kết nối đột ngột (RemoteProtocolError)"
    elif isinstance(exc, httpx.TooManyRedirects):
        base = "Trang đích chuyển hướng quá nhiều lần (TooManyRedirects)"
    elif isinstance(exc, httpx.HTTPError):
        base = f"Lỗi mạng HTTP ({exc_name})"
    else:
        return detail or exc_name

    if detail and detail.lower() not in base.lower():
        return f"{base}: {detail}"
    return base


def format_user_actionable_error(summary: str, guidance: str) -> str:
    """Format a user-input or configuration error with explicit troubleshooting guidance."""
    clean_summary = (summary or "").strip().rstrip(".")
    clean_guidance = (guidance or "").strip()
    if not clean_guidance:
        return clean_summary
    return f"{clean_summary}. Hướng dẫn kiểm tra: {clean_guidance}"


def is_user_cancelled_message(message: str | None) -> bool:
    low = (message or "").strip().lower()
    if not low:
        return False
    return any(
        kw in low
        for kw in (
            "người dùng đã dừng",
            "đã dừng tiến trình",
            "đã hủy bởi người dùng",
            "tiến trình render đã bị hủy",
            "tiến trình tải video đã bị hủy",
            "tiến trình auto đã bị hủy",
        )
    )


def _host_matches_suffix(host: str, suffixes: tuple[str, ...]) -> bool:
    clean = (host or "").strip().lower().split(":")[0]
    if not clean:
        return False
    return any(clean == s or clean.endswith(f".{s}") for s in suffixes)


def looks_like_story_article_url(url: str) -> bool:
    """Return True when a URL clearly looks like a story/blog article instead of a video/Reels link."""
    try:
        parsed = urlparse((url or "").strip())
    except Exception:
        return False
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return False
    host = parsed.netloc.lower()
    if _host_matches_suffix(host, KNOWN_VIDEO_PLATFORM_SUFFIXES):
        return False
    if _host_matches_suffix(host, KNOWN_STORY_DOMAIN_SUFFIXES):
        return True
    path = parsed.path or ""
    if STORY_PATH_HINT_RE.search(path):
        return True
    return False


def diagnose_error(raw_message: str | None) -> ErrorDiagnosis:
    """Classify an error message into user_input / transient / resource / cancelled / system."""
    msg = (raw_message or "").strip()
    low = msg.lower()
    if not msg:
        return ErrorDiagnosis(category="system", summary="Lỗi không xác định.", reportable=True)

    if is_user_cancelled_message(msg):
        return ErrorDiagnosis(
            category="cancelled",
            summary=msg,
            guidance=None,
            reportable=False,
        )

    if any(
        kw in low
        for kw in (
            "unsupported url",
            "link bài viết/truyện",
            "không phải link video",
            "không nằm trong danh sách ttc studio được cấp quyền",
            "không phải ttc cms",
            "không phải feji",
            "kiểm tra lại tài khoản/email hoặc mật khẩu",
            "kiểm tra lại email hoặc mật khẩu",
            "chưa cấu hình",
            "chưa nhập email",
            "chưa chọn website đích",
            "api token sai",
            "cannot parse data",
            "realesrgan",
            "hướng dẫn kiểm tra:",
        )
    ):
        return ErrorDiagnosis(
            category="user_input",
            summary=msg,
            guidance=None,
            reportable=False,
        )

    if any(kw in low for kw in ("malloc of size", "cannot allocate memory", "không đủ ram", "out of memory")):
        return ErrorDiagnosis(
            category="resource",
            summary=msg,
            guidance="Giảm số luồng song song xuống 1–2 luồng, đóng bớt ứng dụng nặng RAM (Chrome, CapCut...) rồi bấm Chạy lại.",
            reportable=False,
        )

    if any(
        kw in low
        for kw in (
            "http 502",
            "http 503",
            "http 504",
            "http 429",
            "readtimeout",
            "connecttimeout",
            "connecterror",
            "lỗi mạng / timeout",
            "không kết nối được tới",
        )
    ):
        return ErrorDiagnosis(
            category="transient",
            summary=msg,
            guidance="Máy chủ đích hoặc mạng đang chậm/bận tạm thời. Vui lòng chờ 1–2 phút rồi bấm Chạy lại.",
            reportable=True,
        )

    return ErrorDiagnosis(category="system", summary=msg, guidance=None, reportable=True)

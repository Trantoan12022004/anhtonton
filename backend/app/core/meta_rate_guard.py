from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import json
import threading
import time
from typing import Any

# Meta error codes that indicate rate limits or spam/action blocks -> must trip circuit breaker immediately.
# Includes BUC Page/Account rate-limit codes (80000, 80001, 80003).
RATE_LIMIT_BREAKER_CODES: frozenset[int] = frozenset({4, 17, 32, 613, 80000, 80001, 80003})
ACTION_BLOCK_ERROR_CODES: frozenset[int] = frozenset({368})
CIRCUIT_BREAKER_ERROR_CODES: frozenset[int] = RATE_LIMIT_BREAKER_CODES | ACTION_BLOCK_ERROR_CODES

# Auth/session/app-deleted fatal errors that should immediately abort bulk sync/publish runs.
AUTH_FATAL_ERROR_CODES: frozenset[int] = frozenset({190, 102, 463, 467})

# Trigger automatic cooldown whenever Meta usage headers exceed 70% (reads) or 50% (BM write mutations).
USAGE_COOLDOWN_THRESHOLD_PCT: float = 70.0
WRITE_USAGE_COOLDOWN_THRESHOLD_PCT: float = 50.0
WRITE_USAGE_SLOWDOWN_THRESHOLD_PCT: float = 35.0

DEFAULT_CIRCUIT_BREAKER_COOLDOWN_SECONDS: int = 1800  # 30 minutes

ACTION_BLOCK_KEYWORDS: tuple[str, ...] = (
    "temporarily blocked",
    "going too fast",
    "misusing this feature",
    "rate limit",
    "too many calls",
    "application request limit",
    "user request limit",
    "giới hạn tần suất",
    "bảo vệ cộng đồng khỏi spam",
)

PAGE_SUSPENDED_KEYWORDS: tuple[str, ...] = (
    "belongs to a page that is not accessible",
    "page that is not accessible",
    "page is not accessible",
    "page has been suspended",
    "page is suspended",
    "page has been disabled",
    "page is disabled",
    "page is unpublished",
    "page has been unpublished",
    "page was deleted",
    "page has been deleted",
    "page does not exist",
)

PAGE_IMPERSONATION_DENIED_KEYWORDS: tuple[str, ...] = (
    "must be an administrator, editor, or moderator of the page in order to impersonate it",
    "in order to impersonate it",
)


def token_fingerprint(token: str) -> str:
    """Hash access token into a non-reversible short key so raw secrets are never stored in memory."""
    cleaned = (token or "").strip()
    if not cleaned:
        return "anonymous"
    return hashlib.sha256(cleaned.encode("utf-8")).hexdigest()[:16]


@dataclass(frozen=True)
class UsageSnapshot:
    max_pct: float = 0.0
    call_count: float = 0.0
    total_cputime: float = 0.0
    total_time: float = 0.0
    estimated_wait_seconds: int = 0
    source_header: str | None = None


@dataclass(frozen=True)
class CooldownState:
    until_monotonic: float
    until_utc: datetime
    reason: str
    max_pct: float | None = None
    source: str = "usage_header"

    def remaining_seconds(self) -> int:
        return max(0, int(round(self.until_monotonic - time.monotonic())))


def _to_float(val: Any) -> float:
    try:
        return float(val)
    except (TypeError, ValueError):
        return 0.0


def _to_int(val: Any) -> int:
    try:
        return max(0, int(float(val)))
    except (TypeError, ValueError):
        return 0


def _extract_metrics_from_entry(entry: dict[str, Any]) -> tuple[float, float, float, float, int]:
    call_c = _to_float(entry.get("call_count"))
    cpu_t = _to_float(entry.get("total_cputime"))
    tot_t = _to_float(entry.get("total_time"))
    max_pct = max(call_c, cpu_t, tot_t)
    # Meta reports estimated_time_to_regain_access in minutes.
    regain_minutes = _to_int(entry.get("estimated_time_to_regain_access"))
    return max_pct, call_c, cpu_t, tot_t, regain_minutes * 60


def parse_usage_headers(headers: Mapping[str, str] | None) -> UsageSnapshot:
    """Parse X-Business-Use-Case-Usage, X-App-Usage, and X-Page-Usage headers safely."""
    if not headers:
        return UsageSnapshot()

    lowered = {str(k).lower(): str(v) for k, v in headers.items() if v is not None}

    best_max = 0.0
    best_call = 0.0
    best_cpu = 0.0
    best_total = 0.0
    best_wait = 0
    best_source: str | None = None

    def _consider(
        max_pct: float,
        call_c: float,
        cpu_t: float,
        tot_t: float,
        wait_sec: int,
        source: str,
    ) -> None:
        nonlocal best_max, best_call, best_cpu, best_total, best_wait, best_source
        if wait_sec > best_wait:
            best_wait = wait_sec
        if max_pct > best_max or (best_source is None and max_pct > 0):
            best_max = max_pct
            best_call = call_c
            best_cpu = cpu_t
            best_total = tot_t
            best_source = source

    # 1. X-Business-Use-Case-Usage: {"<biz_or_app_id>": [{"type": "...", "call_count": ..., ...}]}
    raw_buc = lowered.get("x-business-use-case-usage")
    if raw_buc:
        try:
            parsed = json.loads(raw_buc)
            if isinstance(parsed, dict):
                for entries in parsed.values():
                    if isinstance(entries, list):
                        for entry in entries:
                            if isinstance(entry, dict):
                                m, c, cpu, tot, wait_s = _extract_metrics_from_entry(entry)
                                _consider(m, c, cpu, tot, wait_s, "X-Business-Use-Case-Usage")
        except (ValueError, TypeError):
            pass

    # 2. X-App-Usage / X-Page-Usage: {"call_count": ..., "total_cputime": ..., "total_time": ...}
    for header_key, display_name in (
        ("x-app-usage", "X-App-Usage"),
        ("x-page-usage", "X-Page-Usage"),
    ):
        raw_val = lowered.get(header_key)
        if not raw_val:
            continue
        try:
            parsed = json.loads(raw_val)
            if isinstance(parsed, dict):
                m, c, cpu, tot, wait_s = _extract_metrics_from_entry(parsed)
                _consider(m, c, cpu, tot, wait_s, display_name)
        except (ValueError, TypeError):
            pass

    return UsageSnapshot(
        max_pct=best_max,
        call_count=best_call,
        total_cputime=best_cpu,
        total_time=best_total,
        estimated_wait_seconds=best_wait,
        source_header=best_source,
    )


def is_action_block_368(exc: Any) -> bool:
    """Return True if a MetaGraphError is specifically Meta #368 (spam / limited access block)."""
    code = getattr(exc, "code", None)
    if code in ACTION_BLOCK_ERROR_CODES:
        return True
    msg = str(getattr(exc, "message", None) or exc or "").lower()
    return "#368" in msg or "for security reasons, your account has limited access" in msg


def is_circuit_breaker_error(exc: Any) -> bool:
    """Return True if a MetaGraphError represents a rate limit, spam block (#368), or guard cooldown."""
    if getattr(exc, "is_rate_limit", False):
        return True
    code = getattr(exc, "code", None)
    if code in CIRCUIT_BREAKER_ERROR_CODES:
        return True
    msg = str(getattr(exc, "message", None) or exc or "").lower()
    return any(kw in msg for kw in ACTION_BLOCK_KEYWORDS)


def is_page_suspended_or_inaccessible_error(exc: Any) -> bool:
    """Return True when Meta explicitly indicates the target Page is suspended/disabled/inaccessible (NOT a dead Token)."""
    msg = str(getattr(exc, "message", None) or exc or "").lower()
    if any(kw in msg for kw in PAGE_SUSPENDED_KEYWORDS):
        return True
    return False


def is_page_impersonation_denied_error(exc: Any) -> bool:
    """Return True when Meta #190 indicates this Token lost admin/editor permission on ONE specific Page."""
    code = getattr(exc, "code", None)
    subcode = getattr(exc, "subcode", None)
    msg = str(getattr(exc, "message", None) or exc or "").lower()
    if any(kw in msg for kw in PAGE_IMPERSONATION_DENIED_KEYWORDS):
        return True
    if code == 190 and subcode == 492:
        return True
    return False


def is_sync_abort_error(exc: Any) -> bool:
    """Return True if a MetaGraphError should immediately abort a multi-page Analytics sync job."""
    if is_page_suspended_or_inaccessible_error(exc) or is_page_impersonation_denied_error(exc):
        return False
    if is_circuit_breaker_error(exc):
        return True
    code = getattr(exc, "code", None)
    if code in AUTH_FATAL_ERROR_CODES:
        return True
    status_code = getattr(exc, "status_code", None)
    if status_code in (401, 403):
        return True
    return False


class MetaRateGuard:
    """Process-wide, thread-safe Meta Graph API usage & circuit-breaker guard."""

    def __init__(self, threshold_pct: float = USAGE_COOLDOWN_THRESHOLD_PCT) -> None:
        self.threshold_pct = threshold_pct
        self._lock = threading.Lock()
        self._cooldowns: dict[str, CooldownState] = {}

    def get_cooldown(self, token: str) -> CooldownState | None:
        fp = token_fingerprint(token)
        now_mono = time.monotonic()
        with self._lock:
            state = self._cooldowns.get(fp)
            if state is None:
                return None
            if state.until_monotonic <= now_mono:
                self._cooldowns.pop(fp, None)
                return None
            return state

    def remaining_seconds(self, token: str) -> int:
        state = self.get_cooldown(token)
        return state.remaining_seconds() if state is not None else 0

    def record_response_headers(
        self,
        token: str,
        headers: Mapping[str, str] | None,
        *,
        threshold_pct: float | None = None,
    ) -> CooldownState | None:
        snap = parse_usage_headers(headers)
        limit = self.threshold_pct if threshold_pct is None else threshold_pct
        if snap.max_pct <= limit:
            return None

        default_wait = 120 if snap.max_pct < 85.0 else 300
        wait_seconds = max(default_wait, snap.estimated_wait_seconds)
        now_mono = time.monotonic()
        until_utc = datetime.now(timezone.utc) + timedelta(seconds=wait_seconds)
        reason = (
            f"Meta {snap.source_header or 'API Usage'} đạt {snap.max_pct:.0f}% "
            f"(vượt ngưỡng an toàn {limit:.0f}%). Hệ thống tự động tạm nghỉ {wait_seconds}s để bảo vệ BM."
        )
        state = CooldownState(
            until_monotonic=now_mono + wait_seconds,
            until_utc=until_utc,
            reason=reason,
            max_pct=snap.max_pct,
            source="usage_header",
        )
        fp = token_fingerprint(token)
        with self._lock:
            existing = self._cooldowns.get(fp)
            if existing is None or existing.until_monotonic < state.until_monotonic:
                self._cooldowns[fp] = state
            else:
                state = existing
        return state

    def trip_circuit_breaker(
        self,
        token: str,
        reason: str,
        *,
        cooldown_seconds: int = DEFAULT_CIRCUIT_BREAKER_COOLDOWN_SECONDS,
    ) -> CooldownState:
        wait_seconds = max(60, int(cooldown_seconds))
        now_mono = time.monotonic()
        until_utc = datetime.now(timezone.utc) + timedelta(seconds=wait_seconds)
        state = CooldownState(
            until_monotonic=now_mono + wait_seconds,
            until_utc=until_utc,
            reason=reason,
            max_pct=None,
            source="circuit_breaker",
        )
        fp = token_fingerprint(token)
        with self._lock:
            self._cooldowns[fp] = state
        return state

    def clear_token(self, token: str) -> None:
        fp = token_fingerprint(token)
        with self._lock:
            self._cooldowns.pop(fp, None)

    def reset(self) -> None:
        with self._lock:
            self._cooldowns.clear()


meta_rate_guard = MetaRateGuard()


def ensure_token_ready(token: str) -> None:
    """Raise MetaGraphError(is_rate_limit=True) if the token is currently in cooldown."""
    state = meta_rate_guard.get_cooldown(token)
    if state is None:
        return
    rem = max(1, state.remaining_seconds())
    from app.modules.facebook.graph_client import MetaGraphError

    raise MetaGraphError(
        message=f"{state.reason} (còn {rem}s).",
        code=613,
        error_type="RateLimitCooldown",
        status_code=429,
        is_rate_limit=True,
        retry_after_seconds=rem,
    )


def inspect_response_usage(
    token: str,
    headers: Mapping[str, str] | None,
    *,
    threshold_pct: float | None = None,
    raise_on_cooldown: bool = False,
) -> CooldownState | None:
    """Record Meta usage headers and optionally raise immediately when usage exceeds threshold."""
    state = meta_rate_guard.record_response_headers(token, headers, threshold_pct=threshold_pct)
    if state is not None and raise_on_cooldown:
        rem = max(1, state.remaining_seconds())
        from app.modules.facebook.graph_client import MetaGraphError

        raise MetaGraphError(
            message=state.reason,
            code=613,
            error_type="UsageLimitCooldown",
            status_code=429,
            is_rate_limit=True,
            retry_after_seconds=rem,
        )
    return state


def record_meta_error(token: str, exc: Any, *, trip_on_368: bool = True) -> None:
    """Trip the token circuit breaker when Meta returns #368 / rate-limit errors.

    When `trip_on_368=False`, Meta #368 is deferred so the campaign runner can distinguish
    page/content-level #368 from true token-level #368 before locking the whole token.
    """
    if not trip_on_368 and is_action_block_368(exc):
        return
    if is_circuit_breaker_error(exc):
        reason = getattr(exc, "format_short", None)
        msg = reason() if callable(reason) else str(exc)
        meta_rate_guard.trip_circuit_breaker(token, msg)


def reset_guard_state() -> None:
    """Clear all in-memory cooldown states (useful for isolated unit tests)."""
    meta_rate_guard.reset()

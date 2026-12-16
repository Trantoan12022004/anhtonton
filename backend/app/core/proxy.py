from dataclasses import dataclass
import re
import threading
import time
from typing import Any
from urllib.parse import quote, unquote, urlparse
import httpx
from sqlalchemy.orm import Session

from app.core.security import decrypt_secret, mask_secret

_PROXY_LOCK = threading.Lock()
_proxy_enabled: bool = False
_proxy_url: str | None = None
_proxy_masked: str | None = None
_proxy_generation: int = 0

_CREDENTIAL_IN_URL_RE = re.compile(r"(https?://)([^/@\s]+):([^/@\s]+)@", re.IGNORECASE)


class ProxyConfigurationError(Exception):
    """Raised when proxy is enabled (fail-closed) but config is missing or invalid."""


@dataclass(frozen=True)
class ParsedProxy:
    scheme: str
    host: str
    port: int
    username: str | None
    password: str | None
    proxy_url: str
    masked_display: str


@dataclass(frozen=True)
class ProxyTestResult:
    ok: bool
    outbound_ip: str | None
    latency_ms: int | None
    meta_reachable: bool
    meta_latency_ms: int | None
    proxy_masked: str | None
    message: str


def _validate_host_port(host: str, port_str: str) -> tuple[str, int]:
    clean_host = host.strip().strip("[]")
    if not clean_host or any(ch.isspace() for ch in clean_host):
        raise ProxyConfigurationError("Host proxy không hợp lệ.")
    if not port_str.strip().isdigit():
        raise ProxyConfigurationError("Cổng (port) proxy phải là số từ 1 đến 65535.")
    port = int(port_str.strip())
    if port < 1 or port > 65535:
        raise ProxyConfigurationError("Cổng (port) proxy phải nằm trong khoảng 1–65535.")
    return clean_host, port


def _build_parsed_proxy(
    scheme: str,
    host: str,
    port: int,
    username: str | None,
    password: str | None,
) -> ParsedProxy:
    sch = scheme.strip().lower()
    if sch not in ("http", "https"):
        raise ProxyConfigurationError(
            f"Giao thức proxy '{sch}' chưa được hỗ trợ. Vui lòng dùng HTTP/HTTPS Proxy (dạng host:port:user:pass hoặc http://user:pass@host:port)."
        )
    user_clean = username if username else None
    pass_clean = password if password else None

    if user_clean is not None:
        enc_user = quote(user_clean, safe="")
        enc_pass = quote(pass_clean or "", safe="")
        auth_part = f"{enc_user}:{enc_pass}@"
        masked_pass = mask_secret(pass_clean, visible_prefix=0, visible_suffix=0) if pass_clean else ""
        masked_display = (
            f"{host}:{port} (user: {user_clean}"
            + (f", pass: {masked_pass}" if masked_pass else "")
            + ")"
        )
    else:
        auth_part = ""
        masked_display = f"{host}:{port}"

    proxy_url = f"{sch}://{auth_part}{host}:{port}"
    return ParsedProxy(
        scheme=sch,
        host=host,
        port=port,
        username=user_clean,
        password=pass_clean,
        proxy_url=proxy_url,
        masked_display=masked_display,
    )


def parse_proxy_string(raw: str) -> ParsedProxy:
    """Parse common proxy notations into a canonical URL + masked display.

    Supported formats:
    - host:port:user:pass
    - host:port
    - user:pass@host:port
    - http://host:port
    - http://user:pass@host:port
    - https://user:pass@host:port
    """
    text = (raw or "").strip()
    if not text:
        raise ProxyConfigurationError("Chuỗi cấu hình proxy đang để trống.")
    if any(ch in text for ch in ("\r", "\n", "\t", " ")):
        raise ProxyConfigurationError("Chuỗi proxy không được chứa khoảng trắng hoặc xuống dòng.")

    if "://" in text:
        parsed = urlparse(text)
        scheme = (parsed.scheme or "").lower()
        if not parsed.hostname or parsed.port is None:
            raise ProxyConfigurationError(
                "URL proxy thiếu host hoặc port (ví dụ: http://user:pass@host:port)."
            )
        host, port = _validate_host_port(parsed.hostname, str(parsed.port))
        username = unquote(parsed.username) if parsed.username is not None else None
        password = unquote(parsed.password) if parsed.password is not None else None
        return _build_parsed_proxy(scheme, host, port, username, password)

    # Check host:port:user:pass BEFORE "@" check so passwords containing "@" (e.g. host:15951:user:P@ss) parse accurately
    parts = text.split(":", 3)
    if (
        len(parts) == 4
        and "@" not in parts[0]
        and parts[1].strip().isdigit()
        and 1 <= int(parts[1].strip()) <= 65535
    ):
        host, port = _validate_host_port(parts[0], parts[1])
        return _build_parsed_proxy("http", host, port, parts[2] or None, parts[3] or None)

    if "@" in text:
        # Format: user:pass@host:port
        creds, hostport = text.rsplit("@", 1)
        if ":" not in hostport:
            raise ProxyConfigurationError("Proxy thiếu cổng port (định dạng user:pass@host:port).")
        host_raw, port_raw = hostport.rsplit(":", 1)
        host, port = _validate_host_port(host_raw, port_raw)
        if ":" in creds:
            user_raw, pass_raw = creds.split(":", 1)
        else:
            user_raw, pass_raw = creds, ""
        return _build_parsed_proxy("http", host, port, user_raw or None, pass_raw or None)

    if len(parts) == 2:
        host, port = _validate_host_port(parts[0], parts[1])
        return _build_parsed_proxy("http", host, port, None, None)
    if len(parts) == 4:
        host, port = _validate_host_port(parts[0], parts[1])
        return _build_parsed_proxy("http", host, port, parts[2] or None, parts[3] or None)

    raise ProxyConfigurationError(
        "Định dạng proxy không hợp lệ. Hỗ trợ: host:port:user:pass, host:port hoặc http://user:pass@host:port."
    )


def sanitize_proxy_secrets(text: str) -> str:
    """Scrub any embedded proxy credentials from exception strings before logging or returning to UI."""
    if not text:
        return ""
    return _CREDENTIAL_IN_URL_RE.sub(r"\1***:***@", str(text))


def set_meta_proxy_runtime(enabled: bool, raw_proxy: str | None) -> None:
    """Update the in-memory Meta/Facebook outbound proxy state and bump client generation."""
    global _proxy_enabled, _proxy_url, _proxy_masked, _proxy_generation
    resolved_url: str | None = None
    resolved_masked: str | None = None
    if raw_proxy and raw_proxy.strip():
        try:
            parsed = parse_proxy_string(raw_proxy)
            resolved_url = parsed.proxy_url
            resolved_masked = parsed.masked_display
        except ProxyConfigurationError:
            resolved_url = None
            resolved_masked = None

    with _PROXY_LOCK:
        changed = (
            _proxy_enabled != bool(enabled)
            or _proxy_url != resolved_url
            or _proxy_masked != resolved_masked
        )
        _proxy_enabled = bool(enabled)
        _proxy_url = resolved_url
        _proxy_masked = resolved_masked
        if changed:
            _proxy_generation += 1


def reset_meta_proxy_runtime() -> None:
    """Reset runtime proxy state to disabled (helpful in unit tests)."""
    set_meta_proxy_runtime(False, None)


def load_meta_proxy_from_db(db: Session) -> None:
    """Synchronize runtime proxy cache from AutoPostSettings(id=1) in SQLite."""
    from app.modules.autopost.models import AutoPostSettings

    try:
        row = db.get(AutoPostSettings, 1)
    except Exception:
        return
    if row is None:
        set_meta_proxy_runtime(False, None)
        return
    raw = decrypt_secret(row.encrypted_proxy_url or "") if row.encrypted_proxy_url else ""
    set_meta_proxy_runtime(bool(row.proxy_enabled), raw or None)


def get_meta_proxy_state() -> tuple[bool, str | None, str | None, int]:
    """Return (enabled, proxy_url, masked_display, generation). Fail-closed if enabled without valid URL."""
    with _PROXY_LOCK:
        enabled = _proxy_enabled
        url = _proxy_url
        masked = _proxy_masked
        gen = _proxy_generation

    if enabled and not url:
        raise ProxyConfigurationError(
            "Proxy đang bật nhưng cấu hình proxy bị trống hoặc không hợp lệ — "
            "hệ thống đã chặn kết nối trực tiếp để bảo vệ IP thật."
        )
    return enabled, url, masked, gen


def build_meta_httpx_kwargs() -> tuple[dict[str, Any], int, str | None]:
    """Return (httpx_kwargs, proxy_generation, masked_label) for all Facebook/Meta httpx clients.

    - When proxy is OFF: returns ({}, gen, None) so direct connections and test transports work unchanged.
    - When proxy is ON: returns ({"proxy": proxy_url, "trust_env": False}, gen, masked_label) — fail-closed.
    """
    enabled, url, masked, gen = get_meta_proxy_state()
    if enabled and url:
        return {"proxy": url, "trust_env": False}, gen, masked
    return {}, gen, None


def format_meta_proxy_network_error(exc: Exception, proxy_label: str | None, action_label: str) -> str:
    """Format network/proxy errors in clear Vietnamese while scrubbing any proxy password."""
    clean_err = sanitize_proxy_secrets(str(exc)).strip()
    exc_type = type(exc).__name__
    detail_text = f"{exc_type}: {clean_err}" if clean_err else f"{exc_type} (kết nối bị ngắt đột ngột)"
    low = clean_err.lower()
    if proxy_label:
        if "407" in low or "proxy authentication" in low:
            return (
                f"Proxy ({proxy_label}) từ chối xác thực (HTTP 407) khi {action_label} — "
                "kiểm tra lại Username/Password proxy (đã chặn gửi trực tiếp)."
            )
        if isinstance(exc, httpx.TimeoutException) or "timed out" in low or "timeout" in low:
            return (
                f"Timeout ({exc_type}) khi kết nối qua Proxy ({proxy_label}) lúc {action_label} — "
                "đã chặn gửi trực tiếp để bảo vệ IP thật."
            )
        return (
            f"Lỗi kết nối qua Proxy ({proxy_label}) khi {action_label} "
            f"(đã chặn gửi trực tiếp): {detail_text}"
        )
    if isinstance(exc, httpx.TimeoutException):
        return f"Hết thời gian kết nối khi {action_label} ({exc_type})."
    return f"Lỗi mạng khi {action_label} ({detail_text})."


async def test_outbound_proxy(raw_proxy: str, *, timeout: float = 15.0) -> ProxyTestResult:
    """Test an outbound HTTP/HTTPS proxy by verifying public IP and Meta Graph API reachability."""
    try:
        parsed = parse_proxy_string(raw_proxy)
    except ProxyConfigurationError as exc:
        return ProxyTestResult(
            ok=False,
            outbound_ip=None,
            latency_ms=None,
            meta_reachable=False,
            meta_latency_ms=None,
            proxy_masked=None,
            message=str(exc),
        )

    outbound_ip: str | None = None
    ip_latency_ms: int | None = None
    meta_reachable = False
    meta_latency_ms: int | None = None

    try:
        async with httpx.AsyncClient(
            proxy=parsed.proxy_url,
            trust_env=False,
            timeout=timeout,
            follow_redirects=True,
        ) as client:
            t0 = time.monotonic()
            ip_endpoints = [
                ("https://api.ipify.org?format=json", True),
                ("https://ifconfig.me/ip", False),
            ]
            last_ip_err: Exception | None = None
            for ep_url, is_json in ip_endpoints:
                try:
                    resp = await client.get(ep_url)
                    if resp.status_code == 200:
                        if is_json:
                            data = resp.json()
                            cand = str(data.get("ip") or "").strip()
                        else:
                            cand = resp.text.strip()
                        if cand:
                            outbound_ip = cand
                            ip_latency_ms = int(round((time.monotonic() - t0) * 1000))
                            break
                except Exception as exc:
                    last_ip_err = exc
                    continue

            if not outbound_ip:
                err_txt = (
                    format_meta_proxy_network_error(last_ip_err, parsed.masked_display, "kiểm tra IP Proxy")
                    if last_ip_err is not None
                    else f"Proxy ({parsed.masked_display}) không trả về IP đầu ra hợp lệ."
                )
                return ProxyTestResult(
                    ok=False,
                    outbound_ip=None,
                    latency_ms=None,
                    meta_reachable=False,
                    meta_latency_ms=None,
                    proxy_masked=parsed.masked_display,
                    message=err_txt,
                )

            # Check TLS + routing to graph.facebook.com through the exact same proxy
            t_meta = time.monotonic()
            try:
                r_meta = await client.get("https://graph.facebook.com/")
                meta_latency_ms = int(round((time.monotonic() - t_meta) * 1000))
                # Graph root returns HTTP 400 JSON error (missing endpoint/token) when reachable
                meta_reachable = r_meta.status_code < 500
            except Exception:
                meta_reachable = False

    except Exception as exc:
        return ProxyTestResult(
            ok=False,
            outbound_ip=None,
            latency_ms=None,
            meta_reachable=False,
            meta_latency_ms=None,
            proxy_masked=parsed.masked_display,
            message=format_meta_proxy_network_error(exc, parsed.masked_display, "kiểm tra Proxy"),
        )

    meta_note = (
        f"graph.facebook.com: OK ({meta_latency_ms} ms)"
        if meta_reachable
        else "graph.facebook.com: chưa phản hồi (kiểm tra lại proxy có chặn Facebook không)"
    )
    return ProxyTestResult(
        ok=True,
        outbound_ip=outbound_ip,
        latency_ms=ip_latency_ms,
        meta_reachable=meta_reachable,
        meta_latency_ms=meta_latency_ms,
        proxy_masked=parsed.masked_display,
        message=f"Kết nối Proxy thành công! IP đầu ra: {outbound_ip} ({ip_latency_ms} ms) · {meta_note}.",
    )

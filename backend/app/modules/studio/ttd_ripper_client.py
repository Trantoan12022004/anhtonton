from dataclasses import dataclass
import httpx

from app.core.config import get_electron_bridge_credentials

DEFAULT_TTD_RIPPER_URL = "https://ttdtools.site/ripper"


@dataclass
class TtdSessionInfo:
    bridge_connected: bool = False
    logged_in: bool = False
    cookie_count: int = 0
    ripper_url: str = DEFAULT_TTD_RIPPER_URL
    message: str = ""


@dataclass
class TtdRipPromptResult:
    ok: bool = False
    prompt: str | None = None
    logged_in: bool = False
    error_code: str | None = None
    error: str | None = None
    mode_selected: str = "1_part"


async def get_ttd_session_status(
    *, ripper_url: str = DEFAULT_TTD_RIPPER_URL
) -> TtdSessionInfo:
    bridge_url, bridge_token = get_electron_bridge_credentials()
    if not bridge_url or not bridge_token:
        return TtdSessionInfo(
            bridge_connected=False,
            logged_in=False,
            cookie_count=0,
            ripper_url=ripper_url,
            message="Cần mở ứng dụng Desktop (Electron) để sử dụng phiên đăng nhập TTD Ripper nội bộ.",
        )

    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            resp = await client.get(
                f"{bridge_url}/ttd/session",
                headers={"X-Bridge-Token": bridge_token},
            )
            if resp.status_code != 200:
                return TtdSessionInfo(
                    bridge_connected=True,
                    logged_in=False,
                    cookie_count=0,
                    ripper_url=ripper_url,
                    message=f"Không kiểm tra được phiên TTD Ripper (HTTP {resp.status_code}).",
                )
            data = resp.json()
            logged_in = bool(data.get("logged_in"))
            cookie_count = int(data.get("cookie_count") or 0)
            return TtdSessionInfo(
                bridge_connected=True,
                logged_in=logged_in,
                cookie_count=cookie_count,
                ripper_url=ripper_url,
                message=(
                    "Đã có phiên đăng nhập TTD Ripper — sẵn sàng lấy Prompt tự động."
                    if logged_in
                    else "Chưa đăng nhập ttdtools.site — bấm 'Đăng nhập TTD Ripper' để đăng nhập 1 lần trong app."
                ),
            )
    except Exception as exc:
        return TtdSessionInfo(
            bridge_connected=False,
            logged_in=False,
            cookie_count=0,
            ripper_url=ripper_url,
            message=f"Không kết nối được Electron Bridge cho TTD Ripper: {exc}",
        )


async def rip_prompt_via_ttd_bridge(
    reels_url: str,
    *,
    ripper_url: str = DEFAULT_TTD_RIPPER_URL,
    mode: str = "1_part",
    timeout_ms: int = 240000,
    show_window: bool = False,
) -> TtdRipPromptResult:
    bridge_url, bridge_token = get_electron_bridge_credentials()
    if not bridge_url or not bridge_token:
        return TtdRipPromptResult(
            ok=False,
            logged_in=False,
            error_code="BRIDGE_UNAVAILABLE",
            error="Electron Bridge chưa sẵn sàng — hãy mở app Desktop hoặc dán Prompt thủ công.",
        )

    http_timeout = max(35.0, (timeout_ms / 1000.0) + 15.0)
    try:
        async with httpx.AsyncClient(timeout=http_timeout) as client:
            resp = await client.post(
                f"{bridge_url}/ttd/rip-prompt",
                headers={
                    "X-Bridge-Token": bridge_token,
                    "Content-Type": "application/json",
                },
                json={
                    "reels_url": reels_url,
                    "ripper_url": ripper_url,
                    "mode": mode,
                    "timeout_ms": timeout_ms,
                    "show_window": show_window,
                },
            )
            data = resp.json() if resp.content else {}
            if resp.status_code != 200 or not data.get("ok"):
                return TtdRipPromptResult(
                    ok=False,
                    logged_in=bool(data.get("logged_in", False)),
                    error_code=str(data.get("error_code") or f"HTTP_{resp.status_code}"),
                    error=str(
                        data.get("error")
                        or f"TTD Ripper không trả về prompt (HTTP {resp.status_code})."
                    ),
                    mode_selected=str(data.get("mode_selected") or mode),
                )
            prompt_text = str(data.get("prompt") or "").strip()
            if not prompt_text:
                return TtdRipPromptResult(
                    ok=False,
                    logged_in=True,
                    error_code="EMPTY_PROMPT",
                    error="TTD Ripper hoàn tất nhưng không trích xuất được nội dung prompt.",
                )
            return TtdRipPromptResult(
                ok=True,
                prompt=prompt_text,
                logged_in=True,
                mode_selected=str(data.get("mode_selected") or mode),
            )
    except httpx.TimeoutException:
        return TtdRipPromptResult(
            ok=False,
            logged_in=True,
            error_code="TTD_TIMEOUT",
            error="Hết thời gian chờ TTD Ripper sinh prompt — bạn có thể bấm Rip lại hoặc bật 'Hiện cửa sổ TTD khi rip' để theo dõi.",
        )
    except Exception as exc:
        return TtdRipPromptResult(
            ok=False,
            logged_in=False,
            error_code="TTD_BRIDGE_ERROR",
            error=f"Lỗi gọi TTD Ripper Bridge: {exc}",
        )

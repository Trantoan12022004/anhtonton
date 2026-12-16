import asyncio
import sys
from pathlib import Path
import httpx
import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.proxy import format_meta_proxy_network_error
from app.modules.autopost.publisher import MetaReelsPublisher, classify_publish_error
from app.modules.facebook.graph_client import MetaGraphError, format_meta_http_error


def test_format_network_and_html_503_errors_are_human_readable() -> None:
    empty_net_exc = httpx.RemoteProtocolError("")
    msg = format_meta_proxy_network_error(empty_net_exc, None, "upload binary Reels lên Meta")
    assert "RemoteProtocolError" in msg
    assert not msg.rstrip().endswith(":")

    html_503 = (
        '<!DOCTYPE html><html lang="en" id="facebook">'
        "<head><title>Facebook | Error</title></head><body>Sorry</body></html>"
    )
    msg_503 = format_meta_http_error(503, html_503)
    assert "HTTP 503" in msg_503
    assert "<!DOCTYPE" not in msg_503
    assert "quá tải" in msg_503


def test_publisher_default_timeout_uses_240s_rw_and_30s_connect() -> None:
    pub = MetaReelsPublisher()
    assert pub.timeout == 240.0
    t = pub._build_timeout()
    assert t.connect == 30.0
    assert t.read == 240.0
    assert t.write == 240.0
    assert t.pool == 30.0


def test_publish_reel_retries_on_network_drop_and_503_html(tmp_path: Path) -> None:
    video_file = tmp_path / "sample.mp4"
    video_file.write_bytes(b"\x00\x00\x00\x20ftypisom" + b"A" * 4096)

    calls: list[str] = []
    start_count = 0
    upload_count = 0
    finish_count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal start_count, upload_count, finish_count
        url = str(request.url)
        if "rupload.facebook.com" in url:
            upload_count += 1
            calls.append(f"upload:{upload_count}")
            if upload_count == 1:
                raise httpx.RemoteProtocolError("")
            if upload_count == 2:
                return httpx.Response(
                    503,
                    text='<!DOCTYPE html><html id="facebook"><head><title>Facebook | Error</title></head></html>',
                )
            return httpx.Response(200, json={"success": True})

        body = request.content.decode("utf-8", errors="ignore")
        if "upload_phase=start" in body:
            start_count += 1
            calls.append(f"start:{start_count}")
            return httpx.Response(
                200,
                json={
                    "video_id": f"vid_{start_count}",
                    "upload_url": f"https://rupload.facebook.com/video-upload/v21.0/vid_{start_count}",
                },
            )
        if "upload_phase=finish" in body:
            finish_count += 1
            calls.append(f"finish:{finish_count}")
            if finish_count == 1:
                return httpx.Response(
                    503,
                    text='<!DOCTYPE html><html id="facebook"><head><title>Facebook | Error</title></head></html>',
                )
            return httpx.Response(200, json={"video_id": "vid_3", "post_id": "999_123"})
        return httpx.Response(404)

    async def _run():
        pub = MetaReelsPublisher(graph_version="v21.0", retry_delays=(0.0, 0.0))
        pub._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        try:
            return await pub.publish_reel(
                page_access_token="ptok_retry_test",
                fb_page_id="999",
                video_path=video_file,
                description="Test retry",
            )
        finally:
            await pub.aclose()

    result = asyncio.run(_run())
    assert result.fb_reel_id == "vid_3"
    assert result.fb_post_id == "999_123"
    assert calls == [
        "start:1",
        "upload:1",
        "start:2",
        "upload:2",
        "start:3",
        "upload:3",
        "finish:1",
        "finish:2",
    ]


def test_publish_reel_raises_clean_transient_error_after_exhausting_retries(tmp_path: Path) -> None:
    video_file = tmp_path / "sample2.mp4"
    video_file.write_bytes(b"\x00\x00\x00\x20ftypisom" + b"B" * 2048)

    upload_attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal upload_attempts
        if "rupload.facebook.com" in str(request.url):
            upload_attempts += 1
            return httpx.Response(
                503,
                text='<!DOCTYPE html><html id="facebook"><head><title>Facebook | Error</title></head></html>',
            )
        return httpx.Response(
            200,
            json={
                "video_id": "vid_503",
                "upload_url": "https://rupload.facebook.com/video-upload/v21.0/vid_503",
            },
        )

    async def _run():
        pub = MetaReelsPublisher(graph_version="v21.0", retry_delays=(0.0, 0.0))
        pub._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        try:
            await pub.publish_reel(
                page_access_token="ptok_503_exhaust",
                fb_page_id="999",
                video_path=video_file,
                description="Test 503 exhaust",
            )
        finally:
            await pub.aclose()

    with pytest.raises(MetaGraphError) as exc_info:
        asyncio.run(_run())

    err = exc_info.value
    assert upload_attempts == 3
    assert err.status_code == 503
    assert "<!DOCTYPE" not in err.message
    assert "HTTP 503" in err.message
    assert classify_publish_error(err) == "transient"


def test_publish_reel_does_not_retry_fatal_auth_or_rate_limit_errors(tmp_path: Path) -> None:
    video_file = tmp_path / "sample3.mp4"
    video_file.write_bytes(b"\x00\x00\x00\x20ftypisom" + b"C" * 1024)

    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(
            400,
            json={
                "error": {
                    "message": "Error validating access token",
                    "type": "OAuthException",
                    "code": 190,
                }
            },
        )

    async def _run():
        pub = MetaReelsPublisher(graph_version="v21.0", retry_delays=(0.0, 0.0))
        pub._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        try:
            await pub.publish_reel(
                page_access_token="ptok_auth_fail_test",
                fb_page_id="999",
                video_path=video_file,
                description="Test no retry on 190",
            )
        finally:
            await pub.aclose()

    with pytest.raises(MetaGraphError) as exc_info:
        asyncio.run(_run())

    assert attempts == 1
    assert exc_info.value.code == 190

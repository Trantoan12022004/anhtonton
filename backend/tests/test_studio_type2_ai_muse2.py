import asyncio
from pathlib import Path
import subprocess
import sys
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import get_settings
from app.core.database import Base, get_db
from app.main import create_app
from app.modules.media.downloader import DownloadResult, VideoDownloader, get_video_downloader
from app.modules.stories.cms_client import CmsApiClient, get_cms_client
from app.modules.stories.scraper import StoryHttpFetcher, get_story_fetcher
from app.modules.studio import ai_video_service, auto_pipeline
from app.modules.studio.dopie_client import (
    DopieApiError,
    DopieCreditsInfo,
    DopieEstimateResult,
    DopieGenerationState,
    DopieModelsServersResult,
    DopieServerInfo,
    _parse_catalog_model_to_server,
    _sort_muse2_servers_optimal,
    build_muse2_payload,
    build_muse2_payload_for_spec,
)
from app.modules.studio.fb_comment_extractor import CommentLinkResult
from app.modules.studio.ttd_ripper_client import TtdRipPromptResult, TtdSessionInfo


def _make_sample_mp4(output_path: Path, color: str = "0x4f46e5") -> None:
    cfg = get_settings()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        cfg.ffmpeg_path,
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"color=c={color}:s=360x640:d=0.6",
        "-f",
        "lavfi",
        "-i",
        "anullsrc=r=44100:cl=stereo",
        "-t",
        "0.6",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        str(output_path),
    ]
    res = subprocess.run(
        cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False
    )
    assert res.returncode == 0, f"FFmpeg sample failed: {res.stderr}"


class _FakeDownloader(VideoDownloader):
    def __init__(self, responses: dict[str, tuple[str, str]]) -> None:
        super().__init__()
        self.responses = responses

    async def download_highest_quality(
        self, url: str, output_dir: Path, stem_name: str, on_progress=None, cancel_event=None
    ) -> DownloadResult:
        _ = cancel_event
        title, caption = self.responses[url]
        out = (output_dir / f"{stem_name}.mp4").resolve()
        _make_sample_mp4(out, color="0x0ea5e9")
        if on_progress:
            on_progress(100.0, out.stat().st_size, out.stat().st_size)
        return DownloadResult(saved_path=out, title=title, caption=caption, source_id=stem_name)


class _FakeStoryFetcher(StoryHttpFetcher):
    def __init__(self, pages: dict[str, str]) -> None:
        self.pages = pages

    async def fetch_html(self, url: str, *, retries: int = 3, delay_seconds: float = 0.0) -> str:
        return self.pages[url]

    async def fetch_html_with_final_url(
        self, url: str, *, retries: int = 3, delay_seconds: float = 0.0
    ) -> tuple[str, str]:
        return self.pages[url], url

    async def download_image(self, url: str, dest_dir: Path, stem: str) -> Path | None:
        return None


class _FakeCmsClient(CmsApiClient):
    async def fetch_metadata(self, api_base_url: str, api_token: str, *, author: str | None = None) -> dict:
        return {"categories": [], "tags": [], "series": []}

    async def search_series(self, api_base_url: str, api_token: str, query_text: str | None = None) -> list[dict]:
        return []

    async def create_series(self, api_base_url: str, api_token: str, payload: dict) -> dict:
        return {
            "id": 91,
            "name": payload.get("title", "AI Story"),
            "slug": payload.get("slug", "ai-story"),
        }

    async def create_chapter_posts(self, api_base_url: str, api_token: str, payload: dict) -> list[dict]:
        slug_base = payload.get("permalink", "ai-story")
        return [
            {
                "postId": 901,
                "slug": f"{slug_base}-ch-1",
                "link": f"https://cms.example.com/{slug_base}-ch-1",
            }
        ]

    async def fetch_post_by_slug(self, api_base_url: str, api_token: str, slug: str) -> dict:
        return {
            "currentPostId": 901,
            "series_id": 91,
            "content": "<p>Chapter 1</p>",
            "prev_chapter": None,
            "next_chapter": None,
        }


class _FakeDopieClient:
    def __init__(self, *, fail_call_numbers: set[int] | None = None) -> None:
        self.fail_call_numbers = set(fail_call_numbers or set())
        self.create_calls: list[dict[str, Any]] = []
        self.poll_counts: dict[str, int] = {}
        self.cancelled_ids: list[str] = []
        self._counter = 0

    async def get_account_credits(self) -> DopieCreditsInfo:
        return DopieCreditsInfo(balance=50000.0, currency="VND", discount_percent=10.0, concurrency=15)

    async def get_muse2_servers(self, *, force_refresh: bool = False) -> DopieModelsServersResult:
        _ = force_refresh
        servers = _sort_muse2_servers_optimal(
            [
                DopieServerInfo(
                    model_id="muse-2",
                    server_id="sv60",
                    server_name="SV60",
                    display_name="SV60 - Muse Video 2",
                    status="healthy",
                    enabled=True,
                    maintenance=False,
                    min_price=1094.0,
                    price_10s=2734.0,
                    supported_resolutions=["720p", "1080p-upscale", "4k-upscale"],
                    supported_aspect_ratios=["9:16", "16:9", "1:1"],
                ),
                DopieServerInfo(
                    model_id="muse-video-2-0-3-30s-per-second",
                    server_id="sv28",
                    server_name="SV28",
                    display_name="SV28 - Muse Video 2.0 · 3-30s",
                    status="healthy",
                    enabled=True,
                    maintenance=False,
                    min_price=45.0,
                    price_10s=148.0,
                    duration_options=[3, 4, 5, 8, 10, 12, 15, 20, 30],
                    supported_resolutions=["720p", "1080p-upscale", "4k-upscale"],
                    supported_aspect_ratios=["9:16", "16:9", "1:1"],
                ),
                DopieServerInfo(
                    model_id="muse-2-s8-720p",
                    server_id="sv33",
                    server_name="SV33",
                    display_name="SV33 - Muse 2 Maintenance",
                    status="maintenance",
                    enabled=True,
                    maintenance=True,
                    min_price=10.0,
                    price_10s=10.0,
                ),
            ]
        )
        return DopieModelsServersResult(
            recommended_model_id=servers[0].model_id,
            recommended_server_id=servers[0].server_id,
            servers=servers,
        )

    async def get_model_servers(self, model: str = "muse-2") -> DopieModelsServersResult:
        _ = model
        return await self.get_muse2_servers()

    async def estimate_muse2(
        self,
        *,
        prompt: str,
        model: str = "auto",
        resolution: str = "720p",
        aspect_ratio: str = "9:16",
        duration: int = 10,
        server_id: str = "auto",
    ) -> DopieEstimateResult:
        _ = (prompt, resolution, aspect_ratio, duration)
        eff_model = "muse-video-2-0-3-30s-per-second" if model == "auto" else model
        eff_srv = "sv28" if server_id == "auto" else server_id
        return DopieEstimateResult(
            model=eff_model,
            server_id=eff_srv,
            server_name=f"{eff_srv.upper()} Muse 2",
            cost=4500.0,
            original_cost=5000.0,
            discount_percent=10.0,
            currency="VND",
        )

    async def create_muse2_generation(
        self,
        *,
        prompt: str,
        model: str = "auto",
        resolution: str = "720p",
        aspect_ratio: str = "9:16",
        duration: int = 10,
        server_id: str = "auto",
        idempotency_key: str | None = None,
    ) -> DopieGenerationState:
        self._counter += 1
        call_no = self._counter
        eff_model = "muse-video-2-0-3-30s-per-second" if model == "auto" else model
        eff_srv = "sv28" if server_id == "auto" else server_id
        self.create_calls.append(
            {
                "call_no": call_no,
                "model": eff_model,
                "prompt": prompt,
                "resolution": resolution,
                "aspect_ratio": aspect_ratio,
                "duration": duration,
                "server_id": eff_srv,
                "idempotency_key": idempotency_key,
            }
        )
        gen_id = f"gen-muse2-{call_no}"
        return DopieGenerationState(
            id=gen_id,
            code=f"M2-{call_no:03d}",
            model=eff_model,
            server_id=eff_srv,
            status="queued",
            progress=10.0,
            cost=4500.0,
            currency="VND",
        )

    async def get_generation(self, generation_id: str) -> DopieGenerationState:
        cnt = self.poll_counts.get(generation_id, 0) + 1
        self.poll_counts[generation_id] = cnt
        call_no = int(generation_id.rsplit("-", 1)[-1])
        if call_no in self.fail_call_numbers:
            return DopieGenerationState(
                id=generation_id,
                code=f"M2-{call_no:03d}",
                model="muse-2",
                server_id="sv60",
                status="failed",
                progress=30.0,
                cost=4500.0,
                refunded=True,
                error="GPU timeout on sv60",
            )
        if cnt == 1:
            return DopieGenerationState(
                id=generation_id,
                code=f"M2-{call_no:03d}",
                model="muse-2",
                server_id="sv60",
                status="processing",
                progress=55.0,
                cost=4500.0,
            )
        return DopieGenerationState(
            id=generation_id,
            code=f"M2-{call_no:03d}",
            model="muse-2",
            server_id="sv60",
            status="succeeded",
            progress=100.0,
            cost=4500.0,
            video_url=f"https://cdn.dopie.ai.vn/outputs/{generation_id}.mp4",
        )

    async def cancel_generation(self, generation_id: str) -> bool:
        self.cancelled_ids.append(generation_id)
        return True

    async def download_output_video(
        self, video_url: str, dest_path: Path, *, cancel_event=None
    ) -> Path:
        _ = (video_url, cancel_event)
        _make_sample_mp4(dest_path, color="0x7c3aed")
        return dest_path.resolve()


def _setup_test_app(tmp_path: Path, monkeypatch, fake_dopie: _FakeDopieClient):
    db_file = tmp_path / "type2_ai_muse2.db"
    media_dir = tmp_path / "media_root"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("MEDIA_DIR", str(media_dir))
    get_settings.cache_clear()

    engine = create_engine(
        f"sqlite:///{db_file.as_posix()}", connect_args={"check_same_thread": False}
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    app = create_app()

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db

    # Speed up polling and wire fake Dopie client
    monkeypatch.setattr(auto_pipeline, "AI_VIDEO_POLL_INTERVAL_SECONDS", 0.01)
    monkeypatch.setattr(auto_pipeline, "get_dopie_client", lambda *a, **kw: fake_dopie)
    monkeypatch.setattr(ai_video_service, "get_dopie_client", lambda *a, **kw: fake_dopie)

    async def _no_comment(*args, **kwargs):
        return CommentLinkResult(story_url=None, bridge_available=False)

    monkeypatch.setattr(auto_pipeline, "extract_story_url_from_facebook_comments", _no_comment)
    return app, TestingSessionLocal


def test_ai_video_settings_masking_dopie_status_and_estimate(tmp_path: Path, monkeypatch) -> None:
    # Strict payload validation for muse-2
    payload = build_muse2_payload(
        prompt="  Dramatic neon city rain scene  ",
        resolution="720p",
        aspect_ratio="9:16",
        duration=120,  # should clamp to 60
        server_id="sv60",
    )
    assert set(payload.keys()) == {
        "model",
        "server_id",
        "prompt",
        "mode",
        "resolution",
        "aspect_ratio",
        "duration",
    }
    assert payload["model"] == "muse-2"
    assert payload["mode"] == "create"
    assert payload["duration"] == 60

    fake_dopie = _FakeDopieClient()
    app, _ = _setup_test_app(tmp_path, monkeypatch, fake_dopie)

    async def _fake_ttd_status(*, ripper_url: str = "https://ttdtools.site/ripper"):
        return TtdSessionInfo(
            bridge_connected=True,
            logged_in=True,
            cookie_count=3,
            ripper_url=ripper_url,
            message="Đã đăng nhập",
        )

    monkeypatch.setattr(ai_video_service, "get_ttd_session_status", _fake_ttd_status)

    with TestClient(app) as client:
        # Initially unconfigured
        s0 = client.get("/api/v1/studio/ai-video/settings")
        assert s0.status_code == 200
        assert s0.json()["has_dopie_api_key"] is False

        # Save Dopie API key + defaults
        secret_key = "dk_live_super_secret_key_987654321"
        s1 = client.put(
            "/api/v1/studio/ai-video/settings",
            json={
                "dopie_api_key": secret_key,
                "dopie_default_server_id": "sv60",
                "dopie_default_resolution": "1080p-upscale",
                "dopie_default_duration": 12,
                "dopie_default_videos_per_prompt": 3,
            },
        )
        assert s1.status_code == 200
        body = s1.json()
        assert body["has_dopie_api_key"] is True
        assert body["dopie_api_key_masked"] is not None
        assert secret_key not in body["dopie_api_key_masked"]
        assert body["dopie_default_videos_per_prompt"] == 3

        # Dopie status returns credits & ALL servers ranked cheapest healthy first (sv28 before sv60, maintenance last)
        st = client.get("/api/v1/studio/ai-video/dopie/status")
        assert st.status_code == 200
        st_data = st.json()
        assert st_data["connected"] is True
        assert st_data["balance"] == 50000.0
        assert st_data["recommended_server_id"] == "sv28"
        assert st_data["recommended_model_id"] == "muse-video-2-0-3-30s-per-second"
        assert st_data["healthy_servers_count"] == 2
        assert st_data["total_servers_count"] == 3
        assert st_data["servers"][0]["server_id"] == "sv28"
        assert st_data["servers"][0]["is_recommended"] is True
        assert st_data["servers"][-1]["server_id"] == "sv33"

        # Cost estimate for 2 reels * 3 videos = 6 videos -> 27,000 <= 50,000
        est = client.post(
            "/api/v1/studio/ai-video/dopie/estimate",
            json={
                "reels_count": 2,
                "config": {
                    "model": "muse-2",
                    "server_id": "auto",
                    "resolution": "720p",
                    "aspect_ratio": "9:16",
                    "duration": 10,
                    "videos_per_prompt": 3,
                    "ripper_mode": "1_part",
                },
            },
        )
        assert est.status_code == 200
        est_data = est.json()
        assert est_data["total_videos"] == 6
        assert est_data["total_estimated_cost"] == 27000.0
        assert est_data["sufficient_balance"] is True

        # TTD session status
        ttd = client.get("/api/v1/studio/ai-video/ttd/status")
        assert ttd.status_code == 200
        assert ttd.json()["logged_in"] is True


def test_type2_ai_muse2_end_to_end_k2_auto_attach(tmp_path: Path, monkeypatch) -> None:
    fake_dopie = _FakeDopieClient()
    app, _ = _setup_test_app(tmp_path, monkeypatch, fake_dopie)

    reel_url = "https://www.facebook.com/reel/88001122"
    story_url = "https://fable-test.example.com/blog/muse2-story"
    fake_html = """
    <html><head><title>Moonlight Secret</title></head><body>
      <article>
        <h1>Moonlight Secret</h1>
        <p>Chapter 1: First Encounter</p>
        <p>Under the pouring rain, she recognized the voice she had not heard in ten years.</p>
      </article>
    </body></html>
    """

    app.dependency_overrides[get_video_downloader] = lambda: _FakeDownloader(
        {reel_url: ("Moonlight Reel", f"A secret revealed tonight\nRead more: {story_url}")}
    )
    app.dependency_overrides[get_story_fetcher] = lambda: _FakeStoryFetcher({story_url: fake_html})
    app.dependency_overrides[get_cms_client] = lambda: _FakeCmsClient()

    rip_calls: list[dict[str, Any]] = []

    async def _fake_rip(url: str, *, ripper_url: str, mode: str, show_window: bool = False):
        rip_calls.append({"url": url, "mode": mode, "show_window": show_window})
        return TtdRipPromptResult(
            ok=True,
            prompt="Cinematic 9:16 vertical storytelling scene in pouring rain, emotional close-up, warm streetlamp glow.",
            logged_in=True,
            mode_selected=mode,
        )

    monkeypatch.setattr(auto_pipeline, "rip_prompt_via_ttd_bridge", _fake_rip)

    with TestClient(app) as client:
        # Configure CMS + Dopie key
        client.patch(
            "/api/v1/stories/config",
            json={
                "api_base_url": "https://cms.example.com/api",
                "api_token": "cms-token",
                "auto_download_images": False,
                "auto_translate_en": False,
            },
        )
        client.put(
            "/api/v1/studio/ai-video/settings",
            json={"dopie_api_key": "dk_live_test_key_123456"},
        )

        res = client.post(
            "/api/v1/studio/jobs/auto-pipeline?inline=true",
            json={
                "reels_urls": [reel_url],
                "preset_ids": [],
                "pipeline_mode": "caption_only_wait_video",
                "pause_before_scrape": False,
                "ai_video_enabled": True,
                "ai_pause_before_generate": False,
                "ai_video_config": {
                    "model": "muse-2",
                    "server_id": "auto",
                    "resolution": "720p",
                    "aspect_ratio": "9:16",
                    "duration": 10,
                    "videos_per_prompt": 2,
                    "ripper_mode": "1_part",
                },
            },
        )
        assert res.status_code == 202, res.text
        job = res.json()
        assert job["status"] == "completed"
        assert job["ai_video_enabled"] is True
        assert job["completed_items"] == 1

        item = job["items"][0]
        assert item["status"] == "completed"
        assert item["ai_prompt_source"] == "ttd_ripper"
        assert "pouring rain" in (item["ai_prompt"] or "")
        assert len(item["ai_generations"]) == 2
        assert all(g["status"] == "completed" for g in item["ai_generations"])
        assert all(g["content_item_id"] is not None for g in item["ai_generations"])
        assert all(Path(g["output_video_path"]).is_file() for g in item["ai_generations"])

        # TTD called once in 1_part mode; Dopie called twice with distinct Idempotency-Keys
        assert len(rip_calls) == 1
        assert rip_calls[0]["mode"] == "1_part"
        assert len(fake_dopie.create_calls) == 2
        idem_keys = {c["idempotency_key"] for c in fake_dopie.create_calls}
        assert len(idem_keys) == 2

        # Verify ContentSource automatically transitioned to "ready" with 2 attached ContentItems
        sources = client.get("/api/v1/content/sources").json()["sources"]
        assert len(sources) == 1
        src = sources[0]
        assert src["id"] == item["content_source_id"]
        assert src["status"] == "ready"
        assert src["video_count"] == 2
        assert src["ready_video_count"] == 2
        assert len(src["items"]) == 2
        assert all("Muse 2" in (ci["preset_name"] or "") for ci in src["items"])

        # Excel export works for completed AI videos
        xl = client.get(f"/api/v1/studio/jobs/auto-pipeline/{job['id']}/export-excel")
        assert xl.status_code == 200
        assert len(xl.content) > 500


def test_type2_ai_muse2_fallback_and_partial_retry_no_duplicate(
    tmp_path: Path, monkeypatch
) -> None:
    # Second create call fails; third create call (the retry of variant #2) succeeds!
    fake_dopie = _FakeDopieClient(fail_call_numbers={2})
    app, _ = _setup_test_app(tmp_path, monkeypatch, fake_dopie)

    reel_url = "https://www.facebook.com/reel/99002233"
    story_url = "https://fable-test.example.com/blog/retry-story"
    fake_html = """
    <html><head><title>Retry Story</title></head><body>
      <article><h1>Retry Story</h1><p>Chapter 1</p><p>Story content body here.</p></article>
    </body></html>
    """
    app.dependency_overrides[get_video_downloader] = lambda: _FakeDownloader(
        {reel_url: ("Retry Reel", f"Caption\n{story_url}")}
    )
    app.dependency_overrides[get_story_fetcher] = lambda: _FakeStoryFetcher({story_url: fake_html})
    app.dependency_overrides[get_cms_client] = lambda: _FakeCmsClient()

    # TTD Ripper fails first (user not logged in) -> pauses cleanly at waiting_ai_prompt
    async def _fail_rip(*args, **kwargs):
        return TtdRipPromptResult(
            ok=False,
            logged_in=False,
            error_code="TTD_LOGIN_REQUIRED",
            error="Chưa đăng nhập ttdtools.site/ripper.",
        )

    monkeypatch.setattr(auto_pipeline, "rip_prompt_via_ttd_bridge", _fail_rip)

    with TestClient(app) as client:
        client.patch(
            "/api/v1/stories/config",
            json={
                "api_base_url": "https://cms.example.com/api",
                "api_token": "cms-token",
                "auto_download_images": False,
                "auto_translate_en": False,
            },
        )
        client.put(
            "/api/v1/studio/ai-video/settings",
            json={"dopie_api_key": "dk_live_test_key_654321"},
        )

        start = client.post(
            "/api/v1/studio/jobs/auto-pipeline?inline=true",
            json={
                "reels_urls": [reel_url],
                "preset_ids": [],
                "pipeline_mode": "caption_only_wait_video",
                "ai_video_enabled": True,
                "ai_video_config": {
                    "model": "muse-2",
                    "videos_per_prompt": 2,
                    "resolution": "720p",
                    "aspect_ratio": "9:16",
                    "duration": 8,
                },
            },
        )
        assert start.status_code == 202
        job = start.json()
        assert job["status"] == "waiting_input"
        item = job["items"][0]
        assert item["status"] == "waiting_ai_prompt"
        assert item["content_source_id"] is not None

        # User pastes manual prompt -> resume runs K=2; variant #1 succeeds, variant #2 fails
        res1 = client.post(
            f"/api/v1/studio/jobs/auto-pipeline/items/{item['id']}/resume?inline=true",
            json={"ai_prompt": "Manual dramatic vertical 9:16 prompt for muse 2"},
        )
        assert res1.status_code == 200
        it1 = res1.json()
        assert it1["status"] == "failed"
        assert it1["ai_prompt_source"] == "manual"
        assert len(it1["ai_generations"]) == 2
        v1 = next(g for g in it1["ai_generations"] if g["variant_index"] == 1)
        v2 = next(g for g in it1["ai_generations"] if g["variant_index"] == 2)
        assert v1["status"] == "completed"
        assert v1["content_item_id"] is not None
        assert v2["status"] == "failed"
        assert v2["refunded"] is True
        assert len(fake_dopie.create_calls) == 2

        # User clicks "Tạo lại video lỗi" -> ONLY variant #2 is retried!
        res2 = client.post(
            f"/api/v1/studio/jobs/auto-pipeline/items/{item['id']}/resume?inline=true",
            json={"retry_failed_variants_only": True},
        )
        assert res2.status_code == 200
        it2 = res2.json()
        assert it2["status"] == "completed"
        assert len(fake_dopie.create_calls) == 3  # NOT 4! Variant #1 was NOT re-created
        assert fake_dopie.create_calls[2]["idempotency_key"].endswith("-v2-r1")

        # ContentSource has exactly 2 attached ContentItems (no duplicates)
        sources = client.get("/api/v1/content/sources").json()["sources"]
        assert sources[0]["video_count"] == 2
        assert sources[0]["ready_video_count"] == 2
        assert sources[0]["status"] == "ready"


def test_type2_ai_muse2_cancel_calls_dopie_cancel(tmp_path: Path, monkeypatch) -> None:
    fake_dopie = _FakeDopieClient()
    app, SessionMaker = _setup_test_app(tmp_path, monkeypatch, fake_dopie)

    with TestClient(app) as client:
        client.put(
            "/api/v1/studio/ai-video/settings",
            json={"dopie_api_key": "dk_live_cancel_test_key"},
        )

    # Seed a running job with a queued Dopie generation_id and call cancel_auto_pipeline_job
    from app.modules.studio.models import StudioAutoItem, StudioAutoJob
    import json

    async def _run_cancel():
        with SessionMaker() as db:
            job = StudioAutoJob(
                batch_slug="auto-cancel-test",
                status="running",
                preset_ids_json="[]",
                ai_video_enabled=True,
                total_items=1,
                output_dir=str(tmp_path),
            )
            db.add(job)
            db.flush()
            it = StudioAutoItem(
                job_id=job.id,
                index_number=1,
                reels_url="https://www.facebook.com/reel/555",
                status="generating_ai_video",
                checkpoint_stage="generate_ai_video",
                ai_generations_json=json.dumps(
                    [
                        {
                            "variant_index": 1,
                            "idempotency_key": "k1",
                            "generation_id": "gen-queued-777",
                            "status": "queued",
                            "progress": 10.0,
                        }
                    ]
                ),
            )
            db.add(it)
            db.commit()

            out = auto_pipeline.cancel_auto_pipeline_job(db, job.id)
            assert out.status == "cancelled"
            assert out.items[0].ai_generations[0].status == "cancelled"
            auto_pipeline._auto_cancel_events.pop(job.id, None)
            auto_pipeline._auto_pause_requested.discard(job.id)

        # Yield to event loop so scheduled cancel task runs
        await asyncio.sleep(0.05)

    asyncio.run(_run_cancel())
    assert "gen-queued-777" in fake_dopie.cancelled_ids


def test_dynamic_muse2_payload_builder_across_server_schemas() -> None:
    # 1. SV28 schema: mode="t2v", enum string duration, audio="sound", upscale4k="goc", skips only_if file_url
    sv28_spec = _parse_catalog_model_to_server(
        {
            "id": "muse-video-2-0-3-30s-per-second",
            "server_id": "sv28",
            "server_name": "SV28",
            "display_name": "SV28 - Muse Video 2.0",
            "server_status": "healthy",
            "enabled": True,
            "maintenance": False,
            "pricing": {
                "currency": "VND",
                "min_price": 45,
                "default_price": 45,
                "items": [{"label": "3s", "price": 45}, {"label": "10s", "price": 148}],
            },
            "params": [
                {"name": "prompt", "type": "string", "required": True, "max": 30000},
                {
                    "name": "mode",
                    "type": "enum",
                    "required": True,
                    "default": "ref",
                    "options": [{"value": "ref"}, {"value": "i2v"}, {"value": "t2v"}],
                },
                {
                    "name": "image_url",
                    "type": "file_url",
                    "required": True,
                    "only_if": {"param": "mode", "in": ["i2v"]},
                },
                {
                    "name": "duration",
                    "type": "enum",
                    "required": True,
                    "default": "3",
                    "options": [{"value": "3"}, {"value": "5"}, {"value": "10"}, {"value": "15"}],
                },
                {
                    "name": "aspect_ratio",
                    "type": "enum",
                    "required": True,
                    "default": "9:16",
                    "options": [{"value": "9:16"}, {"value": "16:9"}],
                },
                {
                    "name": "audio",
                    "type": "enum",
                    "required": True,
                    "default": "sound",
                    "options": [{"value": "sound"}, {"value": "none"}],
                },
                {
                    "name": "upscale4k",
                    "type": "enum",
                    "required": False,
                    "default": "goc",
                    "options": [{"value": "goc"}, {"value": "1080p"}, {"value": "4k"}],
                },
            ],
        }
    )
    assert sv28_spec is not None
    assert sv28_spec.price_10s == 148.0
    assert sv28_spec.duration_is_continuous is False
    assert sv28_spec.duration_summary == "3s/5s/10s/15s"
    p_sv28 = build_muse2_payload_for_spec(
        sv28_spec,
        prompt="Vertical drama scene",
        resolution="1080p-upscale",
        aspect_ratio="9:16",
        duration=11,  # snaps to closest option "10"
    )
    assert p_sv28 == {
        "model": "muse-video-2-0-3-30s-per-second",
        "server_id": "sv28",
        "mode": "t2v",
        "prompt": "Vertical drama scene",
        "duration": "10",
        "aspect_ratio": "9:16",
        "audio": "sound",
        "upscale4k": "1080p",
    }

    # 2. SV51 fixed-duration schema: no duration param, no mode param
    sv51_spec = _parse_catalog_model_to_server(
        {
            "id": "muse-video-pro",
            "server_id": "sv51",
            "server_name": "SV51",
            "server_status": "healthy",
            "enabled": True,
            "pricing": {"min_price": 203, "default_price": 203},
            "params": [
                {"name": "prompt", "type": "string", "required": True, "max": 4000},
                {
                    "name": "aspect_ratio",
                    "type": "enum",
                    "required": True,
                    "default": "9:16",
                    "options": [{"value": "9:16"}, {"value": "16:9"}],
                },
                {
                    "name": "upscale4k",
                    "type": "enum",
                    "required": False,
                    "default": "goc",
                    "options": [{"value": "goc"}, {"value": "1080p"}],
                },
            ],
        }
    )
    assert sv51_spec is not None
    assert sv51_spec.supports_duration is False
    p_sv51 = build_muse2_payload_for_spec(
        sv51_spec, prompt="Fixed 10s scene", resolution="720p", aspect_ratio="9:16", duration=10
    )
    assert p_sv51 == {
        "model": "muse-video-pro",
        "server_id": "sv51",
        "prompt": "Fixed 10s scene",
        "aspect_ratio": "9:16",
        "upscale4k": "goc",
    }
    assert "duration" not in p_sv51
    assert "mode" not in p_sv51


def test_type2_ai_muse2_retry_reuses_timed_out_succeeded_generation_without_recharging(
    tmp_path: Path, monkeypatch
) -> None:
    """If local polling timed out (>20m) but video later succeeded on Dopie, retry downloads it with 0 new create calls."""
    import json
    from app.modules.studio.models import StudioAutoItem, StudioAutoJob

    class _SucceededExistingDopie(_FakeDopieClient):
        async def get_generation(self, generation_id: str) -> DopieGenerationState:
            return DopieGenerationState(
                id=generation_id,
                code="M2-OLD",
                model="muse-video-2-0-3-30s-per-second",
                server_id="sv28",
                status="succeeded",
                progress=100.0,
                cost=148.0,
                video_url=f"https://cdn.dopie.ai.vn/outputs/{generation_id}.mp4",
            )

    fake_dopie = _SucceededExistingDopie()
    app, SessionMaker = _setup_test_app(tmp_path, monkeypatch, fake_dopie)

    sample_src = tmp_path / "src_reel.mp4"
    _make_sample_mp4(sample_src, color="0x0ea5e9")

    with TestClient(app) as client:
        client.put(
            "/api/v1/studio/ai-video/settings",
            json={"dopie_api_key": "dk_live_reuse_test_key"},
        )

        with SessionMaker() as db:
            job = StudioAutoJob(
                batch_slug="auto-reuse-test",
                status="failed",
                preset_ids_json="[]",
                ai_video_enabled=True,
                ai_video_config_json=json.dumps(
                    {
                        "model": "auto",
                        "server_id": "auto",
                        "resolution": "720p",
                        "aspect_ratio": "9:16",
                        "duration": 10,
                        "videos_per_prompt": 1,
                        "ripper_mode": "1_part",
                    }
                ),
                total_items=1,
                output_dir=str(tmp_path),
            )
            db.add(job)
            db.flush()
            it = StudioAutoItem(
                job_id=job.id,
                index_number=1,
                reels_url="https://www.facebook.com/reel/1514497557282694",
                status="failed",
                checkpoint_stage="generate_ai_video",
                downloaded_video_path=str(sample_src),
                first_chapter_url="https://cms.example.com/ch-1",
                final_caption="Caption\nhttps://cms.example.com/ch-1",
                ai_prompt="Cinematic vertical prompt",
                ai_prompt_source="ttd_ripper",
                ai_generations_json=json.dumps(
                    [
                        {
                            "variant_index": 1,
                            "idempotency_key": "att-auto-1-1-v1",
                            "generation_id": "gen-already-done-26m",
                            "status": "failed",
                            "error_message": "Hết thời gian chờ Dopie Muse 2 hoàn thành video #1 (> 20 phút).",
                            "progress": 45.0,
                        }
                    ]
                ),
            )
            db.add(it)
            db.commit()
            item_id = it.id

        res = client.post(
            f"/api/v1/studio/jobs/auto-pipeline/items/{item_id}/resume?inline=true",
            json={"retry_failed_variants_only": True},
        )
        assert res.status_code == 200, res.text
        updated = res.json()
        assert updated["status"] == "completed"
        assert len(fake_dopie.create_calls) == 0  # ZERO new create calls -> NO double charge!
        assert updated["ai_generations"][0]["generation_id"] == "gen-already-done-26m"
        assert updated["ai_generations"][0]["status"] == "completed"
        assert updated["ai_generations"][0]["content_item_id"] is not None
        assert Path(updated["ai_generations"][0]["output_video_path"]).is_file()

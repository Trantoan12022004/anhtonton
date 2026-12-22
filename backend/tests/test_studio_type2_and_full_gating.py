from datetime import datetime, timedelta, timezone
from pathlib import Path
import subprocess
import sys

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import Settings, get_settings
from app.core.database import Base, get_db
from app.main import create_app
from app.modules.license import service as license_service
from app.modules.license.entitlements import canonicalize_entitlements_json, resolve_entitlements_dict
from app.modules.license.sheets_license_client import compute_license_hmac_v2
from app.modules.media.downloader import DownloadResult, VideoDownloader, get_video_downloader
from app.modules.stories.cms_client import CmsApiClient, get_cms_client
from app.modules.stories.scraper import StoryHttpFetcher, get_story_fetcher


def _make_sample_video(output_path: Path, color: str = "0x0ea5e9") -> None:
    cfg = get_settings()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        cfg.ffmpeg_path,
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"color=c={color}:s=360x640:d=1.0",
        "-f",
        "lavfi",
        "-i",
        "anullsrc=r=44100:cl=stereo",
        "-t",
        "1.0",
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
    assert res.returncode == 0, f"FFmpeg sample generation failed: {res.stderr}"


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
        _make_sample_video(out)
        if on_progress:
            on_progress(100.0, out.stat().st_size, out.stat().st_size)
        return DownloadResult(saved_path=out, title=title, caption=caption, source_id=stem_name)


class _FakeStoryFetcher(StoryHttpFetcher):
    def __init__(self, pages: dict[str, str]) -> None:
        self.pages = pages

    async def fetch_html(self, url: str, *, retries: int = 3, delay_seconds: float = 0.0) -> str:
        if url not in self.pages:
            raise RuntimeError(f"404 Not Found: {url}")
        return self.pages[url]

    async def fetch_html_with_final_url(
        self, url: str, *, retries: int = 3, delay_seconds: float = 0.0
    ) -> tuple[str, str]:
        return await self.fetch_html(url, retries=retries, delay_seconds=delay_seconds), url

    async def download_image(self, url: str, dest_dir: Path, stem: str) -> Path | None:
        return None


class _FakeCmsClient(CmsApiClient):
    async def fetch_metadata(self, api_base_url: str, api_token: str, *, author: str | None = None) -> dict:
        return {"categories": [], "tags": [], "series": []}

    async def search_series(self, api_base_url: str, api_token: str, query_text: str | None = None) -> list[dict]:
        return []

    async def create_series(self, api_base_url: str, api_token: str, payload: dict) -> dict:
        return {
            "id": 77,
            "name": payload.get("title", "Secret Ring"),
            "slug": payload.get("slug", "secret-ring"),
        }

    async def create_chapter_posts(self, api_base_url: str, api_token: str, payload: dict) -> list[dict]:
        slug_base = payload.get("permalink", "secret-ring")
        return [
            {
                "postId": 701,
                "slug": f"{slug_base}-ch-1",
                "link": f"https://cms.example.com/{slug_base}-ch-1",
            }
        ]

    async def fetch_post_by_slug(self, api_base_url: str, api_token: str, slug: str) -> dict:
        return {
            "currentPostId": 701,
            "series_id": 77,
            "content": "<p>Chapter 1</p>",
            "prev_chapter": None,
            "next_chapter": None,
        }


def test_option2_type2_end_to_end_waiting_resume_attach_and_export(tmp_path: Path, monkeypatch) -> None:
    db_file = tmp_path / "type2_e2e.db"
    media_dir = tmp_path / "media_root"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("MEDIA_DIR", str(media_dir))
    get_settings.cache_clear()

    engine = create_engine(
        f"sqlite:///{db_file.as_posix()}", connect_args={"check_same_thread": False}
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    reel_with_link = "https://www.facebook.com/reel/220001"
    reel_no_link = "https://www.facebook.com/reel/1162444373269846"
    story_url = "https://fable-test.example.com/blog/ten-year-secret"
    fake_html = """
    <html><head><title>A 10-Year Secret</title></head><body>
      <article>
        <h1>A 10-Year Secret</h1>
        <p>Chapter 1: The Wedding Ring</p>
        <p>She laughed while her old classmate crossed the line, never expecting what he would do next.</p>
        <p>When he quietly removed his ring and placed it on the table, the entire dining room froze.</p>
      </article>
    </body></html>
    """

    app = create_app()

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_video_downloader] = lambda: _FakeDownloader(
        {
            reel_with_link: (
                "1.6M views · 35K reactions | Auto Link Reel",
                f"Unforgettable twist!\nRead here: {story_url}",
            ),
            reel_no_link: (
                "1.6M views · 35K reactions | My Wife Laughed When Her Old Classmate Crossed the Line",
                "My Wife Laughed When Her Old Classmate Crossed the Line — But When I Took Off My Wedding Ring, a 10-Year Secret Began to Unravel.\n#RelationshipDrama",
            ),
        }
    )
    app.dependency_overrides[get_story_fetcher] = lambda: _FakeStoryFetcher({story_url: fake_html})
    app.dependency_overrides[get_cms_client] = lambda: _FakeCmsClient()

    # Disable real external HTTP call for comment extractor in unit test
    from app.modules.studio import auto_pipeline
    from app.modules.studio.fb_comment_extractor import CommentLinkResult

    async def _no_comment_link(*args, **kwargs):
        return CommentLinkResult(story_url=None, bridge_available=False)

    monkeypatch.setattr(auto_pipeline, "extract_story_url_from_facebook_comments", _no_comment_link)

    try:
        with TestClient(app) as client:
            client.patch(
                "/api/v1/stories/config",
                json={
                    "api_base_url": "https://cms.example.com/api",
                    "api_token": "test-secret-token",
                    "auto_download_images": False,
                    "auto_translate_en": False,
                },
            )

            # Start Option 2 Kiểu 2 (caption_only_wait_video) with 0 presets
            start_res = client.post(
                "/api/v1/studio/jobs/auto-pipeline?inline=true",
                json={
                    "reels_urls": [reel_with_link, reel_no_link],
                    "preset_ids": [],
                    "pipeline_mode": "caption_only_wait_video",
                    "pause_before_scrape": False,
                },
            )
            assert start_res.status_code == 202, start_res.text
            job = start_res.json()
            assert job["preset_ids"] == []
            assert job["status"] == "waiting_input"
            assert job["completed_items"] == 1
            assert job["waiting_items"] == 1

            item_ok = next(it for it in job["items"] if it["reels_url"] == reel_with_link)
            item_wait = next(it for it in job["items"] if it["reels_url"] == reel_no_link)

            # Item 1 completed Kiểu 2: ContentSource created, no rendered_outputs, final_caption composed
            assert item_ok["status"] == "completed"
            assert item_ok["rendered_outputs"] == []
            assert item_ok["content_source_id"] is not None
            assert "cms.example.com" in (item_ok["final_caption"] or "")
            assert story_url not in (item_ok["final_caption"] or "")

            # Item 2 paused at waiting_story_url (caption had no link)
            assert item_wait["status"] == "waiting_story_url"
            assert item_wait["downloaded_video_path"]
            assert Path(item_wait["downloaded_video_path"]).is_file()

            # Resume Item 2 manually with a Chapter 1 URL directly (skip_scrape=True)
            resume_res = client.post(
                f"/api/v1/studio/jobs/auto-pipeline/items/{item_wait['id']}/resume?inline=true",
                json={
                    "first_chapter_url": "https://cms.example.com/manual-ch-1",
                    "skip_scrape": True,
                },
            )
            assert resume_res.status_code == 200, resume_res.text
            resumed = resume_res.json()
            assert resumed["status"] == "completed"
            assert resumed["rendered_outputs"] == []
            assert resumed["content_source_id"] is not None
            assert (resumed["final_caption"] or "").endswith("\nhttps://cms.example.com/manual-ch-1")
            assert "My Wife Laughed" in (resumed["final_caption"] or "")

            # Verify both ContentSources appear in Tab Content with origin_mode=type2_caption_only
            sources_res = client.get("/api/v1/content/sources")
            assert sources_res.status_code == 200
            sources = sources_res.json()["sources"]
            assert len(sources) == 2
            for src in sources:
                assert src["origin_mode"] == "type2_caption_only"
                assert src["status"] == "waiting_video"
                assert src["sample_video_path"] and Path(src["sample_video_path"]).is_file()

            # Attach 2 custom edited videos to the Kiểu 2 ContentSource
            edit_v1 = tmp_path / "edited_exports" / "ban_dung_1.mp4"
            edit_v2 = tmp_path / "edited_exports" / "ban_dung_2.mp4"
            _make_sample_video(edit_v1, "0x10b981")
            _make_sample_video(edit_v2, "0xf59e0b")

            attach_res = client.post(
                f"/api/v1/content/sources/{resumed['content_source_id']}/attach-videos",
                json={
                    "video_paths": [str(edit_v1), str(edit_v2)],
                    "preset_name": "Tu dung CapCut",
                },
            )
            assert attach_res.status_code == 200, attach_res.text
            attached_payload = attach_res.json()
            assert len(attached_payload["created_items"]) == 2
            for ci in attached_payload["created_items"]:
                assert ci["source_id"] == resumed["content_source_id"]
                assert ci["first_chapter_url"] == "https://cms.example.com/manual-ch-1"
                assert "My Wife Laughed" in ci["caption"]

            # Export Excel & Bundle for the Kiểu 2 Auto job must both succeed cleanly
            excel_res = client.get(f"/api/v1/studio/jobs/auto-pipeline/{job['id']}/export-excel")
            assert excel_res.status_code == 200
            assert len(excel_res.content) > 500

            bundle_dir = tmp_path / "bundle_out"
            bundle_res = client.post(
                f"/api/v1/studio/jobs/auto-pipeline/{job['id']}/export-bundle",
                json={"target_dir": str(bundle_dir), "prefix_sequence": True},
            )
            assert bundle_res.status_code == 200, bundle_res.text
            bdata = bundle_res.json()
            assert bdata["total_rows"] == 2
            assert bdata["skipped_no_video_count"] == 2
            assert Path(bdata["excel_path"]).is_file()
    finally:
        engine.dispose()
        get_settings.cache_clear()


def test_option1_and_type2_strictly_gated_to_studio_full_mode(tmp_path: Path, monkeypatch) -> None:
    db_file = tmp_path / "full_gating.db"
    engine = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False},
        future=True,
    )
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(
        bind=engine, autoflush=False, autocommit=False, expire_on_commit=False
    )

    secret = "full-gate-option1-type2-secret"
    machine_id = "ART-FULL-GATE-001"
    now = datetime.now(timezone.utc)

    def _iso(dt: datetime) -> str:
        return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")

    class _TierClient:
        def __init__(self) -> None:
            self.tier = "pro"
            self.plan_code = "pro_30d"
            self.custom_ent: dict | None = None

        async def fetch_status(self, sheet_url, machine_id, app_edition, app_version):
            _ = (sheet_url, app_edition, app_version)
            st = _iso(now)
            act = _iso(now - timedelta(days=1))
            exp = _iso(now + timedelta(days=29))
            ent = resolve_entitlements_dict(self.tier, self.custom_ent)
            ent_json = canonicalize_entitlements_json(self.tier, ent)
            sig = compute_license_hmac_v2(
                secret=secret,
                machine_id=machine_id,
                status="active",
                plan_code=self.plan_code,
                tier=self.tier,
                entitlements_canonical=ent_json,
                activated_at=act,
                expires_at=exp,
                revoked_at="",
                server_time=st,
            )
            return {
                "ok": True,
                "server_time": st,
                "sig_version": 2,
                "license": {
                    "machine_id": machine_id,
                    "status": "active",
                    "plan_code": self.plan_code,
                    "plan_name": self.plan_code,
                    "plan_days": 30,
                    "tier": self.tier,
                    "activated_at": act,
                    "expires_at": exp,
                    "revoked_at": "",
                },
                "tier": self.tier,
                "entitlements": ent,
                "entitlements_json": ent_json,
                "signature": sig,
            }

        async def report_usage(self, sheet_url, payload):
            return {"ok": True}

    fake_lic = _TierClient()
    enforced_settings = Settings(
        app_edition="lite",
        app_version="2.0.1-lite",
        license_sheet_url="https://script.google.com/macros/s/fake/exec",
        license_signing_secret=secret,
        license_enforcement_enabled=True,
        license_offline_grace_hours=24,
        license_check_cache_seconds=120,
    )
    monkeypatch.setattr(license_service, "get_settings", lambda: enforced_settings)
    monkeypatch.setattr(license_service, "get_license_sheet_client", lambda: fake_lic)
    monkeypatch.setattr(license_service, "get_machine_identity", lambda: (machine_id, "TEST-PC"))

    app = create_app()

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db

    try:
        with TestClient(app) as client:
            # 1. Pro tier (Lite): Option 1 & Option 2 Kiểu 2 MUST return 403 FULL_FEATURES_REQUIRED
            for tier, plan_code in (("trial", "trial_1d"), ("basic", "basic_30d"), ("pro", "pro_30d")):
                fake_lic.tier = tier
                fake_lic.plan_code = plan_code
                fake_lic.custom_ent = None
                st = client.get("/api/v1/license/status?force=true").json()
                assert st["full_features_enabled"] is False

                r_opt1 = client.get("/api/v1/studio/jobs/batch")
                assert r_opt1.status_code == 403
                assert r_opt1.json()["detail"]["code"] == "FULL_FEATURES_REQUIRED"

                r_type2 = client.post(
                    "/api/v1/studio/jobs/auto-pipeline",
                    json={
                        "reels_urls": ["https://www.facebook.com/reel/1162444373269846"],
                        "preset_ids": [],
                        "pipeline_mode": "caption_only_wait_video",
                    },
                )
                assert r_type2.status_code == 403
                assert r_type2.json()["detail"]["code"] == "FULL_FEATURES_REQUIRED"

            # 2. Studio tier toggled to Lite (allow_full_features=False): STILL blocked 403
            fake_lic.tier = "studio"
            fake_lic.plan_code = "studio_30d"
            fake_lic.custom_ent = {"allow_full_features": False}
            st_studio_lite = client.get("/api/v1/license/status?force=true").json()
            assert st_studio_lite["full_features_enabled"] is False

            assert client.get("/api/v1/studio/jobs/batch").status_code == 403
            r_t2_sl = client.post(
                "/api/v1/studio/jobs/auto-pipeline",
                json={
                    "reels_urls": ["https://www.facebook.com/reel/1162444373269846"],
                    "preset_ids": [],
                    "pipeline_mode": "caption_only_wait_video",
                },
            )
            assert r_t2_sl.status_code == 403
            assert r_t2_sl.json()["detail"]["code"] == "FULL_FEATURES_REQUIRED"

            # 3. Studio tier with Full enabled (default): Option 1 GET returns 200 and Kiểu 2 passes license gate
            fake_lic.custom_ent = {"allow_full_features": True}
            st_studio_full = client.get("/api/v1/license/status?force=true").json()
            assert st_studio_full["full_features_enabled"] is True

            assert client.get("/api/v1/studio/jobs/batch").status_code == 200
            # Verify Kiểu 2 passes Full-feature check (only hits validation for empty/invalid URL, NOT 403)
            r_t2_full_check = client.post(
                "/api/v1/studio/jobs/auto-pipeline",
                json={
                    "reels_urls": ["not-a-valid-url"],
                    "preset_ids": [],
                    "pipeline_mode": "caption_only_wait_video",
                },
            )
            assert r_t2_full_check.status_code == 400
    finally:
        engine.dispose()
        get_settings.cache_clear()

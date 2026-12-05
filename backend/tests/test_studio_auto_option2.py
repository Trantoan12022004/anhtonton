from pathlib import Path
import re
import subprocess
import sys
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import get_settings
from app.core.database import Base, get_db
from app.main import create_app
from app.modules.media.downloader import (
    DownloadResult,
    VideoDownloadError,
    VideoDownloader,
    get_video_downloader,
)
from app.modules.stories.cms_client import CmsApiClient, get_cms_client
from app.modules.stories.scraper import StoryHttpFetcher, get_story_fetcher
from app.modules.studio.auto_pipeline import (
    compose_final_caption,
    extract_story_url_from_caption,
)


def _make_sample_video(output_path: Path) -> None:
    cfg = get_settings()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        cfg.ffmpeg_path,
        "-y",
        "-f",
        "lavfi",
        "-i",
        "color=c=0x7c3aed:s=360x640:d=1.0",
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
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    assert res.returncode == 0, f"FFmpeg sample generation failed: {res.stderr}"


class FakeDownloader(VideoDownloader):
    def __init__(self, responses: dict[str, tuple[str, str] | Exception]) -> None:
        super().__init__()
        self.responses = responses

    async def download_highest_quality(
        self, url: str, output_dir: Path, stem_name: str, on_progress=None
    ) -> DownloadResult:
        entry = self.responses[url]
        if isinstance(entry, Exception):
            raise entry
        title, caption = entry
        out = (output_dir / f"{stem_name}.mp4").resolve()
        _make_sample_video(out)
        if on_progress:
            on_progress(100.0, out.stat().st_size, out.stat().st_size)
        return DownloadResult(saved_path=out, title=title, caption=caption, source_id=stem_name)


class FakeStoryFetcher(StoryHttpFetcher):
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


class FakeCmsClient(CmsApiClient):
    def __init__(self) -> None:
        self.existing_series: list[dict] = []
        self.posts_by_slug: dict[str, dict] = {}

    async def fetch_metadata(self, api_base_url: str, api_token: str, *, author: str | None = None) -> dict:
        return {"categories": [], "tags": [], "series": self.existing_series}

    async def search_series(self, api_base_url: str, api_token: str, query_text: str | None = None) -> list[dict]:
        return self.existing_series

    async def create_series(self, api_base_url: str, api_token: str, payload: dict) -> dict:
        rec = {
            "id": 99,
            "name": payload.get("title", "The Hidden Heir"),
            "slug": payload.get("slug", "the-hidden-heir"),
        }
        self.existing_series.append(rec)
        return rec

    async def create_chapter_posts(self, api_base_url: str, api_token: str, payload: dict) -> list[dict]:
        slug_base = payload.get("permalink", "the-hidden-heir")
        series_id = payload.get("series_id", 99)
        count = max(1, payload.get("content", "").count("<h2>CHAPTER "))
        created = []
        for i in range(1, count + 1):
            slug = f"{slug_base}-ch-{i}"
            pid = 500 + i
            created.append(
                {
                    "postId": pid,
                    "slug": slug,
                    "link": f"https://cms.example.com/{slug}",
                }
            )
        for idx, item in enumerate(created):
            self.posts_by_slug[item["slug"]] = {
                "currentPostId": item["postId"],
                "series_id": series_id,
                "content": f"<p>Chapter {idx + 1}</p>",
                "prev_chapter": created[idx - 1]["slug"] if idx > 0 else None,
                "next_chapter": created[idx + 1]["slug"] if idx + 1 < len(created) else None,
            }
        return created

    async def fetch_post_by_slug(self, api_base_url: str, api_token: str, slug: str) -> dict:
        return self.posts_by_slug[slug]


def test_caption_url_extraction_and_final_caption_composition():
    cap = (
        "She thought the wedding was real, until she saw his secret text!\n"
        "Read full story here: https://l.facebook.com/l.php?u=https%3A%2F%2Ftreeiq.net%2Fhidden-heir-ch-1%2F\n"
        "#drama #story"
    )
    extracted = extract_story_url_from_caption(cap)
    assert extracted == "https://treeiq.net/hidden-heir-ch-1/"

    final_cap = compose_final_caption(cap, "https://cms.example.com/the-hidden-heir-ch-1")
    assert "treeiq.net" not in final_cap
    assert "l.facebook.com" not in final_cap
    assert "She thought the wedding was real" in final_cap
    assert final_cap.endswith("\nhttps://cms.example.com/the-hidden-heir-ch-1")


def test_option2_auto_pipeline_full_flow_pause_resume_and_download_failure(
    tmp_path, monkeypatch
):
    db_file = tmp_path / "auto_opt2_test.db"
    media_dir = tmp_path / "media"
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

    reel_auto_ok = "https://www.facebook.com/reel/1001"
    reel_missing_link = "https://www.facebook.com/reel/1002"
    reel_dl_fail = "https://www.facebook.com/reel/1003"
    story_ch1_url = "https://treeiq.net/the-hidden-heir-chapter-1/"

    fake_html = """
    <html><head><title>The Hidden Heir - Chapter 1</title></head>
    <body>
      <article>
        <h1 class="entry-title">The Hidden Heir - Chapter 1</h1>
        <div class="entry-content">
          <p>Chapter 1: Midnight Vow</p>
          <p>She walked out of the ballroom without looking back, leaving the diamond ring on the table.</p>
          <p>Everyone stared in stunned silence as the doors swung shut behind her.</p>
        </div>
      </article>
    </body></html>
    """

    fake_dl = FakeDownloader(
        {
            reel_auto_ok: (
                "Reels Story 1",
                f"Unbelievable plot twist at the wedding!\nFull link: {story_ch1_url}",
            ),
            reel_missing_link: (
                "Reels Story 2",
                "Amazing story without any URL inside caption!",
            ),
            reel_dl_fail: VideoDownloadError("Private or unavailable Reels video"),
        }
    )
    fake_fetcher = FakeStoryFetcher({story_ch1_url: fake_html})
    fake_cms = FakeCmsClient()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_video_downloader] = lambda: fake_dl
    app.dependency_overrides[get_story_fetcher] = lambda: fake_fetcher
    app.dependency_overrides[get_cms_client] = lambda: fake_cms

    with TestClient(app) as client:
        # Configure Story CMS token & disable NVENC for fast headless test
        client.patch(
            "/api/v1/stories/config",
            json={
                "api_base_url": "https://cms.example.com/api",
                "api_token": "test-secret-token",
                "auto_download_images": False,
                "auto_translate_en": False,
            },
        )
        client.patch("/api/v1/studio/settings", json={"use_nvenc": False})

        p1 = client.post("/api/v1/studio/presets", json={"name": "Style One", "zoom_percent": 108.0})
        p2 = client.post("/api/v1/studio/presets", json={"name": "Style Two", "zoom_percent": 115.0})
        pid1, pid2 = p1.json()["id"], p2.json()["id"]

        # Start Option 2 Auto Pipeline with 3 Reels x 2 Presets
        resp = client.post(
            "/api/v1/studio/jobs/auto-pipeline?inline=true",
            json={
                "reels_urls": [reel_auto_ok, reel_missing_link, reel_dl_fail],
                "preset_ids": [pid1, pid2],
                "pause_before_scrape": False,
            },
        )
        assert resp.status_code == 202, resp.text
        job = resp.json()
        assert job["status"] == "waiting_input"
        assert job["completed_items"] == 1
        assert job["waiting_items"] == 1
        assert job["failed_items"] == 1

        it1, it2, it3 = job["items"]

        # Item 1: Full auto succeeded end-to-end -> 2 rendered videos + 2 Content items
        assert it1["status"] == "completed"
        assert it1["extracted_story_url"] == story_ch1_url
        assert it1["first_chapter_url"] == "https://cms.example.com/the-hidden-heir-ch-1"
        assert it1["total_chapters"] == 1
        assert len(it1["rendered_outputs"]) == 2
        assert all(o["status"] == "completed" and o["content_item_id"] is not None for o in it1["rendered_outputs"])
        assert story_ch1_url not in (it1["final_caption"] or "")
        assert (it1["final_caption"] or "").endswith("https://cms.example.com/the-hidden-heir-ch-1")

        # Item 2: Missing link in caption -> paused at waiting_story_url
        assert it2["status"] == "waiting_story_url"
        assert it2["extracted_story_url"] is None
        assert it2["downloaded_video_path"] is not None

        # Item 3: Download failed -> stopped immediately at download_failed
        assert it3["status"] == "download_failed"
        assert "Private or unavailable" in (it3["error_message"] or "")

        # Now user supplies manual Chapter 1 link for Item 2 and clicks Resume!
        res_resume = client.post(
            f"/api/v1/studio/jobs/auto-pipeline/items/{it2['id']}/resume?inline=true",
            json={
                "first_chapter_url": "https://manual.example.com/story-2/chapter-1",
                "total_chapters": 25,
                "skip_scrape": True,
            },
        )
        assert res_resume.status_code == 200, res_resume.text
        it2_done = res_resume.json()
        assert it2_done["status"] == "completed"
        assert len(it2_done["rendered_outputs"]) == 2
        assert (it2_done["final_caption"] or "").endswith(
            "https://manual.example.com/story-2/chapter-1"
        )

        # Verify Tab Content now holds 4 independent Option 2 rows (2 for Reel 1 + 2 for Reel 2)
        content_res = client.get(f"/api/v1/content?batch_id={job['batch_slug']}").json()
        assert content_res["summary"]["option2_count"] == 4
        assert len(content_res["items"]) == 4
        for ci in content_res["items"]:
            assert ci["origin_mode"] == "option2_auto"
            assert ci["video_exists"] is True
            assert re.fullmatch(r"\d{8}_\d{6}\.mp4", ci["video_filename"])
            assert re.fullmatch(r"\d{8}_\d{6}", ci["title"])
            assert ci["original_video_exists"] is True
            assert ci["original_stream_url"] is not None
            assert ci["first_chapter_url"] in {
                "https://cms.example.com/the-hidden-heir-ch-1",
                "https://manual.example.com/story-2/chapter-1",
            }
            assert ci["first_chapter_url"] in ci["caption"]

        # Job status should now be partial (2 completed, 1 download_failed, 0 waiting)
        final_job = client.get(f"/api/v1/studio/jobs/auto-pipeline/{job['id']}").json()
        assert final_job["status"] == "partial"
        assert final_job["completed_items"] == 2
        assert final_job["waiting_items"] == 0
        assert final_job["failed_items"] == 1

        # Verify Type 2 (caption_only_wait_video) + translate_to_en=False persisted on job
        resp_t2 = client.post(
            "/api/v1/studio/jobs/auto-pipeline?inline=true",
            json={
                "reels_urls": [reel_auto_ok],
                "preset_ids": [],
                "pipeline_mode": "caption_only_wait_video",
                "pause_before_scrape": False,
                "translate_to_en": False,
            },
        )
        assert resp_t2.status_code == 202, resp_t2.text
        job_t2 = resp_t2.json()
        assert job_t2["status"] == "completed"
        assert job_t2["translate_to_en"] is False
        assert job_t2["completed_items"] == 1
        assert job_t2["items"][0]["rendered_outputs"] == []

        sources_res = client.get("/api/v1/content/sources?status=waiting_video").json()
        assert sources_res["summary"]["waiting_video_count"] >= 1
        t2_src = sources_res["sources"][0]
        assert t2_src["origin_mode"] == "type2_caption_only"
        assert t2_src["sample_video_exists"] is True
        assert t2_src["first_chapter_url"].startswith("https://cms.example.com/the-hidden-heir")
        assert t2_src["video_count"] == 0

    engine.dispose()
    get_settings.cache_clear()


def test_option2_respects_settings_concurrency_and_serializes_heavy_ai(tmp_path, monkeypatch):
    import threading
    import time
    from app.modules.studio import auto_pipeline
    from app.modules.studio.ai_queue import acquire_heavy_ai_slot
    from app.modules.studio.render_engine import RenderVideoResult
    from app.modules.studio.subtitle_engine import WordTiming

    db_file = tmp_path / "auto_opt2_conc.db"
    media_dir = tmp_path / "media"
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

    r1 = "https://www.facebook.com/reel/800001"
    r2 = "https://www.facebook.com/reel/800002"
    r3 = "https://www.facebook.com/reel/800003"
    s1 = "https://rawstory.example.com/parallel-1"
    s2 = "https://rawstory.example.com/parallel-2"
    s3 = "https://rawstory.example.com/parallel-3"
    html_tpl = """
    <html><head><title>Parallel Story</title></head><body>
    <h1>Parallel Story</h1><p>Read chapter 1: Hello world!</p>
    </body></html>
    """

    fake_dl = FakeDownloader(
        {
            r1: ("Reel 1", f"Story 1\n{s1}"),
            r2: ("Reel 2", f"Story 2\n{s2}"),
            r3: ("Reel 3", f"Story 3\n{s3}"),
        }
    )
    fake_fetcher = FakeStoryFetcher({s1: html_tpl, s2: html_tpl, s3: html_tpl})
    fake_cms = FakeCmsClient()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_video_downloader] = lambda: fake_dl
    app.dependency_overrides[get_story_fetcher] = lambda: fake_fetcher
    app.dependency_overrides[get_cms_client] = lambda: fake_cms

    metrics_lock = threading.Lock()
    active_render = 0
    peak_render = 0
    active_ai = 0
    peak_ai = 0

    def fake_transcribe(_video_path, model_size="small.en", speed=1.0):
        nonlocal active_ai, peak_ai
        with metrics_lock:
            active_ai += 1
            peak_ai = max(peak_ai, active_ai)
        time.sleep(0.06)
        with metrics_lock:
            active_ai -= 1
        return [WordTiming(word="story", start=0.0, end=0.5)]

    def fake_render(*, input_video, output_video, spec, **kwargs):
        nonlocal active_render, peak_render, active_ai, peak_ai
        if spec.enhance_mode == "ai_realesrgan":
            with acquire_heavy_ai_slot():
                with metrics_lock:
                    active_ai += 1
                    peak_ai = max(peak_ai, active_ai)
                time.sleep(0.06)
                with metrics_lock:
                    active_ai -= 1

        with metrics_lock:
            active_render += 1
            peak_render = max(peak_render, active_render)
        time.sleep(0.12)
        with metrics_lock:
            active_render -= 1

        output_video.parent.mkdir(parents=True, exist_ok=True)
        output_video.write_bytes(input_video.read_bytes())
        return RenderVideoResult(
            output_path=output_video,
            subtitle_segments_count=1 if spec.subtitle_enabled else 0,
            encoder_used="libx264",
        )

    monkeypatch.setattr(auto_pipeline, "transcribe_video_to_words", fake_transcribe)
    monkeypatch.setattr(auto_pipeline, "render_video_with_preset", fake_render)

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
        upd = client.patch(
            "/api/v1/studio/settings",
            json={"use_nvenc": False, "max_concurrent_video_jobs": 3},
        )
        assert upd.status_code == 200
        assert upd.json()["max_concurrent_video_jobs"] == 3

        p1 = client.post(
            "/api/v1/studio/presets",
            json={"name": "AI + Sub Preset", "subtitle_enabled": True, "enhance_mode": "ai_realesrgan"},
        )
        p2 = client.post(
            "/api/v1/studio/presets",
            json={"name": "Color Only Preset", "zoom_percent": 110.0},
        )
        assert p1.status_code == 201 and p2.status_code == 201
        pid1, pid2 = p1.json()["id"], p2.json()["id"]

        resp = client.post(
            "/api/v1/studio/jobs/auto-pipeline?inline=true",
            json={
                "reels_urls": [r1, r2, r3],
                "preset_ids": [pid1, pid2],
                "pause_before_scrape": False,
            },
        )
        assert resp.status_code == 202, resp.text
        job = resp.json()
        assert job["status"] == "completed"
        assert job["max_concurrency"] == 3
        assert job["completed_items"] == 3
        assert peak_render >= 2
        assert peak_ai == 1

        content_res = client.get(f"/api/v1/content?batch_id={job['batch_slug']}").json()
        assert len(content_res["items"]) == 6
        filenames = [it["video_filename"] for it in content_res["items"]]
        assert len(set(filenames)) == 6
        assert all(re.fullmatch(r"\d{8}_\d{6}\.mp4", fn) for fn in filenames)

    engine.dispose()
    get_settings.cache_clear()


def test_auto_pipeline_preserves_scraped_info_when_cms_publish_fails(tmp_path: Path, monkeypatch):
    from app.modules.studio import auto_pipeline

    db_file = tmp_path / "auto_opt2_cms_err.db"
    media_dir = tmp_path / "media"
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

    reel_url = "https://www.facebook.com/reel/900001"
    story_url = "https://fable-src.example.com/blog/the-cup"
    html_2ch = """
    <html><head><title>She Ripped the Coffee</title></head><body>
    <article>
      <h1>She Ripped the Coffee</h1>
      <p>Chapter 1</p>
      <p>On a rainy Tuesday morning she walked into the restaurant and took the cup away cleanly.</p>
      <p>Chapter 2</p>
      <p>Everyone stared in silence as the truth behind the betrayal came out into the open.</p>
    </article>
    </body></html>
    """

    class BrokenPublishCmsClient(FakeCmsClient):
        async def create_series(self, api_base_url: str, api_token: str, payload: dict) -> dict:
            raise RuntimeError("Attempted to send a sync request with an AsyncClient instance.")

    fake_dl = FakeDownloader({reel_url: ("Coffee Reel", f"Read here\n{story_url}")})
    fake_fetcher = FakeStoryFetcher({story_url: html_2ch})
    fake_cms = BrokenPublishCmsClient()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_video_downloader] = lambda: fake_dl
    app.dependency_overrides[get_story_fetcher] = lambda: fake_fetcher
    app.dependency_overrides[get_cms_client] = lambda: fake_cms
    monkeypatch.setattr(auto_pipeline, "transcribe_video_to_words", lambda *a, **kw: [])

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
        p_res = client.post("/api/v1/studio/presets", json={"name": "Simple Preset"})
        assert p_res.status_code == 201
        pid = p_res.json()["id"]

        resp = client.post(
            "/api/v1/studio/jobs/auto-pipeline?inline=true",
            json={
                "reels_urls": [reel_url],
                "preset_ids": [pid],
                "pause_before_scrape": False,
            },
        )
        assert resp.status_code == 202, resp.text
        job = resp.json()
        item = job["items"][0]
        assert item["status"] == "waiting_chapter_url"
        assert item["scraped_story_id"] is not None
        assert item["total_chapters"] >= 1
        assert item["story_title"] == "She Ripped the Coffee"
        assert (item["error_message"] or "").startswith("[Lỗi đăng CMS]")
        assert "nhưng đăng lên CMS gặp lỗi" in (item["progress_message"] or "")
        assert "Cào truyện gặp lỗi" not in (item["progress_message"] or "")

    engine.dispose()
    get_settings.cache_clear()

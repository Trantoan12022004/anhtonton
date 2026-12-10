import asyncio
from io import BytesIO
import json
from pathlib import Path
import sys
import time
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import get_settings
from app.core.database import Base, get_db
from app.main import create_app
from app.modules.content.models import ContentItem, ContentSource
from app.modules.media.downloader import DownloadResult, VideoDownloader, get_video_downloader
from app.modules.stories.cms_client import CmsApiClient, get_cms_client
from app.modules.stories.scraper import StoryHttpFetcher, get_story_fetcher
from app.modules.studio import auto_pipeline
from app.modules.studio.models import StudioAutoItem, StudioAutoJob
from app.modules.studio.render_engine import RenderVideoResult


class FakeSlowDownloader(VideoDownloader):
    def __init__(self, delay_first: float = 0.0) -> None:
        super().__init__()
        self.delay_first = delay_first
        self.calls: list[str] = []

    async def download_highest_quality(
        self, url: str, output_dir: Path, stem_name: str, on_progress=None, cancel_event=None
    ) -> DownloadResult:
        self.calls.append(url)
        if self.delay_first > 0 and len(self.calls) == 1:
            await asyncio.sleep(self.delay_first)
        output_dir.mkdir(parents=True, exist_ok=True)
        out = output_dir / f"{stem_name}.mp4"
        out.write_bytes(b"fake-source-reel-bytes")
        num = url.rsplit("/", 1)[-1]
        return DownloadResult(
            saved_path=out,
            title=f"Reel {num}",
            caption=f"Caption for story {num}\nhttps://demo.story.test/s-{num}",
            source_id=num,
        )


class FakeSimpleFetcher(StoryHttpFetcher):
    async def fetch_html(self, url: str, *, retries: int = 3, delay_seconds: float = 0.0) -> str:
        slug = url.rsplit("/", 1)[-1]
        return f"""
        <html><head><title>Story {slug}</title></head>
        <body><article><h1>Chapter 1</h1>
        <p>Enough English words for chapter 1 of story {slug} so scraper parses cleanly without translation.</p>
        </article></body></html>
        """

    async def fetch_html_with_final_url(
        self, url: str, *, retries: int = 3, delay_seconds: float = 0.0
    ) -> tuple[str, str]:
        return await self.fetch_html(url, retries=retries, delay_seconds=delay_seconds), url


class FakeCmsClient(CmsApiClient):
    def __init__(self) -> None:
        self.existing_series: list[dict] = []
        self.posts_by_slug: dict[str, dict] = {}
        self._seq = 100

    async def fetch_metadata(self, api_base_url: str, api_token: str, *, author: str | None = None) -> dict:
        return {"categories": [], "tags": [], "series": self.existing_series}

    async def search_series(self, api_base_url: str, api_token: str, query_text: str | None = None) -> list[dict]:
        return self.existing_series

    async def create_series(self, api_base_url: str, api_token: str, payload: dict) -> dict:
        self._seq += 1
        rec = {
            "id": self._seq,
            "name": payload.get("title", f"Series {self._seq}"),
            "slug": payload.get("slug", f"series-{self._seq}"),
        }
        self.existing_series.append(rec)
        return rec

    async def create_chapter_posts(self, api_base_url: str, api_token: str, payload: dict) -> list[dict]:
        slug_base = payload.get("permalink", f"story-{self._seq}")
        series_id = payload.get("series_id", self._seq)
        slug = f"{slug_base}-ch-1"
        pid = self._seq * 10
        created = [{"postId": pid, "slug": slug, "link": f"https://cms.demo.test/{slug}"}]
        self.posts_by_slug[slug] = {
            "currentPostId": pid,
            "series_id": series_id,
            "content": "<p>Chapter 1</p>",
            "prev_chapter": None,
            "next_chapter": None,
        }
        return created

    async def fetch_post_by_slug(self, api_base_url: str, api_token: str, slug: str) -> dict:
        return self.posts_by_slug[slug]


def test_concurrency_up_to_8_keeps_hardware_recommendation(tmp_path: Path, monkeypatch):
    db_file = tmp_path / "conc8.db"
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

    app.dependency_overrides[get_db] = override_get_db

    with TestClient(app) as client:
        r_sys = client.get("/api/v1/system/settings")
        assert r_sys.status_code == 200
        hw = r_sys.json()["hardware"]
        assert hw["max_allowed_concurrent_jobs"] == 8
        assert 1 <= hw["recommended_concurrent_jobs"] <= 3

        # User can save 8 concurrent threads
        r_upd = client.patch("/api/v1/system/settings", json={"max_concurrent_video_jobs": 8})
        assert r_upd.status_code == 200
        assert r_upd.json()["max_concurrent_video_jobs"] == 8

        # Values above 8 rejected by validation
        r_bad = client.patch("/api/v1/system/settings", json={"max_concurrent_video_jobs": 9})
        assert r_bad.status_code == 422


def test_auto_pipeline_graceful_pause_resume_auto_excel_and_cancel(tmp_path: Path, monkeypatch):
    db_file = tmp_path / "auto_pause.db"
    media_dir = tmp_path / "media"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("MEDIA_DIR", str(media_dir))
    get_settings.cache_clear()

    engine = create_engine(
        f"sqlite:///{db_file.as_posix()}", connect_args={"check_same_thread": False}
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    fake_dl = FakeSlowDownloader(delay_first=0.45)
    fake_ft = FakeSimpleFetcher()
    fake_cms = FakeCmsClient()

    render_calls: list[str] = []

    def fake_render(*, input_video, output_video, spec, **kwargs):
        render_calls.append(f"{Path(input_video).name}->{Path(output_video).name}")
        Path(output_video).parent.mkdir(parents=True, exist_ok=True)
        Path(output_video).write_bytes(b"rendered-mp4-data")
        return RenderVideoResult(
            output_path=Path(output_video),
            subtitle_segments_count=0,
            encoder_used="libx264",
        )

    monkeypatch.setattr(auto_pipeline, "render_video_with_preset", fake_render)
    monkeypatch.setattr(auto_pipeline, "transcribe_video_to_words", lambda *a, **kw: [])

    app = create_app()

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_video_downloader] = lambda: fake_dl
    app.dependency_overrides[get_story_fetcher] = lambda: fake_ft
    app.dependency_overrides[get_cms_client] = lambda: fake_cms

    with TestClient(app) as client:
        # Configure CMS token & create project + preset
        client.patch(
            "/api/v1/stories/config",
            json={"api_token": "test-token-1234", "auto_download_images": False},
        )
        proj = client.post("/api/v1/content/projects", json={"name": "Auto Project"}).json()
        preset = client.post("/api/v1/studio/presets", json={"name": "Fast Preset"}).json()

        # 1. Start background Auto Job with 3 Reels, 1 thread
        r_start = client.post(
            "/api/v1/studio/jobs/auto-pipeline",
            json={
                "reels_urls": [
                    "https://www.facebook.com/reel/1001",
                    "https://www.facebook.com/reel/1002",
                    "https://www.facebook.com/reel/1003",
                ],
                "preset_ids": [preset["id"]],
                "pipeline_mode": "render_with_presets",
                "pause_before_scrape": False,
                "translate_to_en": False,
                "max_concurrency": 1,
                "max_chapters": 5,
                "project_id": proj["id"],
            },
        )
        assert r_start.status_code == 202, r_start.text
        job_id = r_start.json()["id"]

        # Wait briefly so item 1 starts downloading, then request Graceful Pause
        time.sleep(0.12)
        r_pause = client.post(f"/api/v1/studio/jobs/auto-pipeline/{job_id}/pause")
        assert r_pause.status_code == 200
        assert r_pause.json()["status"] in ("pausing", "paused")

        # Poll until graceful pause finishes active item 1 and enters 'paused'
        paused_job = None
        for _ in range(60):
            cur = client.get(f"/api/v1/studio/jobs/auto-pipeline/{job_id}").json()
            if cur["status"] == "paused":
                paused_job = cur
                break
            time.sleep(0.08)

        assert paused_job is not None, "Job did not settle into paused state"
        assert paused_job["completed_items"] == 1
        assert paused_job["paused_items"] == 2
        assert paused_job["items"][0]["status"] == "completed"
        assert paused_job["items"][1]["status"] == "paused"
        assert paused_job["items"][2]["status"] == "paused"
        assert len(fake_dl.calls) == 1

        # 2. Resume job inline -> runs only items 2 & 3, never re-downloads item 1
        fake_dl.delay_first = 0.0
        r_resume = client.post(
            f"/api/v1/studio/jobs/auto-pipeline/{job_id}/resume?inline=true",
            json={"max_concurrency": 2},
        )
        assert r_resume.status_code == 200, r_resume.text
        done_job = r_resume.json()
        assert done_job["status"] == "completed"
        assert done_job["completed_items"] == 3
        assert done_job["max_concurrency"] == 2
        assert len(fake_dl.calls) == 3  # 1 before pause + 2 after resume

        # 3. Auto-generated Excel in output_dir exists & matches all 3 rendered videos
        excel_path_str = done_job["excel_export_path"]
        assert excel_path_str
        excel_path = Path(excel_path_str)
        assert excel_path.is_file()
        wb = load_workbook(excel_path)
        ws = wb.active
        assert ws is not None
        assert ws.max_row == 4  # 1 header + 3 completed videos
        assert ws.cell(row=2, column=12).value == "Auto Project"

        # 4. Also verify download endpoint & bundle export endpoint
        r_dl_xl = client.get(f"/api/v1/studio/jobs/auto-pipeline/{job_id}/export-excel")
        assert r_dl_xl.status_code == 200
        wb2 = load_workbook(BytesIO(r_dl_xl.content))
        assert wb2.active is not None and wb2.active.max_row == 4

        bundle_out = tmp_path / "auto_bundle"
        r_bun = client.post(
            f"/api/v1/studio/jobs/auto-pipeline/{job_id}/export-bundle",
            json={"target_dir": str(bundle_out), "prefix_sequence": True},
        )
        assert r_bun.status_code == 200
        assert r_bun.json()["exported_videos_count"] == 3
        assert len(list(bundle_out.glob("00*.mp4"))) == 3

        # 5. Verify orphaned recovery + incremental preset resume (no duplicate ContentSource/Preset)
        preset2 = client.post("/api/v1/studio/presets", json={"name": "Second Preset"}).json()
        with TestingSessionLocal() as db:
            src_vid = media_dir / "source_recovered.mp4"
            src_vid.write_bytes(b"src-bytes")
            out_p1 = media_dir / "already_done_p1.mp4"
            out_p1.write_bytes(b"p1-bytes")

            existing_src = ContentSource(
                project_id=proj["id"],
                title="Recovered Story",
                caption="Recovered cap\nhttps://cms.demo.test/rec-ch1",
                first_chapter_url="https://cms.demo.test/rec-ch1",
                sample_video_path=str(src_vid),
                origin_mode="option2_auto",
                status="ready",
            )
            db.add(existing_src)
            db.flush()

            orphan_job = StudioAutoJob(
                batch_slug="auto-orphan-test",
                status="running",
                preset_ids_json=json.dumps([preset["id"], preset2["id"]]),
                project_id=proj["id"],
                total_items=1,
                completed_items=0,
                waiting_items=0,
                failed_items=0,
                max_concurrency=2,
                output_dir=str((tmp_path / "orphan_out").resolve()),
            )
            db.add(orphan_job)
            db.flush()

            orphan_item = StudioAutoItem(
                job_id=orphan_job.id,
                index_number=1,
                reels_url="https://www.facebook.com/reel/9999",
                status="rendering",
                checkpoint_stage="render",
                content_source_id=existing_src.id,
                downloaded_video_path=str(src_vid),
                reels_caption="Recovered cap",
                story_title="Recovered Story",
                first_chapter_url="https://cms.demo.test/rec-ch1",
                rendered_outputs_json=json.dumps(
                    [
                        {
                            "preset_id": preset["id"],
                            "preset_name": preset["name"],
                            "status": "completed",
                            "output_video_path": str(out_p1),
                            "content_item_id": None,
                            "encoder_used": "libx264",
                            "error_message": None,
                        }
                    ]
                ),
            )
            db.add(orphan_item)
            db.commit()
            orphan_job_id = orphan_job.id
            src_count_before = len(db.execute(select(ContentSource)).scalars().all())

        # GET triggers recover_orphaned_auto_jobs -> paused
        r_orphan = client.get(f"/api/v1/studio/jobs/auto-pipeline/{orphan_job_id}")
        assert r_orphan.status_code == 200
        assert r_orphan.json()["status"] == "paused"
        assert r_orphan.json()["items"][0]["status"] == "paused"

        render_calls.clear()
        r_rec_resume = client.post(
            f"/api/v1/studio/jobs/auto-pipeline/{orphan_job_id}/resume?inline=true",
            json={},
        )
        assert r_rec_resume.status_code == 200, r_rec_resume.text
        assert r_rec_resume.json()["status"] == "completed"
        # Only preset2 was rendered; preset1 was reused from checkpoint!
        assert len(render_calls) == 1
        with TestingSessionLocal() as db:
            # No duplicate ContentSource created!
            src_count_after = len(db.execute(select(ContentSource)).scalars().all())
            assert src_count_after == src_count_before

        # 6. Verify Cancel on a paused job marks it cancelled & allows deletion
        with TestingSessionLocal() as db:
            j_can = StudioAutoJob(
                batch_slug="auto-cancel-test",
                status="paused",
                preset_ids_json=json.dumps([preset["id"]]),
                total_items=2,
                completed_items=1,
                waiting_items=0,
                failed_items=0,
                max_concurrency=2,
                output_dir=str((tmp_path / "cancel_out").resolve()),
            )
            db.add(j_can)
            db.flush()
            db.add(
                StudioAutoItem(
                    job_id=j_can.id,
                    index_number=1,
                    reels_url="https://www.facebook.com/reel/2001",
                    status="completed",
                )
            )
            db.add(
                StudioAutoItem(
                    job_id=j_can.id,
                    index_number=2,
                    reels_url="https://www.facebook.com/reel/2002",
                    status="paused",
                )
            )
            db.commit()
            cancel_job_id = j_can.id

        r_can = client.post(f"/api/v1/studio/jobs/auto-pipeline/{cancel_job_id}/cancel")
        assert r_can.status_code == 200
        can_data = r_can.json()
        assert can_data["status"] == "cancelled"
        assert can_data["items"][0]["status"] == "completed"  # preserved!
        assert can_data["items"][1]["status"] == "cancelled"

        r_del = client.delete(f"/api/v1/studio/jobs/auto-pipeline/{cancel_job_id}")
        assert r_del.status_code == 204

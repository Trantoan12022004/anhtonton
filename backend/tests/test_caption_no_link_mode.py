import asyncio
import sys
from datetime import datetime, timezone
from pathlib import Path
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.database import Base, get_db
from app.main import app
from app.modules.analytics.models import FbReel
from app.modules.autopost.publisher import PublishedReelResult, get_reels_publisher
from app.modules.content.models import ContentItem, ContentSource
from app.modules.facebook.graph_client import (
    MetaManagedPage,
    MetaSystemUser,
    get_graph_client,
)
from app.modules.media.downloader import DownloadResult, get_video_downloader
from app.modules.studio.auto_pipeline import compose_final_caption
from app.modules.studio.models import StudioAutoJob
from tests.test_studio_auto_option2 import FakeCmsClient, FakeDownloader, FakeStoryFetcher


class _FakeGraph:
    async def fetch_system_user(self, token: str) -> MetaSystemUser:
        return MetaSystemUser(id="su_1", name="System User 1")

    async def fetch_permissions(self, token: str) -> list[str]:
        return ["pages_show_list", "pages_read_engagement", "pages_manage_posts"]

    async def fetch_managed_pages(self, token: str) -> list[MetaManagedPage]:
        return [
            MetaManagedPage(
                fb_page_id="9001",
                name="Page Test No Link",
                access_token="ptok_9001",
                category="Entertainment",
                followers_count=5000,
                fan_count=4800,
                tasks=["MANAGE", "CREATE_CONTENT", "ANALYZE"],
            )
        ]


class _FakePublisher:
    def __init__(self) -> None:
        self.published_calls: list[dict] = []
        self.comment_calls: list[dict] = []

    async def publish_reel(
        self,
        page_access_token: str,
        fb_page_id: str,
        video_path: Path,
        description: str,
        *,
        is_ai_generated: bool = False,
        **kwargs,
    ) -> PublishedReelResult:
        rid = f"reel_{fb_page_id}_{len(self.published_calls) + 1}"
        self.published_calls.append(
            {
                "fb_page_id": fb_page_id,
                "description": description,
                "is_ai_generated": is_ai_generated,
            }
        )
        return PublishedReelResult(
            fb_reel_id=rid,
            permalink_url=f"https://www.facebook.com/reel/{rid}",
        )

    async def post_first_comment(
        self,
        page_access_token: str,
        fb_video_id: str,
        message: str,
        *,
        fb_page_id: str | None = None,
        fb_post_id: str | None = None,
        **kwargs,
    ) -> str:
        self.comment_calls.append({"fb_video_id": fb_video_id, "message": message})
        return f"cmt_{len(self.comment_calls)}"


def _build_autopost_test_client(tmp_path: Path):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    Base.metadata.create_all(bind=engine)

    fake_graph = _FakeGraph()
    fake_pub = _FakePublisher()

    def _override_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_graph_client] = lambda: fake_graph
    app.dependency_overrides[get_reels_publisher] = lambda: fake_pub

    client = TestClient(app)
    return client, TestingSession, fake_pub


def test_compose_final_caption_respects_append_link_flag():
    raw = "He thought she was just a maid.\n👉 https://old-site.example.com/story-1"
    ch1 = "https://cms.example.com/my-story-chapter-1"

    with_link = compose_final_caption(raw, ch1, append_link=True)
    assert with_link == f"He thought she was just a maid.\n{ch1}"

    without_link = compose_final_caption(raw, ch1, append_link=False)
    assert without_link == "He thought she was just a maid."
    assert ch1 not in without_link
    assert "http" not in without_link

    # When raw caption only had a URL, append_link=False yields empty string instead of falling back to ch1
    only_url = compose_final_caption("https://old-site.example.com/only", ch1, append_link=False)
    assert only_url == ""


def test_studio_auto_pipeline_no_link_in_caption_keeps_first_chapter_url(
    tmp_path: Path, monkeypatch
):
    from app.core.config import get_settings
    from app.main import create_app
    from app.modules.stories.cms_client import get_cms_client
    from app.modules.stories.scraper import get_story_fetcher
    from app.modules.studio import auto_pipeline

    db_file = tmp_path / "studio_no_link_test.db"
    media_dir = tmp_path / "media"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("MEDIA_DIR", str(media_dir))
    get_settings.cache_clear()

    engine = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False},
        future=True,
    )
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    Base.metadata.create_all(bind=engine)

    reels_url = "https://www.facebook.com/reel/555111222"
    story_url = "https://treeiq.net/the-hidden-heir-no-link-chapter-1/"

    html_story = """
    <html><head><title>The Hidden Heir - Chapter 1</title></head>
    <body>
      <article>
        <h1 class="entry-title">The Hidden Heir - Chapter 1</h1>
        <div class="entry-content">
          <p>Chapter 1: Midnight Vow</p>
          <p>She walked into the hall without saying a word and everyone froze in stunned silence.</p>
          <p>The entire room turned toward the doors as she calmly placed the ring on the table.</p>
        </div>
      </article>
    </body></html>
    """

    fake_dl = FakeDownloader(
        {
            reels_url: (
                "The Hidden Heir Reel",
                f"Emotional plot twist!\n👉 {story_url}",
            )
        }
    )
    fake_fetcher = FakeStoryFetcher({story_url: html_story})
    fake_cms = FakeCmsClient()

    monkeypatch.setattr(auto_pipeline, "enforce_auto_pipeline_entitlements", lambda *a, **kw: 1)

    test_app = create_app()

    def _override_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    test_app.dependency_overrides[get_db] = _override_db
    test_app.dependency_overrides[get_video_downloader] = lambda: fake_dl
    test_app.dependency_overrides[get_story_fetcher] = lambda: fake_fetcher
    test_app.dependency_overrides[get_cms_client] = lambda: fake_cms

    try:
        with TestClient(test_app) as client:
            client.patch(
                "/api/v1/stories/config",
                json={
                    "api_base_url": "https://cms.example.com/api",
                    "api_token": "tok_cms",
                    "auto_download_images": False,
                    "auto_translate_en": False,
                },
            )
            client.patch("/api/v1/studio/settings", json={"use_nvenc": False})
            preset_resp = client.post(
                "/api/v1/studio/presets",
                json={"name": "Clean Test Preset", "zoom_percent": 105.0},
            )
            assert preset_resp.status_code == 201
            preset_id = preset_resp.json()["id"]

            resp = client.post(
                "/api/v1/studio/jobs/auto-pipeline?inline=true",
                json={
                    "reels_urls": [reels_url],
                    "preset_ids": [preset_id],
                    "pipeline_mode": "render_with_presets",
                    "pause_before_scrape": False,
                    "append_link_to_caption": False,
                    "translate_to_en": False,
                    "max_concurrency": 1,
                },
            )
            assert resp.status_code == 202, resp.text
            job_out = resp.json()
            assert job_out["append_link_to_caption"] is False
            assert job_out["status"] == "completed"
            assert len(job_out["items"]) == 1

            item = job_out["items"][0]
            assert item["final_caption"] == "Emotional plot twist!"
            assert "http" not in (item["final_caption"] or "")
            assert item["first_chapter_url"] == "https://cms.example.com/the-hidden-heir-ch-1"

        with TestingSession() as db:
            src = db.execute(select(ContentSource)).scalar_one()
            assert src.caption == "Emotional plot twist!"
            assert src.first_chapter_url == "https://cms.example.com/the-hidden-heir-ch-1"

            ci = db.execute(select(ContentItem)).scalar_one()
            assert ci.caption == "Emotional plot twist!"
            assert ci.first_chapter_url == "https://cms.example.com/the-hidden-heir-ch-1"

            job_row = db.get(StudioAutoJob, job_out["id"])
            assert job_row is not None
            assert job_row.append_link_to_caption is False
    finally:
        get_settings.cache_clear()


def test_autopost_strip_link_from_caption_across_settings_normal_and_repost(tmp_path: Path):
    client, TestingSession, fake_pub = _build_autopost_test_client(tmp_path)
    try:
        # 1. Settings persistence
        s_get = client.get("/api/v1/autopost/settings")
        assert s_get.status_code == 200
        assert s_get.json()["default_strip_link_from_caption"] is False

        s_put = client.put(
            "/api/v1/autopost/settings",
            json={
                "default_strip_link_from_caption": True,
                "default_cooldown_hours": 0,
                "delay_min_seconds": 0,
                "delay_max_seconds": 0,
                "comment_delay_min_seconds": 0,
                "comment_delay_max_seconds": 0,
                "auto_set_avatar_on_first_post": False,
            },
        )
        assert s_put.status_code == 200
        assert s_put.json()["default_strip_link_from_caption"] is True

        # Connect token & page
        tok_resp = client.post(
            "/api/v1/facebook/tokens",
            json={"name": "Token A", "access_token": "EAA_TEST_TOKEN_1"},
        )
        assert tok_resp.status_code == 201
        targets = client.get("/api/v1/autopost/targets").json()
        page_id = targets["pages"][0]["id"]

        # Create 2 local dummy video files
        v1 = tmp_path / "video_1.mp4"
        v1.write_bytes(b"dummy-mp4-data-1")
        v2 = tmp_path / "video_2.mp4"
        v2.write_bytes(b"dummy-mp4-data-2")

        with TestingSession() as db:
            # Item 1: has link in both caption AND first_chapter_url
            ci1 = ContentItem(
                title="Truyện 1",
                video_path=str(v1),
                caption="Bí mật gia tộc!\nhttps://cms.example.com/truyen-1-chap-1",
                first_chapter_url="https://cms.example.com/truyen-1-chap-1",
                status="ready",
            )
            # Item 2: has link ONLY inside caption (first_chapter_url empty) -> must extract ch1 BEFORE stripping!
            ci2 = ContentItem(
                title="Truyện 2",
                video_path=str(v2),
                caption="Cú twist cuối cùng!\n👉 https://cms.example.com/truyen-2-chap-1",
                first_chapter_url="",
                status="ready",
            )
            db.add_all([ci1, ci2])
            db.commit()
            ci1_id, ci2_id = ci1.id, ci2.id

        # 2. Preview inherits default_strip_link_from_caption=True
        prev = client.post(
            "/api/v1/autopost/campaigns/preview",
            json={
                "page_ids": [page_id],
                "content_item_ids": [ci2_id],
                "comment_enabled": True,
                "comment_prefix": "FULL STORY",
            },
        )
        assert prev.status_code == 200
        row = prev.json()["rows"][0]
        assert row["ready"] is True
        assert row["caption_preview"] == "Cú twist cuối cùng!"
        assert row["comment_preview"] == "FULL STORY: https://cms.example.com/truyen-2-chap-1"

        # Preview with explicit strip_link_from_caption=False keeps the link
        prev_keep = client.post(
            "/api/v1/autopost/campaigns/preview",
            json={
                "page_ids": [page_id],
                "content_item_ids": [ci2_id],
                "comment_enabled": True,
                "comment_prefix": "FULL STORY",
                "strip_link_from_caption": False,
            },
        )
        assert prev_keep.status_code == 200
        assert "https://cms.example.com/truyen-2-chap-1" in prev_keep.json()["rows"][0]["caption_preview"]

        # 3. Normal campaign with strip_link_from_caption=True publishes clean caption & full comment
        camp = client.post(
            "/api/v1/autopost/campaigns?inline=true",
            json={
                "pairs": [{"page_id": page_id, "content_item_id": ci2_id}],
                "comment_enabled": True,
                "comment_prefix": "FULL STORY",
                "strip_link_from_caption": True,
                "cooldown_hours": 0,
            },
        )
        assert camp.status_code == 201
        camp_data = camp.json()
        assert camp_data["strip_link_from_caption"] is True
        assert camp_data["status"] == "completed"
        assert fake_pub.published_calls[-1]["description"] == "Cú twist cuối cùng!"
        assert fake_pub.comment_calls[-1]["message"] == "FULL STORY: https://cms.example.com/truyen-2-chap-1"

        # 4. Single Repost with strip_link_from_caption=True
        repost = client.post(
            "/api/v1/autopost/repost/single?inline=true",
            json={
                "page_id": page_id,
                "content_item_id": ci1_id,
                "caption_override": "Đăng lại cực hay!\nhttps://cms.example.com/truyen-1-chap-1",
                "first_chapter_url_override": "",
                "comment_enabled": True,
                "comment_prefix": "READ HERE",
                "strip_link_from_caption": True,
                "cooldown_hours": 0,
            },
        )
        assert repost.status_code == 201
        assert repost.json()["strip_link_from_caption"] is True
        assert fake_pub.published_calls[-1]["description"] == "Đăng lại cực hay!"
        assert fake_pub.comment_calls[-1]["message"] == "READ HERE: https://cms.example.com/truyen-1-chap-1"

        # 5. Bulk Top Views Preview & Repost with strip_link_from_caption=True
        with TestingSession() as db:
            reel = FbReel(
                page_id=page_id,
                fb_reel_id="fb_top_9001",
                description="Top view reel!\nhttps://cms.example.com/top-view-chap-1",
                permalink_url="https://www.facebook.com/reel/fb_top_9001",
                views=99999,
                published_at=datetime.now(timezone.utc),
            )
            db.add(reel)
            db.flush()
            ci_top = db.get(ContentItem, ci1_id)
            assert ci_top is not None
            ci_top.owner_page_id = page_id
            ci_top.caption = "Top view reel!\nhttps://cms.example.com/top-view-chap-1"
            ci_top.first_chapter_url = "https://cms.example.com/top-view-chap-1"
            ci_top.source_reels_url = "https://www.facebook.com/reel/fb_top_9001"
            ci_top.status = "used"
            db.commit()

        bulk_prev = client.post(
            "/api/v1/autopost/repost/bulk-top-views/preview",
            json={
                "selection_mode": "top_views",
                "period": "all",
                "strip_link_from_caption": True,
            },
        )
        assert bulk_prev.status_code == 200
        bp_row = bulk_prev.json()["rows"][0]
        assert bp_row["eligible"] is True
        assert bp_row["caption_preview"] == "Top view reel!"
        assert bp_row["first_chapter_url"] == "https://cms.example.com/top-view-chap-1"

        bulk_run = client.post(
            "/api/v1/autopost/repost/bulk-top-views?inline=true",
            json={
                "selection_mode": "top_views",
                "period": "all",
                "comment_enabled": True,
                "comment_prefix": "FULL STORY",
                "strip_link_from_caption": True,
                "cooldown_hours": 0,
            },
        )
        assert bulk_run.status_code == 201
        assert bulk_run.json()["strip_link_from_caption"] is True
        assert fake_pub.published_calls[-1]["description"] == "Top view reel!"
        assert fake_pub.comment_calls[-1]["message"] == "FULL STORY: https://cms.example.com/top-view-chap-1"
    finally:
        app.dependency_overrides.clear()

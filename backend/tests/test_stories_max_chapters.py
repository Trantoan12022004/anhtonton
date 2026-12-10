from pathlib import Path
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
from app.modules.stories.scraper import StoryHttpFetcher, get_story_fetcher


class FakeMultiChapterFetcher(StoryHttpFetcher):
    def __init__(self, total_chapters: int = 10) -> None:
        super().__init__()
        self.total_chapters = total_chapters
        self.fetched_urls: list[str] = []

    async def fetch_html(self, url: str, *, retries: int = 3, delay_seconds: float = 0.0) -> str:
        self.fetched_urls.append(url)
        # Extract chapter index from URL like .../ch-3
        ch_num = 1
        if "ch-" in url:
            try:
                ch_num = int(url.rsplit("ch-", 1)[1].strip("/"))
            except ValueError:
                ch_num = 1
        next_link = (
            f'<a rel="next" href="https://demo.novel.test/story/ch-{ch_num + 1}">Next Chapter</a>'
            if ch_num < self.total_chapters
            else ""
        )
        return f"""
        <html>
          <head><title>Long Saga - Chapter {ch_num}</title></head>
          <body>
            <article>
              <h1>Chapter {ch_num}: Event #{ch_num}</h1>
              <p>This is chapter {ch_num} unique story content with enough English words to avoid translation and pass content checks comfortably.</p>
              <p>Second paragraph of chapter {ch_num} telling the next twist of the novel.</p>
              {next_link}
            </article>
          </body>
        </html>
        """

    async def fetch_html_with_final_url(
        self, url: str, *, retries: int = 3, delay_seconds: float = 0.0
    ) -> tuple[str, str]:
        html = await self.fetch_html(url, retries=retries, delay_seconds=delay_seconds)
        return html, url


def test_story_scraper_max_chapters_per_request_and_default_config(tmp_path: Path, monkeypatch):
    db_file = tmp_path / "stories_limit.db"
    media_dir = tmp_path / "media"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("MEDIA_DIR", str(media_dir))
    get_settings.cache_clear()

    engine = create_engine(
        f"sqlite:///{db_file.as_posix()}", connect_args={"check_same_thread": False}
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    fake_fetcher = FakeMultiChapterFetcher(total_chapters=10)
    app = create_app()

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_story_fetcher] = lambda: fake_fetcher

    with TestClient(app) as client:
        # 1. Explicit max_chapters=3 stops strictly at 3 and never fetches ch-4
        r1 = client.post(
            "/api/v1/stories/scrape?inline=true",
            json={
                "url": "https://demo.novel.test/story/ch-1",
                "download_images": False,
                "translate_to_en": False,
                "delay_seconds": 0.0,
                "max_chapters": 3,
            },
        )
        assert r1.status_code == 202, r1.text
        d1 = r1.json()
        assert d1["status"] == "ready"
        assert d1["total_chapters"] == 3
        assert len(d1["chapters"]) == 3
        assert "giới hạn 3 chương" in (d1["progress_message"] or "")
        assert all("ch-4" not in u for u in fake_fetcher.fetched_urls)

        # 2. Save default_max_chapters=4 in StoryConfig and scrape without passing max_chapters
        fake_fetcher.fetched_urls.clear()
        r_cfg = client.patch(
            "/api/v1/stories/config",
            json={"default_max_chapters": 4},
        )
        assert r_cfg.status_code == 200
        assert r_cfg.json()["default_max_chapters"] == 4

        r2 = client.post(
            "/api/v1/stories/scrape?inline=true",
            json={
                "url": "https://demo.novel.test/story/ch-1",
                "download_images": False,
                "translate_to_en": False,
                "delay_seconds": 0.0,
            },
        )
        assert r2.status_code == 202
        d2 = r2.json()
        assert d2["total_chapters"] == 4
        assert all("ch-5" not in u for u in fake_fetcher.fetched_urls)

        # 3. Clear default_max_chapters -> scrapes all 10 chapters
        fake_fetcher.fetched_urls.clear()
        r_cfg_clear = client.patch(
            "/api/v1/stories/config",
            json={"clear_default_max_chapters": True},
        )
        assert r_cfg_clear.status_code == 200
        assert r_cfg_clear.json()["default_max_chapters"] is None

        r3 = client.post(
            "/api/v1/stories/scrape?inline=true",
            json={
                "url": "https://demo.novel.test/story/ch-1",
                "download_images": False,
                "translate_to_en": False,
                "delay_seconds": 0.0,
            },
        )
        assert r3.status_code == 202
        assert r3.json()["total_chapters"] == 10

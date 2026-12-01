import sys
from pathlib import Path
from typing import Any
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.database import Base, get_db
from app.main import app
from app.modules.stories.agy_helper import get_agy_helper
from app.modules.stories.cms_client import CmsApiError, get_cms_client
from app.modules.stories.models import StoryCmsConfig
from app.modules.stories.scraper import StoryFetchError, get_story_fetcher


class FakeFetcher:
    def __init__(self, pages: dict[str, str]) -> None:
        self.pages = pages

    async def fetch_html(self, url: str, *, retries: int = 3, delay_seconds: float = 0.0) -> str:
        if url not in self.pages:
            raise StoryFetchError(f"404: {url}")
        return self.pages[url]

    async def download_image(self, url: str, dest_dir: Path, stem: str) -> Path | None:
        dest_dir.mkdir(parents=True, exist_ok=True)
        out = (dest_dir / f"{stem}.jpg").resolve()
        out.write_bytes(b"\xff\xd8\xff\xe0fakejpeg")
        return out


class FakeAgyHelper:
    def __init__(self) -> None:
        self.learn_calls = 0
        self.translate_calls = 0

    def check_status(self) -> dict[str, Any]:
        return {"available": True, "binary": "agy", "version": "1.4.2", "error": None}

    async def learn_site_recipe(self, url: str, html: str, *, model: str | None = None) -> dict[str, Any]:
        self.learn_calls += 1
        return {
            "story_title_selector": ".weird-story-title",
            "chapter_title_selector": ".weird-ch-title",
            "content_container_selector": ".weird-body",
            "remove_selectors": [".promo-box"],
            "first_chapter_url": "https://novel-alien.example/read/1",
            "chapter_link_selector": None,
            "prev_chapter_selector": "a.go-prev",
            "next_chapter_selector": "a.go-next",
            "next_disabled_selector": None,
            "url_pattern": None,
        }

    async def extract_chapter_fallback(self, url: str, html: str, *, model: str | None = None):
        return None

    async def translate_batch_to_english(self, texts: list[str], *, model: str | None = None) -> list[str]:
        self.translate_calls += 1
        return [f"EN: {t}" for t in texts]


class FakeCmsClient:
    def __init__(self) -> None:
        self.existing_series: list[dict[str, Any]] = [
            {"id": 10, "name": "My Birthday Cake Story", "slug": "my-birthday-cake-story"}
        ]
        self.created_series_calls: list[dict[str, Any]] = []
        self.created_post_payloads: list[dict[str, Any]] = []
        self.uploaded_files: list[str] = []
        self.deleted_ids: list[int] = []
        self.posts_by_slug: dict[str, dict[str, Any]] = {}
        self.fail_post_uncertain = False

    async def fetch_metadata(self, api_base_url: str, token: str, *, author: str | None = None):
        return {
            "categories": [{"id": 1, "name": "Drama"}],
            "tags": [{"id": 5, "name": "Viral"}],
            "series": self.existing_series,
        }

    async def search_series(self, api_base_url: str, token: str, query_text: str | None = None):
        return self.existing_series

    async def create_series(self, api_base_url: str, token: str, payload: dict[str, Any]):
        new_id = 100 + len(self.created_series_calls) + 1
        rec = {
            "id": new_id,
            "name": payload["title"],
            "slug": payload["slug"],
            "category_id": payload.get("category_id"),
            "thumb": payload.get("feature_image", ""),
        }
        self.created_series_calls.append(payload)
        self.existing_series.append(rec)
        return rec

    async def create_chapter_posts(self, api_base_url: str, token: str, payload: dict[str, Any]):
        if self.fail_post_uncertain:
            raise CmsApiError("Timeout 504", status_code=504, uncertain=True)
        self.created_post_payloads.append(payload)
        series_id = payload["series_id"]
        slug_base = payload["permalink"]
        # Count chapters from <h2>CHAPTER N - markers
        count = payload["content"].count("<h2>CHAPTER ")
        created = []
        for i in range(1, count + 1):
            slug = f"{slug_base}-ch-{i}"
            pid = 500 + i
            created.append(
                {
                    "postId": pid,
                    "slug": slug,
                    "link": f"https://vmteasyaz.feji.io/{slug}",
                }
            )
        for idx, item in enumerate(created):
            self.posts_by_slug[item["slug"]] = {
                "currentPostId": item["postId"],
                "series_id": series_id,
                "content": f"<p>Chapter {idx + 1} content</p>",
                "prev_chapter": created[idx - 1]["slug"] if idx > 0 else None,
                "next_chapter": created[idx + 1]["slug"] if idx + 1 < len(created) else None,
            }
        return created

    async def fetch_post_by_slug(self, api_base_url: str, token: str, slug: str):
        return self.posts_by_slug[slug]

    async def delete_post(self, api_base_url: str, token: str, post_id: int):
        self.deleted_ids.append(post_id)

    async def upload_media_file(self, local_path: Path, upload_token: str, website: str, *, upload_url=None):
        self.uploaded_files.append(local_path.name)
        return f"https://cdn.igallery.blog/{website}/{local_path.name}"


def _build_test_client(fetcher: FakeFetcher, agy: FakeAgyHelper, cms: FakeCmsClient):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_story_fetcher] = lambda: fetcher
    app.dependency_overrides[get_agy_helper] = lambda: agy
    app.dependency_overrides[get_cms_client] = lambda: cms
    return TestClient(app), TestingSessionLocal


def test_treeiq_any_chapter_to_full_story_cdn_upload_unique_series_and_ch1_link(tmp_path: Path) -> None:
    base = "https://corenews.treeiq.biz/blog/my-birthday-cake-story"
    pages = {
        f"{base}/chapter-1": f"""
            <html><head><meta property="og:title" content="My Birthday Cake Story" />
            <meta property="og:image" content="https://img.treeiq.biz/cover.jpg" /></head>
            <body>
            <nav class="breadcrumb"><a href="{base}">My Birthday Cake Story</a></nav>
            <article class="story-article">
              <h1>Chapter 1: The Cake</h1>
              <img src="https://img.treeiq.biz/ch1.jpg" />
              <p>I was about to cut my birthday cake in front of three hundred guests when the door opened.</p>
              <p>Everyone stopped talking and stared at the waitress standing beside the table.</p>
            </article>
            <a href="{base}/chapter-1">Chapter 1</a>
            <a href="{base}/chapter-2">Chapter 2</a>
            <a href="{base}/chapter-3">Chapter 3</a>
            </body></html>
        """,
        f"{base}/chapter-2": f"""
            <html><head><title>My Birthday Cake Story | corenews</title></head>
            <body>
            <nav class="breadcrumb"><a href="{base}">My Birthday Cake Story</a></nav>
            <article class="story-article">
              <h1>Chapter 2: The Truth</h1>
              <p>She whispered that the frosting had been poisoned before anyone could take a single bite.</p>
              <p>My hands froze over the silver knife while the room went completely silent.</p>
            </article>
            <a href="{base}/chapter-1">Chapter 1</a>
            <a href="{base}/chapter-2">Chapter 2</a>
            <a href="{base}/chapter-3">Chapter 3</a>
            </body></html>
        """,
        f"{base}/chapter-3": f"""
            <html><head><title>My Birthday Cake Story | corenews</title></head>
            <body>
            <nav class="breadcrumb"><a href="{base}">My Birthday Cake Story</a></nav>
            <article class="story-article">
              <h1>Chapter 3: The Ending</h1>
              <p>Security arrived minutes later and escorted my cousin out through the side entrance.</p>
              <p>I thanked the young waitress and offered her a permanent scholarship that night.</p>
            </article>
            <a href="{base}/chapter-1">Chapter 1</a>
            <a href="{base}/chapter-2">Chapter 2</a>
            <a href="{base}/chapter-3">Chapter 3</a>
            </body></html>
        """,
    }

    fetcher = FakeFetcher(pages)
    agy = FakeAgyHelper()
    cms = FakeCmsClient()
    client, SessionLocal = _build_test_client(fetcher, agy, cms)

    try:
        with client:
            # Configure encrypted API token + bsu_ upload token + temp story dir
            cfg_res = client.patch(
                "/api/v1/stories/config",
                json={
                    "api_base_url": "https://vmteasyaz.feji.io/api",
                    "api_token": "secret_cms_api_token_9999",
                    "upload_token": "bsu_secret_upload_token_8888",
                    "story_output_dir": str(tmp_path / "story"),
                    "auto_download_images": True,
                    "auto_translate_en": True,
                },
            )
            assert cfg_res.status_code == 200
            assert "secret_cms_api_token_9999" not in cfg_res.text
            assert "bsu_secret_upload_token_8888" not in cfg_res.text

            with SessionLocal() as db:
                row = db.execute(select(StoryCmsConfig)).scalar_one()
                assert row.encrypted_api_token != "secret_cms_api_token_9999"
                assert row.encrypted_upload_token != "bsu_secret_upload_token_8888"

            # Paste CHAPTER 2 -> must automatically resolve Chapter 1 and scrape all 3 chapters!
            scrape = client.post(
                "/api/v1/stories/scrape?inline=true",
                json={"url": f"{base}/chapter-2", "delay_seconds": 0.0},
            )
            assert scrape.status_code == 202
            s = scrape.json()
            assert s["status"] == "ready"
            assert s["total_chapters"] == 3
            assert s["detected_language"] == "en"
            assert s["was_translated"] is False  # Already English -> no redundant translation!
            assert agy.translate_calls == 0
            assert Path(s["output_dir"], "full_story.md").is_file()
            assert Path(s["output_dir"], "story-source.json").is_file()

            # Publish -> existing Series "My Birthday Cake Story" exists -> must create "(2)" suffix!
            pub = client.post(
                f"/api/v1/stories/{s['id']}/publish",
                json={"category_id": 1, "tag_ids": [5], "upload_images_to_cdn": True},
            )
            assert pub.status_code == 200
            p_data = pub.json()
            assert p_data["verified"] is True
            assert p_data["series_name"] == "My Birthday Cake Story (2)"
            assert p_data["series_slug"] == "my-birthday-cake-story-2"
            assert p_data["first_chapter_url"] == "https://vmteasyaz.feji.io/my-birthday-cake-story-2-ch-1"
            assert p_data["uploaded_images_count"] >= 1
            assert "cdn.igallery.blog" in cms.created_post_payloads[0]["content"]

            # Unpublish deletes all 3 created posts
            unpub = client.post(f"/api/v1/stories/{s['id']}/unpublish")
            assert unpub.status_code == 200
            assert unpub.json()["deleted_posts_count"] == 3
            assert len(cms.deleted_ids) == 3
    finally:
        app.dependency_overrides.clear()


def test_unknown_domain_learns_ai_recipe_once_and_translates_non_english(tmp_path: Path) -> None:
    pages = {
        "https://novel-alien.example/read/2": """
            <html><body>
              <div class="weird-story-title">Truyện Đêm Khuya</div>
              <div class="weird-ch-title">Chương 2: Bí Mật</div>
              <div class="weird-body">
                <div class="promo-box">Quảng cáo rác</div>
                <p>Cô ấy mở cánh cửa gỗ cũ kỹ và nhìn thấy bức thư đặt trên bàn.</p>
                <p>Ánh đèn vàng hắt lên những dòng chữ viết vội từ mười năm trước.</p>
              </div>
              <a class="go-prev" href="/read/1">Quay lại</a>
            </body></html>
        """,
        "https://novel-alien.example/read/1": """
            <html><body>
              <div class="weird-story-title">Truyện Đêm Khuya</div>
              <div class="weird-ch-title">Chương 1: Khởi Đầu</div>
              <div class="weird-body">
                <p>Mười năm trước, một cơn mưa lớn kéo dài suốt cả đêm đông lạnh giá.</p>
                <p>Không ai biết người phụ nữ bí ẩn kia đã rời khỏi ngôi nhà bằng cách nào.</p>
              </div>
              <a class="go-next" href="/read/2">Tiếp theo</a>
            </body></html>
        """,
    }

    fetcher = FakeFetcher(pages)
    agy = FakeAgyHelper()
    cms = FakeCmsClient()
    client, _ = _build_test_client(fetcher, agy, cms)

    try:
        with client:
            client.patch(
                "/api/v1/stories/config",
                json={
                    "story_output_dir": str(tmp_path / "story"),
                    "ai_enabled": True,
                    "auto_translate_en": True,
                    "auto_download_images": False,
                },
            )

            # First scrape on unknown domain -> learns AI recipe ONCE, jumps to /read/1, scrapes both chapters, translates VI -> EN!
            r1 = client.post(
                "/api/v1/stories/scrape?inline=true",
                json={"url": "https://novel-alien.example/read/2", "delay_seconds": 0.0, "force_relearn": True},
            )
            assert r1.status_code == 202
            d1 = r1.json()
            assert d1["status"] == "ready"
            assert d1["ai_assisted"] is True
            assert d1["total_chapters"] == 2
            assert d1["detected_language"] == "vi"
            assert d1["was_translated"] is True
            assert d1["title"].startswith("EN: ")
            assert agy.learn_calls == 1

            # Site profile persisted in DB
            profiles = client.get("/api/v1/stories/site-profiles").json()
            assert len(profiles) == 1
            assert profiles[0]["domain"] == "novel-alien.example"

            # Second scrape on same domain reuses saved recipe -> 0 additional learn_site_recipe calls!
            r2 = client.post(
                "/api/v1/stories/scrape?inline=true",
                json={"url": "https://novel-alien.example/read/2", "delay_seconds": 0.0},
            )
            assert r2.status_code == 202
            assert r2.json()["total_chapters"] == 2
            assert agy.learn_calls == 1
    finally:
        app.dependency_overrides.clear()


def test_strip_may_you_like_share_related_and_dedupe_chapter_title() -> None:
    from app.modules.stories.cms_client import build_chapter_batch_html
    from app.modules.stories.parsers import (
        format_chapter_display_title,
        format_cms_chapter_marker,
        parse_chapter_page,
    )

    sample_html = """
    <html><body>
      <article class="max-w-[760px] mx-auto">
        <h1>Chapter 3 - The Ghost in the Ledger</h1>
        <div class="v5-prose prose">
          <p>"How much?" I asked, turning away from Daniel's bedside without releasing his limp hand.</p>
          <p>"Daniel is alive," I said.</p>
          <section class="not-prose my-10" data-may-you-like="1" data-clone-skip="1">
            <h3>May you like</h3>
            <div class="grid">
              <a href="/blog/other-story-1"><img src="https://img.example/other1.jpg" /><p>My five-year-old reached for the Christmas present...</p></a>
              <a href="/blog/other-story-2"><img src="https://img.example/other2.jpg" /><p>I invited both of my divorced parents...</p></a>
            </div>
          </section>
          <div class="generic-widget">
            <h3>You may also like</h3>
            <a href="/blog/other-story-3"><p>Another unrelated teaser story...</p></a>
          </div>
          <p>The line fell silent for three long seconds.</p>
          <p>"He won't be for long," she said, and terminated the connection.</p>
        </div>
        <section data-clone-skip="1"><p>Share</p></section>
        <section data-next-chapters=""><h2>Related Stories</h2><a href="/blog/rel-1"><p>Rel 1</p></a></section>
      </article>
    </body></html>
    """
    ch = parse_chapter_page("https://corenews.treeiq.biz/blog/demo/chapter-3", sample_html, 3)
    assert ch.title == "Chapter 3 - The Ghost in the Ledger"
    all_text = "\n".join(e.text or "" for e in ch.elements)
    assert "May you like" not in all_text
    assert "You may also like" not in all_text
    assert "Christmas present" not in all_text
    assert "divorced parents" not in all_text
    assert "Another unrelated teaser" not in all_text
    assert "Share" not in all_text
    assert "Related Stories" not in all_text
    assert "The line fell silent" in all_text
    assert "terminated the connection" in all_text
    assert not any(e.type == "image" for e in ch.elements)

    # Display title & CMS marker never double-prefix "Chapter N"
    assert format_chapter_display_title(3, "Chapter 3 - The Ghost in the Ledger") == "Chapter 3 - The Ghost in the Ledger"
    assert format_chapter_display_title(3, "The Ghost in the Ledger") == "Chapter 3 - The Ghost in the Ledger"
    assert format_cms_chapter_marker(3, "Chapter 3 - The Ghost in the Ledger") == "CHAPTER 3 - The Ghost in the Ledger"
    assert format_cms_chapter_marker(3, "The Ghost in the Ledger") == "CHAPTER 3 - The Ghost in the Ledger"

    batch_html = build_chapter_batch_html(
        [{"chapter_number": 3, "title": ch.title, "elements": [e.to_dict() for e in ch.elements]}]
    )
    assert "<h2>CHAPTER 3 - The Ghost in the Ledger</h2>" in batch_html
    assert "CHAPTER 3 - Chapter 3" not in batch_html


def test_scrape_and_publish_all_in_one_api_returns_ch1_total_and_cover(tmp_path: Path) -> None:
    base = "https://corenews.treeiq.biz/blog/my-birthday-cake-story"
    pages = {
        f"{base}/chapter-1": f"""
            <html><head><meta property="og:title" content="My Birthday Cake Story" />
            <meta property="og:image" content="https://img.treeiq.biz/cover.jpg" /></head>
            <body>
            <nav class="breadcrumb"><a href="{base}">My Birthday Cake Story</a></nav>
            <article class="story-article">
              <h1>Chapter 1 - The Cake</h1>
              <img src="https://img.treeiq.biz/ch1.jpg" />
              <p>I was about to cut my birthday cake in front of three hundred guests when the door opened.</p>
              <p>Everyone stopped talking and stared at the waitress standing beside the table.</p>
            </article>
            <a href="{base}/chapter-1">Chapter 1</a>
            <a href="{base}/chapter-2">Chapter 2</a>
            <a href="{base}/chapter-3">Chapter 3</a>
            </body></html>
        """,
        f"{base}/chapter-2": f"""
            <html><head><title>My Birthday Cake Story | corenews</title>
            <meta property="og:image" content="https://img.treeiq.biz/cover.jpg" /></head>
            <body>
            <nav class="breadcrumb"><a href="{base}">My Birthday Cake Story</a></nav>
            <article class="story-article">
              <h1>Chapter 2 - The Truth</h1>
              <p>She whispered that the frosting had been poisoned before anyone could take a single bite.</p>
              <p>My hands froze over the silver knife while the room went completely silent.</p>
            </article>
            <a href="{base}/chapter-1">Chapter 1</a>
            <a href="{base}/chapter-2">Chapter 2</a>
            <a href="{base}/chapter-3">Chapter 3</a>
            </body></html>
        """,
        f"{base}/chapter-3": f"""
            <html><head><title>My Birthday Cake Story | corenews</title></head>
            <body>
            <nav class="breadcrumb"><a href="{base}">My Birthday Cake Story</a></nav>
            <article class="story-article">
              <h1>Chapter 3 - The Ending</h1>
              <p>Security arrived minutes later and escorted my cousin out through the side entrance.</p>
              <p>I thanked the young waitress and offered her a permanent scholarship that night.</p>
            </article>
            <a href="{base}/chapter-1">Chapter 1</a>
            <a href="{base}/chapter-2">Chapter 2</a>
            <a href="{base}/chapter-3">Chapter 3</a>
            </body></html>
        """,
    }

    fetcher = FakeFetcher(pages)
    agy = FakeAgyHelper()
    cms = FakeCmsClient()
    client, _ = _build_test_client(fetcher, agy, cms)

    try:
        with client:
            # Calling before CMS token is configured fails fast with 400
            fail_res = client.post(
                "/api/v1/stories/scrape-and-publish",
                json={"url": f"{base}/chapter-2", "delay_seconds": 0.0},
            )
            assert fail_res.status_code == 400

            # Configure CMS + CDN tokens once
            cfg_res = client.patch(
                "/api/v1/stories/config",
                json={
                    "api_base_url": "https://vmteasyaz.feji.io/api",
                    "website_domain": "vmteasyaz.feji.io",
                    "api_token": "secret_api_token_1234",
                    "upload_token": "bsu_upload_token_5678",
                    "default_category_id": 1,
                    "default_tag_ids": [5],
                    "story_output_dir": str(tmp_path / "story"),
                    "auto_download_images": True,
                    "auto_translate_en": True,
                },
            )
            assert cfg_res.status_code == 200

            # One-call API: send ONLY source story URL -> returns first_chapter_url, total_chapters, cover_image_url
            res = client.post(
                "/api/v1/stories/scrape-and-publish",
                json={"url": f"{base}/chapter-2", "delay_seconds": 0.0},
            )
            assert res.status_code == 200
            data = res.json()
            assert data["status"] == "published"
            assert data["verified"] is True
            assert data["first_chapter_url"] == "https://vmteasyaz.feji.io/my-birthday-cake-story-2-ch-1"
            assert data["total_chapters"] == 3
            assert data["cover_image_url"] is not None
            assert "cdn.igallery.blog" in data["cover_image_url"]
            assert data["cover_local_path"] is not None
            assert Path(data["cover_local_path"]).is_file()

            # Compact result lookup endpoint returns identical fields
            poll = client.get(f"/api/v1/stories/{data['story_id']}/result")
            assert poll.status_code == 200
            assert poll.json()["first_chapter_url"] == data["first_chapter_url"]
            assert poll.json()["total_chapters"] == 3
            assert poll.json()["cover_image_url"] == data["cover_image_url"]
    finally:
        app.dependency_overrides.clear()


def test_disable_auto_translate_en_via_scrape_and_publish_api(tmp_path: Path) -> None:
    pages = {
        "https://novel-vi.example/read/1": """
            <html><body>
              <div class="weird-story-title">Truyện Đêm Khuya</div>
              <div class="weird-ch-title">Chương 1: Khởi Đầu</div>
              <div class="weird-body">
                <p>Mười năm trước, một cơn mưa lớn kéo dài suốt cả đêm đông lạnh giá.</p>
                <p>Không ai biết người phụ nữ bí ẩn kia đã rời khỏi ngôi nhà bằng cách nào.</p>
              </div>
            </body></html>
        """,
    }
    fetcher = FakeFetcher(pages)
    agy = FakeAgyHelper()
    cms = FakeCmsClient()
    client, _ = _build_test_client(fetcher, agy, cms)

    try:
        with client:
            client.patch(
                "/api/v1/stories/config",
                json={
                    "api_base_url": "https://vmteasyaz.feji.io/api",
                    "website_domain": "vmteasyaz.feji.io",
                    "api_token": "secret_cms_token_12345",
                    "story_output_dir": str(tmp_path / "story"),
                    "ai_enabled": True,
                    "auto_translate_en": True,
                    "auto_download_images": False,
                },
            )

            # 1) POST /stories/scrape with translate_to_en=False overrides config=True -> keeps original VI!
            r1 = client.post(
                "/api/v1/stories/scrape?inline=true",
                json={
                    "url": "https://novel-vi.example/read/1",
                    "translate_to_en": False,
                    "delay_seconds": 0.0,
                },
            )
            assert r1.status_code == 202
            d1 = r1.json()
            assert d1["detected_language"] == "vi"
            assert d1["was_translated"] is False
            assert d1["title"] == "Truyện Đêm Khuya"
            assert agy.translate_calls == 0

            # 2) POST /stories/scrape-and-publish with translate_to_en=False -> keeps original VI!
            r2 = client.post(
                "/api/v1/stories/scrape-and-publish",
                json={
                    "url": "https://novel-vi.example/read/1",
                    "translate_to_en": False,
                    "delay_seconds": 0.0,
                },
            )
            assert r2.status_code == 200
            d2 = r2.json()
            assert d2["status"] == "published"
            assert d2["detected_language"] == "vi"
            assert d2["was_translated"] is False
            assert d2["title"] == "Truyện Đêm Khuya"
            assert agy.translate_calls == 0
    finally:
        app.dependency_overrides.clear()


def test_treeiq_part2_slug_breadcrumb_and_related_next_morning_card_regressions(tmp_path: Path) -> None:
    """Regression test for two real TreeIQ bugs:
    1) Related story card whose title contains 'the next morning' must NOT trigger scraping an extra chapter from another story.
    2) Story whose slug/breadcrumb starts with 'part-2-...' must NOT map the story root URL to chapter 2 (causing duplicate hash stop after chapter 1).
    """
    base = "https://inquest.treeiq.biz/blog/part-2-the-maid-was-hiding-bruises"
    unrelated_story = "https://inquest.treeiq.biz/blog/i-told-my-wife-the-next-morning-she-was-gone"

    toc_html = f"""
      <nav aria-label="Breadcrumb">
        <a href="/">Home</a>
        <a href="{base}">PART 2: The Maid Was Hiding Bruises</a>
      </nav>
      <div class="chapters-nav">
        <a href="{base}/chapter-1">1 Chapter 1</a>
        <a href="{base}/chapter-2">2 Chapter 2</a>
        <a href="{base}/chapter-3">3 Chapter 3</a>
      </div>
      <div class="recommendations">
        <a href="{unrelated_story}">I Told My Wife Falling in Love Was a Mistake — The Next Morning She Was Gone</a>
      </div>
    """

    pages = {
        f"{base}": f"<html><body><h1>Chapter 1</h1><article><p>Unique opening line for chapter one.</p><p>Second paragraph of chapter one.</p></article>{toc_html}</body></html>",
        f"{base}/chapter-1": f"<html><body><h1>Chapter 1</h1><article><p>Unique opening line for chapter one.</p><p>Second paragraph of chapter one.</p></article>{toc_html}</body></html>",
        f"{base}/chapter-2": f"<html><body><h1>Chapter 2</h1><article><p>Completely distinct text for chapter two.</p><p>Second paragraph of chapter two.</p></article>{toc_html}</body></html>",
        f"{base}/chapter-3": f"<html><body><h1>Chapter 3</h1><article><p>Grand finale text for chapter three.</p><p>Second paragraph of chapter three.</p></article>{toc_html}</body></html>",
        unrelated_story: "<html><body><h1>Unrelated Story</h1><article><p>This must never be scraped as chapter 4!</p><p>Another story entirely.</p></article></body></html>",
    }

    fetcher = FakeFetcher(pages)
    agy = FakeAgyHelper()
    cms = FakeCmsClient()
    client, _ = _build_test_client(fetcher, agy, cms)

    try:
        with client:
            client.patch(
                "/api/v1/stories/config",
                json={
                    "story_output_dir": str(tmp_path / "story"),
                    "ai_enabled": False,
                    "auto_translate_en": False,
                    "auto_download_images": False,
                },
            )
            res = client.post(
                "/api/v1/stories/scrape?inline=true",
                json={"url": f"{base}/chapter-1", "delay_seconds": 0.0},
            )
            assert res.status_code == 202
            data = res.json()
            assert data["status"] == "ready"
            assert data["total_chapters"] == 3
            assert [c["source_url"] for c in data["chapters"]] == [
                f"{base}/chapter-1",
                f"{base}/chapter-2",
                f"{base}/chapter-3",
            ]
    finally:
        app.dependency_overrides.clear()


def test_long_story_title_over_255_chars_truncates_cms_search_and_titles(tmp_path: Path) -> None:
    from app.modules.stories.cms_client import (
        CMS_MAX_FIELD_LEN,
        CMS_MAX_SEARCH_LEN,
        choose_unique_series_name_and_slug,
        truncate_cms_text,
    )

    long_title = (
        "THE PRINCE THOUGHT HIS WIFE'S DEATH HAD LEFT HIM WITH ONLY ONE PRECIOUS MEMORY: "
        "THEIR BABY DAUGHTER. THEN HIS LITTLE GIRL CRAWLED TOWARD A POOR MAID AND CALLED HER "
        '"MAMA" IN FRONT OF TWELVE PRINCESSES. BUT THE REAL SHOCK CAME WHEN THE QUEEN RECOGNIZED '
        "THE HANDWRITING ON THE MAID'S HANDKERCHIEF—IT WAS HER DEAD DAUGHTER'S."
    )
    assert len(long_title) > 255

    trimmed_search = truncate_cms_text(long_title, CMS_MAX_SEARCH_LEN)
    assert len(trimmed_search) <= CMS_MAX_SEARCH_LEN
    assert not trimmed_search.endswith(" ")

    # Even when colliding with an existing series of the same truncated name, "(2)" stays <= 255
    u1, s1 = choose_unique_series_name_and_slug(long_title, [])
    assert len(u1) <= CMS_MAX_FIELD_LEN
    u2, s2 = choose_unique_series_name_and_slug(long_title, [{"name": u1, "slug": s1}])
    assert u2.endswith(" (2)")
    assert len(u2) <= CMS_MAX_FIELD_LEN
    assert s2.endswith("-2")

    base = "https://breakingreport.treeiq.biz/blog/his-front-maid-wife-long-slug"
    ch1_html = f"""
      <html><head><meta property="og:title" content='{long_title}' /></head>
      <body>
        <nav aria-label="Breadcrumb">
          <a href="/">Home</a>
          <a href="{base}">{long_title}</a>
        </nav>
        <h1>Chapter 1 - The Beginning</h1>
        <article><p>First paragraph of the royal drama story.</p><p>Second paragraph with rich details.</p></article>
      </body></html>
    """

    class StrictLengthCmsClient(FakeCmsClient):
        def __init__(self) -> None:
            super().__init__()
            self.search_queries: list[str] = []

        async def search_series(self, api_base_url: str, token: str, query_text: str | None = None):
            q = (query_text or "").strip()
            self.search_queries.append(q)
            if len(q) > 255:
                raise CmsApiError("HTTP 422: The search may not be greater than 255 characters.", status_code=422)
            return self.existing_series

        async def create_series(self, api_base_url: str, token: str, payload: dict[str, Any]):
            assert len(payload["title"]) <= 255
            assert len(payload["slug"]) <= 200
            return await super().create_series(api_base_url, token, payload)

        async def create_chapter_posts(self, api_base_url: str, token: str, payload: dict[str, Any]):
            assert len(payload["title"]) <= 255
            return await super().create_chapter_posts(api_base_url, token, payload)

    fetcher = FakeFetcher({f"{base}/chapter-1": ch1_html, base: ch1_html})
    agy = FakeAgyHelper()
    cms = StrictLengthCmsClient()
    client, _ = _build_test_client(fetcher, agy, cms)

    try:
        with client:
            client.patch(
                "/api/v1/stories/config",
                json={
                    "api_base_url": "https://vmteasyaz.feji.io/api",
                    "api_token": "tok_cms_strict_255",
                    "story_output_dir": str(tmp_path / "story"),
                    "ai_enabled": False,
                    "auto_translate_en": False,
                    "auto_download_images": False,
                },
            )
            res = client.post(
                "/api/v1/stories/scrape-and-publish?inline=true",
                json={"url": f"{base}/chapter-1", "delay_seconds": 0.0, "upload_images_to_cdn": False},
            )
            assert res.status_code == 200, res.text
            out = res.json()
            assert out["status"] == "published", out
            assert out["verified"] is True
            assert len(cms.search_queries) == 1
            assert 0 < len(cms.search_queries[0]) <= 255
            assert len(cms.created_series_calls[0]["title"]) <= 255
            assert len(cms.created_post_payloads[0]["title"]) <= 255
    finally:
        app.dependency_overrides.clear()

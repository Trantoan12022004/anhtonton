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
from app.modules.stories.cms_client import CmsApiError, get_cms_client
from app.modules.stories.feji_admin_client import get_feji_admin_client
from app.modules.stories.models import StoryCmsConfig, StorySiteProfile
from app.modules.stories.scraper import StoryFetchError, get_story_fetcher
from app.modules.stories.sheets_issues_client import (
    get_issue_sheet_client,
    normalize_sheet_item,
)
from app.modules.stories.ttc_cms_client import get_ttc_cms_client
from app.modules.stories.ttc_studio_client import get_ttc_studio_client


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


class FakeIssueSheetClient:
    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []

    async def list_issues(self, sheet_url: str, secret: str | None = None) -> list[dict[str, Any]]:
        return [normalize_sheet_item(r) for r in reversed(self.rows)]

    async def submit_issue(
        self,
        sheet_url: str,
        payload: dict[str, Any],
        secret: str | None = None,
    ) -> dict[str, Any]:
        issue_type = str(payload.get("issue_type") or "scrape_error")
        domain = str(payload.get("domain") or "").strip().lower()
        cms_target = str(payload.get("cms_target_domain") or "").strip().lower()
        now_iso = "2026-12-05T10:00:00Z"

        for row in self.rows:
            if row["status"] == "Đã cập nhật" or row["issue_type"] != issue_type:
                continue
            same_key = (
                (row["cms_target_domain"] or row["domain"]) == (cms_target or domain)
                if issue_type == "cms_publish_error"
                else row["domain"] == domain
            )
            if same_key:
                row["occurrence_count"] += 1
                row["sample_url"] = payload.get("sample_url") or row["sample_url"]
                row["cms_target_domain"] = cms_target or row.get("cms_target_domain")
                row["error_message"] = payload.get("error_message") or row.get("error_message")
                if payload.get("user_note"):
                    row["user_note"] = payload.get("user_note")
                row["last_seen_at"] = now_iso
                return normalize_sheet_item(row)

        row = {
            "id": f"row-{len(self.rows) + 2}",
            "first_seen_at": now_iso,
            "last_seen_at": now_iso,
            "issue_type": issue_type,
            "domain": domain,
            "cms_target_domain": cms_target or None,
            "sample_url": payload.get("sample_url") or "",
            "story_title": payload.get("story_title"),
            "source_mode": payload.get("source_mode") or "manual",
            "story_id": payload.get("story_id"),
            "auto_item_id": payload.get("auto_item_id"),
            "parser_used": payload.get("parser_used"),
            "scraped_chapters": payload.get("scraped_chapters"),
            "expected_chapters": payload.get("expected_chapters"),
            "error_message": payload.get("error_message"),
            "user_note": payload.get("user_note"),
            "occurrence_count": 1,
            "status": "Chưa cập nhật",
            "fixed_at": None,
            "fix_note": None,
        }
        self.rows.append(row)
        return normalize_sheet_item(row)

    def set_row_status(self, row_id: str, status_text: str, fix_note: str | None = None) -> None:
        for row in self.rows:
            if row["id"] == row_id:
                row["status"] = status_text
                if fix_note is not None:
                    row["fix_note"] = fix_note
                if status_text == "Đã cập nhật":
                    row["fixed_at"] = "2026-12-05T11:00:00Z"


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
        self.fail_series_422_once = False
        self.fail_post_422_once = False

    async def fetch_metadata(self, api_base_url: str, token: str, *, author: str | None = None):
        return {
            "categories": [{"id": 1, "name": "Drama"}],
            "tags": [{"id": 5, "name": "Viral"}],
            "series": self.existing_series,
        }

    async def search_series(self, api_base_url: str, token: str, query_text: str | None = None):
        return self.existing_series

    async def create_series(self, api_base_url: str, token: str, payload: dict[str, Any]):
        if self.fail_series_422_once:
            self.fail_series_422_once = False
            raise CmsApiError(
                'HTTP 422: {"message": "The slug has already been taken."}',
                status_code=422,
            )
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
        if self.fail_post_422_once:
            self.fail_post_422_once = False
            raise CmsApiError(
                'HTTP 422: {"message": "The permalink has already been taken."}',
                status_code=422,
            )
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


class FakeTtcCmsClient:
    def __init__(self) -> None:
        self.created_posts: list[dict[str, Any]] = []
        self.deleted_ids: list[int] = []

    async def fetch_metadata(self, site_url: str, email: str, password: str):
        return {"categories": [{"id": 7, "name": "Drama Us No 1"}], "tags": [], "series": [], "sites": []}

    async def create_story_post(self, site_url: str, email: str, password: str, **kwargs: Any):
        pid = 2311 + len(self.created_posts)
        slug = "teasy-merged-story-abc1"
        rec = {
            "postId": pid,
            "slug": slug,
            "link": f"https://vmstoryav.teasy.live/story/{slug}",
            "status": "PUBLISHED" if kwargs.get("status_value") != "draft" else "DRAFT",
            "title": kwargs.get("title"),
            "body_html": kwargs.get("body_html"),
            "excerpt": kwargs.get("excerpt"),
        }
        self.created_posts.append(rec)
        return rec

    async def verify_post(self, site_url: str, email: str, password: str, post_id: int, public_url: str, *, expect_published: bool = True):
        return True, []

    async def delete_post(self, site_url: str, email: str, password: str, post_id: int) -> None:
        self.deleted_ids.append(post_id)


class FakeTtcStudioClient:
    def __init__(self) -> None:
        self.published_calls: list[dict[str, Any]] = []
        self.link_calls: list[dict[str, Any]] = []
        self.deleted_batches: list[list[int]] = []

    async def fetch_metadata(self, portal_url: str, email: str, password: str, *, target_site_id: str | None = None):
        sites = [
            {"id": "34", "name": "dailydramaca Drama US · dailydramaca.zaply.live", "domain": "dailydramaca.zaply.live"},
            {"id": "31", "name": "dailydramaus Drama US · dailydramaus.zaply.live", "domain": "dailydramaus.zaply.live"},
        ]
        return {
            "categories": [{"id": 12, "name": "Drama US"}],
            "tags": [],
            "series": [],
            "sites": sites,
            "selected_site_id": target_site_id or "34",
        }

    async def publish_story(self, portal_url: str, email: str, password: str, **kwargs: Any):
        self.published_calls.append(kwargs)
        chapters = kwargs.get("chapters") or []
        posts = []
        for idx, _ch in enumerate(chapters, start=1):
            aid = 420000 + idx
            slug = f"chapter-{idx}-studio-novel"
            posts.append(
                {
                    "postId": aid,
                    "slug": slug,
                    "title": f"Chapter {idx} — {kwargs.get('story_title')}",
                    "link": f"https://dailydramaca.zaply.live/{aid}-{slug}",
                }
            )
        return {
            "posts": posts,
            "first_chapter_url": posts[0]["link"] if posts else None,
            "target_host": "dailydramaca.zaply.live",
            "linked_chapters": len(posts) >= 2,
            "link_warning": None,
        }

    async def link_existing_articles(self, portal_url: str, email: str, password: str, *, domain_id: str, series_title: str, article_ids: list[int]):
        self.link_calls.append({"domain_id": domain_id, "series_title": series_title, "article_ids": article_ids})
        return True, None

    async def verify_articles(self, portal_url: str, email: str, password: str, *, domain_id: str, posts: list[dict[str, Any]], expect_published: bool = True, expect_linked: bool = False):
        return True, []

    async def delete_articles(self, portal_url: str, email: str, password: str, *, domain_id: str, article_ids: list[int]) -> int:
        self.deleted_batches.append(article_ids)
        return len(article_ids)


class FakeFejiAdminClient:
    def __init__(self) -> None:
        self.published_calls: list[dict[str, Any]] = []
        self.verify_calls: list[dict[str, Any]] = []
        self.deleted_batches: list[list[int]] = []

    async def fetch_metadata(self, site_url: str, username: str, password: str):
        return {
            "categories": [{"id": 14, "name": "Fighter"}, {"id": 13, "name": "Drama"}],
            "tags": [{"id": 111, "name": "Bollywood"}, {"id": 110, "name": "Story"}],
            "series": [],
            "sites": [],
        }

    async def publish_story(self, site_url: str, username: str, password: str, **kwargs: Any):
        self.published_calls.append({"site_url": site_url, "username": username, **kwargs})
        chapters = kwargs.get("chapters") or []
        origin = site_url.rstrip("/")
        posts = []
        for idx, _ch in enumerate(chapters, start=1):
            pid = 9100 + idx
            slug = f"chapter-{idx}-feji-login-novel"
            posts.append(
                {
                    "postId": pid,
                    "title": f"Chapter {idx} — {kwargs.get('story_title')}",
                    "slug": slug,
                    "link": f"{origin}/blog/{slug}",
                }
            )
        return {
            "posts": posts,
            "first_chapter_url": posts[0]["link"] if posts else None,
            "cover_image_url": kwargs.get("cover_image_url"),
            "uploaded_images_count": 1 if kwargs.get("upload_images_to_cdn") and kwargs.get("cover_local_path") else 0,
            "linked_chapters": True,
            "link_warning": None,
        }

    async def verify_posts(
        self,
        site_url: str,
        username: str,
        password: str,
        *,
        posts: list[dict[str, Any]],
        expect_published: bool = True,
    ):
        self.verify_calls.append({"site_url": site_url, "posts": posts, "expect_published": expect_published})
        return True, []

    async def delete_posts(self, site_url: str, username: str, password: str, post_ids: list[int]) -> int:
        self.deleted_batches.append(post_ids)
        return len(post_ids)


def _build_test_client(
    fetcher: FakeFetcher,
    cms: FakeCmsClient,
    sheet_client: FakeIssueSheetClient | None = None,
    ttc_cms_client: FakeTtcCmsClient | None = None,
    ttc_studio_client: FakeTtcStudioClient | None = None,
    feji_admin_client: FakeFejiAdminClient | None = None,
):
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

    sheet = sheet_client or FakeIssueSheetClient()
    ttc_cms = ttc_cms_client or FakeTtcCmsClient()
    ttc_studio = ttc_studio_client or FakeTtcStudioClient()
    feji_admin = feji_admin_client or FakeFejiAdminClient()
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_story_fetcher] = lambda: fetcher
    app.dependency_overrides[get_cms_client] = lambda: cms
    app.dependency_overrides[get_issue_sheet_client] = lambda: sheet
    app.dependency_overrides[get_ttc_cms_client] = lambda: ttc_cms
    app.dependency_overrides[get_ttc_studio_client] = lambda: ttc_studio
    app.dependency_overrides[get_feji_admin_client] = lambda: feji_admin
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
    cms = FakeCmsClient()
    client, SessionLocal = _build_test_client(fetcher, cms)

    try:
        with client:
            # Configure plaintext API token + bsu_ upload token + temp story dir (masked in API responses)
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
                assert row.encrypted_api_token == "secret_cms_api_token_9999"
                assert row.encrypted_upload_token == "bsu_secret_upload_token_8888"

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


def test_saved_site_profile_recipe_parses_custom_domain_without_agy(tmp_path: Path) -> None:
    import json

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
    cms = FakeCmsClient()
    client, TestingSessionLocal = _build_test_client(fetcher, cms)

    try:
        with client:
            with TestingSessionLocal() as db:
                db.add(
                    StorySiteProfile(
                        domain="novel-alien.example",
                        parser_type="custom_recipe",
                        recipe_json=json.dumps(
                            {
                                "story_title_selector": ".weird-story-title",
                                "chapter_title_selector": ".weird-ch-title",
                                "content_container_selector": ".weird-body",
                                "remove_selectors": [".promo-box"],
                                "first_chapter_url": "https://novel-alien.example/read/1",
                                "prev_chapter_selector": "a.go-prev",
                                "next_chapter_selector": "a.go-next",
                            }
                        ),
                    )
                )
                db.commit()

            client.patch(
                "/api/v1/stories/config",
                json={
                    "story_output_dir": str(tmp_path / "story"),
                    "auto_translate_en": False,
                    "auto_download_images": False,
                },
            )

            r1 = client.post(
                "/api/v1/stories/scrape?inline=true",
                json={"url": "https://novel-alien.example/read/2", "delay_seconds": 0.0},
            )
            assert r1.status_code == 202
            d1 = r1.json()
            assert d1["status"] == "ready"
            assert d1["ai_assisted"] is False
            assert d1["total_chapters"] == 2
            assert d1["detected_language"] == "vi"
            assert d1["was_translated"] is False
            assert d1["title"] == "Truyện Đêm Khuya"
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
    cms = FakeCmsClient()
    client, _ = _build_test_client(fetcher, cms)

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
            <html><head><title>Truyện Đêm Khuya</title></head><body>
              <article>
                <h1>Truyện Đêm Khuya</h1>
                <p>Mười năm trước, một cơn mưa lớn kéo dài suốt cả đêm đông lạnh giá tại vùng núi phía Bắc.</p>
                <p>Không ai biết người phụ nữ bí ẩn kia đã rời khỏi ngôi nhà gỗ cũ kỹ bằng cách nào.</p>
              </article>
            </body></html>
        """,
    }
    fetcher = FakeFetcher(pages)
    cms = FakeCmsClient()
    client, _ = _build_test_client(fetcher, cms)

    try:
        with client:
            client.patch(
                "/api/v1/stories/config",
                json={
                    "api_base_url": "https://vmteasyaz.feji.io/api",
                    "website_domain": "vmteasyaz.feji.io",
                    "api_token": "secret_cms_token_12345",
                    "story_output_dir": str(tmp_path / "story"),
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
    cms = FakeCmsClient()
    client, _ = _build_test_client(fetcher, cms)

    try:
        with client:
            client.patch(
                "/api/v1/stories/config",
                json={
                    "story_output_dir": str(tmp_path / "story"),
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
    cms = StrictLengthCmsClient()
    client, _ = _build_test_client(fetcher, cms)

    try:
        with client:
            client.patch(
                "/api/v1/stories/config",
                json={
                    "api_base_url": "https://vmteasyaz.feji.io/api",
                    "api_token": "tok_cms_strict_255",
                    "story_output_dir": str(tmp_path / "story"),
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


def test_wp_chsp_hadu_toc_cover_uploads_and_related_isolation(tmp_path: Path) -> None:
    """Covers storyus.hadu.io.vn (WordPress Flatsome + CHSP chapter plugin):
    - Collects all chapters from .chsp-toc (ignoring unrelated Flatsome related-post links)
    - Keeps /uploads/ cover image (not falsely rejected by 'ads' substring)
    - Strips .chsp-toc, .chsp-pnnav, .blog-share inside .entry-content
    """
    ch1_url = "https://storyus.hadu.io.vn/chapter-1-the-winter-that-knew-my-name-h397/"
    ch2_url = "https://storyus.hadu.io.vn/chapter-2-part-2-the-winter-that-knew-my-name-k397/"
    other_url = "https://storyus.hadu.io.vn/chapter-1-when-titan-broke-the-leash-390/"

    toc_widget = f"""
      <div class="chsp-toc">
        <button class="chsp-toc__trigger">Chapter 1/2</button>
        <a href="{ch1_url}">Part 1: THE WINTER THAT KNEW MY NAME H397</a>
        <a href="{ch2_url}">Part 2: PART 2 - THE WINTER THAT KNEW MY NAME K397</a>
      </div>
    """
    related_widget = f"""
      <div class="row large-columns-3">
        <a class="plain" href="{other_url}">WHEN TITAN BROKE THE LEASH CHAPTER 1</a>
      </div>
    """

    pages = {
        ch1_url: f"""
            <html><head>
              <meta property="og:site_name" content="DailyFeed" />
              <meta property="og:title" content="Chapter 1: The Winter That Knew My Name h397 - DailyFeed" />
              <meta property="og:image" content="https://cdn.maxone.media/s7651/uploads/2026/11/cover-38.jpg" />
            </head><body>
              <h1 class="entry-title">Chapter 1: The Winter That Knew My Name h397</h1>
              <div class="entry-content single-page">
                {toc_widget}
                <p>PART 1: The Tear That Chose Me</p>
                <p>The snow fell across the courtyard as the queen watched in silence.</p>
                <p>Mira stepped forward and held the silver needle steady.</p>
                <div class="chsp-pnnav"><a class="chsp-pnnav__card chsp-pnnav__card--next" href="{ch2_url}">Next Part → Part 2</a></div>
                <div class="blog-share text-center"><a href="https://facebook.com/sharer.php">Share</a></div>
              </div>
              {related_widget}
            </body></html>
        """,
        ch2_url: f"""
            <html><head>
              <meta property="og:site_name" content="DailyFeed" />
            </head><body>
              <h1 class="entry-title">Chapter 2: PART 2 – The Winter That Knew My Name k397</h1>
              <div class="entry-content single-page">
                {toc_widget}
                <p>PART 2: The Locked Sewing Room</p>
                <p>The heavy oak door opened to reveal a candle still burning on the table.</p>
                <p>Every stitch on the cloak carried a memory no one dared speak aloud.</p>
                <div class="chsp-pnnav"><a class="chsp-pnnav__card chsp-pnnav__card--prev" href="{ch1_url}">← Previous Part</a></div>
              </div>
              {related_widget}
            </body></html>
        """,
    }

    fetcher = FakeFetcher(pages)
    cms = FakeCmsClient()
    client, _ = _build_test_client(fetcher, cms)

    try:
        with client:
            client.patch(
                "/api/v1/stories/config",
                json={
                    "story_output_dir": str(tmp_path / "story"),
                    "auto_translate_en": False,
                    "auto_download_images": False,
                },
            )
            res = client.post(
                "/api/v1/stories/scrape?inline=true",
                json={"url": ch1_url, "delay_seconds": 0.0},
            )
            assert res.status_code == 202, res.text
            data = res.json()
            assert data["parser_used"] == "wp_chsp"
            assert data["title"] == "The Winter That Knew My Name h397"
            assert data["cover_image_url"] == "https://cdn.maxone.media/s7651/uploads/2026/11/cover-38.jpg"
            assert data["total_chapters"] == 2
            assert [c["source_url"] for c in data["chapters"]] == [ch1_url, ch2_url]
            ch1_text = " ".join(e["text"] or "" for e in data["chapters"][0]["elements"])
            assert "Next Part" not in ch1_text
            assert "WHEN TITAN" not in ch1_text
            assert "silver needle steady" in ch1_text
    finally:
        app.dependency_overrides.clear()


def test_brpro_energy_myhealth_toc_redirect_portuguese_and_vip_stop(tmp_path: Path) -> None:
    """Covers br.energy-myhealth.com (BRPro Novel CMS):
    - Entry URL with ?fbclid=...#brpl348 discovers /book/46132 public TOC
    - Reuses cached Chapter 1 via og:url canonical link, scrapes public chapters 1..2
    - Stops cleanly at VIP/paywalled Chapter 3 ('Carregando conteúdo...') without scraping related books
    - Accurately detects Portuguese ('pt') rather than Vietnamese ('vi')
    """
    entry_url = "https://br.energy-myhealth.com/book_UWlNM3UyV1VUL3BXWjBPQVp1TGl1Zz09?fbclid=abc123#brpl348"
    book_url = "https://br.energy-myhealth.com/book/46132"
    ch1_url = "https://br.energy-myhealth.com/book/chapter/13018440"
    ch2_url = "https://br.energy-myhealth.com/book/chapter/13018441"
    ch3_vip_url = "https://br.energy-myhealth.com/book/chapter/13018442"

    related_books = """
      <ul class="nlist noval">
        <li><a href="/book/46194"><div class="desc">História relacionada que não deve ser copiada.</div></a></li>
      </ul>
    """

    pages = {
        entry_url: f"""
            <html><head>
              <title>Ele Escolheu a Amante - Capítulo 1 — A Carta Que Destruiu o Mafioso</title>
              <meta property="og:title" content="Ele Escolheu a Amante" />
              <meta property="og:url" content="http://br.energy-myhealth.com/book/chapter/13018440" />
              <meta property="og:image" content="https://cdn16.oss-us-west-1.aliyuncs.com/cover.png" />
            </head><body>
              <div><span><a href="/">Novela Mágica</a></span><span><a href="/book/46132">O Mafioso Abandonou a Esposa</a></span><span>Capítulo 1 — A Carta Que Destruiu o Mafioso</span></div>
              <div class="novelread">
                <h2>"O Mafioso Abandonou a Esposa" Capítulo 1 — A Carta Que Destruiu o Mafioso</h2>
                <div class="novelcontent">
                  <p>A música preenchia o salão de festas quando Augusto ergueu a taça diante de todos.</p>
                  <div>PUBLICIDADE</div>
                  <p>Ele não sabia que a esposa estava sozinha no hospital esperando por uma resposta que nunca veio.</p>
                </div>
                <a class="brpro-btn-next" onclick="JumpUrl('/book/chaptervip/13018441')">Próximo Capítulo</a>
                <a href="/book/46132" class="brpro-action-item">Livro</a>
              </div>
              {related_books}
            </body></html>
        """,
        book_url: f"""
            <html><body>
              <h1>O Mafioso Abandonou a Esposa Grávida</h1>
              <ul class="chaps-list" id="chapterlist">
                <li><a href="{ch1_url}">1. Capítulo 1 — A Carta Que Destruiu o Mafioso</a></li>
                <li><a href="{ch2_url}">2. Capítulo 2 — A Filha Que Ele Quase Perdeu</a></li>
                <li><a href="{ch3_vip_url}">3. Capítulo 3 — VIP Bloqueado</a></li>
              </ul>
            </body></html>
        """,
        ch2_url: f"""
            <html><head><title>O Mafioso - Capítulo 2 — A Filha Que Ele Quase Perdeu</title></head>
            <body>
              <div><span><a href="/book/46132">O Mafioso Abandonou a Esposa Grávida</a></span><span>Capítulo 2 — A Filha Que Ele Quase Perdeu</span></div>
              <div class="novelread">
                <div class="novelcontent">
                  <p>Dante passou a noite inteira sentado diante da porta fechada sem conseguir dizer uma palavra.</p>
                  <p>Quando o médico saiu com a carta nas mãos, o homem percebeu que perdera tudo.</p>
                </div>
              </div>
              {related_books}
            </body></html>
        """,
        ch3_vip_url: f"""
            <html><head><title>O Mafioso - Capítulo 3 — VIP Bloqueado</title></head>
            <body>
              <div class="novelread">
                <div class="novelcontent"><div>Carregando conteúdo...</div></div>
              </div>
              {related_books}
            </body></html>
        """,
    }

    fetcher = FakeFetcher(pages)
    cms = FakeCmsClient()
    client, _ = _build_test_client(fetcher, cms)

    try:
        with client:
            client.patch(
                "/api/v1/stories/config",
                json={
                    "story_output_dir": str(tmp_path / "story"),
                    "auto_translate_en": False,
                    "auto_download_images": False,
                },
            )
            res = client.post(
                "/api/v1/stories/scrape?inline=true",
                json={"url": entry_url, "delay_seconds": 0.0},
            )
            assert res.status_code == 202, res.text
            data = res.json()
            assert data["parser_used"] == "brpro"
            assert data["detected_language"] == "pt"
            assert data["title"] == "O Mafioso Abandonou a Esposa Grávida"
            assert data["cover_image_url"] == "https://cdn16.oss-us-west-1.aliyuncs.com/cover.png"
            assert data["total_chapters"] == 2
            assert data["chapters"][0]["title"] == "Capítulo 1 — A Carta Que Destruiu o Mafioso"
            assert data["chapters"][1]["title"] == "Capítulo 2 — A Filha Que Ele Quase Perdeu"
            all_text = " ".join(e["text"] or "" for c in data["chapters"] for e in c["elements"])
            assert "PUBLICIDADE" not in all_text
            assert "Carregando" not in all_text
            assert "História relacionada" not in all_text
    finally:
        app.dependency_overrides.clear()


def test_feji_series_idolsgift_div_paragraphs_and_feji_inkitt_recommendations(tmp_path: Path) -> None:
    """Covers both Feji CMS themes:
    1) newsfeed.idolsgift.com (feji_series): div-wrapped paragraphs, ?fbclid stripping, .series-nav__dropdown-list TOC
    2) hotnewdaily.feji.io (feji_inkitt): .inkitt-reader__content, .chapter-picker__sheet-list TOC with distinct chapter slugs,
       ignoring 'Read Now' links inside .inkitt-reader__recommendations
    """
    # --- 1) Idolsgift (feji_series) ---
    id_ch1_dirty = "https://newsfeed.idolsgift.com/blog/chapter-1-part-1-fourteen-nannies-028?fbclid=IwY2x"
    id_ch1 = "https://newsfeed.idolsgift.com/blog/chapter-1-part-1-fourteen-nannies-028"
    id_ch2 = "https://newsfeed.idolsgift.com/blog/chapter-2-part-2-fourteen-nannies-a028"

    id_toc = f"""
      <nav class="series-nav">
        <div class="series-nav__dropdown">
          <ul class="series-nav__dropdown-list">
            <li class="is-current"><a href="{id_ch1}">1 Chapter 1: PART 1</a></li>
            <li><a href="{id_ch2}">2 Chapter 2: PART 2</a></li>
          </ul>
        </div>
        <a class="series-nav__btn series-nav__btn--next" href="{id_ch2}">Next →</a>
      </nav>
    """

    # --- 2) Hotnewdaily.feji.io (feji_inkitt) ---
    fj_ch1 = "https://hotnewdaily.feji.io/blog/chapter-1-the-veil-that-remembered"
    fj_ch2 = "https://hotnewdaily.feji.io/blog/chapter-2-the-kings-twenty-one-year-lie"
    fj_unrelated = "https://hotnewdaily.feji.io/series/unrelated-tsunami-story"

    fj_picker = f"""
      <section class="chapter-picker__sheet" id="cp-sheet">
        <ol class="chapter-picker__sheet-list">
          <li class="is-current"><a href="{fj_ch1}">01 Chapter 1 - CHAPTER 1: THE VEIL THAT REMEMBERED</a></li>
          <li><a href="{fj_ch2}">02 Chapter 2 - CHAPTER 2: THE KING'S TWENTY-ONE-YEAR LIE</a></li>
        </ol>
      </section>
      <section class="inkitt-reader__recommendations">
        <h2>Further Recommendations</h2>
        <a class="inkitt-reader__recommendation-read" href="{fj_unrelated}">Read Now</a>
      </section>
    """

    pages = {
        id_ch1_dirty: f"""
            <html><head>
              <meta property="og:title" content="Chapter 1: PART 1 - Fourteen Nannies Ran Away 028" />
              <meta property="og:image" content="https://blog.igallery.blog/assets/cover-id.jpg" />
            </head><body>
              <h1 class="module-article-header__title">Fourteen Nannies Ran Away From the Mafia Boss's Son</h1>
              <div class="module-article-content__body">
                <div></div>
                <div>PART 1: The Little Boy Everyone Was Afraid to Touch</div>
                <div>The three-year-old son of Manhattan's most feared mafia boss threw a wooden toy train across the marble floor.</div>
                <div class="in-article-ad"></div>
                <div>My name is Cameron Jenkins, and I refused to walk out the door like the fourteen nannies before me.</div>
                <section class="module module-report-button">Report this article</section>
              </div>
              {id_toc}
            </body></html>
        """,
        id_ch2: f"""
            <html><head>
              <meta property="og:title" content="Chapter 2: PART 2 - Fourteen Nannies Ran Away a028" />
            </head><body>
              <h1 class="module-article-header__title">Fourteen Nannies Ran Away From the Mafia Boss's Son</h1>
              <div class="module-article-content__body">
                <div>PART 2: The File That Should Never Have Existed</div>
                <div>I stared at the folder bearing my mother's name, wondering how he had obtained it so quickly.</div>
                <div>Every page inside revealed a secret nobody in the penthouse wanted uncovered.</div>
              </div>
              {id_toc}
            </body></html>
        """,
        fj_ch1: f"""
            <html><head>
              <meta property="og:title" content="CHAPTER 1: THE VEIL THAT REMEMBERED" />
              <meta property="og:image" content="https://storage-1.igallery.blog/assets/cover-feji.png" />
            </head><body>
              <div class="inkitt-reader">
                <h1>She Was Humiliated Before the Royal Court</h1>
                <h2 class="inkitt-reader__chapter-title">1 | CHAPTER 1: THE VEIL THAT REMEMBERED</h2>
                <div class="inkitt-reader__content module-article-content__body">
                  <p>For three heartbeats, nobody in the royal ballroom moved.</p>
                  <div class="in-article-ad"></div>
                  <p>The orchestra had stopped playing beneath the crystal chandeliers.</p>
                </div>
                <nav class="inkitt-reader__chapter-navigation">
                  <a class="inkitt-reader__chapter-link inkitt-reader__chapter-link--next" href="{fj_ch2}">Next Chapter → CHAPTER 2: THE KING'S TWENTY-ONE-YEAR LIE</a>
                </nav>
                {fj_picker}
              </div>
            </body></html>
        """,
        fj_ch2: f"""
            <html><head>
              <meta property="og:title" content="CHAPTER 2: THE KING'S TWENTY-ONE-YEAR LIE" />
            </head><body>
              <div class="inkitt-reader">
                <h1>She Was Humiliated Before the Royal Court</h1>
                <h2 class="inkitt-reader__chapter-title">2 | CHAPTER 2: THE KING'S TWENTY-ONE-YEAR LIE</h2>
                <div class="inkitt-reader__content module-article-content__body">
                  <p>Duke Sebastian Ashford did not move a single muscle.</p>
                  <p>Someone inside this palace had been waiting for the princess to return for twenty-one years.</p>
                </div>
                {fj_picker}
              </div>
            </body></html>
        """,
    }

    fetcher = FakeFetcher(pages)
    cms = FakeCmsClient()
    client, _ = _build_test_client(fetcher, cms)

    try:
        with client:
            client.patch(
                "/api/v1/stories/config",
                json={
                    "story_output_dir": str(tmp_path / "story"),
                    "auto_translate_en": False,
                    "auto_download_images": False,
                },
            )
            # 1) Idolsgift
            r_id = client.post(
                "/api/v1/stories/scrape?inline=true",
                json={"url": id_ch1_dirty, "delay_seconds": 0.0},
            )
            assert r_id.status_code == 202, r_id.text
            d_id = r_id.json()
            assert d_id["parser_used"] == "feji_series"
            assert d_id["title"] == "Fourteen Nannies Ran Away From the Mafia Boss's Son"
            assert d_id["total_chapters"] == 2
            assert d_id["chapters"][0]["title"] == "Chapter 1 - The Little Boy Everyone Was Afraid to Touch"
            assert d_id["chapters"][1]["title"] == "Chapter 2 - The File That Should Never Have Existed"
            id_text = " ".join(e["text"] or "" for e in d_id["chapters"][0]["elements"])
            assert "wooden toy train" in id_text
            assert "Report this article" not in id_text

            # 2) Feji Inkitt
            r_fj = client.post(
                "/api/v1/stories/scrape?inline=true",
                json={"url": fj_ch1, "delay_seconds": 0.0},
            )
            assert r_fj.status_code == 202, r_fj.text
            d_fj = r_fj.json()
            assert d_fj["parser_used"] == "feji_inkitt"
            assert d_fj["title"] == "She Was Humiliated Before the Royal Court"
            assert d_fj["total_chapters"] == 2
            assert [c["source_url"] for c in d_fj["chapters"]] == [fj_ch1, fj_ch2]
            assert d_fj["chapters"][0]["title"] == "CHAPTER 1: THE VEIL THAT REMEMBERED"
            assert d_fj["chapters"][1]["title"] == "CHAPTER 2: THE KING'S TWENTY-ONE-YEAR LIE"
            fj_text = " ".join(e["text"] or "" for e in d_fj["chapters"][0]["elements"])
            assert "royal ballroom moved" in fj_text
            assert "Further Recommendations" not in fj_text
    finally:
        app.dependency_overrides.clear()


def test_yieldstudio_zaply_sitemap_cluster_and_og_title_guard(tmp_path: Path) -> None:
    """Covers dailydramauz.zaply.live (Yield Studio CMS):
    - Individual chapter pages have ZERO inter-chapter <a> links (only CSS #readmorePxContent)
    - Discovers full chapter cluster (1..N) from /sitemap.xml sorted by chapter number
    - Works even when entry URL has ?fbclid=... or points to a middle chapter
    - Rejects adjacent stories in sitemap via chapter uniqueness + og:title verification
    - Strips injected 'May you like' heading & .ys-mgid-unit ad containers
    """
    story_title = "A poor waitress was threatened over a $5,420 bill — until Booth Nine intervened"
    other_title = "A completely different story about a billionaire's secret twin"

    ch1_dirty = "https://dailydramauz.zaply.live/358011-chapter-1-the-check-they-wouldn-t-pay?fbclid=IwY2x"
    ch1 = "https://dailydramauz.zaply.live/358011-chapter-1-the-check-they-wouldn-t-pay"
    ch2 = "https://dailydramauz.zaply.live/358015-chapter-2-the-woman-in-the-photograph"
    ch3 = "https://dailydramauz.zaply.live/358014-chapter-3-the-price-of-keeping-quiet"
    ch4_wrong_story = "https://dailydramauz.zaply.live/358018-chapter-4-adjacent-wrong-story"
    next_story_ch1 = "https://dailydramauz.zaply.live/358043-chapter-1-the-cardboard-train"

    sitemap_xml = f"""<?xml version="1.0" encoding="UTF-8"?>
    <urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
      <url><loc>https://dailydramauz.zaply.live/357990-chapter-1-earlier-story</loc></url>
      <url><loc>{ch1}</loc><lastmod>2026-12-02T17:00:02+00:00</lastmod></url>
      <url><loc>{ch3}</loc><lastmod>2026-11-29T08:03:04+00:00</lastmod></url>
      <url><loc>{ch2}</loc><lastmod>2026-11-29T08:03:04+00:00</lastmod></url>
      <url><loc>{ch4_wrong_story}</loc><lastmod>2026-11-29T08:03:04+00:00</lastmod></url>
      <url><loc>{next_story_ch1}</loc><lastmod>2026-11-29T08:04:55+00:00</lastmod></url>
    </urlset>
    """

    def _make_ys_page(og_title: str, h1: str, body_p1: str, body_p2: str) -> str:
        return f"""
        <html><head>
          <meta property="og:site_name" content="dailydramauz News Drama USA" />
          <meta property="og:title" content="{og_title} - dailydramauz News Drama USA" />
          <meta property="og:image" content="https://cdn.yieldstudio.com/uploads/cover_og.jpg" />
        </head><body>
          <article>
            <header class="entry-header"><h1 class="entry-title">{h1}</h1></header>
            <div class="post-content entry-content post-content-readmore-px" id="readmorePxContent">
              <p>{body_p1}</p>
              <div class="ys-mgid-unit native_ad">Sponsored Ad Widget</div>
              <h3>May you like</h3>
              <p>{body_p2}</p>
            </div>
            <div class="readmore-fade-overlay"><button id="readMoreTrigger">Read More</button></div>
          </article>
          <footer>Published with <a href="https://yieldstudio.com">Yield Studio</a></footer>
        </body></html>
        """

    pages = {
        ch1_dirty: _make_ys_page(
            story_title,
            "Chapter 1 - THE CHECK THEY WOULDN'T PAY",
            "Natalie placed the five thousand dollar check calmly on the linen tablecloth.",
            "Gabriel Rossi stood up from Booth Nine and asked the manager to preserve the footage.",
        ),
        ch1: _make_ys_page(
            story_title,
            "Chapter 1 - THE CHECK THEY WOULDN'T PAY",
            "Natalie placed the five thousand dollar check calmly on the linen tablecloth.",
            "Gabriel Rossi stood up from Booth Nine and asked the manager to preserve the footage.",
        ),
        ch2: _make_ys_page(
            story_title,
            "Chapter 2 - THE WOMAN IN THE PHOTOGRAPH",
            "The photograph of Rebecca Bennett slipped from Natalie's coat pocket onto the marble floor.",
            "Gabriel studied the faded summer picture and recognized the woman immediately.",
        ),
        ch3: _make_ys_page(
            story_title,
            "Chapter 3 - THE PRICE OF KEEPING QUIET",
            "By morning the restaurant's corporate office had already received three witness statements.",
            "Higgins discovered his suspension notice had been overturned before noon.",
        ),
        ch4_wrong_story: _make_ys_page(
            other_title,
            "Chapter 4 - WRONG STORY",
            "This unrelated story chapter must be rejected by the og:title guard.",
            "It must never appear in Natalie's scraped story.",
        ),
        "https://dailydramauz.zaply.live/sitemap.xml": sitemap_xml,
    }

    fetcher = FakeFetcher(pages)
    cms = FakeCmsClient()
    client, _ = _build_test_client(fetcher, cms)

    try:
        with client:
            client.patch(
                "/api/v1/stories/config",
                json={
                    "story_output_dir": str(tmp_path / "story"),
                    "auto_translate_en": False,
                    "auto_download_images": False,
                },
            )
            res = client.post(
                "/api/v1/stories/scrape?inline=true",
                json={"url": ch1_dirty, "delay_seconds": 0.0},
            )
            assert res.status_code == 202, res.text
            data = res.json()
            assert data["parser_used"] == "yieldstudio"
            assert data["title"] == story_title
            assert data["cover_image_url"] == "https://cdn.yieldstudio.com/uploads/cover_og.jpg"
            assert data["total_chapters"] == 3
            assert [c["source_url"] for c in data["chapters"]] == [ch1, ch2, ch3]
            assert data["chapters"][0]["title"] == "Chapter 1 - THE CHECK THEY WOULDN'T PAY"
            assert data["chapters"][1]["title"] == "Chapter 2 - THE WOMAN IN THE PHOTOGRAPH"
            assert data["chapters"][2]["title"] == "Chapter 3 - THE PRICE OF KEEPING QUIET"
            all_txt = " ".join(e["text"] or "" for c in data["chapters"] for e in c["elements"])
            assert "May you like" not in all_txt
            assert "Sponsored Ad Widget" not in all_txt
            assert "WRONG STORY" not in all_txt
            assert "Rebecca Bennett" in all_txt
    finally:
        app.dependency_overrides.clear()


def test_site_issues_no_auto_log_and_manual_google_sheets_sync(tmp_path: Path, monkeypatch):
    from app.modules.stories import service as stories_service

    monkeypatch.setattr(
        stories_service.get_settings(),
        "issue_tracker_sheet_url",
        "https://script.google.com/macros/s/fake-issue-sheet/exec",
    )
    monkeypatch.setattr(
        stories_service.get_settings(),
        "issue_tracker_sheet_secret",
        "sheet_secret_token_999",
    )

    broken_url_1 = "https://broken-site.example/story-a/chapter-1"
    broken_url_2 = "https://broken-site.example/story-b/chapter-1"

    fetcher = FakeFetcher({})  # Every URL raises StoryFetchError 404
    cms = FakeCmsClient()
    sheet = FakeIssueSheetClient()
    client, _ = _build_test_client(fetcher, cms, sheet)

    try:
        with client:
            client.patch(
                "/api/v1/stories/config",
                json={
                    "story_output_dir": str(tmp_path / "story"),
                    "website_domain": "https://vmteasyaz.feji.io",
                    "auto_translate_en": False,
                    "auto_download_images": False,
                },
            )
            # Config endpoint is not exposed to end users
            assert client.get("/api/v1/stories/site-issues/config").status_code == 405
            assert (
                client.patch(
                    "/api/v1/stories/site-issues/config",
                    json={"sheet_url": "https://evil.example/exec"},
                ).status_code
                == 403
            )

            # 1. Failed scrape MUST NOT auto-save to Google Sheets
            r1 = client.post(
                "/api/v1/stories/scrape?inline=true",
                json={"url": broken_url_1, "delay_seconds": 0.0},
            )
            assert r1.status_code == 202
            assert r1.json()["status"] == "failed"

            issues_empty = client.get("/api/v1/stories/site-issues")
            assert issues_empty.status_code == 200
            assert issues_empty.json()["configured"] is True
            assert issues_empty.json()["sheet_url"] is None
            assert issues_empty.json()["stats"]["total"] == 0
            assert len(sheet.rows) == 0

            # 2. User explicitly clicks Report -> submits scrape_error with error details
            rep1 = client.post(
                "/api/v1/stories/site-issues",
                json={
                    "url": broken_url_1,
                    "issue_type": "scrape_error",
                    "source_mode": "manual",
                    "error_message": "HTTP 404 on broken-site.example",
                },
            )
            assert rep1.status_code == 201, rep1.text
            issue1 = rep1.json()
            assert issue1["domain"] == "broken-site.example"
            assert issue1["issue_type"] == "scrape_error"
            assert "404" in (issue1["error_message"] or "")
            assert issue1["occurrence_count"] == 1
            assert issue1["status"] == "unfixed"

            # Reporting second broken URL on same domain deduplicates while still open
            rep2 = client.post(
                "/api/v1/stories/site-issues",
                json={
                    "url": broken_url_2,
                    "issue_type": "scrape_error",
                    "source_mode": "manual",
                    "error_message": "Selector not matched",
                },
            )
            assert rep2.status_code == 201
            assert rep2.json()["id"] == issue1["id"]
            assert rep2.json()["occurrence_count"] == 2
            assert rep2.json()["sample_url"] == broken_url_2

            # 3. Report CMS publish error (stores cms_target_domain)
            cms_rep = client.post(
                "/api/v1/stories/site-issues",
                json={
                    "url": "https://source-novel.example/story/1",
                    "issue_type": "cms_publish_error",
                    "cms_target_domain": "https://vmteasyaz.feji.io",
                    "source_mode": "auto",
                    "story_title": "Cake Novel",
                    "error_message": "HTTP 401: Invalid CMS API Token",
                },
            )
            assert cms_rep.status_code == 201, cms_rep.text
            cms_item = cms_rep.json()
            assert cms_item["issue_type"] == "cms_publish_error"
            assert cms_item["cms_target_domain"] == "vmteasyaz.feji.io"

            # 4. Admin updates Google Sheets status directly -> app syncs read-only status
            sheet.set_row_status(issue1["id"], "Đang xử lý")
            in_prog = client.get("/api/v1/stories/site-issues?status=in_progress").json()
            assert len(in_prog["items"]) == 1
            assert in_prog["items"][0]["status"] == "in_progress"
            assert in_prog["stats"]["in_progress"] == 1
            assert in_prog["stats"]["cms_publish_error_unfixed"] == 1

            sheet.set_row_status(issue1["id"], "Đã cập nhật", fix_note="Added site parser")
            fixed_res = client.get("/api/v1/stories/site-issues?status=fixed").json()
            assert len(fixed_res["items"]) == 1
            assert fixed_res["items"][0]["is_fixed"] is True
            assert fixed_res["items"][0]["fix_note"] == "Added site parser"

            # 5. Users in app CANNOT update or delete issues (Admin manages status in Google Sheets)
            assert client.patch(
                f"/api/v1/stories/site-issues/{issue1['id']}",
                json={"is_fixed": True},
            ).status_code == 403
            assert client.delete(f"/api/v1/stories/site-issues/{issue1['id']}").status_code == 403
    finally:
        app.dependency_overrides.clear()


def test_site_issues_missing_chapters_optional_note_and_filters(tmp_path: Path, monkeypatch):
    from app.modules.stories import service as stories_service

    monkeypatch.setattr(
        stories_service.get_settings(),
        "issue_tracker_sheet_url",
        "https://script.google.com/macros/s/fake-issue-sheet/exec",
    )
    monkeypatch.setattr(
        stories_service.get_settings(),
        "issue_tracker_sheet_secret",
        None,
    )

    fetcher = FakeFetcher({})
    cms = FakeCmsClient()
    sheet = FakeIssueSheetClient()
    client, _ = _build_test_client(fetcher, cms, sheet)

    try:
        with client:
            client.patch(
                "/api/v1/stories/config",
                json={
                    "story_output_dir": str(tmp_path / "story"),
                    "auto_translate_en": False,
                    "auto_download_images": False,
                },
            )

            # 1. User reports missing chapters WITHOUT optional user_note
            rep_no_note = client.post(
                "/api/v1/stories/site-issues",
                json={
                    "url": "https://partial-site.example/novel/ch-1",
                    "issue_type": "missing_chapters",
                    "source_mode": "manual",
                    "story_title": "Incomplete Novel",
                    "parser_used": "universal",
                    "scraped_chapters": 3,
                    "expected_chapters": 12,
                },
            )
            assert rep_no_note.status_code == 201, rep_no_note.text
            d1 = rep_no_note.json()
            assert d1["domain"] == "partial-site.example"
            assert d1["issue_type"] == "missing_chapters"
            assert d1["user_note"] is None
            assert d1["scraped_chapters"] == 3
            assert d1["expected_chapters"] == 12

            # 2. Report with optional user_note from Auto pipeline
            rep_auto = client.post(
                "/api/v1/stories/site-issues",
                json={
                    "url": "https://auto-broken.example/book/1",
                    "issue_type": "scrape_error",
                    "source_mode": "auto",
                    "auto_item_id": 77,
                    "error_message": "HTTP 403 Forbidden",
                    "user_note": "Needs cloudscraper",
                },
            )
            assert rep_auto.status_code == 201

            auto_list = client.get("/api/v1/stories/site-issues?source_mode=auto").json()
            assert len(auto_list["items"]) == 1
            assert auto_list["items"][0]["domain"] == "auto-broken.example"
            assert auto_list["items"][0]["user_note"] == "Needs cloudscraper"

            miss_list = client.get(
                "/api/v1/stories/site-issues?issue_type=missing_chapters&q=partial-site"
            ).json()
            assert len(miss_list["items"]) == 1
            assert miss_list["items"][0]["id"] == d1["id"]
    finally:
        app.dependency_overrides.clear()


def test_truncated_url_sitemap_resolution_feji_recommended_strip_and_ch1_prologue(tmp_path: Path):
    import asyncio
    from app.modules.stories.parsers import parse_story_entry, split_single_page_parts, ContentElement
    from app.modules.stories.scraper import scrape_full_story

    truncated_url = "https://dailyhumanity.cafex.biz/.../her-dance-silenced"
    resolved_url = (
        "https://dailyhumanity.feji.io/blog/"
        "her-dance-silenced-the-royal-court-but-the-mark-on-her-gown-terrified-the-prince"
    )
    feji_html = """<!DOCTYPE html>
<html lang="en">
<head><title>HER DANCE SILENCED THE ROYAL COURT</title></head>
<body class="theme-inkitt">
  <article class="inkitt-reader__main">
    <h1 class="module-article-header__title">HER DANCE SILENCED THE ROYAL COURT</h1>
    <h2 class="inkitt-reader__chapter-title">1 | HER DANCE SILENCED THE ROYAL COURT</h2>
    <div class="inkitt-reader__content module-article-content__body">
      <h1>THE GIRL IN PINK WHO BROKE THE ROYAL CURSE</h1>
      <p>The entire royal court laughed when she stepped onto the spinning golden platform.</p>
      <p>Her mother had trained her to balance and dance on moving blades since age seven.</p>
      <p>When the prince spotted the silver rose mark on her gown, his goblet shattered.</p>
      <h2>CHAPTER 2: THE KINGDOM BUILT UPON A LIE</h2>
      <p>Beneath the marble throne lay an ancient iron chest bearing seven kings' seals.</p>
      <p>The queen had waited twenty years in exile to reclaim what was stolen.</p>
      <h2>CHAPTER 5: THE TRIAL OF TWO KINGS</h2>
      <p>The morning after the surrender, the people awoke remembering their true lineage.</p>
      <p>THE END.</p>
      <div style="margin-top: 40px; border-top: 1px solid #edeff2cf;">
        <h2 style="margin-top: 0;">Chapter 3: THE DAUGHTER NOBODY CLAIMED</h2>
        <div class="recommended-thumbnail"><img src="https://cdn.example/rec.jpg" /></div>
        <p>Unrelated recommended story text that must be stripped completely.</p>
      </div>
    </div>
  </article>
</body>
</html>"""

    pages = {
        "https://dailyhumanity.cafex.biz/robots.txt": "User-agent: *\nSitemap: https://dailyhumanity.feji.io/sitemap.xml\n",
        "https://dailyhumanity.feji.io/sitemap.xml": (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
            "<sitemap><loc>https://dailyhumanity.feji.io/sitemap-pages.xml</loc></sitemap>"
            "<sitemap><loc>https://dailyhumanity.feji.io/sitemap-posts.xml</loc></sitemap>"
            "</sitemapindex>"
        ),
        "https://dailyhumanity.feji.io/sitemap-posts.xml": (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
            "<url><loc>https://dailyhumanity.feji.io/blog/unrelated-christmas-story</loc></url>"
            f"<url><loc>{resolved_url}</loc></url>"
            "</urlset>"
        ),
        resolved_url: feji_html,
    }
    fetcher = FakeFetcher(pages)
    res = asyncio.run(
        scrape_full_story(
            url=truncated_url,
            story_root_dir=tmp_path / "story",
            fetcher=fetcher,  # type: ignore[arg-type]
            download_images=False,
            translate_to_en=False,
            delay_seconds=0.0,
        )
    )
    assert res["parser_used"] == "feji_inkitt"
    chapters = res["chapters"]
    assert len(chapters) == 3
    assert chapters[0]["chapter_number"] == 1
    assert "royal court laughed" in chapters[0]["elements"][0]["text"]
    assert "CHAPTER 2" in chapters[1]["title"].upper()
    assert "CHAPTER 5" in chapters[2]["title"].upper()
    all_text = " ".join(
        el.get("text", "") for ch in chapters for el in ch["elements"]
    )
    assert "Unrelated recommended story" not in all_text
    assert "DAUGHTER NOBODY CLAIMED" not in all_text

    # Single marker ("CHAPTER 2") + meaningful leading Chapter 1 paragraphs must split into 2 chapters
    single_marker_els = [
        ContentElement(type="text", text="Opening paragraph of chapter one with enough words."),
        ContentElement(type="text", text="Second paragraph of chapter one continuing the plot."),
        ContentElement(type="heading", text="CHAPTER 2: THE NEXT DAY"),
        ContentElement(type="text", text="Chapter two begins here with full details."),
    ]
    split = split_single_page_parts(single_marker_els, "https://example.com/s", "My Story")
    assert split is not None and len(split) == 2
    assert "Opening paragraph" in split[0].elements[0].text
    assert "CHAPTER 2" in split[1].title.upper()

    # JS redirect shim + Quizfoto START button
    shim_url = "https://lifestoriesai.net/chapter-1-the-veil"
    dest_url = "https://hotnewdaily.feji.io/blog/chapter-1-the-veil"
    shim_pages = {
        shim_url: f'<html><head><title>Redirect</title></head><body><script>window.location.href="{dest_url}";</script></body></html>',
        dest_url: '<html><body><article><h1>THE VEIL</h1><p>Paragraph 1 of the story.</p><p>Paragraph 2 of the story.</p></article></body></html>',
    }
    res_shim = asyncio.run(
        scrape_full_story(
            url=shim_url,
            story_root_dir=tmp_path / "story2",
            fetcher=FakeFetcher(shim_pages),  # type: ignore[arg-type]
            download_images=False,
            translate_to_en=False,
            delay_seconds=0.0,
        )
    )
    assert len(res_shim["chapters"]) == 1
    assert "Paragraph 1" in res_shim["chapters"][0]["elements"][0]["text"]

    quizfoto_cover = (
        '<html><body><h1>She Kicked His Cane</h1>'
        '<a href="/story/11482/1/she-kicked-his-cane">START</a></body></html>'
    )
    q_meta = parse_story_entry(
        "https://www.quizfoto.com/story-start/11482/she-kicked-his-cane",
        quizfoto_cover,
    )
    assert q_meta.first_chapter_url == "https://www.quizfoto.com/story/11482/1/she-kicked-his-cane"


def test_cms_slug_200_char_suffix_and_422_retry_on_series_and_posts(tmp_path: Path):
    from app.modules.stories.cms_client import build_suffixed_slug

    long_slug = "a" * 200
    suffixed = build_suffixed_slug(long_slug, "2")
    assert len(suffixed) <= 200
    assert suffixed.endswith("-2")

    story_url = "https://slug-retry.example/novel/chapter-1"
    pages = {
        story_url: """
            <html><head><meta property="og:title" content="Collision Novel" /></head>
            <body><article><h1>Chapter 1</h1>
            <p>First long paragraph to ensure proper extraction from the HTML page.</p>
            <p>Second paragraph continuing the storyline with enough narrative content.</p>
            </article></body></html>
        """,
    }
    fetcher = FakeFetcher(pages)
    cms = FakeCmsClient()
    cms.fail_series_422_once = True
    cms.fail_post_422_once = True
    client, _ = _build_test_client(fetcher, cms)

    try:
        with client:
            client.patch(
                "/api/v1/stories/config",
                json={
                    "api_base_url": "https://vmteasyaz.feji.io/api",
                    "website_domain": "https://vmteasyaz.feji.io",
                    "api_token": "tok_retry_test_123456",
                    "story_output_dir": str(tmp_path / "story"),
                    "auto_translate_en": False,
                    "auto_download_images": False,
                },
            )
            s_res = client.post(
                "/api/v1/stories/scrape?inline=true",
                json={"url": story_url, "delay_seconds": 0.0},
            )
            assert s_res.status_code == 202
            story_id = s_res.json()["id"]

            pub_res = client.post(
                f"/api/v1/stories/{story_id}/publish",
                json={"category_id": 1},
            )
            assert pub_res.status_code == 200, pub_res.text
            pub_data = pub_res.json()
            assert pub_data["story"]["status"] == "published"
            assert pub_data["verified"] is True
            assert cms.created_series_calls[0]["slug"].endswith("-2")
            assert cms.created_series_calls[0]["title"] == "Collision Novel"
            assert cms.created_post_payloads[0]["permalink"].endswith("-2")
    finally:
        app.dependency_overrides.clear()


def test_ttc_cms_config_connect_publish_verify_and_unpublish(tmp_path: Path):
    base = "https://ttc-src.example/book"
    pages = {
        f"{base}/chapter-1": f"""
            <html><head><meta property="og:title" content="Teasy Merging Story" /></head>
            <body>
            <nav class="breadcrumb"><a href="{base}">Teasy Merging Story</a></nav>
            <article class="story-article"><h1>Chapter 1: Beginning</h1>
            <p>I stood in front of the entire boardroom when the envelope hit the polished mahogany table.</p>
            <p>Everyone stopped whispering and stared at the signatures printed across the bottom page.</p>
            </article>
            <a href="{base}/chapter-1">Chapter 1</a>
            <a href="{base}/chapter-2">Chapter 2</a>
            </body></html>
        """,
        f"{base}/chapter-2": f"""
            <html><head><title>Teasy Merging Story</title></head>
            <body>
            <nav class="breadcrumb"><a href="{base}">Teasy Merging Story</a></nav>
            <article class="story-article"><h1>Chapter 2: Climax</h1>
            <p>Opening scene of chapter two with enough narrative details to pass clean extraction.</p>
            <p>Closing paragraph of chapter two as the truth finally came out before the guests.</p>
            </article>
            <a href="{base}/chapter-1">Chapter 1</a>
            <a href="{base}/chapter-2">Chapter 2</a>
            </body></html>
        """,
    }
    fetcher = FakeFetcher(pages)
    cms = FakeCmsClient()
    ttc_cms = FakeTtcCmsClient()
    client, _ = _build_test_client(fetcher, cms, ttc_cms_client=ttc_cms)

    try:
        with client:
            cfg_res = client.patch(
                "/api/v1/stories/config",
                json={
                    "cms_provider": "ttc_cms",
                    "api_base_url": "https://vmstoryav.teasy.live/admin/posts",
                    "cms_login_email": "vinhmai@teasy.live",
                    "cms_password": "SecretPassword123!",
                    "cms_publish_status": "published",
                    "story_output_dir": str(tmp_path / "story"),
                    "auto_translate_en": False,
                    "auto_download_images": False,
                },
            )
            assert cfg_res.status_code == 200, cfg_res.text
            cfg_data = cfg_res.json()
            assert cfg_data["cms_provider"] == "ttc_cms"
            assert cfg_data["api_base_url"] == "https://vmstoryav.teasy.live"
            assert cfg_data["website_domain"] == "vmstoryav.teasy.live"
            assert cfg_data["has_cms_password"] is True
            assert "SecretPassword123!" not in cfg_res.text

            conn = client.post("/api/v1/stories/cms/connect")
            assert conn.status_code == 200, conn.text
            assert conn.json()["cms_provider"] == "ttc_cms"
            assert conn.json()["categories"][0]["name"] == "Drama Us No 1"

            s_res = client.post(
                "/api/v1/stories/scrape?inline=true",
                json={"url": f"{base}/chapter-1", "delay_seconds": 0.0},
            )
            assert s_res.status_code == 202
            story_id = s_res.json()["id"]

            pub_res = client.post(f"/api/v1/stories/{story_id}/publish", json={"category_id": 7})
            assert pub_res.status_code == 200, pub_res.text
            pub_data = pub_res.json()
            assert pub_data["verified"] is True
            assert pub_data["published_post_count"] == 1
            assert pub_data["first_chapter_url"] == "https://vmstoryav.teasy.live/story/teasy-merged-story-abc1"
            assert "Chapter 1: Beginning" in (ttc_cms.created_posts[0]["body_html"] or "")
            assert "Chapter 2: Climax" in (ttc_cms.created_posts[0]["body_html"] or "")

            ver_res = client.post(f"/api/v1/stories/{story_id}/verify")
            assert ver_res.status_code == 200
            assert ver_res.json()["verified"] is True

            unpub_res = client.post(f"/api/v1/stories/{story_id}/unpublish")
            assert unpub_res.status_code == 200
            assert unpub_res.json()["deleted_posts_count"] == 1
            assert ttc_cms.deleted_ids == [2311]
    finally:
        app.dependency_overrides.clear()


def test_ttc_studio_config_connect_per_chapter_publish_and_unpublish(tmp_path: Path):
    base = "https://studio-src.example/book"
    pages = {
        f"{base}/chapter-1": f"""
            <html><head><meta property="og:title" content="Studio Multi Chapter Novel" /></head>
            <body>
            <nav class="breadcrumb"><a href="{base}">Studio Multi Chapter Novel</a></nav>
            <article class="story-article"><h1>Chapter 1</h1>
            <p>Chapter one narrative paragraph with sufficient words for clean scraping and splitting.</p>
            <p>More plot details inside chapter one as the main character walked into the mansion.</p>
            </article>
            <a href="{base}/chapter-1">Chapter 1</a>
            <a href="{base}/chapter-2">Chapter 2</a>
            </body></html>
        """,
        f"{base}/chapter-2": f"""
            <html><head><title>Studio Multi Chapter Novel</title></head>
            <body>
            <nav class="breadcrumb"><a href="{base}">Studio Multi Chapter Novel</a></nav>
            <article class="story-article"><h1>Chapter 2</h1>
            <p>Chapter two narrative paragraph with sufficient words for extraction on the second page.</p>
            <p>Ending paragraph of chapter two concluding the test story cleanly.</p>
            </article>
            <a href="{base}/chapter-1">Chapter 1</a>
            <a href="{base}/chapter-2">Chapter 2</a>
            </body></html>
        """,
    }
    fetcher = FakeFetcher(pages)
    cms = FakeCmsClient()
    ttc_studio = FakeTtcStudioClient()
    client, _ = _build_test_client(fetcher, cms, ttc_studio_client=ttc_studio)

    try:
        with client:
            client.patch(
                "/api/v1/stories/config",
                json={
                    "cms_provider": "ttc_studio",
                    "api_base_url": "https://cms.ttcnetwork.site/partner/docs",
                    "cms_login_email": "nghiep6688@ttcnetwork.site",
                    "cms_password": "StudioPassword99!",
                    "cms_publish_status": "published",
                    "cms_studio_chapter_mode": "per_chapter_linked",
                    "story_output_dir": str(tmp_path / "story"),
                    "auto_translate_en": False,
                    "auto_download_images": False,
                },
            )
            conn = client.post("/api/v1/stories/cms/connect")
            assert conn.status_code == 200, conn.text
            conn_data = conn.json()
            assert conn_data["cms_provider"] == "ttc_studio"
            assert len(conn_data["sites"]) == 2
            assert conn_data["selected_site_id"] == "34"

            s_res = client.post(
                "/api/v1/stories/scrape?inline=true",
                json={"url": f"{base}/chapter-1", "delay_seconds": 0.0},
            )
            assert s_res.status_code == 202
            story_id = s_res.json()["id"]

            pub_res = client.post(f"/api/v1/stories/{story_id}/publish", json={})
            assert pub_res.status_code == 200, pub_res.text
            pub_data = pub_res.json()
            assert pub_data["verified"] is True
            assert pub_data["published_post_count"] == 2
            assert pub_data["first_chapter_url"] == "https://dailydramaca.zaply.live/420001-chapter-1-studio-novel"
            assert ttc_studio.published_calls[0]["chapter_mode"] == "per_chapter_linked"
            assert ttc_studio.published_calls[0]["status_value"] == "published"

            unpub_res = client.post(f"/api/v1/stories/{story_id}/unpublish")
            assert unpub_res.status_code == 200
            assert unpub_res.json()["deleted_posts_count"] == 2
            assert ttc_studio.deleted_batches == [[420001, 420002]]
    finally:
        app.dependency_overrides.clear()


def test_real_ttc_cms_and_studio_clients_send_async_requests_via_httpx(tmp_path: Path, monkeypatch):
    import asyncio
    import httpx
    from app.modules.stories import ttc_cms_client as ttc_cms_mod
    from app.modules.stories import ttc_studio_client as ttc_studio_mod

    # 1. Exercise real TtcCmsClient.create_story_post through real httpx.AsyncClient + MockTransport
    #    (both without cover file -> urlencoded, and with local cover file -> multipart/form-data)
    recorded_cms_requests: list[tuple[str, str, bytes]] = []

    def cms_handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        body_bytes = request.content
        recorded_cms_requests.append((request.method, path, body_bytes))
        if request.method == "GET" and path == "/login":
            return httpx.Response(200, text='<input name="csrf_token" value="csrf-login-1" />')
        if request.method == "POST" and path == "/login":
            return httpx.Response(
                302,
                headers={
                    "Location": "/admin/posts",
                    "Set-Cookie": "treeiq_session=mock-cms-session; Path=/",
                },
            )
        if request.method == "GET" and path == "/admin/posts":
            return httpx.Response(200, text="<html><body>Admin Posts</body></html>")
        if request.method == "GET" and path == "/admin/posts/new":
            return httpx.Response(
                200,
                text=(
                    '<form><input name="csrf_token" value="csrf-post-1" />'
                    '<select name="category_id"><option value="7">Drama</option></select></form>'
                ),
            )
        if request.method == "POST" and path == "/admin/posts":
            return httpx.Response(
                302,
                headers={"Location": "/admin/posts/901"},
            )
        if request.method == "GET" and path == "/admin/posts/901":
            return httpx.Response(
                200,
                text=(
                    '<input name="slug" value="real-async-story" />'
                    '<select name="status"><option value="published" selected>Published</option></select>'
                ),
            )
        raise AssertionError(f"Unexpected TTC CMS request: {request.method} {request.url}")

    real_async_client = httpx.AsyncClient

    class MockCmsAsyncClient(real_async_client):
        def __init__(self, *args, **kwargs):
            kwargs.pop("transport", None)
            super().__init__(*args, transport=httpx.MockTransport(cms_handler), **kwargs)

    monkeypatch.setattr(ttc_cms_mod.httpx, "AsyncClient", MockCmsAsyncClient)

    cover_file = tmp_path / "cover.png"
    cover_file.write_bytes(b"\x89PNG\r\n\x1a\nfake-png-bytes")

    async def _run_cms():
        c = ttc_cms_mod.TtcCmsClient()
        res_no_file = await c.create_story_post(
            "https://vmstoryav.teasy.live",
            "user@example.com",
            "pass",
            title="Real Async Story",
            category_id=7,
            status_value="published",
            excerpt="Short excerpt",
            body_html="<p>Body HTML</p>",
            body_text="Body Text",
            cover_local_path=None,
            cover_image_url=None,
        )
        res_with_file = await c.create_story_post(
            "https://vmstoryav.teasy.live",
            "user@example.com",
            "pass",
            title="Real Async Story Cover",
            category_id=7,
            status_value="published",
            excerpt="Short excerpt",
            body_html="<p>Body HTML</p>",
            body_text="Body Text",
            cover_local_path=str(cover_file),
            cover_image_url=None,
        )
        return res_no_file, res_with_file

    res_no_file, res_with_file = asyncio.run(_run_cms())
    assert res_no_file["postId"] == 901
    assert res_with_file["postId"] == 901
    post_bodies = [body for m, p, body in recorded_cms_requests if m == "POST" and p == "/admin/posts"]
    assert len(post_bodies) == 2
    assert b'name="category_ids"' in post_bodies[0]
    assert b"\r\n\r\n7\r\n" in post_bodies[0]
    assert b'name="category_ids"' in post_bodies[1]
    assert b'filename="cover.png"' in post_bodies[1]

    # 2. Exercise real TtcStudioClient.publish_story (small batch /apply AND large batch /prepare + /apply-chunk)
    studio_created_count = 0
    yield_list_get_count = 0
    create_bodies: list[bytes] = []
    recorded_series_preview_bodies: list[bytes] = []
    recorded_series_apply_bodies: list[bytes] = []
    recorded_series_prepare_bodies: list[bytes] = []
    recorded_chunk_bodies: list[bytes] = []

    def studio_handler(request: httpx.Request) -> httpx.Response:
        nonlocal studio_created_count, yield_list_get_count
        path = request.url.path
        if request.method == "GET" and path == "/login":
            return httpx.Response(200, text='<input name="csrf_token" value="st-login" />')
        if request.method == "POST" and path == "/login":
            return httpx.Response(
                302,
                headers={
                    "Location": "/partner/yield",
                    "Set-Cookie": "treeiq_session=mock-studio-session; Path=/",
                },
            )
        if request.method == "GET" and path == "/partner/yield":
            yield_list_get_count += 1
            return httpx.Response(200, text="<html><body>All Articles</body></html>")
        if request.method == "GET" and path == "/partner/yield/new":
            return httpx.Response(
                200,
                text=(
                    '<form><input name="csrf_token" value="st-new" />'
                    '<select name="domain"><option value="34">Site · dailydramaca.zaply.live</option></select></form>'
                ),
            )
        if request.method == "POST" and path == "/partner/yield/create":
            create_bodies.append(request.content)
            studio_created_count += 1
            aid = 500 + studio_created_count
            return httpx.Response(
                302,
                headers={"Location": f"/partner/yield/edit?domain=34&article={aid}"},
            )
        if request.method == "GET" and path == "/partner/yield/edit":
            aid_q = request.url.params.get("article", "501")
            ch_idx = max(1, int(aid_q) - 500)
            return httpx.Response(
                200,
                text=(
                    f'<form><input name="slug" value="chapter-{ch_idx}-studio-async-novel" />'
                    f'<input name="featured_image_url" value="https://cdn.yieldstudio.com/uploads/ch1-cover.webp" /></form>'
                ),
            )
        if request.method == "GET" and path == "/partner/yield/series":
            return httpx.Response(200, text='<input name="csrf_token" value="st-series" />')
        if request.method == "POST" and path == "/partner/yield/series/preview":
            body_b = request.content
            recorded_series_preview_bodies.append(body_b)
            # Extract articles=... ids from form body to mimic real small (<=10) vs large (>10) preview HTML
            from urllib.parse import parse_qs as _parse_qs
            parsed_form = _parse_qs(body_b.decode("utf-8"))
            aids = parsed_form.get("articles", [])
            hidden_inputs = f'<input type="hidden" name="csrf_token" value="st-apply" /><input type="hidden" name="domain" value="34" />'
            for idx_a, aid_s in enumerate(aids, start=1):
                hidden_inputs += f'<input type="hidden" name="articles" value="{aid_s}" /><input type="hidden" name="order_{aid_s}" value="{idx_a}" />'
            if len(aids) > 10:
                return httpx.Response(
                    200,
                    text=f'<form method="post" action="/partner/yield/series/apply" data-series-large-apply="">{hidden_inputs}</form>',
                )
            return httpx.Response(
                200,
                text=f'<form method="post" action="/partner/yield/series/apply">{hidden_inputs}</form>',
            )
        if request.method == "POST" and path == "/partner/yield/series/apply":
            recorded_series_apply_bodies.append(request.content)
            return httpx.Response(
                302,
                headers={"Location": "/partner/yield?domain=34&notice=DONE"},
            )
        if request.method == "POST" and path == "/partner/yield/series/prepare":
            recorded_series_prepare_bodies.append(request.content)
            return httpx.Response(200, json={"ok": True, "batch": "batch-large-12", "total": 12})
        if request.method == "POST" and path == "/partner/yield/series/apply-chunk":
            recorded_chunk_bodies.append(request.content)
            return httpx.Response(200, json={"ok": True, "completed": 12, "total": 12, "done": True})
        raise AssertionError(f"Unexpected TTC Studio request: {request.method} {request.url}")

    class MockStudioAsyncClient(real_async_client):
        def __init__(self, *args, **kwargs):
            kwargs.pop("transport", None)
            super().__init__(*args, transport=httpx.MockTransport(studio_handler), **kwargs)

    monkeypatch.setattr(ttc_studio_mod.httpx, "AsyncClient", MockStudioAsyncClient)

    async def _run_studio_small_and_large():
        st = ttc_studio_mod.TtcStudioClient()
        small_res = await st.publish_story(
            "https://cms.ttcnetwork.site",
            "studio@example.com",
            "pass",
            domain_id="34",
            story_title="Studio Small Novel",
            chapters=[
                {"chapter_number": 1, "title": "Ch 1", "elements": [{"type": "paragraph", "text": "Para 1"}]},
                {"chapter_number": 2, "title": "Ch 2", "elements": [{"type": "paragraph", "text": "Para 2"}]},
            ],
            category_id=None,
            author_name="",
            status_value="published",
            chapter_mode="per_chapter_linked",
        )
        large_chapters = [
            {"chapter_number": i, "title": f"Ch {i}", "elements": [{"type": "paragraph", "text": f"Para {i}"}]}
            for i in range(1, 13)
        ]
        large_res = await st.publish_story(
            "https://cms.ttcnetwork.site",
            "studio@example.com",
            "pass",
            domain_id="34",
            story_title="Studio Large Novel",
            chapters=large_chapters,
            category_id=None,
            author_name="AuthorX",
            status_value="published",
            chapter_mode="per_chapter_linked",
            cover_image_url="https://src.example.com/orig-cover.jpg",
        )
        return small_res, large_res

    small_res, large_res = asyncio.run(_run_studio_small_and_large())

    # Small batch assertions: /series/apply called directly
    assert len(small_res["posts"]) == 2
    assert small_res["linked_chapters"] is True
    assert len(recorded_series_apply_bodies) == 1
    assert b"articles=501&articles=502" in recorded_series_apply_bodies[0]
    assert b"order_501=1&order_502=2" in recorded_series_apply_bodies[0]

    # Large batch assertions: /series/prepare + /series/apply-chunk multipart FormData called, strict order preserved
    assert len(large_res["posts"]) == 12
    assert large_res["linked_chapters"] is True
    assert large_res["link_warning"] is None
    assert [p["title"] for p in large_res["posts"]] == [
        f"Chapter {i} — Studio Large Novel" for i in range(1, 13)
    ]
    assert len(recorded_series_prepare_bodies) == 1
    assert b'name="articles"' in recorded_series_prepare_bodies[0]
    assert b'name="order_514"' in recorded_series_prepare_bodies[0]
    assert len(recorded_chunk_bodies) == 1
    assert b"batch-large-12" in recorded_chunk_bodies[0]

    # Fast-path optimization assertions: cover hosted ONCE on Ch1, reused on Ch2..12 without host_cover_url, zero extra GET /partner/yield during chapter creations
    assert yield_list_get_count == 3  # 2 login redirects + 1 /series/apply redirect; ZERO during 14 creates
    large_create_bodies = create_bodies[2:]  # chapters 1..12 of large_res
    assert len(large_create_bodies) == 12
    assert b"host_cover_url" in large_create_bodies[0]
    assert b"https://src.example.com/orig-cover.jpg" in large_create_bodies[0]
    for rest_body in large_create_bodies[1:]:
        assert b"host_cover_url" not in rest_body
        assert b"https://cdn.yieldstudio.com/uploads/ch1-cover.webp" in rest_body


def test_ttc_studio_verify_retries_linking_when_initially_unlinked(tmp_path: Path):
    base = "https://retry-link-src.example/book"
    pages = {
        f"{base}/ch-1": f"""
            <html><head><title>Retry Link Novel</title></head><body>
            <article><h1>Retry Link Novel</h1>
            <p>Chapter 1</p><p>First chapter paragraph with enough words to scrape cleanly.</p>
            <p>Chapter 2</p><p>Second chapter paragraph with enough words to scrape cleanly.</p>
            </article></body></html>
        """
    }

    class PartiallyFailedStudioClient(FakeTtcStudioClient):
        async def publish_story(self, portal_url: str, email: str, password: str, **kwargs: Any):
            res = await super().publish_story(portal_url, email, password, **kwargs)
            res["linked_chapters"] = False
            res["link_warning"] = "Transient link timeout"
            return res

    fetcher = FakeFetcher(pages)
    cms = FakeCmsClient()
    ttc_studio = PartiallyFailedStudioClient()
    client, _ = _build_test_client(fetcher, cms, ttc_studio_client=ttc_studio)

    try:
        with client:
            client.patch(
                "/api/v1/stories/config",
                json={
                    "cms_provider": "ttc_studio",
                    "api_base_url": "https://cms.ttcnetwork.site",
                    "cms_login_email": "nghiep6688@ttcnetwork.site",
                    "cms_password": "StudioPassword99!",
                    "story_output_dir": str(tmp_path / "story"),
                    "auto_translate_en": False,
                    "auto_download_images": False,
                },
            )
            client.post("/api/v1/stories/cms/connect")
            s_res = client.post(
                "/api/v1/stories/scrape?inline=true",
                json={"url": f"{base}/ch-1", "delay_seconds": 0.0},
            )
            story_id = s_res.json()["id"]

            pub_res = client.post(f"/api/v1/stories/{story_id}/publish", json={})
            assert pub_res.status_code == 200
            pub_data = pub_res.json()
            assert pub_data["verified"] is False
            assert pub_data["story"]["status"] == "verifying"

            # Verify endpoint automatically retries linking existing articles and resolves verifying -> published
            ver_res = client.post(f"/api/v1/stories/{story_id}/verify")
            assert ver_res.status_code == 200
            ver_data = ver_res.json()
            assert ver_data["verified"] is True
            assert ver_data["story"]["status"] == "published"
            assert len(ttc_studio.link_calls) == 1
            assert ttc_studio.link_calls[0]["article_ids"] == [420001, 420002]
    finally:
        app.dependency_overrides.clear()


def test_publish_unexpected_exception_resets_status_and_marks_cms_error(tmp_path: Path):
    story_url = "https://unexpected-err.example/story"
    pages = {
        story_url: """
            <html><head><title>Unexpected Error Novel</title></head>
            <body><article><h1>Unexpected Error Novel</h1>
            <p>Chapter 1 paragraph with enough words for scraping cleanly before publish fails.</p>
            </article></body></html>
        """
    }

    class BrokenTtcCmsClient(FakeTtcCmsClient):
        async def create_story_post(self, *args, **kwargs):
            raise RuntimeError("Attempted to send a sync request with an AsyncClient instance.")

    fetcher = FakeFetcher(pages)
    cms = FakeCmsClient()
    ttc_cms = BrokenTtcCmsClient()
    client, _ = _build_test_client(fetcher, cms, ttc_cms_client=ttc_cms)

    try:
        with client:
            client.patch(
                "/api/v1/stories/config",
                json={
                    "cms_provider": "ttc_cms",
                    "api_base_url": "https://vmstoryav.teasy.live",
                    "cms_login_email": "vinhmai@teasy.live",
                    "cms_password": "SecretPassword123!",
                    "story_output_dir": str(tmp_path / "story"),
                    "auto_translate_en": False,
                    "auto_download_images": False,
                },
            )
            s_res = client.post(
                "/api/v1/stories/scrape?inline=true",
                json={"url": story_url, "delay_seconds": 0.0},
            )
            assert s_res.status_code == 202
            story_id = s_res.json()["id"]

            pub_res = client.post(f"/api/v1/stories/{story_id}/publish", json={})
            assert pub_res.status_code == 400
            assert pub_res.json()["detail"].startswith("[Lỗi đăng CMS]")

            detail = client.get(f"/api/v1/stories/{story_id}").json()
            assert detail["status"] == "ready"
            assert detail["total_chapters"] >= 1
            assert (detail["error_message"] or "").startswith("[Lỗi đăng CMS]")
    finally:
        app.dependency_overrides.clear()


def test_feji_admin_login_mode_config_connect_publish_verify_unpublish(tmp_path: Path) -> None:
    base = "https://feji-login-src.example/book"
    pages = {
        f"{base}/ch-1": """
            <html><head><title>Midnight Promise</title>
            <meta property="og:image" content="https://img.example/cover.jpg" /></head>
            <body><article><h1>Midnight Promise</h1>
            <p>Chapter 1</p><p>Opening paragraph for chapter one with plenty of readable content.</p>
            <p>Chapter 2</p><p>Second chapter paragraph continuing the dramatic story cleanly.</p>
            <p>Chapter 3</p><p>Third chapter finale paragraph wrapping up the arc nicely.</p>
            </article></body></html>
        """
    }

    fetcher = FakeFetcher(pages)
    cms = FakeCmsClient()
    feji_admin = FakeFejiAdminClient()
    client, _ = _build_test_client(fetcher, cms, feji_admin_client=feji_admin)

    try:
        with client:
            cfg_res = client.patch(
                "/api/v1/stories/config",
                json={
                    "cms_provider": "feji",
                    "feji_auth_mode": "login",
                    "api_base_url": "https://vmteasyaz.feji.io/admin",
                    "cms_login_email": "admin",
                    "cms_password": "FejiPassword123!",
                    "cms_publish_status": "published",
                    "story_output_dir": str(tmp_path / "story"),
                    "auto_translate_en": False,
                    "auto_download_images": True,
                },
            )
            assert cfg_res.status_code == 200, cfg_res.text
            cfg_data = cfg_res.json()
            assert cfg_data["cms_provider"] == "feji"
            assert cfg_data["feji_auth_mode"] == "login"
            assert cfg_data["api_base_url"] == "https://vmteasyaz.feji.io"
            assert cfg_data["website_domain"] == "vmteasyaz.feji.io"
            assert cfg_data["has_api_token"] is False
            assert cfg_data["has_cms_password"] is True

            meta_res = client.post("/api/v1/stories/cms/connect")
            assert meta_res.status_code == 200, meta_res.text
            meta_data = meta_res.json()
            assert meta_data["cms_provider"] == "feji"
            assert meta_data["feji_auth_mode"] == "login"
            assert len(meta_data["categories"]) == 2
            assert len(meta_data["tags"]) == 2

            scrape_res = client.post(
                "/api/v1/stories/scrape?inline=true",
                json={"url": f"{base}/ch-1", "delay_seconds": 0.0},
            )
            assert scrape_res.status_code == 202, scrape_res.text
            story_id = scrape_res.json()["id"]
            assert scrape_res.json()["total_chapters"] == 3

            pub_res = client.post(
                f"/api/v1/stories/{story_id}/publish",
                json={"category_id": 14, "tag_ids": [111], "apply_image_to_all": True, "upload_images_to_cdn": True},
            )
            assert pub_res.status_code == 200, pub_res.text
            pub_data = pub_res.json()
            assert pub_data["verified"] is True
            assert pub_data["published_post_count"] == 3
            assert pub_data["series_id"] is None
            assert pub_data["series_name"] is None
            assert pub_data["first_chapter_url"] == "https://vmteasyaz.feji.io/blog/chapter-1-feji-login-novel"
            assert pub_data["story"]["status"] == "published"
            assert len(feji_admin.published_calls) == 1
            assert feji_admin.published_calls[0]["username"] == "admin"
            assert feji_admin.published_calls[0]["category_id"] == 14
            assert feji_admin.published_calls[0]["tag_ids"] == [111]
            assert len(cms.created_series_calls) == 0  # Token API must NOT be called

            ver_res = client.post(f"/api/v1/stories/{story_id}/verify")
            assert ver_res.status_code == 200, ver_res.text
            assert ver_res.json()["verified"] is True

            unpub_res = client.post(f"/api/v1/stories/{story_id}/unpublish")
            assert unpub_res.status_code == 200, unpub_res.text
            assert unpub_res.json()["deleted_posts_count"] == 3
            assert feji_admin.deleted_batches == [[9101, 9102, 9103]]
    finally:
        app.dependency_overrides.clear()


def test_real_feji_admin_client_async_flow_and_put_fallback(tmp_path: Path, monkeypatch) -> None:
    import asyncio
    import json as _json
    import httpx
    from app.modules.stories import feji_admin_client as feji_mod

    posts_store: dict[int, dict[str, Any]] = {}
    slug_to_id: dict[str, int] = {}
    next_post_id = 5000
    put_updates: list[tuple[int, dict[str, Any]]] = []
    deleted_ids: list[int] = []
    uploaded_put_count = 0
    fail_first_slug_once = True
    auto_sync_reciprocal = False  # Exercise PUT fallback!

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal next_post_id, uploaded_put_count, fail_first_slug_once
        path = request.url.path

        if request.url.host == "storage-put.example":
            uploaded_put_count += 1
            return httpx.Response(200)

        if request.method == "GET" and path == "/login":
            return httpx.Response(200, text='<form><input type="hidden" name="_token" value="login-tok-1" /></form>')
        if request.method == "POST" and path == "/login":
            return httpx.Response(
                302,
                headers={"Location": "/admin/dashboard", "Set-Cookie": "feji_sess=abc; Path=/"},
            )
        if request.method == "GET" and path == "/admin/dashboard":
            return httpx.Response(200, text='<html><head><meta name="csrf-token" content="spa-csrf-1" /></head></html>')
        if request.method == "GET" and path == "/admin/api/v1/me":
            assert request.headers.get("X-CSRF-TOKEN") == "spa-csrf-1"
            return httpx.Response(200, json={"ok": True, "data": {"user": {"id": 4, "username": "admin"}}})
        if request.method == "GET" and path == "/admin/api/v1/taxonomies/categories":
            return httpx.Response(
                200,
                json={"ok": True, "data": {"current_page": 1, "last_page": 1, "data": [{"id": 14, "title": "Fighter"}]}},
            )
        if request.method == "GET" and path == "/admin/api/v1/taxonomies/tags":
            return httpx.Response(
                200,
                json={"ok": True, "data": {"current_page": 1, "last_page": 1, "data": [{"id": 111, "title": "Drama"}]}},
            )
        if request.method == "POST" and path == "/admin/api/v1/uploads/presigned-image-url":
            return httpx.Response(
                200,
                json={
                    "ok": True,
                    "data": {
                        "upload": {
                            "method": "PUT",
                            "url": "https://storage-put.example/upload/cover.jpg",
                            "headers": {"Content-Type": "image/jpeg", "Content-Length": "12"},
                        },
                        "fileUrl": "https://storage-1.igallery.blog/assets/hosted-cover.jpg",
                    },
                },
            )
        if request.method == "POST" and path == "/admin/api/v1/posts":
            body = _json.loads(request.content.decode("utf-8"))
            if fail_first_slug_once:
                fail_first_slug_once = False
                return httpx.Response(
                    422,
                    json={"message": "The slug has already been taken.", "errors": {"slug": ["The slug has already been taken."]}},
                )
            next_post_id += 1
            pid = next_post_id
            slug = body["slug"]
            rec = {
                "id": pid,
                "title": body["title"],
                "slug": slug,
                "image": body.get("image") or "",
                "permalink": f"https://vmteasyaz.feji.io/blog/{slug}",
                "description": body["description"],
                "seo_title": body.get("seo_title") or "",
                "seo_description": body.get("seo_description") or "",
                "seo_keywords": body.get("seo_keywords") or "",
                "selected_categories": body.get("selected_categories") or [],
                "selected_tags": body.get("selected_tags") or [],
                "is_active": body.get("is_active", True),
                "is_home": body.get("is_home", True),
                "is_top": body.get("is_top", True),
                "series_id": body.get("series_id"),
                "prev_chapter": body.get("prev_chapter"),
                "next_chapter": body.get("next_chapter"),
                "version": "1",
            }
            posts_store[pid] = rec
            slug_to_id[slug] = pid
            if auto_sync_reciprocal and rec["prev_chapter"] and rec["prev_chapter"] in slug_to_id:
                posts_store[slug_to_id[rec["prev_chapter"]]]["next_chapter"] = slug
            return httpx.Response(201, json={"ok": True, "message": "Post created.", "data": rec})
        if request.method == "GET" and path.startswith("/admin/api/v1/posts/"):
            pid = int(path.rsplit("/", 1)[-1])
            return httpx.Response(200, json={"ok": True, "data": posts_store[pid]})
        if request.method == "PUT" and path.startswith("/admin/api/v1/posts/"):
            pid = int(path.rsplit("/", 1)[-1])
            body = _json.loads(request.content.decode("utf-8"))
            put_updates.append((pid, body))
            posts_store[pid].update(
                {
                    "description": body.get("description", posts_store[pid]["description"]),
                    "series_id": body.get("series_id"),
                    "prev_chapter": body.get("prev_chapter"),
                    "next_chapter": body.get("next_chapter"),
                    "version": "2",
                }
            )
            return httpx.Response(200, json={"ok": True, "data": posts_store[pid]})
        if request.method == "DELETE" and path.startswith("/admin/api/v1/posts/"):
            pid = int(path.rsplit("/", 1)[-1])
            deleted_ids.append(pid)
            posts_store.pop(pid, None)
            return httpx.Response(200, json={"ok": True, "message": "Post deleted."})
        if request.method == "GET" and path.startswith("/blog/"):
            slug_req = path.split("/blog/", 1)[-1].strip("/")
            pid_req = slug_to_id.get(slug_req)
            body_html = posts_store[pid_req]["description"] if pid_req in posts_store else "Public chapter"
            return httpx.Response(200, text=f"<html><body><article>{body_html}</article></body></html>")
        raise AssertionError(f"Unexpected Feji Admin request: {request.method} {request.url}")

    real_async_client = httpx.AsyncClient

    class MockFejiAsyncClient(real_async_client):
        def __init__(self, *args, **kwargs):
            kwargs.pop("transport", None)
            super().__init__(*args, transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(feji_mod.httpx, "AsyncClient", MockFejiAsyncClient)

    cover_file = tmp_path / "cover.jpg"
    cover_file.write_bytes(b"\xff\xd8\xff\xe0fakejpeg")

    async def _run():
        c = feji_mod.FejiAdminClient()
        meta = await c.fetch_metadata("https://vmteasyaz.feji.io/admin", "admin", "Vnpt@123")
        pub = await c.publish_story(
            "https://vmteasyaz.feji.io/admin",
            "admin",
            "Vnpt@123",
            story_title="The Silver Key",
            chapters=[
                {"chapter_number": 1, "title": "Ch 1", "elements": [{"type": "text", "text": "Chapter 1 text."}]},
                {"chapter_number": 2, "title": "Ch 2", "elements": [{"type": "text", "text": "Chapter 2 text."}]},
                {"chapter_number": 3, "title": "Ch 3", "elements": [{"type": "text", "text": "Chapter 3 text."}]},
            ],
            category_id=14,
            tag_ids=[111],
            status_value="published",
            apply_image_to_all=True,
            upload_images_to_cdn=True,
            cover_local_path=str(cover_file),
            cover_image_url="https://orig.example/cover.jpg",
        )
        ok, errs = await c.verify_posts(
            "https://vmteasyaz.feji.io",
            "admin",
            "Vnpt@123",
            posts=pub["posts"],
            expect_published=True,
        )
        deleted = await c.delete_posts(
            "https://vmteasyaz.feji.io",
            "admin",
            "Vnpt@123",
            [p["postId"] for p in pub["posts"]],
        )
        return meta, pub, ok, errs, deleted

    meta, pub, ok, errs, deleted = asyncio.run(_run())
    assert meta["categories"] == [{"id": 14, "name": "Fighter"}]
    assert meta["tags"] == [{"id": 111, "name": "Drama"}]
    assert uploaded_put_count == 1
    assert pub["uploaded_images_count"] == 1
    assert pub["cover_image_url"] == "https://storage-1.igallery.blog/assets/hosted-cover.jpg"
    assert len(pub["posts"]) == 3
    # First chapter retried slug collision with -2 suffix
    assert pub["posts"][0]["slug"].endswith("-2")
    # Every chapter published standalone (series_id=None) with clickable Next/Prev buttons in description HTML
    assert len(put_updates) == 2
    assert put_updates[0][1]["series_id"] is None
    assert put_updates[0][1]["next_chapter"] == pub["posts"][1]["slug"]
    assert pub["posts"][1]["link"] in put_updates[0][1]["description"]
    assert "Next Chapter (Chapter 2)" in put_updates[0][1]["description"]
    assert "Previous Chapter" not in put_updates[0][1]["description"]

    assert put_updates[1][1]["series_id"] is None
    assert put_updates[1][1]["prev_chapter"] == pub["posts"][0]["slug"]
    assert put_updates[1][1]["next_chapter"] == pub["posts"][2]["slug"]
    assert pub["posts"][0]["link"] in put_updates[1][1]["description"]
    assert pub["posts"][2]["link"] in put_updates[1][1]["description"]
    assert "Previous Chapter (Chapter 1)" in put_updates[1][1]["description"]
    assert "Next Chapter (Chapter 3)" in put_updates[1][1]["description"]

    # Even if Feji auto-synced reciprocal next_chapter on POST, Chapter 1 & 2 MUST still get inline Next buttons
    auto_sync_reciprocal = True
    fail_first_slug_once = False
    put_updates.clear()
    pub2 = asyncio.run(
        feji_mod.FejiAdminClient().publish_story(
            "https://vmteasyaz.feji.io/admin",
            "admin",
            "Vnpt@123",
            story_title="Standalone Inkitt Theme Test",
            chapters=[
                {"chapter_number": 1, "title": "Ch 1", "elements": [{"type": "text", "text": "Part 1"}]},
                {"chapter_number": 2, "title": "Ch 2", "elements": [{"type": "text", "text": "Part 2"}]},
            ],
            upload_images_to_cdn=False,
        )
    )
    assert len(put_updates) == 1
    assert pub2["posts"][1]["link"] in put_updates[0][1]["description"]
    assert put_updates[0][1]["series_id"] is None
    ch2_stored = posts_store[pub2["posts"][1]["postId"]]
    assert ch2_stored["series_id"] is None
    assert pub2["posts"][0]["link"] in ch2_stored["description"]
    assert "Previous Chapter (Chapter 1)" in ch2_stored["description"]

    assert ok is True, errs
    assert deleted == 3
    assert len(deleted_ids) == 3


def test_prepare_upload_image_and_multipart_webp_bmp_and_invalid(tmp_path: Path) -> None:
    from PIL import Image
    from app.modules.stories.cms_client import prepare_upload_image
    from app.modules.stories.ttc_cms_client import _build_multipart_files

    # 1. Valid WebP cover must ALWAYS report image/webp (even on Windows Python 3.10)
    webp_bytes = b"RIFF\x20\x00\x00\x00WEBPVP8X\n\x00\x00\x00fakewebpdata"
    webp_path = tmp_path / "cover.webp"
    webp_path.write_bytes(webp_bytes)
    prepared_webp = prepare_upload_image(webp_path)
    assert prepared_webp == ("cover.webp", webp_bytes, "image/webp")
    mp = _build_multipart_files(str(webp_path))
    assert mp["featured_file"][0] == "cover.webp"
    assert mp["featured_file"][2] == "image/webp"

    # 2. Extension mismatch (WebP bytes stored as .jpg) must normalize filename & MIME to match bytes
    mismatched_path = tmp_path / "cover.jpg"
    mismatched_path.write_bytes(webp_bytes)
    prepared_mismatch = prepare_upload_image(mismatched_path)
    assert prepared_mismatch == ("cover.webp", webp_bytes, "image/webp")

    # 3. Unsupported image format (BMP) is converted via Pillow into JPEG
    bmp_path = tmp_path / "cover.bmp"
    Image.new("RGB", (16, 16), color=(120, 80, 40)).save(bmp_path, format="BMP")
    prepared_bmp = prepare_upload_image(bmp_path)
    assert prepared_bmp is not None
    assert prepared_bmp[0] == "cover.jpg"
    assert prepared_bmp[2] == "image/jpeg"
    assert prepared_bmp[1].startswith(b"\xff\xd8\xff")

    # 4. HTML error page disguised as .jpg must be rejected cleanly (None) so callers fall back to remote URL
    html_fake = tmp_path / "bad_cover.jpg"
    html_fake.write_bytes(b"<!DOCTYPE html><html><body>403 Forbidden</body></html>")
    assert prepare_upload_image(html_fake) is None
    mp_bad = _build_multipart_files(str(html_fake))
    assert mp_bad["featured_file"] == ("", b"", "application/octet-stream")


def test_ttc_studio_webp_cover_mime_and_list_redirect_hosted_cover_reuse(tmp_path: Path, monkeypatch) -> None:
    import asyncio
    import re
    import httpx
    from app.modules.stories import ttc_studio_client as ttc_studio_mod

    created_rows: list[tuple[int, str, str]] = []
    create_bodies: list[bytes] = []
    next_aid = 700

    def _render_list_html() -> str:
        trs = []
        for aid, title, slug in reversed(created_rows):
            trs.append(
                f'<tr data-yield-article-row="" data-article-id="{aid}">'
                f'<td><strong>{title}</strong></td>'
                f'<td><a href="https://dailydramaca.zaply.live/{aid}-{slug}">View</a></td></tr>'
            )
        return f"<html><body><table>{''.join(trs)}</table></body></html>"

    def studio_handler(request: httpx.Request) -> httpx.Response:
        nonlocal next_aid
        path = request.url.path
        if request.method == "GET" and path == "/login":
            return httpx.Response(200, text='<input name="csrf_token" value="st-login" />')
        if request.method == "POST" and path == "/login":
            return httpx.Response(
                302,
                headers={
                    "Location": "/partner/yield",
                    "Set-Cookie": "treeiq_session=mock-webp-session; Path=/",
                },
            )
        if request.method == "GET" and path == "/partner/yield":
            return httpx.Response(200, text=_render_list_html())
        if request.method == "GET" and path == "/partner/yield/new":
            return httpx.Response(
                200,
                text=(
                    '<form><input name="csrf_token" value="st-new" />'
                    '<select name="domain"><option value="34">Site · dailydramaca.zaply.live</option></select></form>'
                ),
            )
        if request.method == "POST" and path == "/partner/yield/create":
            raw = request.content
            create_bodies.append(raw)
            # Mimic live TTC Studio strict check: reject non-empty featured_file with octet-stream!
            if b'filename="cover.webp"' in raw and b"Content-Type: image/webp" not in raw:
                return httpx.Response(
                    400,
                    text="<html><body>Action not confirmed FEATURED_IMAGE_FILE_TYPE_INVALID</body></html>",
                )
            next_aid += 1
            m_title = re.search(rb'name="title"\r\n\r\n([^\r\n]+)', raw)
            m_slug = re.search(rb'name="slug"\r\n\r\n([^\r\n]+)', raw)
            title_s = m_title.group(1).decode("utf-8") if m_title else f"Art {next_aid}"
            slug_s = m_slug.group(1).decode("utf-8") if m_slug else f"art-{next_aid}"
            created_rows.append((next_aid, title_s, slug_s))
            # Mimic real TTC Studio redirect to list page with notice query param
            return httpx.Response(
                302,
                headers={"Location": "/partner/yield?domain=34&notice=Article+created"},
            )
        if request.method == "GET" and path == "/partner/yield/edit":
            return httpx.Response(
                200,
                text=(
                    '<form><input name="slug" value="chapter-1-webp-story" />'
                    '<input name="featured_image_url" value="https://cdn.yieldstudio.com/uploads/hosted-webp.webp" /></form>'
                ),
            )
        if request.method == "POST" and path == "/partner/yield/series/preview":
            return httpx.Response(
                200,
                text='<form method="post" action="/partner/yield/series/apply"><input type="hidden" name="csrf_token" value="st-apply" /></form>',
            )
        if request.method == "POST" and path == "/partner/yield/series/apply":
            return httpx.Response(302, headers={"Location": "/partner/yield?domain=34&notice=DONE"})
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    real_async_client = httpx.AsyncClient

    class MockStudioAsyncClient(real_async_client):
        def __init__(self, *args, **kwargs):
            kwargs.pop("transport", None)
            super().__init__(*args, transport=httpx.MockTransport(studio_handler), **kwargs)

    monkeypatch.setattr(ttc_studio_mod.httpx, "AsyncClient", MockStudioAsyncClient)

    cover_webp = tmp_path / "cover.webp"
    cover_webp.write_bytes(b"RIFF\x24\x00\x00\x00WEBPVP8X\n\x00\x00\x00mockwebpbytes")

    res = asyncio.run(
        ttc_studio_mod.TtcStudioClient().publish_story(
            "https://cms.ttcnetwork.site",
            "user@example.com",
            "pass",
            domain_id="34",
            story_title="THE LITTLE GIRLS NO ONE STOPPED FOR",
            chapters=[
                {"chapter_number": 1, "title": "Ch 1", "elements": [{"type": "text", "text": "Part 1"}]},
                {"chapter_number": 2, "title": "Ch 2", "elements": [{"type": "text", "text": "Part 2"}]},
                {"chapter_number": 3, "title": "Ch 3", "elements": [{"type": "text", "text": "Part 3"}]},
            ],
            cover_local_path=str(cover_webp),
            cover_image_url="https://cdnlav.maxone.media/s8123/posts/2026/12/cover.webp",
        )
    )
    assert len(res["posts"]) == 3
    assert res["linked_chapters"] is True
    assert len(create_bodies) == 3
    # Ch 1 uploaded cover.webp with exact image/webp MIME type
    assert b'filename="cover.webp"' in create_bodies[0]
    assert b"Content-Type: image/webp" in create_bodies[0]
    # Ch 2 & Ch 3 reused the Yield CDN URL fetched from Ch 1 edit page without re-uploading or re-hosting
    for body in create_bodies[1:]:
        assert b"https://cdn.yieldstudio.com/uploads/hosted-webp.webp" in body
        assert b"host_cover_url" not in body

    # Also test corrupted local cover -> falls back to remote cover_image_url + host_cover_url=1
    bad_cover = tmp_path / "broken_cover.jpg"
    bad_cover.write_bytes(b"<html>not an image</html>")
    create_bodies.clear()
    res_fallback = asyncio.run(
        ttc_studio_mod.TtcStudioClient().publish_story(
            "https://cms.ttcnetwork.site",
            "user@example.com",
            "pass",
            domain_id="34",
            story_title="Fallback Remote Cover Story",
            chapters=[
                {"chapter_number": 1, "title": "Ch 1", "elements": [{"type": "text", "text": "Only ch"}]},
            ],
            cover_local_path=str(bad_cover),
            cover_image_url="https://cdnlav.maxone.media/s8123/posts/2026/12/cover.webp",
        )
    )
    assert len(res_fallback["posts"]) == 1
    assert b"broken_cover" not in create_bodies[0]
    assert b"not an image" not in create_bodies[0]
    assert b"https://cdnlav.maxone.media/s8123/posts/2026/12/cover.webp" in create_bodies[0]
    assert b"host_cover_url" in create_bodies[0]


def test_feji_admin_webp_and_scraper_download_image_magic_bytes(tmp_path: Path, monkeypatch) -> None:
    import asyncio
    import json as _json
    import httpx
    from app.modules.stories import feji_admin_client as feji_mod
    from app.modules.stories import scraper as scraper_mod

    # 1. FejiAdminClient._upload_image_via_session must send image/webp for .webp even when mimetypes returns None
    seen_presign_payloads: list[dict[str, Any]] = []

    def feji_handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "storage.example":
            return httpx.Response(200)
        if request.url.path == "/admin/api/v1/uploads/presigned-image-url":
            payload = _json.loads(request.content.decode("utf-8"))
            seen_presign_payloads.append(payload)
            return httpx.Response(
                200,
                json={
                    "ok": True,
                    "data": {
                        "upload": {"method": "PUT", "url": "https://storage.example/put/cover.webp", "headers": {}},
                        "fileUrl": "https://cdn.example/cover.webp",
                    },
                },
            )
        raise AssertionError(f"Unexpected Feji request: {request.url}")

    real_async_client = httpx.AsyncClient

    class MockFejiClient(real_async_client):
        def __init__(self, *args, **kwargs):
            kwargs.pop("transport", None)
            super().__init__(*args, transport=httpx.MockTransport(feji_handler), **kwargs)

    monkeypatch.setattr(feji_mod.httpx, "AsyncClient", MockFejiClient)

    webp_file = tmp_path / "cover.webp"
    webp_file.write_bytes(b"RIFF\x20\x00\x00\x00WEBPVP8X\n\x00\x00\x00fejiwebp")

    async def _upload_feji():
        async with MockFejiClient() as c:
            return await feji_mod.FejiAdminClient()._upload_image_via_session(
                c, "https://site.feji.io", "csrf-1", webp_file
            )

    hosted_url = asyncio.run(_upload_feji())
    assert hosted_url == "https://cdn.example/cover.webp"
    assert seen_presign_payloads[0]["fileName"] == "cover.webp"
    assert seen_presign_payloads[0]["contentType"] == "image/webp"

    # 2. StoryHttpFetcher.download_image sniffs magic bytes (.webp served at .jpg URL) and rejects HTML pages
    def dl_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/fake-ext.jpg"):
            return httpx.Response(
                200,
                headers={"content-type": "application/octet-stream"},
                content=b"RIFF\x20\x00\x00\x00WEBPVP8X\n\x00\x00\x00realwebp",
            )
        if request.url.path.endswith("/error-page.jpg"):
            return httpx.Response(
                200,
                headers={"content-type": "text/html"},
                content=b"<!DOCTYPE html><html><body>Blocked</body></html>",
            )
        return httpx.Response(404)

    class MockScraperClient(real_async_client):
        def __init__(self, *args, **kwargs):
            kwargs.pop("transport", None)
            super().__init__(*args, transport=httpx.MockTransport(dl_handler), **kwargs)

    monkeypatch.setattr(scraper_mod.httpx, "AsyncClient", MockScraperClient)

    fetcher = scraper_mod.StoryHttpFetcher()
    saved_webp = asyncio.run(fetcher.download_image("https://cdn.example/fake-ext.jpg", tmp_path, "sniffed"))
    assert saved_webp is not None
    assert saved_webp.name == "sniffed.webp"

    rejected_html = asyncio.run(fetcher.download_image("https://cdn.example/error-page.jpg", tmp_path, "bad"))
    assert rejected_html is None


def test_cms_and_feji_admin_http_429_retry_after_recovery(tmp_path: Path, monkeypatch) -> None:
    import asyncio
    import time
    import httpx
    from app.core.error_guidance import compute_rate_limit_wait_seconds
    from app.modules.stories import cms_client as cms_mod
    from app.modules.stories import feji_admin_client as feji_mod

    # 1. Verify Retry-After / X-RateLimit-Reset calculation
    assert compute_rate_limit_wait_seconds({"Retry-After": "12"}, 0) == 12.5
    assert compute_rate_limit_wait_seconds({"Retry-After": "120"}, 0) == 65.0  # clamped safely
    reset_wait = compute_rate_limit_wait_seconds(
        {"X-RateLimit-Reset": str(int(time.time()) + 20)}, 0
    )
    assert 18.0 <= reset_wait <= 23.0
    assert compute_rate_limit_wait_seconds({}, 0) == 5.0
    assert compute_rate_limit_wait_seconds({}, 1) == 15.0

    # Record sleeps instead of waiting real seconds
    recorded_sleeps: list[float] = []

    async def fake_sleep(sec: float) -> None:
        recorded_sleeps.append(sec)

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)

    # 2. CmsApiClient recovers from HTTP 429 Too Many Attempts on GET /series, POST /series, POST /posts, and media upload
    cms_counts: dict[str, int] = {}

    def cms_429_handler(request: httpx.Request) -> httpx.Response:
        key = f"{request.method} {request.url.path}"
        cms_counts[key] = cms_counts.get(key, 0) + 1
        # Fail first attempt of every call with Laravel's exact 429 Too Many Attempts + Retry-After
        if cms_counts[key] == 1:
            return httpx.Response(
                429,
                headers={"Retry-After": "11"},
                json={"message": "Too Many Attempts."},
            )
        if request.method == "GET" and request.url.path == "/api/series":
            return httpx.Response(200, json={"data": [], "last_page": 1})
        if request.method == "POST" and request.url.path == "/api/series":
            return httpx.Response(201, json={"id": 77, "name": "Rate Limited Novel", "slug": "rate-limited-novel"})
        if request.method == "POST" and request.url.path == "/api/posts":
            return httpx.Response(
                201,
                json={"posts": [{"postId": 801, "slug": "chapter-1", "link": "https://vmteasyaz.feji.io/blog/chapter-1"}]},
            )
        if request.method == "POST" and request.url.path == "/upload":
            return httpx.Response(200, json={"url": "https://cdn.example/uploaded-after-429.jpg"})
        raise AssertionError(f"Unexpected CMS request: {key}")

    real_async_client = httpx.AsyncClient

    class MockCms429Client(real_async_client):
        def __init__(self, *args, **kwargs):
            kwargs.pop("transport", None)
            super().__init__(*args, transport=httpx.MockTransport(cms_429_handler), **kwargs)

    monkeypatch.setattr(cms_mod.httpx, "AsyncClient", MockCms429Client)

    img_file = tmp_path / "cover.jpg"
    img_file.write_bytes(b"\xff\xd8\xff\xe0fake-jpeg")

    async def _run_cms_429():
        c = cms_mod.CmsApiClient()
        found = await c.search_series("https://vmteasyaz.feji.io/api", "tok-123", "Rate Limited")
        ser = await c.create_series("https://vmteasyaz.feji.io/api", "tok-123", {"title": "Rate Limited Novel"})
        posts = await c.create_chapter_posts("https://vmteasyaz.feji.io/api", "tok-123", {"title": "Rate Limited Novel"})
        up_url = await c.upload_media_file(
            img_file, "up-tok", "vmteasyaz.feji.io", upload_url="https://cdn.example/upload"
        )
        return found, ser, posts, up_url

    found, ser, posts, up_url = asyncio.run(_run_cms_429())
    assert found == []
    assert ser["id"] == 77
    assert posts[0]["postId"] == 801
    assert up_url == "https://cdn.example/uploaded-after-429.jpg"
    assert recorded_sleeps == [11.5, 11.5, 11.5, 11.5]
    recorded_sleeps.clear()

    # 3. FejiAdminClient recovers from HTTP 429 on /login, POST /admin/api/v1/posts (WITHOUT wasted slug-lookup GET!), and PUT link update
    feji_counts: dict[str, int] = {}
    lookup_gets = 0

    def feji_429_handler(request: httpx.Request) -> httpx.Response:
        nonlocal lookup_gets
        key = f"{request.method} {request.url.path}"
        feji_counts[key] = feji_counts.get(key, 0) + 1
        if request.method == "GET" and request.url.path == "/admin/api/v1/posts":
            lookup_gets += 1
        if request.method == "POST" and request.url.path == "/admin/api/v1/posts" and feji_counts[key] == 1:
            return httpx.Response(429, headers={"Retry-After": "9"}, json={"message": "Too Many Attempts."})
        if request.method == "PUT" and request.url.path == "/admin/api/v1/posts/901" and feji_counts[key] == 1:
            return httpx.Response(429, headers={"Retry-After": "7"}, json={"message": "Too Many Attempts."})
        if request.method == "GET" and request.url.path == "/login":
            return httpx.Response(200, text='<input name="_token" value="tok-login" />')
        if request.method == "POST" and request.url.path == "/login":
            return httpx.Response(
                302,
                headers={"Location": "/admin/dashboard"},
            )
        if request.method == "GET" and request.url.path == "/admin/dashboard":
            return httpx.Response(200, text='<meta name="csrf-token" content="csrf-admin" />')
        if request.method == "POST" and request.url.path == "/admin/api/v1/posts":
            pid = 900 + (feji_counts[key] - 1)
            slug = f"chapter-{pid - 900}-story"
            return httpx.Response(
                201,
                json={"data": {"id": pid, "title": f"Ch {pid - 900}", "slug": slug, "permalink": f"https://vmteasyaz.feji.io/blog/{slug}", "version": "1"}},
            )
        if request.method == "GET" and request.url.path == "/admin/api/v1/posts/901":
            return httpx.Response(
                200,
                json={"data": {"id": 901, "title": "Ch 1", "slug": "chapter-1-story", "description": "<p>Ch 1</p>", "version": "1"}},
            )
        if request.method == "PUT" and request.url.path == "/admin/api/v1/posts/901":
            return httpx.Response(200, json={"data": {"id": 901}})
        raise AssertionError(f"Unexpected Feji request: {key}")

    class MockFeji429Client(real_async_client):
        def __init__(self, *args, **kwargs):
            kwargs.pop("transport", None)
            super().__init__(*args, transport=httpx.MockTransport(feji_429_handler), **kwargs)

    monkeypatch.setattr(feji_mod.httpx, "AsyncClient", MockFeji429Client)

    async def _run_feji_429():
        fc = feji_mod.FejiAdminClient()
        return await fc.publish_story(
            "https://vmteasyaz.feji.io",
            "admin",
            "pass",
            story_title="Rate Limit Feji Story",
            chapters=[
                {"chapter_number": 1, "title": "Ch 1", "elements": [{"type": "text", "text": "Para 1"}]},
                {"chapter_number": 2, "title": "Ch 2", "elements": [{"type": "text", "text": "Para 2"}]},
            ],
            upload_images_to_cdn=False,
        )

    feji_res = asyncio.run(_run_feji_429())
    assert len(feji_res["posts"]) == 2
    assert feji_res["linked_chapters"] is True
    assert lookup_gets == 0  # Must NOT waste extra GET /posts lookup on HTTP 429!
    assert recorded_sleeps == [9.5, 7.5]

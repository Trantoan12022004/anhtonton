import asyncio
import io
from pathlib import Path
from types import SimpleNamespace
import httpx
from PIL import Image
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import set_electron_bridge_credentials
from app.core.database import Base, get_db
from app.core.error_guidance import (
    diagnose_error,
    format_http_error,
    looks_like_story_article_url,
)
from app.main import app
from app.modules.media.downloader import (
    DownloadResult,
    VideoDownloader,
    VideoDownloadError,
    _translate_ytdlp_error,
    normalize_video_download_url,
)
from app.modules.stories import feji_admin_client as feji_mod
from app.modules.stories import service as stories_service
from app.modules.stories import ttc_cms_client as ttc_cms_mod
from app.modules.stories import ttc_studio_client as ttc_studio_mod
from app.modules.stories.cms_client import CmsApiError
from app.modules.stories.parsers import parse_chapter_page, parse_story_entry
from app.modules.stories.schemas import StoryScrapeRequest, StorySiteIssueCreate
from app.modules.stories.scraper import StoryHttpFetcher
from app.modules.stories.sheets_issues_client import IssueSheetClient
from app.modules.studio import auto_pipeline, pipeline, render_engine
from app.modules.studio.fb_comment_extractor import (
    CommentLinkResult,
    clean_facebook_reels_title,
    extract_story_url_from_facebook_html,
    extract_story_url_from_text,
)
from app.modules.studio.models import StudioAutoJob, StudioPreset


def _make_test_db():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    SessionTesting = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    return engine, SessionTesting


def test_wordpress_post_page_numbers_parser_for_bilgireis_magfeeds() -> None:
    html = """
    <html>
      <head>
        <meta property="og:title" content="Queen Victoria Tried to Silence the Maid Before Twelve Princesses - Magfeeds.net" />
      </head>
      <body>
        <article class="entry-content">
          <h1>Queen Victoria Tried to Silence the Maid Before Twelve Princesses</h1>
          <p>Paragraph one of the historical drama story with enough text to pass parser heuristics cleanly.</p>
          <p>Paragraph two continuing the story right before the WordPress nextpage pagination links.</p>
          <div class="page-links">
            <span class="post-page-numbers current">1</span>
            <a class="post-page-numbers" href="https://magfeeds.net/queen-victoria-tried-to-silence-the-maid-before-twelve-princesses/2/">2</a>
            <a class="post-page-numbers" href="https://magfeeds.net/queen-victoria-tried-to-silence-the-maid-before-twelve-princesses/3/">3</a>
            <a class="post-page-numbers" href="https://magfeeds.net/queen-victoria-tried-to-silence-the-maid-before-twelve-princesses/4/">4</a>
          </div>
          <a href="https://magfeeds.net/queen-victoria-tried-to-silence-the-maid-before-twelve-princesses/2/">Continue Reading →</a>
        </article>
      </body>
    </html>
    """
    url = "https://magfeeds.net/queen-victoria-tried-to-silence-the-maid-before-twelve-princesses/?utm_source=usa"
    meta = parse_story_entry(url, html)
    assert meta.title == "Queen Victoria Tried to Silence the Maid Before Twelve Princesses"
    assert meta.is_single_page is False
    assert meta.total_chapters == 4
    assert meta.chapter_urls == [
        "https://magfeeds.net/queen-victoria-tried-to-silence-the-maid-before-twelve-princesses/",
        "https://magfeeds.net/queen-victoria-tried-to-silence-the-maid-before-twelve-princesses/2/",
        "https://magfeeds.net/queen-victoria-tried-to-silence-the-maid-before-twelve-princesses/3/",
        "https://magfeeds.net/queen-victoria-tried-to-silence-the-maid-before-twelve-princesses/4/",
    ]
    ch1 = parse_chapter_page(url, html, 1)
    assert ch1.next_url == "https://magfeeds.net/queen-victoria-tried-to-silence-the-maid-before-twelve-princesses/2/"
    body_text = " ".join(e.text or "" for e in ch1.elements)
    assert "Paragraph one" in body_text
    assert "1 2 3 4" not in body_text


def test_ttc_studio_retry_502_timeout_idempotent_and_domain_resolution(monkeypatch) -> None:
    monkeypatch.setattr(ttc_studio_mod, "TTC_STUDIO_PACING_DELAY_SECONDS", 0.0)
    monkeypatch.setattr(ttc_studio_mod, "TTC_REQUEST_RETRY_BACKOFFS", (0.0, 0.0, 0.0))
    monkeypatch.setattr(ttc_cms_mod, "TTC_LOGIN_RETRY_BACKOFFS", (0.0, 0.0))

    login_calls = 0
    create_calls = 0
    created_on_server = False

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal login_calls, create_calls, created_on_server
        path = request.url.path
        if request.method == "GET" and path == "/login":
            return httpx.Response(200, text='<input name="csrf_token" value="st-login" />')
        if request.method == "POST" and path == "/login":
            login_calls += 1
            return httpx.Response(
                302,
                headers={"Location": "/partner/yield", "Set-Cookie": "treeiq_session=ok; Path=/"},
            )
        if request.method == "GET" and path == "/partner/yield/new":
            return httpx.Response(
                200,
                text=(
                    '<form><input name="csrf_token" value="st-new" />'
                    '<select name="domain"><option value="34">News · dailydramaca.zaply.live</option></select></form>'
                ),
            )
        if request.method == "POST" and path == "/partner/yield/create":
            create_calls += 1
            if create_calls == 1:
                # Transient 502 before commit -> lookup finds nothing -> retry succeeds
                return httpx.Response(502, text="<html><title>TTC Studio Error</title><body>Bad Gateway</body></html>")
            if create_calls == 2:
                # Commit succeeds on server but response times out -> idempotent lookup recovers it without 3rd POST!
                created_on_server = True
                raise httpx.ReadTimeout("")
            raise AssertionError("Should not create duplicate article after idempotent recovery!")
        if request.method == "GET" and path == "/partner/yield":
            if created_on_server:
                return httpx.Response(
                    200,
                    text=(
                        '<table><tr data-yield-article-row data-article-id="777">'
                        '<td><strong>Resilient Story</strong>'
                        '<a href="https://dailydramaca.zaply.live/777-resilient-story">View</a></td></tr></table>'
                    ),
                )
            return httpx.Response(200, text="<table></table>")
        if request.method == "GET" and path == "/partner/yield/edit":
            return httpx.Response(
                200,
                text='<textarea id="yield-body-html"><p>Hello Chapter 1</p></textarea>',
            )
        if str(request.url) == "https://dailydramaca.zaply.live/777-resilient-story":
            return httpx.Response(200, text="<html><body>Published!</body></html>")
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    real_client = httpx.AsyncClient

    class MockClient(real_client):
        def __init__(self, *args, **kwargs):
            kwargs.pop("transport", None)
            super().__init__(*args, transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(ttc_studio_mod.httpx, "AsyncClient", MockClient)

    st = ttc_studio_mod.TtcStudioClient()
    # 1. Passing domain name instead of numeric ID '34' resolves automatically & inline verify reuses session (1 login!)
    res = asyncio.run(
        st.publish_story(
            "https://cms.ttcnetwork.site",
            "user@ttcnetwork.site",
            "pass",
            domain_id="dailydramaca.zaply.live",
            story_title="Resilient Story",
            chapters=[{"chapter_number": 1, "title": "Ch 1", "elements": [{"type": "text", "text": "Hello"}]}],
            chapter_mode="single_post",
            verify_inline=True,
        )
    )
    assert login_calls == 1
    assert create_calls == 2
    assert res["resolved_domain_id"] == "34"
    assert res["posts"][0]["postId"] == 777
    assert res["inline_verified"] is True

    # 2. Unknown site ID produces user-actionable guidance listing authorized sites
    try:
        asyncio.run(
            st.publish_story(
                "https://cms.ttcnetwork.site",
                "user@ttcnetwork.site",
                "pass",
                domain_id="wrong-site.zaply.live",
                story_title="Resilient Story",
                chapters=[{"chapter_number": 1, "title": "Ch 1", "elements": [{"type": "text", "text": "Hello"}]}],
            )
        )
        raise AssertionError("Expected CmsApiError for unauthorized site")
    except CmsApiError as exc:
        assert "34 (dailydramaca.zaply.live)" in exc.message
        assert "Hướng dẫn kiểm tra:" in exc.message


def test_ttc_cms_platform_mismatch_and_jpeg_cover_fallback(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(ttc_cms_mod, "TTC_LOGIN_RETRY_BACKOFFS", (0.0, 0.0))

    # 1. Pointing TTC CMS at a Feji site (Laravel _token + XSRF-TOKEN) -> clear user guidance
    def feji_site_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"Set-Cookie": "XSRF-TOKEN=abc; Path=/"},
            text='<html><head><title>Sign in — Blogbio</title></head><body><form><input type="hidden" name="_token" value="lar" /></form></body></html>',
        )

    real_client = httpx.AsyncClient

    class MockFejiSiteClient(real_client):
        def __init__(self, *args, **kwargs):
            kwargs.pop("transport", None)
            super().__init__(*args, transport=httpx.MockTransport(feji_site_handler), **kwargs)

    monkeypatch.setattr(ttc_cms_mod.httpx, "AsyncClient", MockFejiSiteClient)
    try:
        asyncio.run(ttc_cms_mod.TtcCmsClient().fetch_metadata("https://newstoryam.feji.io", "a@b.com", "pw"))
        raise AssertionError("Expected platform mismatch CmsApiError")
    except CmsApiError as exc:
        assert "Feji" in exc.message
        assert "Hướng dẫn kiểm tra:" in exc.message

    # 2. WebP cover rejected with "Định dạng ảnh không hợp lệ" -> auto re-encode to JPEG and succeed!
    webp_path = tmp_path / "cover.webp"
    buf = io.BytesIO()
    Image.new("RGB", (16, 16), (200, 50, 50)).save(buf, format="WEBP")
    webp_path.write_bytes(buf.getvalue())

    uploaded_bodies: list[bytes] = []

    def ttc_handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "GET" and path == "/login":
            return httpx.Response(200, text='<input name="csrf_token" value="c1" />')
        if request.method == "POST" and path == "/login":
            return httpx.Response(302, headers={"Location": "/admin/posts", "Set-Cookie": "treeiq_session=ok; Path=/"})
        if request.method == "GET" and path == "/admin/posts":
            return httpx.Response(200, text="<html><body>Posts list</body></html>")
        if request.method == "GET" and path == "/admin/posts/new":
            return httpx.Response(200, text='<input name="csrf_token" value="c2" /><select name="category_id"><option value="1">Drama</option></select>')
        if request.method == "POST" and path == "/admin/posts":
            uploaded_bodies.append(request.content)
            if len(uploaded_bodies) == 1:
                return httpx.Response(
                    200,
                    text='<nav>Sidebar noise</nav><div class="alert-danger">Định dạng ảnh không hợp lệ (chỉ hỗ trợ JPG/PNG)</div><input name="csrf_token" value="c3" />',
                )
            return httpx.Response(302, headers={"Location": "/admin/posts/555"})
        if request.method == "GET" and path == "/admin/posts/555":
            return httpx.Response(200, text='<input name="slug" value="jpeg-fallback-story" />')
        raise AssertionError(f"Unexpected TTC CMS request: {request.method} {request.url}")

    class MockTtcClient(real_client):
        def __init__(self, *args, **kwargs):
            kwargs.pop("transport", None)
            super().__init__(*args, transport=httpx.MockTransport(ttc_handler), **kwargs)

    monkeypatch.setattr(ttc_cms_mod.httpx, "AsyncClient", MockTtcClient)
    created = asyncio.run(
        ttc_cms_mod.TtcCmsClient().create_story_post(
            "https://vmstoryav.teasy.live",
            "editor@teasy.live",
            "pw",
            title="JPEG Fallback Story",
            category_id=1,
            excerpt="Ex",
            body_html="<p>Body</p>",
            body_text="Body",
            cover_local_path=str(webp_path),
        )
    )
    assert created["postId"] == 555
    assert len(uploaded_bodies) == 2
    assert b"image/webp" in uploaded_bodies[0]
    assert b"image/jpeg" in uploaded_bodies[1]
    assert b'filename="cover.jpg"' in uploaded_bodies[1]


def test_feji_admin_http_to_https_redirect_and_timeout_idempotent_retry(monkeypatch) -> None:
    monkeypatch.setattr(feji_mod, "FEJI_RETRY_BACKOFFS", (0.0, 0.0, 0.0))

    post_schemes: list[str] = []
    create_attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal create_attempts
        if request.method == "GET" and request.url.path == "/login" and request.url.scheme == "http":
            return httpx.Response(301, headers={"Location": "https://newstoryaf.feji.io/login"})
        if request.method == "GET" and request.url.path == "/login" and request.url.scheme == "https":
            return httpx.Response(200, text='<form><input type="hidden" name="_token" value="tok-https" /></form>')
        if request.method == "POST" and request.url.path == "/login":
            post_schemes.append(request.url.scheme)
            return httpx.Response(
                302,
                headers={"Location": "https://newstoryaf.feji.io/admin/dashboard"},
            )
        if request.method == "GET" and request.url.path == "/admin/dashboard":
            return httpx.Response(200, text='<meta name="csrf-token" content="spa-csrf" />')
        if request.method == "POST" and request.url.path == "/admin/api/v1/posts":
            create_attempts += 1
            if create_attempts == 1:
                raise httpx.ReadTimeout("")
            raise AssertionError("Should recover existing post via slug lookup without duplicate POST!")
        if request.method == "GET" and request.url.path == "/admin/api/v1/posts":
            return httpx.Response(
                200,
                json={
                    "data": {
                        "data": [
                            {
                                "id": 888,
                                "title": "Redirected Feji Story",
                                "slug": "redirected-feji-story",
                                "permalink": "https://newstoryaf.feji.io/blog/redirected-feji-story",
                                "version": "1",
                            }
                        ]
                    }
                },
            )
        raise AssertionError(f"Unexpected Feji request: {request.method} {request.url}")

    real_client = httpx.AsyncClient

    class MockFejiClient(real_client):
        def __init__(self, *args, **kwargs):
            kwargs.pop("transport", None)
            super().__init__(*args, transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(feji_mod.httpx, "AsyncClient", MockFejiClient)

    res = asyncio.run(
        feji_mod.FejiAdminClient().publish_story(
            "http://newstoryaf.feji.io",
            "admin@feji.io",
            "secret",
            story_title="Redirected Feji Story",
            chapters=[{"chapter_number": 1, "title": "Ch 1", "elements": [{"type": "text", "text": "Body"}]}],
            upload_images_to_cdn=False,
        )
    )
    assert post_schemes == ["https"]
    assert create_attempts == 1
    assert res["posts"][0]["postId"] == 888
    assert res["first_chapter_url"] == "https://newstoryaf.feji.io/blog/redirected-feji-story"


def test_http_error_formatting_never_empty_and_cancel_not_reportable(tmp_path: Path) -> None:
    msg = format_http_error(httpx.ReadTimeout(""))
    assert "ReadTimeout" in msg
    assert len(msg) > 15

    diag = diagnose_error("FFmpeg render video thất bại: x264 [error]: malloc of size 7400525 failed")
    assert diag.category == "resource"
    assert diag.reportable is False

    # User-cancelled scrape -> status="cancelled", error_message=None, blocked from Sheet reporting
    _engine, SessionTesting = _make_test_db()
    with SessionTesting() as db:
        story = stories_service.create_scrape_record(
            db, StoryScrapeRequest(url="https://angry.treeiq.biz/some-story")
        )
        sid = story.id

    cancel_ev = asyncio.Event()
    cancel_ev.set()

    class InstantCancelFetcher(StoryHttpFetcher):
        async def fetch_html_with_final_url(self, url: str, *, retries: int = 3, delay_seconds: float = 0.4):
            raise asyncio.CancelledError("Người dùng đã dừng cào.")

    asyncio.run(
        stories_service.run_scrape_job_by_id(
            sid,
            StoryScrapeRequest(url="https://angry.treeiq.biz/some-story"),
            InstantCancelFetcher(),
            session_factory=SessionTesting,
            external_cancel_event=cancel_ev,
        )
    )
    with SessionTesting() as db:
        detail = stories_service.get_story_detail(db, sid)
        assert detail.status == "cancelled"
        assert detail.error_message is None

        try:
            asyncio.run(
                stories_service.report_site_issue_to_sheet(
                    db,
                    StorySiteIssueCreate(
                        url="https://angry.treeiq.biz/some-story",
                        issue_type="scrape_error",
                        error_message="Người dùng đã dừng tiến trình cào.",
                    ),
                    IssueSheetClient(),
                )
            )
            raise AssertionError("Should block reporting user-cancelled scrape")
        except Exception as exc:
            assert "chủ động dừng" in str(getattr(exc, "detail", exc))


def test_downloader_story_url_rejection_and_fb_url_normalization(tmp_path: Path) -> None:
    story_url = "https://familygo.chosouthrussianovcharka.com/stories/part-1-part-1-the-insignia-beneath-his-boot"
    assert looks_like_story_article_url(story_url) is True
    assert looks_like_story_article_url("https://web.facebook.com/reel/1162225163333860") is False
    assert normalize_video_download_url("https://web.facebook.com/reel/1162225163333860") == (
        "https://www.facebook.com/reel/1162225163333860"
    )

    dl = VideoDownloader()
    try:
        dl._download_sync(story_url, tmp_path, "test")
        raise AssertionError("Expected VideoDownloadError for story URL")
    except VideoDownloadError as exc:
        assert "không phải link video" in str(exc)
        assert "Hướng dẫn kiểm tra:" in str(exc)

    translated = _translate_ytdlp_error(
        "ERROR: [facebook] 1162225163333860: Cannot parse data; please report this issue on yt-dlp",
        "https://web.facebook.com/reel/1162225163333860",
    )
    assert "Hướng dẫn kiểm tra:" in translated
    assert "Đăng nhập Facebook" in translated


def test_facebook_comment_link_extraction_and_fbcdn_filtering(monkeypatch, tmp_path: Path) -> None:
    # 1. fbcdn.net is ignored cleanly
    assert extract_story_url_from_text("Image: https://static.xx.fbcdn.net/rsrc.php/v3/y1/r/abc.png") is None
    assert (
        extract_story_url_from_text(
            "Read full: https://l.facebook.com/l.php?u=https%3A%2F%2Fstoryus.cotich.net%2Fstories%2Fpart-1"
        )
        == "https://storyus.cotich.net/stories/part-1"
    )
    assert clean_facebook_reels_title("410K views · 11K reactions | Chicago Boss Story") == "Chicago Boss Story"

    # 2. SSR HTML / Relay JSON comment extraction
    fake_fb_html = (
        '{"preferred_body":{"text":"Full story link here: '
        'https:\\/\\/pinnacle.treeiq.biz\\/blog\\/my-story\\/chapter-1"}}'
    )
    found_url, excerpt = extract_story_url_from_facebook_html(fake_fb_html)
    assert found_url == "https://pinnacle.treeiq.biz/blog/my-story/chapter-1"
    assert excerpt is not None and "Full story link" in excerpt

    # 3. Auto Pipeline Stage 1 falls back to comment extractor when caption has no URL
    _engine, SessionTesting = _make_test_db()
    with SessionTesting() as db:
        preset = StudioPreset(name="Comment Test Preset")
        db.add(preset)
        db.commit()
        preset_id = preset.id

    dummy_video = tmp_path / "reel_comment.mp4"
    dummy_video.write_bytes(b"\x00\x00\x00\x18ftypmp42")

    class NoLinkCaptionDownloader(VideoDownloader):
        async def download_highest_quality(self, url, output_dir, stem_name, on_progress=None, cancel_event=None):
            target = output_dir / f"{stem_name}.mp4"
            target.write_bytes(dummy_video.read_bytes())
            return DownloadResult(
                saved_path=target,
                title="410K views · 11K reactions | Drama Without Link In Caption",
                caption="Read full story in the pinned comment below!",
                source_id="123456",
            )

    async def fake_comment_extract(reels_url: str, *, dl_comments=None, timeout_seconds: float = 22.0):
        return CommentLinkResult(
            story_url="https://storyus.cotich.net/stories/from-comment-part-1",
            source="browser_comment",
            comment_excerpt="Full story: https://storyus.cotich.net/stories/from-comment-part-1",
            fb_logged_in=True,
            bridge_available=True,
        )

    monkeypatch.setattr(auto_pipeline, "extract_story_url_from_facebook_comments", fake_comment_extract)

    with SessionTesting() as db:
        job_out = asyncio.run(
            auto_pipeline.start_auto_pipeline_job(
                db,
                auto_pipeline.AutoPipelineCreateRequest(
                    reels_urls=["https://www.facebook.com/reel/555666777"],
                    preset_ids=[preset_id],
                    pause_before_scrape=True,
                ),
                inline=True,
                downloader=NoLinkCaptionDownloader(),
            )
        )
        assert len(job_out.items) == 1
        it = job_out.items[0]
        assert it.reels_title == "Drama Without Link In Caption"
        assert it.extracted_story_url == "https://storyus.cotich.net/stories/from-comment-part-1"
        assert it.story_url == "https://storyus.cotich.net/stories/from-comment-part-1"
        assert "bình luận" in it.progress_message


def test_single_active_job_guard_and_story_url_rejection_api(tmp_path: Path, monkeypatch) -> None:
    _engine, SessionTesting = _make_test_db()

    def override_get_db():
        db = SessionTesting()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    try:
        with SessionTesting() as db:
            preset = StudioPreset(name="Guard Preset")
            db.add(preset)
            db.flush()
            preset_id = preset.id

            # Seed an actively running Auto job AND register a live non-done dummy task so orphan recovery keeps it running
            active_job = StudioAutoJob(
                batch_slug="auto-running-guard-1",
                status="running",
                preset_ids_json=f"[{preset_id}]",
                total_items=1,
                completed_items=0,
                waiting_items=0,
                failed_items=0,
                max_concurrency=2,
                output_dir=str(tmp_path),
            )
            db.add(active_job)
            db.commit()
            running_job_id = active_job.id

        class FakeLiveTask:
            def done(self) -> bool:
                return False

        auto_pipeline._auto_tasks_by_id[running_job_id] = FakeLiveTask()  # type: ignore[assignment]
        sample_vid = tmp_path / "clip.mp4"
        sample_vid.write_bytes(b"fake-mp4")

        client = TestClient(app)
        from app.modules.studio import job_guard

        try:
            # --- LITE MODE (full_features=False): strictly 1 active Auto/Batch job at a time ---
            monkeypatch.setattr(job_guard, "is_full_features_enabled", lambda _db: False)

            # 1. /jobs/active reports the active Auto job & blocks starting a new one in Lite mode
            r_act = client.get("/api/v1/studio/jobs/active")
            assert r_act.status_code == 200
            assert r_act.json()["active"] is True
            assert r_act.json()["batch_slug"] == "auto-running-guard-1"
            assert r_act.json()["max_concurrent_auto_jobs"] == 1
            assert r_act.json()["can_start_new_auto_job"] is False

            # 2. Starting a 2nd Auto job in Lite mode is blocked with HTTP 409
            r_auto2 = client.post(
                "/api/v1/studio/jobs/auto-pipeline",
                json={"reels_urls": ["https://www.facebook.com/reel/123"], "preset_ids": [preset_id]},
            )
            assert r_auto2.status_code == 409
            assert "1 job" in r_auto2.json()["detail"]

            # 3. Starting a Batch Render job while Auto job is running is ALSO blocked with HTTP 409
            r_batch = client.post(
                "/api/v1/studio/jobs/batch",
                json={"video_paths": [str(sample_vid)], "preset_ids": [preset_id]},
            )
            assert r_batch.status_code == 409
            assert "1 job" in r_batch.json()["detail"]

            # --- FULL MODE (full_features=True): allows up to 20 concurrent Auto jobs ---
            monkeypatch.setattr(job_guard, "is_full_features_enabled", lambda _db: True)
            r_act_full = client.get("/api/v1/studio/jobs/active")
            assert r_act_full.status_code == 200
            assert r_act_full.json()["active_auto_jobs_count"] == 1
            assert r_act_full.json()["max_concurrent_auto_jobs"] == 20
            assert r_act_full.json()["can_start_new_auto_job"] is True

            # Verify ensure_can_start_auto_job passes in Full mode with 1 active job, and blocks when cap reached
            with SessionTesting() as db:
                job_guard.ensure_can_start_auto_job(db)  # should NOT raise!
                second_job = StudioAutoJob(
                    batch_slug="auto-running-guard-2",
                    status="running",
                    preset_ids_json=f"[{preset_id}]",
                    total_items=1,
                    completed_items=0,
                    waiting_items=0,
                    failed_items=0,
                    max_concurrency=2,
                    output_dir=str(tmp_path),
                )
                db.add(second_job)
                db.commit()
                second_job_id = second_job.id
            auto_pipeline._auto_tasks_by_id[second_job_id] = FakeLiveTask()  # type: ignore[assignment]
            try:
                monkeypatch.setattr(job_guard, "MAX_CONCURRENT_AUTO_JOBS_FULL", 2)
                r_auto_full_cap = client.post(
                    "/api/v1/studio/jobs/auto-pipeline",
                    json={"reels_urls": ["https://www.facebook.com/reel/456"], "preset_ids": [preset_id]},
                )
                assert r_auto_full_cap.status_code == 409
                assert "Bản Full" in r_auto_full_cap.json()["detail"]
            finally:
                auto_pipeline._auto_tasks_by_id.pop(second_job_id, None)
                monkeypatch.setattr(job_guard, "MAX_CONCURRENT_AUTO_JOBS_FULL", 20)
                with SessionTesting() as db:
                    j2 = db.get(StudioAutoJob, second_job_id)
                    if j2 is not None:
                        j2.status = "completed"
                        db.commit()

            # 4. Pasting a story article URL into Auto Pipeline is rejected upfront with HTTP 400 + guidance
            r_story_url = client.post(
                "/api/v1/studio/jobs/auto-pipeline",
                json={
                    "reels_urls": [
                        "https://familygo.chosouthrussianovcharka.com/stories/part-1-the-insignia"
                    ],
                    "preset_ids": [preset_id],
                },
            )
            assert r_story_url.status_code == 400
            assert "Hướng dẫn kiểm tra:" in r_story_url.json()["detail"]
        finally:
            auto_pipeline._auto_tasks_by_id.pop(running_job_id, None)

        # 5. Once active job is cancelled/finished, /jobs/active reports active=False
        with SessionTesting() as db:
            j = db.get(StudioAutoJob, running_job_id)
            assert j is not None
            j.status = "completed"
            db.commit()

        r_act2 = client.get("/api/v1/studio/jobs/active")
        assert r_act2.status_code == 200
        assert r_act2.json()["active"] is False
    finally:
        app.dependency_overrides.clear()
        set_electron_bridge_credentials(None, None)


def test_render_engine_x264_oom_retries_in_low_memory_mode(monkeypatch, tmp_path: Path) -> None:
    src_video = tmp_path / "input.mp4"
    src_video.write_bytes(b"fake-input")
    out_video = tmp_path / "output.mp4"

    monkeypatch.setattr(render_engine, "is_nvenc_available", lambda _p="ffmpeg": False)
    monkeypatch.setattr(render_engine, "_has_audio_stream", lambda _ff, _vp: False)
    monkeypatch.setattr(
        render_engine,
        "probe_video_metadata",
        lambda _vp, _ff="ffprobe": SimpleNamespace(width=1080, height=1920, fps=30.0, duration_seconds=5.0),
    )

    recorded_cmds: list[list[str]] = []

    class FakeProc:
        def __init__(self, cmd: list[str], attempt_idx: int) -> None:
            self.cmd = cmd
            self.attempt_idx = attempt_idx
            self.stdout = io.StringIO("progress=end\n")
            self.returncode = 1 if attempt_idx == 1 else 0

        def communicate(self, timeout: int = 120):
            if self.attempt_idx == 1:
                return "", "x264 [error]: malloc of size 7400525 failed\nError while opening encoder"
            Path(self.cmd[-1]).write_bytes(b"rendered-mp4-ok" * 200)
            return "", ""

    def fake_popen(cmd, **kwargs):
        recorded_cmds.append(list(cmd))
        return FakeProc(list(cmd), len(recorded_cmds))

    monkeypatch.setattr(render_engine.subprocess, "Popen", fake_popen)

    res = render_engine.render_video_with_preset(
        ffmpeg_path="ffmpeg",
        ffprobe_path="ffprobe",
        input_video=src_video,
        output_video=out_video,
        spec=render_engine.RenderPresetSpec(use_nvenc=False, x264_threads=4),
    )
    assert res.output_path == out_video.resolve()
    assert len(recorded_cmds) == 2
    assert "-threads" in recorded_cmds[0]
    assert "superfast" in recorded_cmds[1]
    assert "-x264-params" in recorded_cmds[1]
    assert any("rc-lookahead=10" in arg for arg in recorded_cmds[1])

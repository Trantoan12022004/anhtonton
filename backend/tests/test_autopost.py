import sys
from datetime import datetime, timedelta, timezone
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
from app.modules.analytics.models import FbPageState, FbReel
from app.modules.autopost.publisher import PublishedReelResult, get_reels_publisher
from app.modules.content.models import ContentItem
from app.modules.facebook.graph_client import (
    MetaGraphError,
    MetaManagedPage,
    MetaSystemUser,
    get_graph_client,
)
from app.modules.facebook.models import FbToken
from app.modules.media.downloader import DownloadResult, get_video_downloader


class FakeGraphForAutoPost:
    def __init__(self) -> None:
        self.pages = [
            MetaManagedPage(
                fb_page_id="2001",
                name="Page Ngôn Tình A",
                access_token="ptok_2001",
                category="Entertainment",
                followers_count=20000,
                fan_count=19000,
                tasks=["MANAGE", "CREATE_CONTENT", "ANALYZE"],
            ),
            MetaManagedPage(
                fb_page_id="2002",
                name="Page Review Truyện B",
                access_token="ptok_2002",
                category="Media",
                followers_count=12000,
                fan_count=11500,
                tasks=["MANAGE", "CREATE_CONTENT", "ANALYZE"],
            ),
        ]

    async def fetch_system_user(self, token: str) -> MetaSystemUser:
        return MetaSystemUser(id=f"su_{token[-4:]}", name=f"SU {token[-4:]}")

    async def fetch_permissions(self, token: str) -> list[str]:
        return ["pages_show_list", "pages_read_engagement", "pages_manage_posts", "read_insights"]

    async def fetch_managed_pages(self, token: str) -> list[MetaManagedPage]:
        return [
            MetaManagedPage(
                fb_page_id=p.fb_page_id,
                name=p.name,
                access_token=f"{token}_{p.fb_page_id}",
                category=p.category,
                followers_count=p.followers_count,
                fan_count=p.fan_count,
                tasks=p.tasks,
            )
            for p in self.pages
        ]


class FakeReelsPublisher:
    def __init__(self) -> None:
        self.counter = 0
        self.published_calls: list[dict] = []
        self.comment_calls: list[dict] = []
        self.event_log: list[str] = []
        self.next_publish_error: MetaGraphError | None = None
        self.fail_comment_once: bool = False

    async def publish_reel(
        self,
        page_access_token: str,
        fb_page_id: str,
        video_path: Path,
        description: str,
    ) -> PublishedReelResult:
        if self.next_publish_error is not None:
            err = self.next_publish_error
            self.next_publish_error = None
            raise err
        self.counter += 1
        reel_id = f"fb_reel_{fb_page_id}_{self.counter}"
        self.event_log.append(f"publish:{fb_page_id}")
        self.published_calls.append(
            {
                "fb_page_id": fb_page_id,
                "video_path": str(video_path),
                "description": description,
                "reel_id": reel_id,
            }
        )
        return PublishedReelResult(
            fb_reel_id=reel_id,
            permalink_url=f"https://www.facebook.com/reel/{reel_id}",
        )

    async def post_first_comment(
        self,
        page_access_token: str,
        fb_video_id: str,
        message: str,
        *,
        fb_page_id: str | None = None,
        fb_post_id: str | None = None,
    ) -> str:
        if self.fail_comment_once:
            self.fail_comment_once = False
            raise MetaGraphError("Video still processing", code=100, status_code=400)
        cid = f"cmt_{fb_video_id}_{len(self.comment_calls) + 1}"
        self.event_log.append(f"comment:{fb_video_id}")
        self.comment_calls.append({"fb_video_id": fb_video_id, "message": message, "cid": cid})
        return cid

    async def aclose(self) -> None:
        return None


class FakeVideoDownloader:
    def __init__(self, tmp_dir: Path) -> None:
        self.tmp_dir = tmp_dir
        self.downloaded_urls: list[str] = []

    async def download_highest_quality(
        self,
        url: str,
        output_dir: Path,
        stem_name: str,
    ) -> DownloadResult:
        self.downloaded_urls.append(url)
        output_dir.mkdir(parents=True, exist_ok=True)
        out_file = output_dir / f"{stem_name}.mp4"
        out_file.write_bytes(b"\x00\x00\x00\x18ftypmp42fakevideo")
        return DownloadResult(
            saved_path=out_file,
            title="Top Viral Reel",
            caption="Caption tải về từ Reel cũ\nhttps://cms.example.com/truyen-cu/ch-1",
            source_id="legacy_viral_999",
        )


def _build_client(tmp_path: Path):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)

    fake_graph = FakeGraphForAutoPost()
    fake_pub = FakeReelsPublisher()
    fake_dl = FakeVideoDownloader(tmp_path)

    def override_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_graph_client] = lambda: fake_graph
    app.dependency_overrides[get_reels_publisher] = lambda: fake_pub
    app.dependency_overrides[get_video_downloader] = lambda: fake_dl

    client = TestClient(app)
    return client, TestingSession, fake_pub


def _seed_token_pages_and_content(client: TestClient, tmp_path: Path):
    # 1. Create Token Group & Token (auto syncs 2 pages)
    g_resp = client.post("/api/v1/facebook/groups", json={"name": "Ca Sáng", "color": "#10b981"})
    assert g_resp.status_code == 201
    tg_id = g_resp.json()["id"]

    t_resp = client.post(
        "/api/v1/facebook/tokens",
        json={
            "name": "SU Ca Sáng 01",
            "group_id": tg_id,
            "access_token": "EAAB_AUTOPOST_TEST_TOKEN_0001",
        },
    )
    assert t_resp.status_code == 201
    token_id = t_resp.json()["token"]["id"]

    # 2. Fetch targets to get page IDs
    targets = client.get(f"/api/v1/autopost/targets?token_group_id={tg_id}").json()
    pages = sorted(targets["pages"], key=lambda p: p["fb_page_id"])
    assert len(pages) == 2
    p1_id, p2_id = pages[0]["id"], pages[1]["id"]

    # 3. Create 2 local video files & 2 unassigned ContentItems
    v1 = tmp_path / "video_1.mp4"
    v2 = tmp_path / "video_2.mp4"
    v1.write_bytes(b"\x00\x00\x00\x18ftypmp42video1")
    v2.write_bytes(b"\x00\x00\x00\x18ftypmp42video2")

    c1 = client.post(
        "/api/v1/content",
        json={
            "title": "Truyện Ngôn Tình 1",
            "video_path": str(v1),
            "caption": "Đoạn hay nhất tập 1\nhttps://cms.example.com/truyen-1/chuong-1",
            "first_chapter_url": "https://cms.example.com/truyen-1/chuong-1",
            "status": "ready",
        },
    )
    c2 = client.post(
        "/api/v1/content",
        json={
            "title": "Truyện Review 2",
            "video_path": str(v2),
            "caption": "Review siêu cuốn\nhttps://cms.example.com/truyen-2/chuong-1",
            "first_chapter_url": "https://cms.example.com/truyen-2/chuong-1",
            "status": "ready",
        },
    )
    assert c1.status_code == 201 and c2.status_code == 201
    return tg_id, token_id, p1_id, p2_id, c1.json()["id"], c2.json()["id"]


def test_autopost_full_flow_1_video_1_page_cooldown_comment_and_repost(tmp_path: Path):
    client, TestingSession, fake_pub = _build_client(tmp_path)
    try:
        # 1. Settings defaults & customization
        s_get = client.get("/api/v1/autopost/settings")
        assert s_get.status_code == 200
        assert s_get.json()["default_cooldown_hours"] == 5.0
        assert s_get.json()["default_top_views_limit"] == 3
        assert s_get.json()["default_comment_prefix"] == "FULL STORY"

        s_put = client.put(
            "/api/v1/autopost/settings",
            json={"default_comment_prefix": "ĐỌC TRỌN BỘ", "default_top_views_limit": 5},
        )
        assert s_put.status_code == 200
        assert s_put.json()["default_comment_prefix"] == "ĐỌC TRỌN BỘ"
        assert s_put.json()["default_top_views_limit"] == 5

        tg_id, _tok_id, p1_id, p2_id, c1_id, c2_id = _seed_token_pages_and_content(client, tmp_path)

        # 2. Preview Smart 1-to-1 pairing
        prev = client.post(
            "/api/v1/autopost/campaigns/preview",
            json={
                "token_group_id": tg_id,
                "page_ids": [p1_id, p2_id],
                "content_item_ids": [c1_id, c2_id],
                "comment_enabled": True,
                "comment_prefix": "ĐỌC TRỌN BỘ",
            },
        )
        assert prev.status_code == 200
        prev_data = prev.json()
        assert prev_data["ready_count"] == 2
        assert prev_data["blocked_count"] == 0
        assert prev_data["rows"][0]["comment_preview"] == (
            "ĐỌC TRỌN BỘ: https://cms.example.com/truyen-1/chuong-1"
        )

        # 3. Create & Execute Normal Campaign (inline=true)
        camp_resp = client.post(
            "/api/v1/autopost/campaigns?inline=true",
            json={
                "token_group_id": tg_id,
                "pairs": [
                    {"page_id": p1_id, "content_item_id": c1_id},
                    {"page_id": p2_id, "content_item_id": c2_id},
                ],
                "comment_enabled": True,
                "comment_prefix": "ĐỌC TRỌN BỘ",
                "cooldown_hours": 5.0,
            },
        )
        assert camp_resp.status_code == 201
        camp = camp_resp.json()
        assert camp["status"] == "completed"
        assert camp["succeeded_items"] == 2
        assert len(fake_pub.published_calls) == 2
        assert len(fake_pub.comment_calls) == 2
        assert fake_pub.comment_calls[0]["message"] == (
            "ĐỌC TRỌN BỘ: https://cms.example.com/truyen-1/chuong-1"
        )

        # Verify 1-Video-1-Page ownership locked & both pages now in 5h cooldown
        with TestingSession() as db:
            ci1 = db.get(ContentItem, c1_id)
            ci2 = db.get(ContentItem, c2_id)
            assert ci1 is not None and ci1.owner_page_id == p1_id and ci1.posted_count == 1
            assert ci2 is not None and ci2.owner_page_id == p2_id and ci2.posted_count == 1

        targets_after = client.get(f"/api/v1/autopost/targets?token_group_id={tg_id}").json()
        for p in targets_after["pages"]:
            assert p["effective_status"] == "locked_post_cooldown"
            assert p["eligible_for_post"] is False

        # 4. Strict 1 Video = 1 Page enforcement: cannot post c1 (owned by p1) onto p2!
        cross_camp = client.post(
            "/api/v1/autopost/campaigns?inline=true",
            json={
                "token_group_id": tg_id,
                "pairs": [{"page_id": p2_id, "content_item_id": c1_id}],
            },
        )
        assert cross_camp.status_code == 400
        assert "1 Video = 1 Page" in cross_camp.json()["detail"]

        cross_repost = client.post(
            "/api/v1/autopost/repost/single?inline=true",
            json={"page_id": p2_id, "token_group_id": tg_id, "content_item_id": c1_id},
        )
        assert cross_repost.status_code == 400
        assert "1 Video = 1 Page" in cross_repost.json()["detail"]

        # 5. Unlock Page 1 manually -> Single Repost c1 onto Page 1 succeeds!
        unlock_resp = client.post(f"/api/v1/analytics/pages/{p1_id}/unlock")
        assert unlock_resp.status_code == 200

        repost_resp = client.post(
            "/api/v1/autopost/repost/single?inline=true",
            json={
                "page_id": p1_id,
                "token_group_id": tg_id,
                "content_item_id": c1_id,
                "comment_enabled": True,
                "comment_prefix": "FULL STORY",
            },
        )
        assert repost_resp.status_code == 201
        repost_camp = repost_resp.json()
        assert repost_camp["mode"] == "repost"
        assert repost_camp["status"] == "completed"
        assert repost_camp["items"][0]["is_repost"] is True
        assert fake_pub.comment_calls[-1]["message"] == (
            "FULL STORY: https://cms.example.com/truyen-1/chuong-1"
        )

        with TestingSession() as db:
            ci1 = db.get(ContentItem, c1_id)
            assert ci1 is not None and ci1.posted_count == 2
    finally:
        app.dependency_overrides.clear()


def test_top_views_per_page_and_legacy_import_repost(tmp_path: Path):
    client, TestingSession, fake_pub = _build_client(tmp_path)
    try:
        tg_id, _tok_id, p1_id, _p2_id, c1_id, _c2_id = _seed_token_pages_and_content(
            client, tmp_path
        )

        # Publish c1 on p1 first so we have 1 app-published reel
        res = client.post(
            "/api/v1/autopost/campaigns?inline=true",
            json={
                "token_group_id": tg_id,
                "pairs": [{"page_id": p1_id, "content_item_id": c1_id}],
                "cooldown_hours": 0,
            },
        )
        assert res.status_code == 201
        app_reel_fb_id = res.json()["items"][0]["fb_reel_id"]

        # Seed 4 Reels in FbReel for Page 1 (1 matching app-published + 3 legacy reels)
        now = datetime.now(timezone.utc)
        with TestingSession() as db:
            r_legacy_top = FbReel(
                page_id=p1_id,
                fb_reel_id="legacy_viral_999",
                description="Reel cũ top 1 triệu view\nhttps://cms.example.com/truyen-cu/ch-1",
                permalink_url="https://www.facebook.com/reel/legacy_viral_999",
                views=1_500_000,
                views_delta_24h=80_000,
                likes=55000,
                published_at=now - timedelta(days=5),
            )
            r_app = FbReel(
                page_id=p1_id,
                fb_reel_id=app_reel_fb_id,
                description="Reel đăng từ app",
                permalink_url=f"https://www.facebook.com/reel/{app_reel_fb_id}",
                views=420_000,
                views_delta_24h=12_000,
                likes=9000,
                published_at=now - timedelta(days=1),
            )
            r_third = FbReel(
                page_id=p1_id,
                fb_reel_id="legacy_mid_333",
                description="Reel top 3",
                permalink_url="https://www.facebook.com/reel/legacy_mid_333",
                views=120_000,
                published_at=now - timedelta(days=10),
            )
            r_fourth = FbReel(
                page_id=p1_id,
                fb_reel_id="legacy_low_444",
                description="Reel top 4",
                permalink_url="https://www.facebook.com/reel/legacy_low_444",
                views=15_000,
                published_at=now - timedelta(days=15),
            )
            db.add_all([r_legacy_top, r_app, r_third, r_fourth])
            db.commit()
            legacy_top_id = r_legacy_top.id

        # Default limit = 3 -> returns top 3 sorted by views DESC
        top3 = client.get(f"/api/v1/autopost/pages/{p1_id}/top-views").json()
        assert top3["limit"] == 3
        assert len(top3["items"]) == 3
        assert top3["items"][0]["fb_reel_id"] == "legacy_viral_999"
        assert top3["items"][0]["has_local_content"] is False
        assert top3["items"][1]["fb_reel_id"] == app_reel_fb_id
        assert top3["items"][1]["has_local_content"] is True
        assert top3["items"][1]["content_item_id"] == c1_id

        # Explicit limit = 5 -> returns all 4
        top5 = client.get(f"/api/v1/autopost/pages/{p1_id}/top-views?limit=5").json()
        assert len(top5["items"]) == 4

        # Import legacy top reel to local ContentItem (binds owner_page_id = p1_id)
        imp = client.post(
            f"/api/v1/autopost/top-views/{legacy_top_id}/import-local",
            json={},
        )
        assert imp.status_code == 200
        imp_data = imp.json()
        assert imp_data["content_item_id"] > 0
        assert imp_data["first_chapter_url"] == "https://cms.example.com/truyen-cu/ch-1"

        # Now top-views shows has_local_content=True for legacy_viral_999
        top3_after = client.get(f"/api/v1/autopost/pages/{p1_id}/top-views").json()
        assert top3_after["items"][0]["has_local_content"] is True

        # Repost legacy top reel onto Page 1 using reel_id!
        repost_top = client.post(
            "/api/v1/autopost/repost/single?inline=true",
            json={
                "page_id": p1_id,
                "token_group_id": tg_id,
                "reel_id": legacy_top_id,
                "comment_enabled": True,
                "comment_prefix": "FULL STORY",
            },
        )
        assert repost_top.status_code == 201
        assert repost_top.json()["mode"] == "top_views"
        assert repost_top.json()["status"] == "completed"
        assert fake_pub.comment_calls[-1]["message"] == (
            "FULL STORY: https://cms.example.com/truyen-cu/ch-1"
        )
    finally:
        app.dependency_overrides.clear()


def test_error_classification_locks_token_or_page_and_retry_comment(tmp_path: Path):
    client, TestingSession, fake_pub = _build_client(tmp_path)
    try:
        tg_id, token_id, p1_id, p2_id, c1_id, c2_id = _seed_token_pages_and_content(
            client, tmp_path
        )

        # Case A: Token Error (Meta #190) -> auto-locks FbToken with lock_source='autopost'
        fake_pub.next_publish_error = MetaGraphError(
            "Error validating access token: Session has expired",
            code=190,
            error_type="OAuthException",
            status_code=400,
        )
        r_tok = client.post(
            "/api/v1/autopost/campaigns?inline=true",
            json={
                "token_group_id": tg_id,
                "pairs": [{"page_id": p1_id, "content_item_id": c1_id}],
            },
        )
        assert r_tok.status_code == 201
        assert r_tok.json()["status"] == "failed"
        assert r_tok.json()["items"][0]["error_type"] == "token_error"

        with TestingSession() as db:
            tok = db.get(FbToken, token_id)
            assert tok is not None
            assert tok.is_locked is True
            assert tok.lock_source == "autopost"
            # Unlock token for Case B
            tok.is_locked = False
            tok.status = "active"
            tok.lock_source = None
            tok.lock_reason = None
            db.commit()

        # Case B: Page-specific Error (Meta #1363030) -> records error_type='page_error',
        # unlocks Page and releases Content back to 'ready' so user can re-select them!
        fake_pub.next_publish_error = MetaGraphError(
            "This page is restricted from publishing video due to a page policy violation",
            code=1363030,
            error_type="GraphMethodException",
            status_code=400,
        )
        r_page = client.post(
            "/api/v1/autopost/campaigns?inline=true",
            json={
                "token_group_id": tg_id,
                "pairs": [{"page_id": p2_id, "content_item_id": c2_id}],
            },
        )
        assert r_page.status_code == 201
        assert r_page.json()["status"] == "failed"
        assert r_page.json()["items"][0]["error_type"] == "page_error"

        targets_after_err = client.get(f"/api/v1/autopost/targets?token_group_id={tg_id}").json()
        p2_target = next(p for p in targets_after_err["pages"] if p["id"] == p2_id)
        assert p2_target["in_active_campaign"] is False
        assert p2_target["eligible_for_post"] is True
        c2_after_err = client.get(f"/api/v1/content/{c2_id}").json()
        assert c2_after_err["status"] == "ready"

        # Case C: Comment fails once on p1 -> Reel still published, retry-comment succeeds!
        fake_pub.fail_comment_once = True
        r_cmt = client.post(
            "/api/v1/autopost/campaigns?inline=true",
            json={
                "token_group_id": tg_id,
                "pairs": [{"page_id": p1_id, "content_item_id": c1_id}],
                "cooldown_hours": 0,
            },
        )
        assert r_cmt.status_code == 201
        item = r_cmt.json()["items"][0]
        assert item["status"] == "published"
        assert item["comment_id"] is None
        assert item["comment_error"] is not None

        retry_cmt = client.post(f"/api/v1/autopost/items/{item['id']}/retry-comment")
        assert retry_cmt.status_code == 200
        assert retry_cmt.json()["comment_id"] is not None
        assert retry_cmt.json()["comment_error"] is None
    finally:
        app.dependency_overrides.clear()


def test_default_reels_publisher_uses_meta_graph_api_version():
    pub = get_reels_publisher()
    assert pub.graph_version.startswith("v")
    assert f"graph.facebook.com/{pub.graph_version}" in pub.base_url
    assert f"rupload.facebook.com/video-upload/{pub.graph_version}" in pub.rupload_base


def test_reels_publisher_keeps_video_id_and_falls_back_on_error_12(tmp_path: Path):
    import asyncio
    import httpx
    from app.modules.autopost.publisher import MetaReelsPublisher

    video = tmp_path / "sample.mp4"
    video.write_bytes(b"\x00\x00\x00\x18ftypmp42sample")

    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        calls.append(url)
        if url.endswith("/1384650821408369/video_reels"):
            body = request.content.decode("utf-8", errors="ignore")
            if "upload_phase=start" in body:
                return httpx.Response(
                    200,
                    json={
                        "video_id": "2149829775626621",
                        "upload_url": "https://rupload.facebook.com/video-upload/v21.0/2149829775626621",
                    },
                )
            # Meta finish often returns ONLY post_id (without video_id)
            return httpx.Response(200, json={"success": True, "post_id": "122096280741570547"})
        if "rupload.facebook.com" in url:
            return httpx.Response(200, json={"success": True})
        if url.endswith("/122096280741570547/comments"):
            return httpx.Response(
                400,
                json={
                    "error": {
                        "message": "(#12) singular statuses API is deprecated for versions v2.4 and higher",
                        "type": "OAuthException",
                        "code": 12,
                    }
                },
            )
        if url.endswith("/1384650821408369_122096280741570547/comments"):
            return httpx.Response(200, json={"id": "cmt_fallback_ok_999"})
        return httpx.Response(404, json={"error": {"message": f"Unexpected URL {url}", "code": 404}})

    async def run():
        pub = MetaReelsPublisher(graph_version="v21.0")
        pub._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        try:
            res = await pub.publish_reel("ptok", "1384650821408369", video, "Test caption")
            assert res.fb_reel_id == "2149829775626621"
            assert res.permalink_url == "https://www.facebook.com/reel/2149829775626621"
            assert res.fb_post_id == "1384650821408369_122096280741570547"

            # Legacy bare post_id triggers #12 -> falls back to {page_id}_{post_id}/comments!
            cid = await pub.post_first_comment(
                "ptok",
                "122096280741570547",
                "FULL STORY: https://example.com/ch1",
                fb_page_id="1384650821408369",
            )
            assert cid == "cmt_fallback_ok_999"
        finally:
            await pub.aclose()

    asyncio.run(run())


def test_default_token_group_selected_by_time_of_day():
    from app.modules.autopost.schemas import AutoPostTokenGroupOut
    from app.modules.autopost.service import pick_default_token_group_id

    groups = [
        AutoPostTokenGroupOut(
            id=1, name="Sáng", color="#f59e0b", token_count=2, active_token_count=2, locked_token_count=0, unique_page_count=5
        ),
        AutoPostTokenGroupOut(
            id=2, name="Chiều", color="#38bdf8", token_count=2, active_token_count=2, locked_token_count=0, unique_page_count=5
        ),
        AutoPostTokenGroupOut(
            id=3, name="Đêm", color="#10b981", token_count=2, active_token_count=2, locked_token_count=0, unique_page_count=5
        ),
    ]

    assert pick_default_token_group_id(groups, reference_hour=8) == 1
    assert pick_default_token_group_id(groups, reference_hour=15) == 2
    assert pick_default_token_group_id(groups, reference_hour=20) == 3
    assert pick_default_token_group_id(groups, reference_hour=2) == 3


def test_single_repost_auto_downloads_when_missing_or_deleted(tmp_path: Path):
    client, TestingSession, fake_pub = _build_client(tmp_path)
    try:
        tg_id, _, p1_id, p2_id, c1_id, _ = _seed_token_pages_and_content(client, tmp_path)
        fake_dl = app.dependency_overrides[get_video_downloader]()

        # 1. Reel without any local ContentItem -> single repost auto-downloads without manual import!
        with TestingSession() as db:
            reel_no_local = FbReel(
                page_id=p1_id,
                fb_reel_id="reel_missing_local_111",
                description="Top 1 thiếu file\nhttps://cms.example.com/missing-local/ch-1",
                permalink_url="https://www.facebook.com/reel/reel_missing_local_111",
                views=77000,
                views_delta_24h=4000,
                published_at=datetime.now(timezone.utc) - timedelta(days=2),
                is_viral=True,
            )
            db.add(reel_no_local)
            db.commit()
            db.refresh(reel_no_local)
            reel_no_local_id = reel_no_local.id

        res1 = client.post(
            "/api/v1/autopost/repost/single?inline=true",
            json={
                "page_id": p1_id,
                "token_group_id": tg_id,
                "reel_id": reel_no_local_id,
                "cooldown_hours": 0,
                "comment_enabled": True,
                "comment_prefix": "FULL STORY",
            },
        )
        assert res1.status_code == 201, res1.text
        c1 = res1.json()
        assert c1["status"] == "completed"
        assert c1["succeeded_items"] == 1
        assert "https://www.facebook.com/reel/reel_missing_local_111" in fake_dl.downloaded_urls
        assert Path(c1["items"][0]["video_path"]).is_file()

        # 2. Existing ContentItem whose original video file on disk was deleted -> auto-redownloads cleanly!
        with TestingSession() as db:
            ci_p2 = db.get(ContentItem, c1_id)
            assert ci_p2 is not None
            old_path = Path(ci_p2.video_path)
            if old_path.is_file():
                old_path.unlink()
            ci_p2.owner_page_id = p2_id
            ci_p2.source_reels_url = "https://www.facebook.com/reel/reel_deleted_disk_222"
            db.commit()

        res2 = client.post(
            "/api/v1/autopost/repost/single?inline=true",
            json={
                "page_id": p2_id,
                "token_group_id": tg_id,
                "content_item_id": c1_id,
                "cooldown_hours": 0,
            },
        )
        assert res2.status_code == 201, res2.text
        assert res2.json()["status"] == "completed"
        assert "https://www.facebook.com/reel/reel_deleted_disk_222" in fake_dl.downloaded_urls
        assert len(fake_pub.published_calls) == 2
    finally:
        app.dependency_overrides.clear()


def test_bulk_top_views_repost_skips_locked_and_auto_downloads_missing(tmp_path: Path):
    client, TestingSession, fake_pub = _build_client(tmp_path)
    try:
        # Seed pages: p1 + p2
        tg_id, _, p1_id, p2_id, c1_id, _ = _seed_token_pages_and_content(client, tmp_path)
        fake_dl = app.dependency_overrides[get_video_downloader]()

        # Bind c1 to p1 AND link via legacy TopReel so p1 already has local video on disk
        with TestingSession() as db:
            ci1 = db.get(ContentItem, c1_id)
            assert ci1 is not None
            ci1.owner_page_id = p1_id
            ci1.source_reels_url = "https://www.facebook.com/reel/p1_top_has_local"

            r1 = FbReel(
                page_id=p1_id,
                fb_reel_id="p1_top_has_local",
                description="P1 Top View Có Sẵn\nhttps://cms.example.com/p1/ch-1",
                permalink_url="https://www.facebook.com/reel/p1_top_has_local",
                views=120000,
                views_delta_24h=9000,
                published_at=datetime.now(timezone.utc) - timedelta(days=3),
                is_viral=True,
            )
            r2 = FbReel(
                page_id=p2_id,
                fb_reel_id="p2_top_needs_download",
                description="P2 Top View Cần Tải\nhttps://cms.example.com/p2/ch-1",
                permalink_url="https://www.facebook.com/reel/p2_top_needs_download",
                views=95000,
                views_delta_24h=7000,
                published_at=datetime.now(timezone.utc) - timedelta(days=2),
                is_viral=True,
            )
            db.add_all([r1, r2])
            db.commit()

        # Preview all pages -> both p1 (local) and p2 (auto-download) eligible
        prev = client.post(
            "/api/v1/autopost/repost/bulk-top-views/preview",
            json={"token_group_id": tg_id, "period": "all"},
        )
        assert prev.status_code == 200, prev.text
        pv = prev.json()
        assert pv["eligible_count"] == 2
        assert pv["ready_local_count"] == 1
        assert pv["auto_download_count"] == 1
        assert pv["skipped_locked_count"] == 0

        # Manually lock p1, leaving only p2 unlocked -> preview must skip locked p1!
        lock_res = client.post(
            f"/api/v1/analytics/pages/{p1_id}/lock",
            json={"duration_hours": 12, "reason": "Tạm khóa test bulk"},
        )
        assert lock_res.status_code == 200

        prev2 = client.post(
            "/api/v1/autopost/repost/bulk-top-views/preview",
            json={"token_group_id": tg_id, "period": "all"},
        )
        pv2 = prev2.json()
        assert pv2["eligible_count"] == 1
        assert pv2["auto_download_count"] == 1
        assert pv2["skipped_locked_count"] == 1

        # Unlock p1 so BOTH run (p1 local without download, p2 auto-downloaded!)
        client.post(f"/api/v1/analytics/pages/{p1_id}/unlock")

        run_res = client.post(
            "/api/v1/autopost/repost/bulk-top-views?inline=true",
            json={
                "token_group_id": tg_id,
                "period": "all",
                "comment_enabled": True,
                "comment_prefix": "FULL STORY",
            },
        )
        assert run_res.status_code == 201, run_res.text
        camp = run_res.json()
        assert camp["status"] == "completed"
        assert camp["total_items"] == 2
        assert camp["succeeded_items"] == 2
        # Only p2's missing Reel was downloaded via Reels Downloader API!
        assert fake_dl.downloaded_urls == ["https://www.facebook.com/reel/p2_top_needs_download"]
        assert len(fake_pub.published_calls) == 2
    finally:
        app.dependency_overrides.clear()


def test_autopost_circuit_breaker_368_halts_campaign_and_two_phase_comments(tmp_path: Path):
    from app.core.meta_rate_guard import reset_guard_state
    from app.modules.autopost.models import AutoPostCampaign, AutoPostItem
    from app.modules.autopost.service import compute_token_hourly_wait_seconds

    reset_guard_state()
    client, TestingSession, fake_pub = _build_client(tmp_path)
    try:
        v1 = tmp_path / "cb1.mp4"
        v2 = tmp_path / "cb2.mp4"
        v1.write_bytes(b"mp4-cb-1")
        v2.write_bytes(b"mp4-cb-2")

        tg_id = client.post("/api/v1/facebook/groups", json={"name": "Ca Sáng"}).json()["id"]
        token_id = client.post(
            "/api/v1/facebook/tokens",
            json={"name": "Tok Safety", "access_token": "EAA_SAFETY_368_TOKEN", "group_id": tg_id},
        ).json()["token"]["id"]

        # 1. Verify safe defaults
        settings = client.get("/api/v1/autopost/settings").json()
        assert settings["delay_min_seconds"] == 60
        assert settings["delay_max_seconds"] == 120
        assert settings["comment_delay_min_seconds"] == 30
        assert settings["comment_delay_max_seconds"] == 60
        assert settings["max_posts_per_token_per_hour"] == 8

        pages = client.get("/api/v1/autopost/targets", params={"token_group_id": tg_id}).json()["pages"]
        p1_id, p2_id = pages[0]["id"], pages[1]["id"]

        c1_id = client.post(
            "/api/v1/content",
            json={
                "title": "Clip 2-Phase 1",
                "video_path": str(v1),
                "caption": "Cap 1",
                "first_chapter_url": "https://example.com/c1",
            },
        ).json()["id"]
        c2_id = client.post(
            "/api/v1/content",
            json={
                "title": "Clip 2-Phase 2",
                "video_path": str(v2),
                "caption": "Cap 2",
                "first_chapter_url": "https://example.com/c2",
            },
        ).json()["id"]

        # 2. Verify 2-Phase execution: ALL publish_reel calls finish BEFORE any post_first_comment!
        res_2p = client.post(
            "/api/v1/autopost/campaigns?inline=true",
            json={
                "token_group_id": tg_id,
                "cooldown_hours": 0,
                "comment_enabled": True,
                "comment_prefix": "FULL STORY",
                "pairs": [
                    {"page_id": p1_id, "content_item_id": c1_id},
                    {"page_id": p2_id, "content_item_id": c2_id},
                ],
            },
        )
        assert res_2p.status_code == 201, res_2p.text
        camp_2p = res_2p.json()
        assert camp_2p["status"] == "completed"
        assert all(it["comment_id"] is not None for it in camp_2p["items"])
        assert fake_pub.event_log[:2] == ["publish:2001", "publish:2002"]
        assert fake_pub.event_log[2:] == ["comment:fb_reel_2001_1", "comment:fb_reel_2002_2"]

        # 3. Verify strict Meta #368 (threshold=1) locks Token AND immediately halts the entire Campaign (Page 2 is skipped!)
        assert client.put("/api/v1/autopost/settings", json={"error_368_token_lock_threshold": 1}).status_code == 200
        v3 = tmp_path / "cb3.mp4"
        v4 = tmp_path / "cb4.mp4"
        v3.write_bytes(b"mp4-cb-3")
        v4.write_bytes(b"mp4-cb-4")
        c3_id = client.post(
            "/api/v1/content",
            json={"title": "Clip 368 A", "video_path": str(v3), "caption": "Cap 3"},
        ).json()["id"]
        c4_id = client.post(
            "/api/v1/content",
            json={"title": "Clip 368 B", "video_path": str(v4), "caption": "Cap 4"},
        ).json()["id"]

        fake_pub.published_calls.clear()
        fake_pub.next_publish_error = MetaGraphError(
            "Để bảo vệ cộng đồng khỏi spam, chúng tôi giới hạn tần suất bạn đăng bài.",
            code=368,
            error_type="OAuthException",
            status_code=400,
        )
        res_368 = client.post(
            "/api/v1/autopost/campaigns?inline=true",
            json={
                "token_group_id": tg_id,
                "cooldown_hours": 0,
                "pairs": [
                    {"page_id": p1_id, "content_item_id": c3_id},
                    {"page_id": p2_id, "content_item_id": c4_id},
                ],
            },
        )
        assert res_368.status_code == 201, res_368.text
        camp_368 = res_368.json()
        assert camp_368["status"] == "failed"
        assert camp_368["failed_items"] == 1
        assert camp_368["skipped_items"] == 1
        assert camp_368["items"][0]["error_type"] == "token_error"
        assert camp_368["items"][1]["status"] == "skipped"
        assert "circuit breaker" in (camp_368["items"][1]["error_message"] or "").lower()
        assert len(fake_pub.published_calls) == 0

        with TestingSession() as db:
            tok = db.get(FbToken, token_id)
            assert tok is not None and tok.is_locked is True

        # 4. Verify rolling 60-minute Auto-Wait calculation at 8 posts/hour cap
        with TestingSession() as db:
            now = datetime.now(timezone.utc)
            # We already have 2 published items in last hour -> below 8 -> 0s wait
            assert compute_token_hourly_wait_seconds(db, token_id, 8, now=now) == 0
            # Add 6 more published items in last 20 minutes -> total 8 -> must wait!
            dummy_camp = db.execute(select(AutoPostCampaign)).scalars().first()
            assert dummy_camp is not None
            for i in range(6):
                db.add(
                    AutoPostItem(
                        campaign_id=dummy_camp.id,
                        page_id=p1_id,
                        token_id=token_id,
                        video_path=str(v1),
                        caption_used="",
                        first_chapter_url="",
                        status="published",
                        published_at=now - timedelta(minutes=20 - i),
                    )
                )
            db.commit()
            wait_s = compute_token_hourly_wait_seconds(db, token_id, 8, now=now)
            assert wait_s > 0
            # Cap disabled (0) -> 0s wait
            assert compute_token_hourly_wait_seconds(db, token_id, 0, now=now) == 0
    finally:
        reset_guard_state()
        app.dependency_overrides.clear()


def test_token_failover_primary_to_backup2_and_backup3_without_groups(tmp_path: Path):
    from app.core.meta_rate_guard import reset_guard_state

    reset_guard_state()

    class TokenAwareFailoverPublisher(FakeReelsPublisher):
        def __init__(self) -> None:
            super().__init__()
            self.fail_tokens: dict[str, MetaGraphError] = {}

        async def publish_reel(
            self,
            page_access_token: str,
            fb_page_id: str,
            video_path: Path,
            description: str,
        ) -> PublishedReelResult:
            for prefix, err in self.fail_tokens.items():
                if page_access_token.startswith(prefix):
                    raise err
            return await super().publish_reel(page_access_token, fb_page_id, video_path, description)

    pub = TokenAwareFailoverPublisher()
    client, TestingSession, _ = _build_client(tmp_path)
    app.dependency_overrides[get_reels_publisher] = lambda: pub
    try:
        v1 = tmp_path / "fo1.mp4"
        v2 = tmp_path / "fo2.mp4"
        v1.write_bytes(b"mp4-failover-1")
        v2.write_bytes(b"mp4-failover-2")

        # Add 3 tokens WITHOUT any Token Group: T1 (#1 Chính), T2 (#2 Dự phòng), T3 (#3 Dự phòng)
        t1 = client.post(
            "/api/v1/facebook/tokens",
            json={"name": "Chính #1", "access_token": "EAA_FO_PRIMARY_0001"},
        ).json()["token"]["id"]
        t2 = client.post(
            "/api/v1/facebook/tokens",
            json={"name": "Dự phòng #2", "access_token": "EAA_FO_BACKUP2_0002"},
        ).json()["token"]["id"]
        t3 = client.post(
            "/api/v1/facebook/tokens",
            json={"name": "Dự phòng #3", "access_token": "EAA_FO_BACKUP3_0003"},
        ).json()["token"]["id"]

        targets = client.get("/api/v1/autopost/targets").json()
        p1 = targets["pages"][0]
        assert p1["primary_token_name"] == "Chính #1"
        assert p1["backup_token_names"] == ["Dự phòng #2", "Dự phòng #3"]
        p1_id, p2_id = targets["pages"][0]["id"], targets["pages"][1]["id"]

        c1_id = client.post(
            "/api/v1/content",
            json={
                "title": "Clip Failover 1",
                "video_path": str(v1),
                "caption": "Cap FO 1",
                "first_chapter_url": "https://example.com/fo1",
            },
        ).json()["id"]
        c2_id = client.post(
            "/api/v1/content",
            json={
                "title": "Clip Failover 2",
                "video_path": str(v2),
                "caption": "Cap FO 2",
                "first_chapter_url": "https://example.com/fo2",
            },
        ).json()["id"]

        # Primary (#1) fails with #190 and Backup #2 fails with #368 -> auto failover to Backup #3!
        pub.fail_tokens["EAA_FO_PRIMARY_0001"] = MetaGraphError("Session expired", code=190, status_code=400)
        pub.fail_tokens["EAA_FO_BACKUP2_0002"] = MetaGraphError("Action blocked #368", code=368, status_code=400)

        res = client.post(
            "/api/v1/autopost/campaigns?inline=true",
            json={
                "cooldown_hours": 0,
                "comment_enabled": True,
                "comment_prefix": "FULL STORY",
                "pairs": [
                    {"page_id": p1_id, "content_item_id": c1_id},
                    {"page_id": p2_id, "content_item_id": c2_id},
                ],
            },
        )
        assert res.status_code == 201, res.text
        camp = res.json()
        assert camp["status"] == "completed"
        assert camp["succeeded_items"] == 2
        assert all(it["token_id"] == t3 for it in camp["items"])
        assert all(it["comment_id"] is not None for it in camp["items"])

        with TestingSession() as db:
            assert db.get(FbToken, t1).is_locked is True
            assert db.get(FbToken, t2).is_locked is True
            assert db.get(FbToken, t3).is_locked is False

        # Now T3 also fails -> no backup left -> stops posting cleanly!
        v3 = tmp_path / "fo3.mp4"
        v4 = tmp_path / "fo4.mp4"
        v3.write_bytes(b"mp4-failover-3")
        v4.write_bytes(b"mp4-failover-4")
        c3_id = client.post("/api/v1/content", json={"title": "FO 3", "video_path": str(v3)}).json()["id"]
        c4_id = client.post("/api/v1/content", json={"title": "FO 4", "video_path": str(v4)}).json()["id"]
        pub.fail_tokens["EAA_FO_BACKUP3_0003"] = MetaGraphError("Token revoked", code=190, status_code=400)

        res2 = client.post(
            "/api/v1/autopost/campaigns?inline=true",
            json={
                "cooldown_hours": 0,
                "pairs": [
                    {"page_id": p1_id, "content_item_id": c3_id},
                    {"page_id": p2_id, "content_item_id": c4_id},
                ],
            },
        )
        assert res2.status_code == 201
        camp2 = res2.json()
        assert camp2["status"] == "failed"
        assert camp2["failed_items"] == 1
        assert camp2["skipped_items"] == 1
        assert camp2["items"][0]["error_type"] == "token_error"
    finally:
        reset_guard_state()
        app.dependency_overrides.clear()


def test_sequential_campaign_queue_and_pause_resume_and_live_progress(tmp_path: Path):
    import asyncio
    from app.modules.autopost import service as ap_service
    from app.modules.autopost.models import AutoPostCampaign, AutoPostItem

    client, TestingSession, fake_pub = _build_client(tmp_path)
    try:
        v1 = tmp_path / "q1.mp4"
        v2 = tmp_path / "q2.mp4"
        v3 = tmp_path / "q3.mp4"
        for f in (v1, v2, v3):
            f.write_bytes(b"mp4-queue-test-data")

        tok_res = client.post(
            "/api/v1/facebook/tokens",
            json={"name": "Tok Queue", "access_token": "EAA_QUEUE_TOKEN_9999"},
        )
        tok_id = tok_res.json()["token"]["id"]
        pages = client.get("/api/v1/autopost/targets").json()["pages"]
        p1_id, p2_id = pages[0]["id"], pages[1]["id"]
        with TestingSession() as db:
            from app.core.security import encrypt_secret
            from app.modules.facebook.models import FbPage, FbTokenPage

            p3 = FbPage(fb_page_id="2003", name="Page Queue 3")
            db.add(p3)
            db.flush()
            db.add(
                FbTokenPage(
                    token_id=tok_id,
                    page_id=p3.id,
                    encrypted_page_access_token=encrypt_secret("EAA_PAGE_3"),
                    is_enabled=True,
                    priority=1,
                )
            )
            db.commit()
            p3_id = p3.id

        c1_id = client.post(
            "/api/v1/content",
            json={"title": "Q Clip 1", "video_path": str(v1), "first_chapter_url": "https://example.com/q1"},
        ).json()["id"]
        c2_id = client.post(
            "/api/v1/content",
            json={"title": "Q Clip 2", "video_path": str(v2), "first_chapter_url": "https://example.com/q2"},
        ).json()["id"]
        c3_id = client.post(
            "/api/v1/content",
            json={"title": "Q Clip 3", "video_path": str(v3), "first_chapter_url": "https://example.com/q3"},
        ).json()["id"]

        # 1. Pause mid-Phase 1 and Resume -> Phase 2 still comments BOTH items!
        class PauseAfterFirstPublisher(FakeReelsPublisher):
            def __init__(self, session_factory) -> None:
                super().__init__()
                self._sf = session_factory
                self.pause_campaign_id: int | None = None
                self._paused_once = False

            async def publish_reel(self, page_access_token, fb_page_id, video_path, description):
                res = await super().publish_reel(page_access_token, fb_page_id, video_path, description)
                if self.pause_campaign_id and not self._paused_once:
                    self._paused_once = True
                    with self._sf() as db:
                        ap_service.pause_campaign(db, self.pause_campaign_id)
                return res

        pause_pub = PauseAfterFirstPublisher(TestingSession)
        app.dependency_overrides[get_reels_publisher] = lambda: pause_pub

        # Create campaign scheduled far in future then start via resume after pause to get ID cleanly
        with TestingSession() as db:
            camp_pr = AutoPostCampaign(
                name="Pause Resume Test",
                mode="normal",
                cooldown_hours=0,
                comment_enabled=True,
                comment_prefix="FULL STORY",
                delay_min_seconds=0,
                delay_max_seconds=0,
                status="running",
                total_items=2,
            )
            db.add(camp_pr)
            db.flush()
            db.add(
                AutoPostItem(
                    campaign_id=camp_pr.id,
                    page_id=p1_id,
                    content_item_id=c1_id,
                    video_path=str(v1),
                    caption_used="Cap 1",
                    first_chapter_url="https://example.com/q1",
                    comment_text="FULL STORY: https://example.com/q1",
                    status="pending",
                )
            )
            db.add(
                AutoPostItem(
                    campaign_id=camp_pr.id,
                    page_id=p2_id,
                    content_item_id=c2_id,
                    video_path=str(v2),
                    caption_used="Cap 2",
                    first_chapter_url="https://example.com/q2",
                    comment_text="FULL STORY: https://example.com/q2",
                    status="pending",
                )
            )
            db.commit()
            camp_pr_id = camp_pr.id

        # 2. While camp_pr is 'running', creating a NEW campaign on another Page must put it in 'queued' (#1), NOT run it!
        queued_res = client.post(
            "/api/v1/autopost/campaigns?inline=true",
            json={
                "name": "Campaign #2 Queued",
                "cooldown_hours": 0,
                "pairs": [{"page_id": p3_id, "content_item_id": c3_id}],
            },
        )
        assert queued_res.status_code == 201
        queued_camp = queued_res.json()
        assert queued_camp["status"] == "queued"
        assert queued_camp["queue_position"] == 1
        assert len(pause_pub.published_calls) == 0

        # 3. Verify live progress & delay countdown serialization while camp_pr is 'running'
        with TestingSession() as db:
            first_item_id = (
                db.execute(
                    select(AutoPostItem.id)
                    .where(AutoPostItem.campaign_id == camp_pr_id)
                    .order_by(AutoPostItem.id.asc())
                )
                .scalars()
                .first()
            )
        assert first_item_id is not None
        now = datetime.now(timezone.utc)
        rt = ap_service._get_runtime_state(camp_pr_id)
        rt.activity = "delay_post"
        rt.active_item_id = first_item_id
        rt.message = "Chờ giãn cách"
        rt.started_at = now
        rt.wait_until = now + timedelta(seconds=45)
        rt.wait_total_seconds = 60.0

        detail_delay = client.get(f"/api/v1/autopost/campaigns/{camp_pr_id}").json()
        assert detail_delay["runtime_activity"] == "delay_post"
        assert detail_delay["delay_remaining_seconds"] is not None
        assert 40 <= detail_delay["delay_remaining_seconds"] <= 46
        assert detail_delay["items"][0]["active_phase"] == "waiting_post"

        rt.activity = "publishing"
        rt.estimated_total_seconds = 20.0
        rt.reported_percent = 65
        rt.reported_remaining_seconds = 7.0
        rt.wait_until = None
        detail_pub = client.get(f"/api/v1/autopost/campaigns/{camp_pr_id}").json()
        assert detail_pub["active_progress_percent"] == 65
        assert detail_pub["items"][0]["active_phase"] == "publishing"
        assert detail_pub["items"][0]["progress_percent"] == 65

        # 4. Run camp_pr -> pauses cleanly right after Item 1 publishes
        pause_pub.pause_campaign_id = camp_pr_id
        asyncio.run(
            ap_service.run_campaign_by_id(
                camp_pr_id,
                publisher=pause_pub,
                session_factory=TestingSession,
                skip_delays=True,
                auto_dispatch_next=False,
            )
        )
        paused_detail = client.get(f"/api/v1/autopost/campaigns/{camp_pr_id}").json()
        assert paused_detail["status"] == "paused"
        assert paused_detail["items"][0]["status"] == "published"
        assert paused_detail["items"][0]["comment_id"] is None
        assert paused_detail["items"][1]["status"] == "pending"

        # 5. Resume camp_pr -> publishes Item 2 AND posts Phase 2 comments for BOTH Item 1 and Item 2!
        resumed = client.post(f"/api/v1/autopost/campaigns/{camp_pr_id}/resume?inline=true")
        assert resumed.status_code == 200, resumed.text
        done_camp = resumed.json()
        assert done_camp["status"] == "completed"
        assert done_camp["succeeded_items"] == 2
        assert all(it["comment_id"] is not None for it in done_camp["items"])

        # 6. Now camp_pr is finished -> queued Campaign #2 can start and complete!
        started_q = client.post(f"/api/v1/autopost/campaigns/{queued_camp['id']}/start-now?inline=true")
        assert started_q.status_code == 200, started_q.text
        assert started_q.json()["status"] == "completed"
    finally:
        app.dependency_overrides.clear()


def test_first_post_auto_avatar_crop_modes_skip_rules_and_non_fatal_error(tmp_path: Path):
    import subprocess
    from PIL import Image
    from app.core.config import get_settings
    from app.modules.facebook.models import FbPage
    from app.modules.media.video_utils import extract_video_avatar_frame

    app_settings = get_settings()

    # Generate a real 1-second 360x640 (9:16) sample MP4 using FFmpeg
    sample_v1 = tmp_path / "real_v1.mp4"
    sample_v2 = tmp_path / "real_v2.mp4"
    sample_v3 = tmp_path / "real_v3.mp4"
    cmd = [
        app_settings.ffmpeg_path,
        "-y",
        "-f",
        "lavfi",
        "-i",
        "color=c=0x336699:s=360x640:d=1",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        str(sample_v1),
    ]
    subprocess.run(cmd, check=True, capture_output=True)
    sample_v2.write_bytes(sample_v1.read_bytes())
    sample_v3.write_bytes(sample_v1.read_bytes())

    # 1. Verify extract_video_avatar_frame for both crop modes
    sq_img = extract_video_avatar_frame(
        sample_v1, tmp_path / "av_sq", app_settings.ffmpeg_path, crop_mode="square_center", size=720
    )
    with Image.open(sq_img) as im:
        assert im.size == (720, 720)

    orig_img = extract_video_avatar_frame(
        sample_v1, tmp_path / "av_orig", app_settings.ffmpeg_path, crop_mode="original_frame", size=720
    )
    with Image.open(orig_img) as im:
        assert im.size == (360, 640)

    # 2. Build client with avatar-capable fake publisher
    class FakeReelsPublisherWithAvatar(FakeReelsPublisher):
        def __init__(self) -> None:
            super().__init__()
            self.avatar_calls: list[dict] = []
            self.next_avatar_error: MetaGraphError | None = None

        async def update_page_avatar(
            self,
            page_access_token: str,
            fb_page_id: str,
            image_path: Path,
        ) -> str | None:
            if self.next_avatar_error is not None:
                err = self.next_avatar_error
                self.next_avatar_error = None
                raise err
            with Image.open(image_path) as im:
                size = im.size
            self.event_log.append(f"avatar:{fb_page_id}")
            self.avatar_calls.append(
                {
                    "fb_page_id": fb_page_id,
                    "size": size,
                    "exists": image_path.exists(),
                }
            )
            return f"https://graph.facebook.com/{fb_page_id}/picture?auto=1"

    client, TestingSession, _ = _build_client(tmp_path)
    avatar_pub = FakeReelsPublisherWithAvatar()
    app.dependency_overrides[get_reels_publisher] = lambda: avatar_pub
    try:
        # Verify settings defaults and persistence of avatar_crop_mode
        s0 = client.get("/api/v1/autopost/settings").json()
        assert s0["auto_set_avatar_on_first_post"] is True
        assert s0["avatar_crop_mode"] == "square_center"
        assert s0["avatar_delay_min_seconds"] == 30
        assert s0["avatar_delay_max_seconds"] == 60

        s1 = client.put(
            "/api/v1/autopost/settings",
            json={
                "auto_set_avatar_on_first_post": True,
                "avatar_crop_mode": "original_frame",
                "avatar_delay_min_seconds": 0,
                "avatar_delay_max_seconds": 0,
            },
        )
        assert s1.status_code == 200
        assert s1.json()["avatar_crop_mode"] == "original_frame"

        s2 = client.put(
            "/api/v1/autopost/settings",
            json={"avatar_crop_mode": "square_center"},
        )
        assert s2.status_code == 200
        assert s2.json()["avatar_crop_mode"] == "square_center"

        # Seed token + 2 brand-new pages + 3 real videos
        g_resp = client.post("/api/v1/facebook/groups", json={"name": "Avatar Group"}).json()
        tg_id = g_resp["id"]
        client.post(
            "/api/v1/facebook/tokens",
            json={
                "name": "SU Avatar",
                "group_id": tg_id,
                "access_token": "EAAB_AVATAR_TOKEN_0001",
            },
        )
        pages = sorted(
            client.get(f"/api/v1/autopost/targets?token_group_id={tg_id}").json()["pages"],
            key=lambda p: p["fb_page_id"],
        )
        p1_id, p2_id = pages[0]["id"], pages[1]["id"]

        c1_id = client.post(
            "/api/v1/content",
            json={"title": "V1", "video_path": str(sample_v1), "caption": "Cap 1", "status": "ready"},
        ).json()["id"]
        c2_id = client.post(
            "/api/v1/content",
            json={"title": "V2", "video_path": str(sample_v2), "caption": "Cap 2", "status": "ready"},
        ).json()["id"]
        c3_id = client.post(
            "/api/v1/content",
            json={"title": "V3", "video_path": str(sample_v3), "caption": "Cap 3", "status": "ready"},
        ).json()["id"]

        # A. First normal post on brand-new p1 -> sets 720x720 avatar BEFORE publishing Reel
        r_first = client.post(
            "/api/v1/autopost/campaigns?inline=true",
            json={
                "token_group_id": tg_id,
                "cooldown_hours": 0,
                "comment_enabled": False,
                "pairs": [{"page_id": p1_id, "content_item_id": c1_id}],
            },
        )
        assert r_first.status_code == 201, r_first.text
        camp1 = r_first.json()
        assert camp1["status"] == "completed"
        assert camp1["items"][0]["avatar_updated"] is True
        assert camp1["items"][0]["avatar_error"] is None
        assert len(avatar_pub.avatar_calls) == 1
        assert avatar_pub.avatar_calls[0]["size"] == (720, 720)
        assert avatar_pub.event_log[:2] == ["avatar:2001", "publish:2001"]

        with TestingSession() as db:
            p1_row = db.get(FbPage, p1_id)
            assert p1_row is not None
            assert p1_row.avatar_auto_set_at is not None
            assert p1_row.avatar_url == "https://graph.facebook.com/2001/picture?auto=1"

        # B. Second normal post on p1 -> MUST SKIP avatar setting
        r_second = client.post(
            "/api/v1/autopost/campaigns?inline=true",
            json={
                "token_group_id": tg_id,
                "cooldown_hours": 0,
                "comment_enabled": False,
                "pairs": [{"page_id": p1_id, "content_item_id": c2_id}],
            },
        )
        assert r_second.status_code == 201, r_second.text
        camp2 = r_second.json()
        assert camp2["status"] == "completed"
        assert camp2["items"][0]["avatar_updated"] is False
        assert len(avatar_pub.avatar_calls) == 1  # unchanged!

        # C. Single Repost on p1 -> MUST SKIP avatar setting
        r_repost = client.post(
            "/api/v1/autopost/repost/single?inline=true",
            json={
                "page_id": p1_id,
                "token_group_id": tg_id,
                "content_item_id": c1_id,
                "cooldown_hours": 0,
                "comment_enabled": False,
            },
        )
        assert r_repost.status_code == 201, r_repost.text
        assert r_repost.json()["items"][0]["avatar_updated"] is False
        assert len(avatar_pub.avatar_calls) == 1

        # D. Non-fatal avatar error on brand-new p2 -> records avatar_error, still publishes Reel!
        avatar_pub.next_avatar_error = MetaGraphError(
            "Temporary picture upload error", code=200, status_code=403
        )
        r_p2 = client.post(
            "/api/v1/autopost/campaigns?inline=true",
            json={
                "token_group_id": tg_id,
                "cooldown_hours": 0,
                "comment_enabled": False,
                "pairs": [{"page_id": p2_id, "content_item_id": c3_id}],
            },
        )
        assert r_p2.status_code == 201, r_p2.text
        camp_p2 = r_p2.json()
        assert camp_p2["status"] == "completed"
        assert camp_p2["items"][0]["status"] == "published"
        assert camp_p2["items"][0]["avatar_updated"] is False
        assert "Temporary picture upload error" in (camp_p2["items"][0]["avatar_error"] or "")
        with TestingSession() as db:
            p2_row = db.get(FbPage, p2_id)
            assert p2_row is not None and p2_row.avatar_auto_set_at is None
    finally:
        app.dependency_overrides.clear()


def test_proxy_parser_fail_closed_and_client_generation_refresh() -> None:
    import pytest
    from app.core.proxy import (
        ProxyConfigurationError,
        build_meta_httpx_kwargs,
        format_meta_proxy_network_error,
        parse_proxy_string,
        reset_meta_proxy_runtime,
        sanitize_proxy_secrets,
        set_meta_proxy_runtime,
    )
    from app.modules.analytics.graph_analytics import MetaAnalyticsClient
    from app.modules.autopost.publisher import MetaReelsPublisher, classify_publish_error
    from app.modules.facebook.graph_client import MetaGraphError

    try:
        # 1. Parse host:port:user:pass (including special characters in password)
        p1 = parse_proxy_string("proxy.example.net:15951:demo-user:Pa@ss:123")
        assert p1.scheme == "http"
        assert p1.host == "proxy.example.net"
        assert p1.port == 15951
        assert p1.username == "demo-user"
        assert p1.password == "Pa@ss:123"
        assert p1.proxy_url == "http://demo-user:Pa%40ss%3A123@proxy.example.net:15951"
        assert "Pa@ss:123" not in p1.masked_display
        assert "proxy.example.net:15951" in p1.masked_display

        # 2. Parse host:port, user:pass@host:port, and http:// URL
        p2 = parse_proxy_string("10.0.0.5:8080")
        assert p2.proxy_url == "http://10.0.0.5:8080"
        assert p2.username is None

        p3 = parse_proxy_string("alice:secret@proxy2.example.net:3128")
        assert p3.proxy_url == "http://alice:secret@proxy2.example.net:3128"

        p4 = parse_proxy_string("https://bob:pw@secure.example.net:443")
        assert p4.scheme == "https"
        assert p4.proxy_url == "https://bob:pw@secure.example.net:443"

        # 3. Invalid formats rejected cleanly
        for bad in ("", "badhost", "host:99999", "host:abc", "socks5://1.2.3.4:1080", "host:8080 with space"):
            with pytest.raises(ProxyConfigurationError):
                parse_proxy_string(bad)

        # 4. Secret scrubbing & transient error classification
        scrubbed = sanitize_proxy_secrets("ConnectError to http://alice:SuperSecret@1.2.3.4:8080")
        assert "SuperSecret" not in scrubbed
        assert "***:***@" in scrubbed

        proxy_err = MetaGraphError(
            format_meta_proxy_network_error(
                RuntimeError("407 Proxy Authentication Required"),
                "proxy.example.net:15951",
                "khởi tạo phiên tải Reels",
            )
        )
        assert "407" in proxy_err.message
        assert classify_publish_error(proxy_err) == "transient"

        # 5. Fail-closed when proxy enabled without valid URL
        set_meta_proxy_runtime(True, None)
        with pytest.raises(ProxyConfigurationError):
            build_meta_httpx_kwargs()
        pub = MetaReelsPublisher()
        with pytest.raises(MetaGraphError, match="bảo vệ IP thật"):
            pub._get_client()
        ana = MetaAnalyticsClient()
        with pytest.raises(MetaGraphError, match="bảo vệ IP thật"):
            ana._get_client()

        # 6. Enabling valid proxy injects proxy kwargs & changing proxy recreates httpx client
        set_meta_proxy_runtime(True, "proxy1.example.net:8000:u1:p1")
        kwargs1, gen1, label1 = build_meta_httpx_kwargs()
        assert kwargs1 == {"proxy": "http://u1:p1@proxy1.example.net:8000", "trust_env": False}
        assert label1 and "proxy1.example.net:8000" in label1

        c_pub_1 = pub._get_client()
        c_ana_1 = ana._get_client()
        assert pub._get_client() is c_pub_1
        assert ana._get_client() is c_ana_1

        set_meta_proxy_runtime(True, "proxy2.example.net:9000:u2:p2")
        kwargs2, gen2, _ = build_meta_httpx_kwargs()
        assert gen2 > gen1
        assert kwargs2["proxy"] == "http://u2:p2@proxy2.example.net:9000"
        c_pub_2 = pub._get_client()
        c_ana_2 = ana._get_client()
        assert c_pub_2 is not c_pub_1
        assert c_ana_2 is not c_ana_1

        # Turning off proxy switches back to direct (no proxy kwargs)
        set_meta_proxy_runtime(False, None)
        kwargs3, _gen3, label3 = build_meta_httpx_kwargs()
        assert kwargs3 == {}
        assert label3 is None
        assert pub._get_client() is not c_pub_2
    finally:
        reset_meta_proxy_runtime()


def test_autopost_proxy_settings_api_and_test_endpoint(tmp_path: Path, monkeypatch) -> None:
    from app.core import proxy as proxy_mod
    from app.modules.autopost import service as autopost_svc

    client, _TestingSession, _ = _build_client(tmp_path)
    tested_inputs: list[str] = []

    async def _fake_test_outbound_proxy(raw_proxy: str, *, timeout: float = 15.0):
        tested_inputs.append(raw_proxy)
        parsed = proxy_mod.parse_proxy_string(raw_proxy)
        return proxy_mod.ProxyTestResult(
            ok=True,
            outbound_ip="203.0.113.55",
            latency_ms=142,
            meta_reachable=True,
            meta_latency_ms=188,
            proxy_masked=parsed.masked_display,
            message=f"Kết nối Proxy thành công! IP đầu ra: 203.0.113.55 (142 ms).",
        )

    monkeypatch.setattr(autopost_svc, "test_outbound_proxy", _fake_test_outbound_proxy)

    try:
        proxy_mod.reset_meta_proxy_runtime()

        # 1. Enabling proxy without configuring a proxy string must return 400
        r_bad = client.put("/api/v1/autopost/settings", json={"proxy_enabled": True})
        assert r_bad.status_code == 400

        # 2. Save valid host:port:user:pass and enable proxy -> password NEVER returned in response
        r_save = client.put(
            "/api/v1/autopost/settings",
            json={
                "proxy_enabled": True,
                "proxy_raw": "proxy.demo.net:15951:demo_user:VerySecret99",
            },
        )
        assert r_save.status_code == 200, r_save.text
        assert "VerySecret99" not in r_save.text
        body = r_save.json()
        assert body["proxy_enabled"] is True
        assert body["proxy_configured"] is True
        assert body["proxy_host"] == "proxy.demo.net"
        assert body["proxy_port"] == 15951
        assert body["proxy_username"] == "demo_user"
        assert "proxy.demo.net:15951" in (body["proxy_masked"] or "")

        # Verify runtime proxy was updated immediately
        kw, _gen, _lbl = proxy_mod.build_meta_httpx_kwargs()
        assert kw["proxy"] == "http://demo_user:VerySecret99@proxy.demo.net:15951"
        assert kw["trust_env"] is False

        # 3. Test saved proxy (omitting proxy_raw) -> uses DB stored proxy cleanly
        r_test_saved = client.post("/api/v1/autopost/proxy/test", json={})
        assert r_test_saved.status_code == 200, r_test_saved.text
        t_data = r_test_saved.json()
        assert t_data["ok"] is True
        assert t_data["outbound_ip"] == "203.0.113.55"
        assert t_data["meta_reachable"] is True
        assert "VerySecret99" not in r_test_saved.text
        assert tested_inputs[-1] == "proxy.demo.net:15951:demo_user:VerySecret99"

        # 4. Test an unsaved candidate proxy before saving
        r_test_cand = client.post(
            "/api/v1/autopost/proxy/test",
            json={"proxy_raw": "cand.demo.net:9090:u2:p2"},
        )
        assert r_test_cand.status_code == 200
        assert tested_inputs[-1] == "cand.demo.net:9090:u2:p2"

        # 5. Clear proxy -> disables proxy and clears runtime cache
        r_clear = client.put("/api/v1/autopost/settings", json={"clear_proxy": True})
        assert r_clear.status_code == 200
        c_body = r_clear.json()
        assert c_body["proxy_enabled"] is False
        assert c_body["proxy_configured"] is False
        assert c_body["proxy_masked"] is None
        kw_after, _, _ = proxy_mod.build_meta_httpx_kwargs()
        assert kw_after == {}
    finally:
        proxy_mod.reset_meta_proxy_runtime()
        app.dependency_overrides.clear()


def test_reels_publisher_sends_is_ai_generated_flag_on_finish(tmp_path: Path) -> None:
    import asyncio
    from urllib.parse import parse_qs
    import httpx
    from app.modules.autopost.publisher import MetaReelsPublisher

    default_pub = get_reels_publisher()
    assert default_pub.graph_version == "v27.0"

    video = tmp_path / "ai_reel.mp4"
    video.write_bytes(b"\x00\x00\x00\x18ftypmp42aireel")

    finish_bodies: list[dict[str, list[str]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.endswith("/1384650821408369/video_reels"):
            body_str = request.content.decode("utf-8", errors="ignore")
            parsed = parse_qs(body_str)
            if parsed.get("upload_phase") == ["start"]:
                return httpx.Response(
                    200,
                    json={
                        "video_id": "999888777",
                        "upload_url": "https://rupload.facebook.com/video-upload/v27.0/999888777",
                    },
                )
            finish_bodies.append(parsed)
            return httpx.Response(200, json={"success": True, "post_id": "122096280741570547"})
        if "rupload.facebook.com" in url:
            return httpx.Response(200, json={"success": True})
        return httpx.Response(404, json={"error": {"message": f"Unexpected URL {url}", "code": 404}})

    async def run() -> None:
        pub = MetaReelsPublisher()
        assert pub.graph_version == "v27.0"
        pub._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        try:
            await pub.publish_reel(
                "ptok",
                "1384650821408369",
                video,
                "AI tagged reel",
                is_ai_generated=True,
            )
            await pub.publish_reel(
                "ptok",
                "1384650821408369",
                video,
                "Non-AI reel",
                is_ai_generated=False,
            )
        finally:
            await pub.aclose()

    asyncio.run(run())
    assert len(finish_bodies) == 2
    assert finish_bodies[0].get("is_ai_generated") == ["true"]
    assert "is_ai_generated" not in finish_bodies[1]


def test_autopost_is_ai_generated_default_and_override(tmp_path: Path) -> None:
    class AiAwareFakeReelsPublisher(FakeReelsPublisher):
        async def publish_reel(
            self,
            page_access_token: str,
            fb_page_id: str,
            video_path: Path,
            description: str,
            *,
            is_ai_generated: bool = False,
        ) -> PublishedReelResult:
            res = await super().publish_reel(
                page_access_token, fb_page_id, video_path, description
            )
            self.published_calls[-1]["is_ai_generated"] = is_ai_generated
            return res

    client, _TestingSession, _ = _build_client(tmp_path)
    ai_pub = AiAwareFakeReelsPublisher()
    app.dependency_overrides[get_reels_publisher] = lambda: ai_pub

    try:
        # 1. Default settings should have default_is_ai_generated=True
        s_get = client.get("/api/v1/autopost/settings")
        assert s_get.status_code == 200
        assert s_get.json()["default_is_ai_generated"] is True

        tg_id, _tok_id, p1_id, p2_id, c1_id, c2_id = _seed_token_pages_and_content(client, tmp_path)

        # 2. Campaign without explicit is_ai_generated inherits settings default (True)
        r_camp1 = client.post(
            "/api/v1/autopost/campaigns?inline=true",
            json={
                "token_group_id": tg_id,
                "pairs": [{"page_id": p1_id, "content_item_id": c1_id}],
                "cooldown_hours": 0.0,
                "comment_enabled": False,
            },
        )
        assert r_camp1.status_code == 201, r_camp1.text
        assert r_camp1.json()["is_ai_generated"] is True
        assert ai_pub.published_calls[-1]["is_ai_generated"] is True

        # 3. Campaign with explicit is_ai_generated=False overrides default
        r_camp2 = client.post(
            "/api/v1/autopost/campaigns?inline=true",
            json={
                "token_group_id": tg_id,
                "pairs": [{"page_id": p2_id, "content_item_id": c2_id}],
                "cooldown_hours": 0.0,
                "comment_enabled": False,
                "is_ai_generated": False,
            },
        )
        assert r_camp2.status_code == 201, r_camp2.text
        assert r_camp2.json()["is_ai_generated"] is False
        assert ai_pub.published_calls[-1]["is_ai_generated"] is False

        # 4. Updating settings default_is_ai_generated=False propagates to new campaigns
        s_put = client.put(
            "/api/v1/autopost/settings",
            json={"default_is_ai_generated": False},
        )
        assert s_put.status_code == 200
        assert s_put.json()["default_is_ai_generated"] is False

        v3 = tmp_path / "video_3.mp4"
        v3.write_bytes(b"\x00\x00\x00\x18ftypmp42video3")
        c3 = client.post(
            "/api/v1/content",
            json={
                "title": "Truyện 3",
                "video_path": str(v3),
                "caption": "Caption 3",
                "status": "ready",
            },
        )
        assert c3.status_code == 201
        r_camp3 = client.post(
            "/api/v1/autopost/campaigns?inline=true",
            json={
                "token_group_id": tg_id,
                "pairs": [{"page_id": p1_id, "content_item_id": c3.json()["id"]}],
                "cooldown_hours": 0.0,
                "comment_enabled": False,
            },
        )
        assert r_camp3.status_code == 201, r_camp3.text
        assert r_camp3.json()["is_ai_generated"] is False
        assert ai_pub.published_calls[-1]["is_ai_generated"] is False
    finally:
        app.dependency_overrides.clear()


def test_autopost_locks_pages_and_queues_content_until_error_or_cancel(tmp_path: Path):
    client, _TestingSession, fake_pub = _build_client(tmp_path)
    try:
        tg_id, _tok_id, p1_id, p2_id, c1_id, c2_id = _seed_token_pages_and_content(client, tmp_path)
        future_iso = (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat()

        # 1. Create a scheduled campaign holding (p1, c1)
        r_sched = client.post(
            "/api/v1/autopost/campaigns",
            json={
                "name": "Chiến dịch giữ chỗ #1",
                "token_group_id": tg_id,
                "pairs": [{"page_id": p1_id, "content_item_id": c1_id}],
                "scheduled_at": future_iso,
            },
        )
        assert r_sched.status_code == 201, r_sched.text
        camp1 = r_sched.json()
        assert camp1["status"] == "scheduled"

        # 2. Target Page p1 must be locked (in_active_campaign=True, eligible_for_post=False)
        targets = client.get(f"/api/v1/autopost/targets?token_group_id={tg_id}").json()
        p1_info = next(p for p in targets["pages"] if p["id"] == p1_id)
        p2_info = next(p for p in targets["pages"] if p["id"] == p2_id)
        assert p1_info["in_active_campaign"] is True
        assert p1_info["eligible_for_post"] is False
        assert p1_info["active_campaign_id"] == camp1["id"]
        assert p1_info["active_campaign_name"] == "Chiến dịch giữ chỗ #1"
        assert p2_info["in_active_campaign"] is False
        assert p2_info["eligible_for_post"] is True

        # 3. Content c1 must be in 'queued' status with active_campaign metadata
        c_list = client.get("/api/v1/content?status=ready,queued&unassigned_only=true").json()
        assert c_list["summary"]["queued_count"] == 1
        assert c_list["summary"]["ready_count"] == 1
        c1_info = next(c for c in c_list["items"] if c["id"] == c1_id)
        assert c1_info["status"] == "queued"
        assert c1_info["active_campaign_id"] == camp1["id"]
        assert c1_info["active_campaign_name"] == "Chiến dịch giữ chỗ #1"

        # 4. Preview blocks p1 and only pairs p2 with ready content c2
        prev = client.post(
            "/api/v1/autopost/campaigns/preview",
            json={"token_group_id": tg_id, "page_ids": [p1_id, p2_id]},
        )
        assert prev.status_code == 200
        prev_data = prev.json()
        assert prev_data["ready_count"] == 1
        assert prev_data["blocked_count"] == 1
        p2_row = next(r for r in prev_data["rows"] if r["page_id"] == p2_id)
        assert p2_row["ready"] is True
        assert p2_row["content_item_id"] == c2_id
        p1_row = next(r for r in prev_data["rows"] if r["page_id"] == p1_id)
        assert p1_row["ready"] is False
        assert "Chiến dịch giữ chỗ #1" in (p1_row["warning"] or "")

        # 5. Creating another campaign with locked Page p1 or queued Content c1 is rejected (409)
        r_dup_page = client.post(
            "/api/v1/autopost/campaigns?inline=true",
            json={
                "token_group_id": tg_id,
                "pairs": [{"page_id": p1_id, "content_item_id": c2_id}],
            },
        )
        assert r_dup_page.status_code == 409

        r_dup_content = client.post(
            "/api/v1/autopost/campaigns?inline=true",
            json={
                "token_group_id": tg_id,
                "pairs": [{"page_id": p2_id, "content_item_id": c1_id}],
            },
        )
        assert r_dup_content.status_code == 409

        # 6. Cancelling camp1 unlocks both p1 and c1 immediately
        r_cancel = client.post(f"/api/v1/autopost/campaigns/{camp1['id']}/cancel")
        assert r_cancel.status_code == 200
        assert r_cancel.json()["status"] == "cancelled"

        targets_after_cancel = client.get(f"/api/v1/autopost/targets?token_group_id={tg_id}").json()
        p1_unlocked = next(p for p in targets_after_cancel["pages"] if p["id"] == p1_id)
        assert p1_unlocked["in_active_campaign"] is False
        assert p1_unlocked["eligible_for_post"] is True
        assert client.get(f"/api/v1/content/{c1_id}").json()["status"] == "ready"

        # 7. Publish failure unlocks p1 and releases c1 back to 'ready'
        fake_pub.next_publish_error = MetaGraphError(
            "Temporary Meta upload error",
            code=1,
            error_type="OAuthException",
            status_code=500,
        )
        r_fail = client.post(
            "/api/v1/autopost/campaigns?inline=true",
            json={
                "token_group_id": tg_id,
                "pairs": [{"page_id": p1_id, "content_item_id": c1_id}],
            },
        )
        assert r_fail.status_code == 201
        camp_fail = r_fail.json()
        assert camp_fail["status"] == "failed"

        targets_after_fail = client.get(f"/api/v1/autopost/targets?token_group_id={tg_id}").json()
        p1_after_fail = next(p for p in targets_after_fail["pages"] if p["id"] == p1_id)
        assert p1_after_fail["in_active_campaign"] is False
        assert p1_after_fail["eligible_for_post"] is True
        assert client.get(f"/api/v1/content/{c1_id}").json()["status"] == "ready"

        # 8. If another campaign claims (p1, c1), retrying camp_fail is blocked with 409
        r_claim = client.post(
            "/api/v1/autopost/campaigns",
            json={
                "name": "Chiến dịch giữ lại",
                "token_group_id": tg_id,
                "pairs": [{"page_id": p1_id, "content_item_id": c1_id}],
                "scheduled_at": future_iso,
            },
        )
        assert r_claim.status_code == 201
        r_retry_conflict = client.post(f"/api/v1/autopost/campaigns/{camp_fail['id']}/retry-failed")
        assert r_retry_conflict.status_code == 409
    finally:
        app.dependency_overrides.clear()


def test_autopost_immediate_comment_mode_and_settings_default(tmp_path: Path):
    client, _TestingSession, fake_pub = _build_client(tmp_path)
    try:
        tg_id, _tok_id, p1_id, p2_id, c1_id, c2_id = _seed_token_pages_and_content(client, tmp_path)

        # 1. Default settings should have default_comment_mode='after_all'
        s_get = client.get("/api/v1/autopost/settings")
        assert s_get.status_code == 200
        assert s_get.json()["default_comment_mode"] == "after_all"

        # 2. Campaign with explicit comment_mode='immediate' comments right after each publish
        fake_pub.event_log.clear()
        r_imm = client.post(
            "/api/v1/autopost/campaigns?inline=true",
            json={
                "token_group_id": tg_id,
                "pairs": [
                    {"page_id": p1_id, "content_item_id": c1_id},
                    {"page_id": p2_id, "content_item_id": c2_id},
                ],
                "cooldown_hours": 0.0,
                "comment_enabled": True,
                "comment_prefix": "FULL STORY",
                "comment_mode": "immediate",
            },
        )
        assert r_imm.status_code == 201, r_imm.text
        camp_imm = r_imm.json()
        assert camp_imm["status"] == "completed"
        assert camp_imm["comment_mode"] == "immediate"
        assert all(it["comment_id"] is not None for it in camp_imm["items"])
        # Interleaved order: publish #1 -> comment #1 -> publish #2 -> comment #2!
        assert fake_pub.event_log == [
            "publish:2001",
            "comment:fb_reel_2001_1",
            "publish:2002",
            "comment:fb_reel_2002_2",
        ]

        # 3. Updating settings default_comment_mode='immediate' propagates to new campaigns
        s_put = client.put(
            "/api/v1/autopost/settings",
            json={"default_comment_mode": "immediate"},
        )
        assert s_put.status_code == 200
        assert s_put.json()["default_comment_mode"] == "immediate"

        v3 = tmp_path / "video_imm_3.mp4"
        v4 = tmp_path / "video_imm_4.mp4"
        v3.write_bytes(b"\x00\x00\x00\x18ftypmp42v3")
        v4.write_bytes(b"\x00\x00\x00\x18ftypmp42v4")
        c3 = client.post(
            "/api/v1/content",
            json={
                "title": "Truyện Imm 3",
                "video_path": str(v3),
                "caption": "Cap 3",
                "first_chapter_url": "https://example.com/imm3",
                "status": "ready",
            },
        ).json()["id"]
        c4 = client.post(
            "/api/v1/content",
            json={
                "title": "Truyện Imm 4",
                "video_path": str(v4),
                "caption": "Cap 4",
                "first_chapter_url": "https://example.com/imm4",
                "status": "ready",
            },
        ).json()["id"]

        fake_pub.event_log.clear()
        r_inherit = client.post(
            "/api/v1/autopost/campaigns?inline=true",
            json={
                "token_group_id": tg_id,
                "pairs": [
                    {"page_id": p1_id, "content_item_id": c3},
                    {"page_id": p2_id, "content_item_id": c4},
                ],
                "cooldown_hours": 0.0,
                "comment_enabled": True,
            },
        )
        assert r_inherit.status_code == 201, r_inherit.text
        assert r_inherit.json()["comment_mode"] == "immediate"
        assert fake_pub.event_log == [
            "publish:2001",
            "comment:fb_reel_2001_3",
            "publish:2002",
            "comment:fb_reel_2002_4",
        ]
    finally:
        app.dependency_overrides.clear()

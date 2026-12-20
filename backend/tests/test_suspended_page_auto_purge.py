import sys
from pathlib import Path
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.database import Base, get_db
from app.core.meta_rate_guard import (
    is_page_impersonation_denied_error,
    is_page_suspended_or_inaccessible_error,
    is_sync_abort_error,
)
from app.core.security import encrypt_secret
from app.main import app
from app.modules.analytics.graph_analytics import RemotePageStats, get_analytics_client
from app.modules.analytics.models import FbPageState
from app.modules.autopost.publisher import (
    PublishedReelResult,
    classify_publish_error,
    get_reels_publisher,
    should_halt_campaign,
)
from app.modules.content.models import ContentItem
from app.modules.facebook.graph_client import MetaGraphError
from app.modules.facebook.models import (
    FbPage,
    FbToken,
    FbTokenErrorLog,
    FbTokenPage,
    FbTokenPageExclusion,
)


def test_error_classification_separates_suspended_page_and_impersonation_from_dead_token() -> None:
    suspended = MetaGraphError(
        "This Page access token belongs to a Page that is not accessible.",
        code=190,
        error_type="OAuthException",
    )
    assert is_page_suspended_or_inaccessible_error(suspended) is True
    assert is_sync_abort_error(suspended) is False
    assert should_halt_campaign(suspended) is False
    assert classify_publish_error(suspended) == "page_suspended"

    impersonation = MetaGraphError(
        "The user must be an administrator, editor, or moderator of the page in order to impersonate it.",
        code=190,
        subcode=492,
        error_type="OAuthException",
    )
    assert is_page_impersonation_denied_error(impersonation) is True
    assert is_sync_abort_error(impersonation) is False
    assert should_halt_campaign(impersonation) is False
    assert classify_publish_error(impersonation) == "page_access_lost"

    real_dead_token = MetaGraphError(
        "Error validating access token: Session has expired.",
        code=190,
        subcode=463,
        error_type="OAuthException",
    )
    assert is_page_suspended_or_inaccessible_error(real_dead_token) is False
    assert is_page_impersonation_denied_error(real_dead_token) is False
    assert is_sync_abort_error(real_dead_token) is True
    assert should_halt_campaign(real_dead_token) is True
    assert classify_publish_error(real_dead_token) == "token_error"


class FakeSuspendedPagePublisher:
    def __init__(self, outcomes: dict[tuple[str | None, str], Exception | str]) -> None:
        self.outcomes = outcomes
        self.calls: list[tuple[str, str]] = []

    async def publish_reel(
        self,
        page_access_token: str,
        fb_page_id: str,
        video_path: Path,
        description: str,
        **kwargs,
    ) -> PublishedReelResult:
        self.calls.append((page_access_token, fb_page_id))
        outcome = self.outcomes.get((page_access_token, fb_page_id))
        if outcome is None:
            outcome = self.outcomes.get((None, fb_page_id), "ok")
        if isinstance(outcome, Exception):
            raise outcome
        return PublishedReelResult(
            fb_reel_id=f"reel_{fb_page_id}_{len(self.calls)}",
            permalink_url=f"https://www.facebook.com/reel/reel_{fb_page_id}",
            fb_post_id=f"{fb_page_id}_post_1",
        )

    async def post_first_comment(self, *args, **kwargs) -> str:
        return "cmt_ok"

    async def aclose(self) -> None:
        return None


class FakeAnalyticsWithSuspendedPage:
    def __init__(self, suspended_fb_ids: set[str]) -> None:
        self.suspended_fb_ids = suspended_fb_ids
        self.calls: list[str] = []

    async def fetch_page_bundle_combined(
        self,
        page_access_token: str,
        fb_page_id: str,
        *,
        limit: int = 30,
        sync_mode: str = "fast",
        include_avatar: bool = False,
    ):
        self.calls.append(fb_page_id)
        if fb_page_id in self.suspended_fb_ids:
            raise MetaGraphError(
                "This Page access token belongs to a Page that is not accessible.",
                code=190,
                error_type="OAuthException",
            )
        return (
            RemotePageStats(
                fb_page_id=fb_page_id,
                name=f"Healthy {fb_page_id}",
                category="Media",
                followers_count=5000,
                fan_count=4800,
            ),
            [],
        )

    async def aclose(self) -> None:
        return None


def _build_env(tmp_path: Path, publisher=None, analytics_client=None):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def _override_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_db
    if publisher is not None:
        app.dependency_overrides[get_reels_publisher] = lambda: publisher
    if analytics_client is not None:
        app.dependency_overrides[get_analytics_client] = lambda: analytics_client
    client = TestClient(app)

    v1 = tmp_path / "vid1.mp4"
    v2 = tmp_path / "vid2.mp4"
    v1.write_bytes(b"\x00\x00\x00\x20ftypisom" + b"1" * 512)
    v2.write_bytes(b"\x00\x00\x00\x20ftypisom" + b"2" * 512)

    db = TestingSession()
    try:
        t1 = FbToken(
            name="Token 1",
            token_hash="h_t1",
            encrypted_token=encrypt_secret("su_1"),
            masked_token="su_1...1111",
            is_locked=False,
        )
        t2 = FbToken(
            name="Token 2",
            token_hash="h_t2",
            encrypted_token=encrypt_secret("su_2"),
            masked_token="su_2...2222",
            is_locked=False,
        )
        p_dead = FbPage(fb_page_id="fb_dead_1", name="Dramatic Suspended 01")
        p_alive = FbPage(fb_page_id="fb_alive_2", name="Dramatic Healthy 02")
        db.add_all([t1, t2, p_dead, p_alive])
        db.flush()

        db.add_all(
            [
                FbTokenPage(
                    token_id=t1.id,
                    page_id=p_dead.id,
                    encrypted_page_access_token=encrypt_secret("ptok_t1_dead"),
                    priority=1,
                    is_enabled=True,
                ),
                FbTokenPage(
                    token_id=t2.id,
                    page_id=p_dead.id,
                    encrypted_page_access_token=encrypt_secret("ptok_t2_dead"),
                    priority=2,
                    is_enabled=True,
                ),
                FbTokenPage(
                    token_id=t1.id,
                    page_id=p_alive.id,
                    encrypted_page_access_token=encrypt_secret("ptok_t1_alive"),
                    priority=1,
                    is_enabled=True,
                ),
                FbTokenPage(
                    token_id=t2.id,
                    page_id=p_alive.id,
                    encrypted_page_access_token=encrypt_secret("ptok_t2_alive"),
                    priority=2,
                    is_enabled=True,
                ),
            ]
        )
        c1 = ContentItem(title="Vid 1", video_path=str(v1), caption="Cap 1", first_chapter_url="", status="ready")
        c2 = ContentItem(title="Vid 2", video_path=str(v2), caption="Cap 2", first_chapter_url="", status="ready")
        db.add_all([c1, c2])
        db.commit()
        ids = {
            "t1_id": t1.id,
            "t2_id": t2.id,
            "p_dead_id": p_dead.id,
            "p_alive_id": p_alive.id,
            "c1_id": c1.id,
            "c2_id": c2.id,
        }
    finally:
        db.close()

    return client, TestingSession, ids, engine


def test_autopost_purges_suspended_page_keeps_all_tokens_alive_and_continues_to_next_page(
    tmp_path: Path,
) -> None:
    pub = FakeSuspendedPagePublisher(
        {
            (None, "fb_dead_1"): MetaGraphError(
                "This Page access token belongs to a Page that is not accessible.",
                code=190,
                error_type="OAuthException",
            ),
            (None, "fb_alive_2"): "ok",
        }
    )
    client, SessionFactory, ids, engine = _build_env(tmp_path, publisher=pub)
    try:
        # Disable auto avatar so we test Reels publish directly
        client.put("/api/v1/autopost/settings", json={"auto_set_avatar_on_first_post": False})

        resp = client.post(
            "/api/v1/autopost/campaigns?inline=true",
            json={
                "pairs": [
                    {"page_id": ids["p_dead_id"], "content_item_id": ids["c1_id"]},
                    {"page_id": ids["p_alive_id"], "content_item_id": ids["c2_id"]},
                ],
                "comment_enabled": False,
                "delay_min_seconds": 0,
                "delay_max_seconds": 0,
            },
        )
        assert resp.status_code == 201, resp.text
        camp = resp.json()
        # Dead page was purged; healthy page succeeded!
        assert camp["succeeded_items"] == 1
        assert camp["status"] == "completed"
        # Crucially: did NOT waste backup token #2 on fb_dead_1!
        assert len([c for c in pub.calls if c[1] == "fb_dead_1"]) == 1
        assert len([c for c in pub.calls if c[1] == "fb_alive_2"]) == 1

        db = SessionFactory()
        try:
            # Dead page deleted from fb_pages, healthy page still exists
            assert db.get(FbPage, ids["p_dead_id"]) is None
            assert db.get(FbPage, ids["p_alive_id"]) is not None

            # Both tokens remained UNLOCKED!
            assert db.get(FbToken, ids["t1_id"]).is_locked is False
            assert db.get(FbToken, ids["t2_id"]).is_locked is False

            # Exclusions added for BOTH tokens so re-syncing never pulls dead page back
            excls = (
                db.execute(
                    select(FbTokenPageExclusion).where(
                        FbTokenPageExclusion.fb_page_id == "fb_dead_1"
                    )
                )
                .scalars()
                .all()
            )
            assert {e.token_id for e in excls} == {ids["t1_id"], ids["t2_id"]}

            # Video 1 was released back to 'ready' (not stuck in 'queued')!
            assert db.get(ContentItem, ids["c1_id"]).status == "ready"
        finally:
            db.close()

        # Verify persistent error log API captured the event!
        logs_resp = client.get("/api/v1/facebook/error-logs")
        assert logs_resp.status_code == 200, logs_resp.text
        logs_data = logs_resp.json()
        assert logs_data["purged_pages_count"] == 1
        assert logs_data["token_locked_count"] == 0
        assert logs_data["items"][0]["event_type"] == "page_suspended_purged"
        assert logs_data["items"][0]["fb_page_id"] == "fb_dead_1"
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_autopost_when_auto_delete_disabled_locks_only_page_and_keeps_tokens_alive(
    tmp_path: Path,
) -> None:
    pub = FakeSuspendedPagePublisher(
        {
            (None, "fb_dead_1"): MetaGraphError(
                "This Page access token belongs to a Page that is not accessible.",
                code=190,
                error_type="OAuthException",
            ),
            (None, "fb_alive_2"): "ok",
        }
    )
    client, SessionFactory, ids, engine = _build_env(tmp_path, publisher=pub)
    try:
        client.put(
            "/api/v1/autopost/settings",
            json={"auto_set_avatar_on_first_post": False, "auto_delete_suspended_pages": False},
        )
        resp = client.post(
            "/api/v1/autopost/campaigns?inline=true",
            json={
                "pairs": [
                    {"page_id": ids["p_dead_id"], "content_item_id": ids["c1_id"]},
                    {"page_id": ids["p_alive_id"], "content_item_id": ids["c2_id"]},
                ],
                "comment_enabled": False,
                "delay_min_seconds": 0,
                "delay_max_seconds": 0,
            },
        )
        assert resp.status_code == 201, resp.text
        assert resp.json()["succeeded_items"] == 1
        assert resp.json()["failed_items"] == 1

        db = SessionFactory()
        try:
            # Dead page NOT deleted, only locked at page level
            assert db.get(FbPage, ids["p_dead_id"]) is not None
            st = db.execute(
                select(FbPageState).where(FbPageState.page_id == ids["p_dead_id"])
            ).scalar_one()
            assert st.lock_type == "post_error"
            # Both tokens still unlocked!
            assert db.get(FbToken, ids["t1_id"]).is_locked is False
            assert db.get(FbToken, ids["t2_id"]).is_locked is False
        finally:
            db.close()
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_autopost_impersonation_denied_fails_over_without_locking_token(tmp_path: Path) -> None:
    # Token 1 lost permission on fb_dead_1, but Token 2 still works!
    pub = FakeSuspendedPagePublisher(
        {
            ("ptok_t1_dead", "fb_dead_1"): MetaGraphError(
                "The user must be an administrator, editor, or moderator of the page in order to impersonate it.",
                code=190,
                subcode=492,
                error_type="OAuthException",
            ),
            ("ptok_t2_dead", "fb_dead_1"): "ok",
        }
    )
    client, SessionFactory, ids, engine = _build_env(tmp_path, publisher=pub)
    try:
        client.put(
            "/api/v1/autopost/settings",
            json={"auto_set_avatar_on_first_post": False, "token_distribution_mode": "priority_failover"},
        )
        resp = client.post(
            "/api/v1/autopost/campaigns?inline=true",
            json={
                "pairs": [{"page_id": ids["p_dead_id"], "content_item_id": ids["c1_id"]}],
                "comment_enabled": False,
                "delay_min_seconds": 0,
                "delay_max_seconds": 0,
            },
        )
        assert resp.status_code == 201, resp.text
        assert resp.json()["status"] == "completed"
        assert resp.json()["succeeded_items"] == 1

        db = SessionFactory()
        try:
            # Page still exists (Token 2 succeeded!), Token 1 NOT locked, only link (t1, p_dead) detached!
            assert db.get(FbPage, ids["p_dead_id"]) is not None
            assert db.get(FbToken, ids["t1_id"]).is_locked is False
            assert db.get(FbToken, ids["t2_id"]).is_locked is False
            remaining_links = (
                db.execute(select(FbTokenPage).where(FbTokenPage.page_id == ids["p_dead_id"]))
                .scalars()
                .all()
            )
            assert [l.token_id for l in remaining_links] == [ids["t2_id"]]
        finally:
            db.close()
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_analytics_sync_purges_suspended_page_and_continues_syncing_healthy_pages(
    tmp_path: Path,
) -> None:
    fake_analytics = FakeAnalyticsWithSuspendedPage(suspended_fb_ids={"fb_dead_1"})
    client, SessionFactory, ids, engine = _build_env(tmp_path, analytics_client=fake_analytics)
    try:
        resp = client.post("/api/v1/analytics/sync?inline=true", json={})
        assert resp.status_code == 202, resp.text
        job = resp.json()
        assert job["status"] == "completed"
        assert job["succeeded_pages"] == 1
        assert job["failed_pages"] == 0
        # Healthy page was synced (NOT globally aborted!)
        assert "fb_alive_2" in fake_analytics.calls

        db = SessionFactory()
        try:
            assert db.get(FbPage, ids["p_dead_id"]) is None
            assert db.get(FbPage, ids["p_alive_id"]) is not None
            logs = db.execute(select(FbTokenErrorLog)).scalars().all()
            assert len(logs) == 1
            assert logs[0].source == "analytics_sync"
            assert logs[0].event_type == "page_suspended_purged"
        finally:
            db.close()
    finally:
        app.dependency_overrides.clear()
        engine.dispose()

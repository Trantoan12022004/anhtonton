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
from app.core.security import encrypt_secret
from app.main import app
from app.modules.analytics.models import FbPageState, FbReel
from app.modules.autopost.models import AutoPostCampaign, AutoPostItem
from app.modules.facebook.graph_client import MetaGraphError, get_graph_client
from app.modules.facebook.models import FbPage, FbToken, FbTokenPage


class FakeDeleteGraphClient:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []
        # Map (token, object_id) or (None, object_id) -> MetaGraphError | bool
        self.outcomes: dict[tuple[str | None, str], MetaGraphError | bool] = {}

    async def delete_post(self, page_access_token: str, post_id: str) -> bool:
        self.calls.append((page_access_token, post_id))
        outcome = self.outcomes.get((page_access_token, post_id))
        if outcome is None:
            outcome = self.outcomes.get((None, post_id), True)
        if isinstance(outcome, Exception):
            raise outcome
        return bool(outcome)


def _make_test_env():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    fake_graph = FakeDeleteGraphClient()

    def _override_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_graph_client] = lambda: fake_graph
    client = TestClient(app)
    return client, TestingSession, fake_graph, engine


def _seed_page_with_tokens_and_reels(SessionFactory):
    db = SessionFactory()
    try:
        tok_primary = FbToken(
            name="Primary Token",
            token_hash="hash_su_tok_1",
            encrypted_token=encrypt_secret("su_tok_1"),
            masked_token="su_t...ok_1",
            fb_user_id="su_1",
            fb_user_name="SU Primary",
            is_locked=False,
        )
        tok_backup = FbToken(
            name="Backup Token",
            token_hash="hash_su_tok_2",
            encrypted_token=encrypt_secret("su_tok_2"),
            masked_token="su_t...ok_2",
            fb_user_id="su_2",
            fb_user_name="SU Backup",
            is_locked=False,
        )
        page = FbPage(
            fb_page_id="page_1001",
            name="Fanpage Drama 01",
            followers_count=1000,
            fan_count=900,
        )
        db.add_all([tok_primary, tok_backup, page])
        db.flush()

        db.add_all(
            [
                FbTokenPage(
                    token_id=tok_primary.id,
                    page_id=page.id,
                    encrypted_page_access_token=encrypt_secret("ptok_primary"),
                    priority=1,
                    is_enabled=True,
                ),
                FbTokenPage(
                    token_id=tok_backup.id,
                    page_id=page.id,
                    encrypted_page_access_token=encrypt_secret("ptok_backup"),
                    priority=2,
                    is_enabled=True,
                ),
            ]
        )

        r1 = FbReel(
            page_id=page.id,
            fb_reel_id="fb_reel_101",
            description="Reel Tập 1",
            permalink_url="https://www.facebook.com/reel/fb_reel_101",
            views=5000,
            likes=200,
            comments=30,
            shares=20,
            views_delta_24h=400,
            is_viral=True,
            published_at=datetime.now(timezone.utc),
        )
        r2 = FbReel(
            page_id=page.id,
            fb_reel_id="fb_reel_102",
            description="Reel Tập 2",
            permalink_url="https://www.facebook.com/reel/fb_reel_102",
            views=1200,
            likes=50,
            comments=10,
            shares=5,
            views_delta_24h=50,
            is_viral=False,
            published_at=datetime.now(timezone.utc),
        )
        r3 = FbReel(
            page_id=page.id,
            fb_reel_id="fb_reel_103",
            description="Reel Tập 3",
            permalink_url="https://www.facebook.com/reel/fb_reel_103",
            views=800,
            likes=25,
            comments=5,
            shares=2,
            views_delta_24h=20,
            is_viral=False,
            published_at=datetime.now(timezone.utc),
        )
        db.add_all([r1, r2, r3])
        db.flush()

        state = FbPageState(
            page_id=page.id,
            reels_count=3,
            total_reel_views=7000,
            total_reel_engagements=347,
            views_delta_24h=470,
            viral_reels_count=1,
        )
        db.add(state)

        camp = AutoPostCampaign(
            name="Campaign Delete Test",
            mode="normal",
            status="completed",
            total_items=3,
            succeeded_items=2,
            failed_items=1,
        )
        db.add(camp)
        db.flush()

        it1 = AutoPostItem(
            campaign_id=camp.id,
            page_id=page.id,
            token_id=tok_primary.id,
            video_path="C:/tmp/reel_101.mp4",
            caption_used="Caption Reel 1",
            status="published",
            fb_reel_id="fb_reel_101",
            fb_post_id="page_1001_post_101",
            permalink_url="https://www.facebook.com/reel/fb_reel_101",
        )
        it2 = AutoPostItem(
            campaign_id=camp.id,
            page_id=page.id,
            token_id=tok_primary.id,
            video_path="C:/tmp/reel_102.mp4",
            caption_used="Caption Reel 2",
            status="published",
            fb_reel_id="fb_reel_102",
            fb_post_id="page_1001_post_102",
            permalink_url="https://www.facebook.com/reel/fb_reel_102",
        )
        it_failed = AutoPostItem(
            campaign_id=camp.id,
            page_id=page.id,
            token_id=tok_primary.id,
            video_path="C:/tmp/reel_failed.mp4",
            caption_used="Caption Failed",
            status="failed",
            error_message="Network error",
        )
        db.add_all([it1, it2, it_failed])
        db.commit()

        return {
            "page_id": page.id,
            "reel_ids": [r1.id, r2.id, r3.id],
            "item_ids": [it1.id, it2.id, it_failed.id],
        }
    finally:
        db.close()


def test_analytics_bulk_delete_reels_updates_kpis_and_autopost_items():
    client, SessionFactory, fake_graph, engine = _make_test_env()
    try:
        seeded = _seed_page_with_tokens_and_reels(SessionFactory)
        r1_id, r2_id, r3_id = seeded["reel_ids"]

        resp = client.post(
            "/api/v1/analytics/reels/bulk-delete?inline=true",
            json={"reel_ids": [r1_id, r2_id]},
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["total_requested"] == 2
        assert data["deleted_count"] == 2
        assert data["failed_count"] == 0
        assert data["skipped_count"] == 0
        assert data["aborted_by_rate_limit"] is False
        assert fake_graph.calls == [
            ("ptok_primary", "fb_reel_101"),
            ("ptok_primary", "fb_reel_102"),
        ]

        db = SessionFactory()
        try:
            remaining = db.execute(select(FbReel)).scalars().all()
            assert [r.id for r in remaining] == [r3_id]

            state = db.execute(
                select(FbPageState).where(FbPageState.page_id == seeded["page_id"])
            ).scalar_one()
            assert state.reels_count == 1
            assert state.total_reel_views == 800
            assert state.total_reel_engagements == 32
            assert state.views_delta_24h == 20

            it1 = db.get(AutoPostItem, seeded["item_ids"][0])
            it2 = db.get(AutoPostItem, seeded["item_ids"][1])
            assert it1 is not None and it1.status == "deleted"
            assert it2 is not None and it2.status == "deleted"
        finally:
            db.close()
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_analytics_delete_failover_to_backup_token_and_missing_local_cleanup():
    client, SessionFactory, fake_graph, engine = _make_test_env()
    try:
        seeded = _seed_page_with_tokens_and_reels(SessionFactory)
        r1_id, r2_id, _r3_id = seeded["reel_ids"]

        # Primary fails with #200 on r1, Backup succeeds!
        fake_graph.outcomes[("ptok_primary", "fb_reel_101")] = MetaGraphError(
            "Permissions error", code=200
        )
        fake_graph.outcomes[("ptok_primary", "page_1001_post_101")] = MetaGraphError(
            "Permissions error", code=200
        )
        fake_graph.outcomes[("ptok_backup", "fb_reel_101")] = True

        # r2 does not exist on FB anymore (#100 subcode 33)
        fake_graph.outcomes[(None, "fb_reel_102")] = MetaGraphError(
            "Object with ID 'fb_reel_102' does not exist", code=100, subcode=33
        )
        fake_graph.outcomes[(None, "page_1001_post_102")] = MetaGraphError(
            "Object with ID 'page_1001_post_102' does not exist", code=100, subcode=33
        )

        # First call with remove_local_if_missing_on_fb=False -> r1 deleted via Backup, r2 fails with not_found_on_fb=True
        resp1 = client.post(
            "/api/v1/analytics/reels/bulk-delete?inline=true",
            json={"reel_ids": [r1_id, r2_id], "remove_local_if_missing_on_fb": False},
        )
        assert resp1.status_code == 200, resp1.text
        d1 = resp1.json()
        assert d1["deleted_count"] == 1
        assert d1["failed_count"] == 1
        assert d1["results"][0]["status"] == "deleted"
        assert d1["results"][0]["token_used"] == "Backup Token"
        assert d1["results"][1]["status"] == "failed"
        assert d1["results"][1]["not_found_on_fb"] is True

        # Second call for r2 with remove_local_if_missing_on_fb=True -> cleans local DB
        resp2 = client.post(
            "/api/v1/analytics/reels/bulk-delete?inline=true",
            json={"reel_ids": [r2_id], "remove_local_if_missing_on_fb": True},
        )
        assert resp2.status_code == 200, resp2.text
        d2 = resp2.json()
        assert d2["deleted_count"] == 1
        assert d2["results"][0]["removed_on_fb"] is False
        assert d2["results"][0]["removed_locally"] is True
        assert d2["results"][0]["not_found_on_fb"] is True
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_analytics_bulk_delete_circuit_breaker_aborts_on_rate_limit():
    client, SessionFactory, fake_graph, engine = _make_test_env()
    try:
        seeded = _seed_page_with_tokens_and_reels(SessionFactory)
        r1_id, r2_id, r3_id = seeded["reel_ids"]

        fake_graph.outcomes[(None, "fb_reel_102")] = MetaGraphError(
            "It looks like you were misusing this feature by going too fast.", code=368
        )

        resp = client.post(
            "/api/v1/analytics/reels/bulk-delete?inline=true",
            json={"reel_ids": [r1_id, r2_id, r3_id]},
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["aborted_by_rate_limit"] is True
        assert data["deleted_count"] == 1
        assert data["failed_count"] == 1
        assert data["skipped_count"] == 1
        assert [r["status"] for r in data["results"]] == ["deleted", "failed", "skipped"]
        # Ensure r3 was never called on Meta API after circuit breaker tripped
        assert all(oid != "fb_reel_103" for _tok, oid in fake_graph.calls)
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_autopost_bulk_delete_items_with_post_id_fallback_and_skip_non_published():
    client, SessionFactory, fake_graph, engine = _make_test_env()
    try:
        seeded = _seed_page_with_tokens_and_reels(SessionFactory)
        it1_id, it2_id, it_failed_id = seeded["item_ids"]

        # For it1, fb_reel_101 returns #100 -> falls back to fb_post_id page_1001_post_101 and succeeds!
        fake_graph.outcomes[("ptok_primary", "fb_reel_101")] = MetaGraphError(
            "Unsupported delete request", code=100, subcode=33
        )
        fake_graph.outcomes[("ptok_primary", "page_1001_post_101")] = True

        resp = client.post(
            "/api/v1/autopost/items/bulk-delete?inline=true",
            json={"item_ids": [it1_id, it2_id, it_failed_id]},
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["total_requested"] == 3
        assert data["deleted_count"] == 2
        assert data["failed_count"] == 0
        assert data["skipped_count"] == 1
        assert data["results"][0]["status"] == "deleted"
        assert data["results"][0]["fb_object_id"] == "page_1001_post_101"
        assert data["results"][1]["status"] == "deleted"
        assert data["results"][2]["status"] == "skipped"

        db = SessionFactory()
        try:
            assert db.get(AutoPostItem, it1_id).status == "deleted"
            assert db.get(AutoPostItem, it2_id).status == "deleted"
            assert db.get(AutoPostItem, it_failed_id).status == "failed"

            # Matching FbReel rows were also removed and page KPIs recalculated
            remaining_reels = db.execute(select(FbReel)).scalars().all()
            assert [r.fb_reel_id for r in remaining_reels] == ["fb_reel_103"]
            state = db.execute(
                select(FbPageState).where(FbPageState.page_id == seeded["page_id"])
            ).scalar_one()
            assert state.reels_count == 1
            assert state.total_reel_views == 800
        finally:
            db.close()

        # Calling again on already-deleted item skips cleanly
        resp_again = client.post(
            "/api/v1/autopost/items/bulk-delete?inline=true",
            json={"item_ids": [it1_id]},
        )
        assert resp_again.status_code == 200
        assert resp_again.json()["skipped_count"] == 1
        assert resp_again.json()["deleted_count"] == 0
    finally:
        app.dependency_overrides.clear()
        engine.dispose()

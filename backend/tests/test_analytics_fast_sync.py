from datetime import datetime, timezone
from pathlib import Path
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.core.database import Base, get_db
from app.core.meta_rate_guard import reset_guard_state
from app.core.security import encrypt_secret
from app.main import app
from app.modules.analytics.graph_analytics import (
    MetaAnalyticsClient,
    RemotePageStats,
    RemoteReelItem,
    get_analytics_client,
)
from app.modules.analytics.models import (
    FbPageSnapshot,
    FbPageState,
    FbReel,
    FbReelSnapshot,
)
from app.modules.facebook.graph_client import MetaGraphError
from app.modules.facebook.models import FbPage, FbToken, FbTokenPage


def _setup_env(tmp_path: Path):
    reset_guard_state()
    db_path = tmp_path / "fast_sync.db"
    engine = create_engine(
        f"sqlite:///{db_path.as_posix()}", connect_args={"check_same_thread": False}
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
    return TestClient(app), TestingSession, engine


def test_fast_sync_uses_combined_call_keeps_essential_metrics_and_skips_snapshots(
    tmp_path: Path,
) -> None:
    combined_calls: list[tuple[str, str, str]] = []

    class FakeCombinedAnalyticsClient:
        async def fetch_page_bundle_combined(
            self,
            page_access_token: str,
            fb_page_id: str,
            *,
            limit: int = 30,
            sync_mode: str = "fast",
            include_avatar: bool = False,
        ) -> tuple[RemotePageStats, list[RemoteReelItem]]:
            combined_calls.append((page_access_token, fb_page_id, sync_mode))
            stats = RemotePageStats(
                fb_page_id=fb_page_id,
                name=f"Page {fb_page_id}",
                category=None if sync_mode == "fast" else "Entertainment",
                avatar_url=None if (sync_mode == "fast" and not include_avatar) else "https://img/av.jpg",
                followers_count=1200,
                fan_count=1100,
            )
            reel = RemoteReelItem(
                fb_reel_id=f"reel_{fb_page_id}_1",
                description="Fast sync reel",
                permalink_url=f"https://www.facebook.com/reel/reel_{fb_page_id}_1",
                thumbnail_url=None if sync_mode == "fast" else "https://img/th.jpg",
                published_at=datetime.now(timezone.utc),
                views=4500,
                plays=4500,
                replays=0 if sync_mode == "fast" else 300,
                avg_watch_time_ms=0 if sync_mode == "fast" else 9500,
                likes=120,
                comments=25,
                shares=14,
                insights_loaded=True,
            )
            return stats, [reel]

        async def aclose(self) -> None:
            return None

    client, TestingSession, engine = _setup_env(tmp_path)
    app.dependency_overrides[get_analytics_client] = lambda: FakeCombinedAnalyticsClient()
    try:
        with TestingSession() as db:
            t1 = FbToken(
                name="T1",
                token_hash="ht1",
                masked_token="EAA...1",
                encrypted_token=encrypt_secret("EAA_1"),
                status="active",
                is_locked=False,
            )
            t2 = FbToken(
                name="T2",
                token_hash="ht2",
                masked_token="EAA...2",
                encrypted_token=encrypt_secret("EAA_2"),
                status="active",
                is_locked=False,
            )
            db.add_all([t1, t2])
            db.flush()

            p1 = FbPage(fb_page_id="5001", name="Page 5001", avatar_url="https://existing/av1.jpg", category="Media")
            p2 = FbPage(fb_page_id="5002", name="Page 5002")
            db.add_all([p1, p2])
            db.flush()
            for p in (p1, p2):
                db.add(FbPageState(page_id=p.id))
                db.add(
                    FbTokenPage(
                        token_id=t1.id,
                        page_id=p.id,
                        encrypted_page_access_token=encrypt_secret(f"tok1_{p.fb_page_id}"),
                        is_enabled=True,
                        priority=1,
                    )
                )
                db.add(
                    FbTokenPage(
                        token_id=t2.id,
                        page_id=p.id,
                        encrypted_page_access_token=encrypt_secret(f"tok2_{p.fb_page_id}"),
                        is_enabled=True,
                        priority=2,
                    )
                )
            # Pre-existing reel with watch_time & replays to confirm fast sync does NOT wipe them
            db.add(
                FbReel(
                    page_id=p1.id,
                    fb_reel_id="reel_5001_1",
                    views=1000,
                    replays=88,
                    avg_watch_time_ms=7200,
                    thumbnail_url="https://existing/thumb.jpg",
                )
            )
            db.commit()
            p1_id = p1.id

        # Default sync triggers FAST mode
        r_fast = client.post("/api/v1/analytics/sync?inline=true", json={})
        assert r_fast.status_code == 202, r_fast.text
        job_fast = r_fast.json()
        assert job_fast["status"] == "completed"
        assert job_fast["sync_mode"] == "fast"
        assert job_fast["succeeded_pages"] == 2
        assert len(combined_calls) == 2
        # Verify pages were balanced across T1 and T2 (1 each!)
        used_prefixes = {tok.split("_")[0] for tok, _, _ in combined_calls}
        assert used_prefixes == {"tok1", "tok2"}

        with TestingSession() as db:
            p1_after = db.get(FbPage, p1_id)
            assert p1_after.followers_count == 1200
            # Existing avatar & category preserved in fast mode!
            assert p1_after.avatar_url == "https://existing/av1.jpg"
            assert p1_after.category == "Media"

            reel1 = db.execute(select(FbReel).where(FbReel.fb_reel_id == "reel_5001_1")).scalar_one()
            assert reel1.views == 4500
            assert reel1.likes == 120
            assert reel1.comments == 25
            assert reel1.shares == 14
            # Existing replays / watch time / thumbnail preserved in fast mode!
            assert reel1.replays == 88
            assert reel1.avg_watch_time_ms == 7200
            assert reel1.thumbnail_url == "https://existing/thumb.jpg"

            # Zero snapshots written during fast mode!
            assert len(db.execute(select(FbReelSnapshot)).scalars().all()) == 0
            assert len(db.execute(select(FbPageSnapshot)).scalars().all()) == 0

        # Explicit FULL mode writes snapshots & updates watch time/replays
        r_full = client.post("/api/v1/analytics/sync?inline=true", json={"sync_mode": "full"})
        assert r_full.status_code == 202
        assert r_full.json()["sync_mode"] == "full"
        with TestingSession() as db:
            assert len(db.execute(select(FbReelSnapshot)).scalars().all()) == 2
            assert len(db.execute(select(FbPageSnapshot)).scalars().all()) == 2
            reel1 = db.execute(select(FbReel).where(FbReel.fb_reel_id == "reel_5001_1")).scalar_one()
            assert reel1.avg_watch_time_ms == 9500
            assert reel1.replays == 300
    finally:
        reset_guard_state()
        app.dependency_overrides.clear()
        engine.dispose()


def test_fast_sync_isolates_aborted_token_while_other_token_succeeds(tmp_path: Path) -> None:
    class PartialAbortAnalyticsClient:
        async def fetch_page_bundle_combined(
            self,
            page_access_token: str,
            fb_page_id: str,
            *,
            limit: int = 30,
            sync_mode: str = "fast",
            include_avatar: bool = False,
        ) -> tuple[RemotePageStats, list[RemoteReelItem]]:
            if page_access_token.startswith("bad_tok_"):
                raise MetaGraphError("Token expired #190", code=190, status_code=401)
            return (
                RemotePageStats(fb_page_id=fb_page_id, name=f"OK {fb_page_id}", followers_count=50),
                [],
            )

        async def aclose(self) -> None:
            return None

    client, TestingSession, engine = _setup_env(tmp_path)
    app.dependency_overrides[get_analytics_client] = lambda: PartialAbortAnalyticsClient()
    try:
        with TestingSession() as db:
            t_bad = FbToken(
                name="Bad",
                token_hash="hb",
                masked_token="EAA...B",
                encrypted_token=encrypt_secret("EAA_B"),
                status="active",
                is_locked=False,
            )
            t_ok = FbToken(
                name="Good",
                token_hash="hg",
                masked_token="EAA...G",
                encrypted_token=encrypt_secret("EAA_G"),
                status="active",
                is_locked=False,
            )
            db.add_all([t_bad, t_ok])
            db.flush()

            p_bad = FbPage(fb_page_id="6001", name="Bad Page")
            p_ok = FbPage(fb_page_id="6002", name="Good Page")
            db.add_all([p_bad, p_ok])
            db.flush()
            db.add_all([FbPageState(page_id=p_bad.id), FbPageState(page_id=p_ok.id)])
            db.add(
                FbTokenPage(
                    token_id=t_bad.id,
                    page_id=p_bad.id,
                    encrypted_page_access_token=encrypt_secret("bad_tok_6001"),
                    is_enabled=True,
                )
            )
            db.add(
                FbTokenPage(
                    token_id=t_ok.id,
                    page_id=p_ok.id,
                    encrypted_page_access_token=encrypt_secret("ok_tok_6002"),
                    is_enabled=True,
                )
            )
            db.commit()

        res = client.post("/api/v1/analytics/sync?inline=true", json={"sync_mode": "fast"})
        assert res.status_code == 202, res.text
        job = res.json()
        # Bad token failed its page, but Good token STILL succeeded!
        assert job["succeeded_pages"] == 1
        assert job["failed_pages"] == 1
        assert job["status"] == "completed"
    finally:
        reset_guard_state()
        app.dependency_overrides.clear()
        engine.dispose()


def test_meta_analytics_client_combined_fallback_to_two_step() -> None:
    import asyncio

    calls: list[str] = []

    class TestClientSub(MetaAnalyticsClient):
        async def _get(self, url: str, token: str, params=None):
            calls.append(f"{url}|{(params or {}).get('fields', '')}")
            if "video_reels.limit(" in str((params or {}).get("fields", "")):
                raise MetaGraphError("Nested video_reels unsupported", code=100, status_code=400)
            if url.endswith("/video_reels"):
                return {
                    "data": [
                        {
                            "id": "r_fb_1",
                            "description": "Fallback reel",
                            "likes": {"summary": {"total_count": 5}},
                            "comments": {"summary": {"total_count": 2}},
                            "video_insights": {
                                "data": [
                                    {"name": "fb_reels_total_plays", "values": [{"value": 777}]},
                                    {"name": "post_video_social_actions", "values": [{"value": {"SHARE": 3}}]},
                                ]
                            },
                        }
                    ]
                }
            return {"id": "999", "name": "Fallback Page", "followers_count": 321, "fan_count": 300}

    cli = TestClientSub()
    stats, reels = asyncio.run(cli.fetch_page_bundle_combined("tok", "999", limit=15, sync_mode="fast"))
    assert stats.followers_count == 321
    assert len(reels) == 1
    assert reels[0].views == 777
    assert reels[0].shares == 3
    assert len(calls) == 3  # 1 failed combined + 1 basic stats + 1 video_reels

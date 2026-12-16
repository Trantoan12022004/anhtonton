from datetime import datetime, timedelta, timezone
from pathlib import Path
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.core.database import Base, get_db
from app.core.meta_rate_guard import reset_guard_state
from app.core.security import encrypt_secret
from app.main import app
from app.modules.analytics.models import FbPageState, FbReel
from app.modules.autopost.models import AutoPostCampaign, AutoPostItem
from app.modules.content.models import ContentItem
from app.modules.facebook.graph_client import MetaGraphError, get_graph_client
from app.modules.facebook.models import FbPage, FbToken, FbTokenPage


def _setup_env(tmp_path: Path):
    reset_guard_state()
    db_path = tmp_path / "page_refresh.db"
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


def test_bulk_page_refresh_deletes_reels_rotates_tokens_and_resets_state(tmp_path: Path) -> None:
    deleted_calls: list[tuple[str, str]] = []

    class FakeDeleteGraphClient:
        async def delete_post(self, page_access_token: str, object_id: str) -> bool:
            deleted_calls.append((page_access_token, object_id))
            return True

        async def aclose(self) -> None:
            return None

    client, TestingSession, engine = _setup_env(tmp_path)
    app.dependency_overrides[get_graph_client] = lambda: FakeDeleteGraphClient()
    try:
        with TestingSession() as db:
            now = datetime.now(timezone.utc)
            t1 = FbToken(
                name="Token A",
                token_hash="h1",
                masked_token="EAA...1",
                encrypted_token=encrypt_secret("EAA_1"),
                status="active",
                is_locked=False,
            )
            t2 = FbToken(
                name="Token B",
                token_hash="h2",
                masked_token="EAA...2",
                encrypted_token=encrypt_secret("EAA_2"),
                status="active",
                is_locked=False,
            )
            db.add_all([t1, t2])
            db.flush()

            p1 = FbPage(fb_page_id="1001", name="Zero View 1", avatar_auto_set_at=now)
            p2 = FbPage(fb_page_id="1002", name="Zero View 2", avatar_auto_set_at=now)
            p3 = FbPage(fb_page_id="1003", name="Busy Campaign Page")
            db.add_all([p1, p2, p3])
            db.flush()

            for p in (p1, p2, p3):
                db.add(
                    FbTokenPage(
                        token_id=t1.id,
                        page_id=p.id,
                        encrypted_page_access_token=encrypt_secret(f"ptok_A_{p.fb_page_id}"),
                        is_enabled=True,
                        priority=1,
                    )
                )
                db.add(
                    FbTokenPage(
                        token_id=t2.id,
                        page_id=p.id,
                        encrypted_page_access_token=encrypt_secret(f"ptok_B_{p.fb_page_id}"),
                        is_enabled=True,
                        priority=2,
                    )
                )

            db.add(
                FbPageState(
                    page_id=p1.id,
                    reels_count=2,
                    total_reel_views=0,
                    lock_type="post_cooldown",
                    locked_at=now,
                    locked_until=now + timedelta(hours=4),
                    lock_reason="Cooldown",
                )
            )
            db.add(FbPageState(page_id=p2.id, reels_count=1, total_reel_views=0))
            db.add(FbPageState(page_id=p3.id, reels_count=1, total_reel_views=0))

            db.add_all(
                [
                    FbReel(page_id=p1.id, fb_reel_id="r_p1_1", views=0),
                    FbReel(page_id=p1.id, fb_reel_id="r_p1_2", views=0),
                    FbReel(page_id=p2.id, fb_reel_id="r_p2_1", views=0),
                    FbReel(page_id=p3.id, fb_reel_id="r_p3_1", views=0),
                ]
            )

            vf = tmp_path / "owned.mp4"
            vf.write_bytes(b"mp4")
            ci = ContentItem(
                title="Owned Clip",
                video_path=str(vf),
                status="used",
                owner_page_id=p1.id,
            )
            db.add(ci)
            db.flush()

            # Past published item on p1 + active campaign item on p3
            past_camp = AutoPostCampaign(name="Past", status="completed", total_items=1, succeeded_items=1)
            active_camp = AutoPostCampaign(name="Active", status="running", total_items=1)
            db.add_all([past_camp, active_camp])
            db.flush()
            db.add(
                AutoPostItem(
                    campaign_id=past_camp.id,
                    page_id=p1.id,
                    token_id=t1.id,
                    content_item_id=ci.id,
                    video_path=str(vf),
                    status="published",
                    fb_reel_id="r_p1_1",
                )
            )
            db.add(
                AutoPostItem(
                    campaign_id=active_camp.id,
                    page_id=p3.id,
                    token_id=t1.id,
                    video_path=str(vf),
                    status="pending",
                )
            )
            db.commit()
            p1_id, p2_id, p3_id, ci_id = p1.id, p2.id, p3.id, ci.id

        # 1. Preview should mark p3 as ineligible (active campaign) and count 3 reels on p1+p2
        prev = client.post(
            "/api/v1/analytics/pages/refresh/preview",
            json={"page_ids": [p1_id, p2_id, p3_id]},
        )
        assert prev.status_code == 200, prev.text
        pv = prev.json()
        assert pv["eligible_pages"] == 2
        assert pv["skipped_pages"] == 1
        assert pv["total_reels_to_delete"] == 3

        # 2. Execute refresh inline with reset_avatar_flag=True & release_content_ownership=True
        exec_res = client.post(
            "/api/v1/analytics/pages/refresh?inline=true",
            json={
                "page_ids": [p1_id, p2_id, p3_id],
                "pace_preset": "safe",
                "clear_cooldown_lock": True,
                "reset_avatar_flag": True,
                "release_content_ownership": True,
            },
        )
        assert exec_res.status_code == 202, exec_res.text
        job = exec_res.json()
        assert job["status"] == "completed"
        assert job["succeeded_pages"] == 2
        assert job["skipped_pages"] == 1
        assert job["deleted_reels"] == 3
        assert len(deleted_calls) == 3
        # Verify token rotation across Token A and Token B!
        used_tok_prefixes = [tok.split("_")[1] for tok, _ in deleted_calls]
        assert "A" in used_tok_prefixes and "B" in used_tok_prefixes

        with TestingSession() as db:
            # Reels deleted locally for p1 and p2; untouched for p3
            assert len(db.execute(select(FbReel).where(FbReel.page_id == p1_id)).scalars().all()) == 0
            assert len(db.execute(select(FbReel).where(FbReel.page_id == p2_id)).scalars().all()) == 0
            assert len(db.execute(select(FbReel).where(FbReel.page_id == p3_id)).scalars().all()) == 1

            # Cooldown cleared & KPIs zeroed on p1
            st1 = db.execute(select(FbPageState).where(FbPageState.page_id == p1_id)).scalar_one()
            assert st1.reels_count == 0
            assert st1.lock_type == "none"

            # Avatar auto-set flag reset & owned content released back to ready
            assert db.get(FbPage, p1_id).avatar_auto_set_at is None
            ci_after = db.get(ContentItem, ci_id)
            assert ci_after.owner_page_id is None
            assert ci_after.status == "ready"
    finally:
        reset_guard_state()
        app.dependency_overrides.clear()
        engine.dispose()


def test_bulk_page_refresh_aborts_early_on_rate_limit(tmp_path: Path) -> None:
    class RateLimitDeleteClient:
        async def delete_post(self, page_access_token: str, object_id: str) -> bool:
            if object_id == "r_2":
                raise MetaGraphError("Rate limit #368", code=368, status_code=400)
            return True

        async def aclose(self) -> None:
            return None

    client, TestingSession, engine = _setup_env(tmp_path)
    app.dependency_overrides[get_graph_client] = lambda: RateLimitDeleteClient()
    try:
        with TestingSession() as db:
            t1 = FbToken(
                name="Solo Token",
                token_hash="h_solo",
                masked_token="EAA...S",
                encrypted_token=encrypt_secret("EAA_SOLO"),
                status="active",
                is_locked=False,
            )
            db.add(t1)
            db.flush()
            pids = []
            for i in range(1, 4):
                p = FbPage(fb_page_id=f"200{i}", name=f"Page {i}")
                db.add(p)
                db.flush()
                db.add(FbPageState(page_id=p.id, reels_count=1))
                db.add(
                    FbTokenPage(
                        token_id=t1.id,
                        page_id=p.id,
                        encrypted_page_access_token=encrypt_secret(f"ptok_{i}"),
                        is_enabled=True,
                        priority=1,
                    )
                )
                db.add(FbReel(page_id=p.id, fb_reel_id=f"r_{i}", views=0))
                pids.append(p.id)
            db.commit()

        res = client.post(
            "/api/v1/analytics/pages/refresh?inline=true",
            json={"page_ids": pids, "pace_preset": "safe"},
        )
        assert res.status_code == 202, res.text
        job = res.json()
        assert job["status"] == "partial"
        assert job["succeeded_pages"] == 1
        assert job["failed_pages"] == 1
        assert job["skipped_pages"] == 1
        assert "bảo vệ BM" in (job["error_summary"] or "")
    finally:
        reset_guard_state()
        app.dependency_overrides.clear()
        engine.dispose()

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
from app.modules.analytics import service as analytics_service
from app.modules.analytics.graph_analytics import (
    RemotePageStats,
    RemoteReelItem,
    get_analytics_client,
)
from app.modules.analytics.models import AnalyticsSyncJob, FbReelSnapshot
from app.modules.facebook.graph_client import (
    MetaManagedPage,
    MetaSystemUser,
    get_graph_client,
)


class FakeGraphForSetup:
    def __init__(self) -> None:
        self.pages = [
            MetaManagedPage(
                fb_page_id="1001",
                name="Page Ngôn Tình 01",
                access_token="ptok_1001",
                category="Entertainment",
                followers_count=15000,
                fan_count=14000,
                tasks=["MANAGE", "CREATE_CONTENT", "ANALYZE"],
            ),
            MetaManagedPage(
                fb_page_id="1002",
                name="Page Review Phim 02",
                access_token="ptok_1002",
                category="Media",
                followers_count=8500,
                fan_count=8000,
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


class FakeAnalyticsClient:
    def __init__(self) -> None:
        self.round = 1

    async def fetch_page_basic_stats(
        self, page_access_token: str, fb_page_id: str
    ) -> RemotePageStats:
        bump = 250 * (self.round - 1)
        if fb_page_id == "1001":
            return RemotePageStats(
                fb_page_id="1001",
                name="Page Ngôn Tình 01",
                category="Entertainment",
                followers_count=15000 + bump,
                fan_count=14000 + bump,
            )
        return RemotePageStats(
            fb_page_id="1002",
            name="Page Review Phim 02",
            category="Media",
            followers_count=8500 + bump,
            fan_count=8000 + bump,
        )

    async def fetch_page_reels(
        self, page_access_token: str, fb_page_id: str, limit: int = 30
    ) -> list[RemoteReelItem]:
        now = datetime.now(timezone.utc)
        if fb_page_id == "1001":
            return [
                RemoteReelItem(
                    fb_reel_id="reel_a1",
                    description="Tập 1 ngôn tình siêu cuốn",
                    permalink_url="https://www.facebook.com/reel/reel_a1",
                    length_seconds=45.0,
                    published_at=now - timedelta(hours=5),
                    likes=120 * self.round,
                    comments=30 * self.round,
                ),
                RemoteReelItem(
                    fb_reel_id="reel_a2",
                    description="Tập 2 nhẹ nhàng",
                    permalink_url="https://www.facebook.com/reel/reel_a2",
                    length_seconds=30.0,
                    published_at=now - timedelta(days=2),
                    likes=40,
                    comments=10,
                ),
            ]
        return [
            RemoteReelItem(
                fb_reel_id="reel_b1",
                description="Review phim bom tấn",
                permalink_url="https://www.facebook.com/reel/reel_b1",
                length_seconds=60.0,
                published_at=now - timedelta(hours=12),
                likes=80,
                comments=20,
            )
        ]

    async def fetch_reel_insights(
        self, page_access_token: str, fb_reel_id: str
    ) -> dict[str, int]:
        if fb_reel_id == "reel_a1":
            # Round 1: 1000 views -> Round 2: 3200 views (+2200 -> viral!)
            views = 1000 if self.round == 1 else 3200
            return {
                "views": views,
                "plays": views,
                "replays": 150 * self.round,
                "reach": int(views * 0.85),
                "avg_watch_time_ms": 18500,
                "shares": 45 * self.round,
                "likes": 120 * self.round,
                "comments": 30 * self.round,
            }
        if fb_reel_id == "reel_a2":
            views = 900 if self.round == 1 else 950
            return {
                "views": views,
                "plays": views,
                "replays": 20,
                "reach": 800,
                "avg_watch_time_ms": 9200,
                "shares": 5,
                "likes": 40,
                "comments": 10,
            }
        return {
            "views": 2000 if self.round == 1 else 2100,
            "plays": 2000 if self.round == 1 else 2100,
            "replays": 50,
            "reach": 1800,
            "avg_watch_time_ms": 21000,
            "shares": 15,
            "likes": 80,
            "comments": 20,
        }


def _build_client(fake_setup: FakeGraphForSetup, fake_analytics: FakeAnalyticsClient):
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
    app.dependency_overrides[get_graph_client] = lambda: fake_setup
    app.dependency_overrides[get_analytics_client] = lambda: fake_analytics
    return TestClient(app), TestingSessionLocal


def test_analytics_sync_growth_viral_and_page_groups() -> None:
    fake_setup = FakeGraphForSetup()
    fake_analytics = FakeAnalyticsClient()
    client, SessionLocal = _build_client(fake_setup, fake_analytics)

    try:
        with client:
            # Seed 1 token with 2 pages
            res_tok = client.post(
                "/api/v1/facebook/tokens",
                json={"name": "Token Sáng", "access_token": "EAA_ANALYTICS_SEED_0001"},
            )
            assert res_tok.status_code == 201

            # Create Page Group & assign Page 1
            pg_grp = client.post(
                "/api/v1/analytics/page-groups",
                json={"name": "Ngôn Tình", "color": "#ec4899"},
            )
            assert pg_grp.status_code == 201
            group_id = pg_grp.json()["id"]

            pages_initial = client.get("/api/v1/analytics/pages").json()
            assert pages_initial["total_pages"] == 2
            p1 = next(p for p in pages_initial["pages"] if p["fb_page_id"] == "1001")

            assign = client.post(
                "/api/v1/analytics/pages/assign-group",
                json={"page_ids": [p1["id"]], "page_group_id": group_id},
            )
            assert assign.status_code == 200
            assert assign.json()["affected_count"] == 1

            # Sync round 1 (inline=true, sync_mode=full to test snapshot growth & viral)
            j1 = client.post("/api/v1/analytics/sync?inline=true", json={"sync_mode": "full"})
            assert j1.status_code == 202
            assert j1.json()["status"] == "completed"
            assert j1.json()["succeeded_pages"] == 2

            # Shift round 1 snapshots back by 1 hour so round 2 creates a distinct time bucket
            with SessionLocal() as db:
                snaps = db.execute(select(FbReelSnapshot)).scalars().all()
                for s in snaps:
                    s.captured_at = datetime.now(timezone.utc) - timedelta(hours=1)
                db.commit()

            # Sync round 2 -> reel_a1 jumps from 1000 to 3200 (+2200 -> viral!)
            fake_analytics.round = 2
            j2 = client.post("/api/v1/analytics/sync?inline=true", json={"sync_mode": "full"})
            assert j2.status_code == 202
            assert j2.json()["succeeded_pages"] == 2

            detail = client.get(f"/api/v1/analytics/pages/{p1['id']}").json()
            assert detail["page"]["page_group_name"] == "Ngôn Tình"
            assert detail["page"]["viral_reels_count"] == 1
            reel_a1 = next(r for r in detail["reels"] if r["fb_reel_id"] == "reel_a1")
            assert reel_a1["views"] == 3200
            assert reel_a1["views_delta_last"] == 2200
            assert reel_a1["views_delta_24h"] == 2200
            assert reel_a1["is_viral"] is True

            # Growth chart cumulative & delta
            cum = client.get(
                f"/api/v1/analytics/pages/{p1['id']}/growth?mode=cumulative&range=7d"
            ).json()
            assert cum["snapshot_count"] == 2
            assert len(cum["points"]) == 2
            key_a1 = next(s["data_key"] for s in cum["series"] if s["fb_reel_id"] == "reel_a1")
            assert cum["points"][0][key_a1] == 1000
            assert cum["points"][1][key_a1] == 3200

            delta = client.get(
                f"/api/v1/analytics/pages/{p1['id']}/growth?mode=delta&range=7d"
            ).json()
            assert delta["points"][0][key_a1] == 0
            assert delta["points"][1][key_a1] == 2200

            # Top reels leaderboard with viral_only & group filter
            top_viral = client.get(
                f"/api/v1/analytics/top-reels?page_group_id={group_id}&viral_only=true"
            ).json()
            assert len(top_viral) == 1
            assert top_viral[0]["fb_reel_id"] == "reel_a1"

            # Settings update: intervals < 60 minutes must be rejected to protect BM
            bad_cfg = client.patch(
                "/api/v1/analytics/settings",
                json={"auto_sync_enabled": True, "sync_interval_minutes": 15},
            )
            assert bad_cfg.status_code == 422

            cfg = client.patch(
                "/api/v1/analytics/settings",
                json={"auto_sync_enabled": False, "sync_interval_minutes": 120, "reels_limit_per_page": 50},
            ).json()
            assert cfg["auto_sync_enabled"] is False
            assert cfg["sync_interval_minutes"] == 120
            assert cfg["reels_limit_per_page"] == 50
    finally:
        app.dependency_overrides.clear()


def test_flexible_per_shift_page_locks_and_bulk_actions() -> None:
    fake_setup = FakeGraphForSetup()
    fake_analytics = FakeAnalyticsClient()
    client, SessionLocal = _build_client(fake_setup, fake_analytics)

    try:
        with client:
            # 3 shift groups with 3 tokens managing the same pages
            g1 = client.post("/api/v1/facebook/groups", json={"name": "Sáng"}).json()
            g2 = client.post("/api/v1/facebook/groups", json={"name": "Chiều"}).json()
            g3 = client.post("/api/v1/facebook/groups", json={"name": "Đêm"}).json()

            t1 = client.post(
                "/api/v1/facebook/tokens",
                json={"name": "Sáng 1", "access_token": "EAA_SHIFT_SANG_0001", "group_id": g1["id"]},
            ).json()["token"]
            t2 = client.post(
                "/api/v1/facebook/tokens",
                json={"name": "Chiều 1", "access_token": "EAA_SHIFT_CHIEU_0002", "group_id": g2["id"]},
            ).json()["token"]
            t3 = client.post(
                "/api/v1/facebook/tokens",
                json={"name": "Đêm 1", "access_token": "EAA_SHIFT_DEM_0003", "group_id": g3["id"]},
            ).json()["token"]

            pages = client.get("/api/v1/analytics/pages").json()["pages"]
            p1_id = pages[0]["id"]
            p2_id = pages[1]["id"]
            assert pages[0]["effective_status"]["status"] == "ready"

            # 1. Method 2: Lock 1 of 3 tokens (user manual) -> partial_token_lock (2/3 active)
            client.post(f"/api/v1/facebook/tokens/{t2['id']}/lock", json={"reason": "Tạm dừng ca chiều"})
            p1_after_1 = client.get(f"/api/v1/analytics/pages/{p1_id}").json()["page"]
            eff1 = p1_after_1["effective_status"]
            assert eff1["status"] == "partial_token_lock"
            assert eff1["active_token_count"] == 2
            assert eff1["total_enabled_token_count"] == 3
            assert "Do người dùng khóa Token" in eff1["lock_reason"]

            # 2. Lock remaining 2 tokens -> ALL locked -> locked_by_token
            client.post(f"/api/v1/facebook/tokens/{t1['id']}/lock", json={"reason": "Test lock 1"})
            client.post(f"/api/v1/facebook/tokens/{t3['id']}/lock", json={"reason": "Test lock 3"})
            p1_all_locked = client.get(f"/api/v1/analytics/pages/{p1_id}").json()["page"]
            assert p1_all_locked["effective_status"]["status"] == "locked_by_token"
            assert p1_all_locked["effective_status"]["can_manual_unlock"] is False

            # Cannot manually unlock a page that is locked_by_token
            unlock_blocked = client.post(f"/api/v1/analytics/pages/{p1_id}/unlock")
            assert unlock_blocked.status_code == 409

            # Bulk unlock skips locked_by_token pages cleanly
            bulk_un = client.post(
                "/api/v1/analytics/pages/bulk-unlock",
                json={"page_ids": [p1_id, p2_id]},
            ).json()
            assert bulk_un["affected_count"] == 0
            assert bulk_un["skipped_count"] == 2

            # Unlock 1 token -> page automatically unlocks to partial_token_lock
            client.post(
                f"/api/v1/facebook/tokens/{t1['id']}/unlock",
                json={"verify_after_unlock": False},
            )
            p1_partial = client.get(f"/api/v1/analytics/pages/{p1_id}").json()["page"]
            assert p1_partial["effective_status"]["status"] == "partial_token_lock"

            # Unlock remaining tokens -> ready
            client.post(f"/api/v1/facebook/tokens/{t2['id']}/unlock", json={"verify_after_unlock": False})
            client.post(f"/api/v1/facebook/tokens/{t3['id']}/unlock", json={"verify_after_unlock": False})
            assert client.get(f"/api/v1/analytics/pages/{p1_id}").json()["page"]["effective_status"]["status"] == "ready"

            # 3. Manual timed page lock (4 hours) -> unlockable manually
            locked_m = client.post(
                f"/api/v1/analytics/pages/{p1_id}/lock",
                json={"duration_hours": 4, "reason": "Đang tối ưu nội dung"},
            ).json()
            assert locked_m["effective_status"]["status"] == "locked_manual"
            assert locked_m["effective_status"]["can_manual_unlock"] is True
            assert locked_m["effective_status"]["remaining_minutes"] >= 238

            unlocked_m = client.post(f"/api/v1/analytics/pages/{p1_id}/unlock").json()
            assert unlocked_m["effective_status"]["status"] == "ready"

            # 4. Post cooldown lock -> unlockable manually
            with SessionLocal() as db:
                cd = analytics_service.apply_post_cooldown_lock(db, p2_id, 2.0, "Nghỉ sau đăng Reels")
                assert cd.effective_status.status == "locked_post_cooldown"
                assert cd.effective_status.can_manual_unlock is True

            # Bulk lock & bulk unlock
            bl = client.post(
                "/api/v1/analytics/pages/bulk-lock",
                json={"page_ids": [p1_id, p2_id], "duration_hours": 6, "reason": "Bảo trì"},
            ).json()
            assert bl["affected_count"] == 2

            bu = client.post(
                "/api/v1/analytics/pages/bulk-unlock",
                json={"page_ids": [p1_id, p2_id]},
            ).json()
            assert bu["affected_count"] == 2
            assert bu["skipped_count"] == 0
    finally:
        app.dependency_overrides.clear()


def test_orphan_sync_job_recovery_cancel_and_nested_insights_skip():
    fake_graph = FakeGraphForSetup()

    class NestedOnlyAnalyticsClient:
        def __init__(self) -> None:
            self.insights_calls = 0

        async def fetch_page_basic_stats(
            self, page_access_token: str, fb_page_id: str
        ) -> RemotePageStats:
            return RemotePageStats(
                fb_page_id=fb_page_id,
                name=f"Page {fb_page_id}",
                followers_count=1000,
                fan_count=900,
            )

        async def fetch_page_reels(
            self, page_access_token: str, fb_page_id: str, limit: int = 30
        ) -> list[RemoteReelItem]:
            return [
                RemoteReelItem(
                    fb_reel_id=f"nested_{fb_page_id}",
                    description="Nested insight reel",
                    views=5555,
                    plays=5555,
                    likes=100,
                    comments=10,
                    shares=5,
                    insights_loaded=True,
                )
            ]

        async def fetch_reel_insights(
            self, page_access_token: str, fb_reel_id: str
        ) -> dict[str, int]:
            self.insights_calls += 1
            return {"views": 0, "plays": 0, "replays": 0, "reach": 0, "avg_watch_time_ms": 0, "shares": 0, "likes": 0, "comments": 0}

    nested_client = NestedOnlyAnalyticsClient()
    client, SessionLocal = _build_client(fake_graph, nested_client)  # type: ignore[arg-type]

    try:
        with client:
            client.post(
                "/api/v1/facebook/tokens",
                json={"name": "Tok Nested", "access_token": "EAA_nested_token_99999"},
            )

            # 1. Insert a stale orphaned 'running' job (started 2 minutes ago, no active asyncio task)
            with SessionLocal() as db:
                stale = AnalyticsSyncJob(
                    trigger_type="manual",
                    scope_label="Tất cả Fanpage",
                    status="running",
                    total_pages=2,
                    processed_pages=0,
                    current_page_name="Page 1001",
                    started_at=datetime.now(timezone.utc) - timedelta(minutes=2),
                )
                db.add(stale)
                db.commit()
                stale_id = stale.id

            # get_latest_sync_job must auto-recover the orphaned job to failed
            latest = client.get("/api/v1/analytics/sync/jobs/latest").json()
            assert latest["id"] == stale_id
            assert latest["status"] == "failed"
            assert latest["current_page_name"] is None

            # 2. Manual cancel endpoint must also mark an active/pending job as failed
            with SessionLocal() as db:
                fresh = AnalyticsSyncJob(
                    trigger_type="manual",
                    scope_label="Test Cancel",
                    status="running",
                    total_pages=2,
                    processed_pages=0,
                    started_at=datetime.now(timezone.utc),
                )
                db.add(fresh)
                db.commit()
                fresh_id = fresh.id

            cancelled = client.post(f"/api/v1/analytics/sync/jobs/{fresh_id}/cancel").json()
            assert cancelled["status"] == "failed"
            assert "hủy" in (cancelled["error_summary"] or "").lower()

            # 3. Sync with nested insights_loaded=True must skip redundant per-reel fetch_reel_insights calls
            sync_res = client.post("/api/v1/analytics/sync?inline=true", json={}).json()
            assert sync_res["status"] == "completed"
            assert sync_res["succeeded_pages"] == 2
            assert nested_client.insights_calls == 0
    finally:
        app.dependency_overrides.clear()


def test_page_post_error_lock_and_verify_unlock() -> None:
    from app.modules.analytics import service as analytics_service
    from app.modules.facebook.graph_client import MetaGraphError

    class VerifiableGraphClient(FakeGraphForSetup):
        def __init__(self) -> None:
            super().__init__()
            self.should_fail = True
            self.deleted: list[str] = []

        async def publish_test_post(
            self, page_access_token: str, fb_page_id: str, message: str, *, published: bool = False
        ) -> str:
            if self.should_fail:
                raise MetaGraphError("Temporarily blocked from posting", code=368)
            return f"{fb_page_id}_probe_post_1"

        async def delete_post(self, page_access_token: str, post_id: str) -> bool:
            self.deleted.append(post_id)
            return True

    vgraph = VerifiableGraphClient()
    fake_an = FakeAnalyticsClient()
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)

    def override_get_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_graph_client] = lambda: vgraph
    app.dependency_overrides[get_analytics_client] = lambda: fake_an

    try:
        with TestClient(app) as client:
            client.post(
                "/api/v1/facebook/tokens",
                json={"name": "Tok Verify", "access_token": "EAA_verify_unlock_123456"},
            )
            pages = client.get("/api/v1/analytics/pages").json()["pages"]
            p1_id = pages[0]["id"]

            # Lock page with post_error
            with SessionLocal() as db:
                analytics_service.apply_post_error_lock(db, p1_id, "Meta #368: Blocked")

            locked_list = client.get("/api/v1/analytics/pages").json()
            assert locked_list["locked_post_error_count"] == 1
            p1_state = next(p for p in locked_list["pages"] if p["id"] == p1_id)
            assert p1_state["effective_status"]["status"] == "locked_post_error"

            # 1. Verify-unlock while still blocked -> stays locked with updated error
            r_fail = client.post(f"/api/v1/analytics/pages/{p1_id}/verify-unlock")
            assert r_fail.status_code == 200, r_fail.text
            assert r_fail.json()["verified"] is False
            assert r_fail.json()["unlocked"] is False
            assert r_fail.json()["page"]["effective_status"]["status"] == "locked_post_error"

            # 2. Once Page restriction clears, verify-unlock publishes+deletes probe and unlocks Page!
            vgraph.should_fail = False
            r_ok = client.post(f"/api/v1/analytics/pages/{p1_id}/verify-unlock")
            assert r_ok.status_code == 200, r_ok.text
            assert r_ok.json()["verified"] is True
            assert r_ok.json()["unlocked"] is True
            assert r_ok.json()["page"]["effective_status"]["status"] == "ready"
            assert len(vgraph.deleted) == 1
    finally:
        app.dependency_overrides.clear()


def test_analytics_sync_aborts_immediately_on_auth_or_rate_limit_error() -> None:
    from app.modules.facebook.graph_client import MetaGraphError

    class MultiPageGraphSetup(FakeGraphForSetup):
        def __init__(self) -> None:
            self.pages = [
                MetaManagedPage(
                    fb_page_id=f"300{i}",
                    name=f"Page Test {i}",
                    access_token=f"ptok_300{i}",
                    category="Media",
                    followers_count=1000 * i,
                    fan_count=900 * i,
                    tasks=["MANAGE", "ANALYZE"],
                )
                for i in range(1, 6)
            ]

    class FatalRateLimitAnalyticsClient:
        def __init__(self) -> None:
            self.calls: list[str] = []

        async def fetch_page_basic_stats(self, page_access_token: str, fb_page_id: str) -> RemotePageStats:
            self.calls.append(fb_page_id)
            raise MetaGraphError(
                "Error validating application. Application has been deleted.",
                code=190,
                status_code=400,
            )

        async def fetch_page_reels(self, page_access_token: str, fb_page_id: str, limit: int = 30):
            return []

    fake_setup = MultiPageGraphSetup()
    fatal_client = FatalRateLimitAnalyticsClient()
    client, _ = _build_client(fake_setup, fatal_client)
    try:
        with client:
            client.post(
                "/api/v1/facebook/tokens",
                json={"name": "Tok Abort", "access_token": "EAA_ABORT_SYNC_001"},
            )
            res = client.post("/api/v1/analytics/sync?inline=true", json={})
            assert res.status_code == 202, res.text
            job = res.json()
            assert job["status"] == "failed"
            assert job["skipped_pages"] >= 3
            assert len(fatal_client.calls) <= analytics_service.SYNC_PAGE_CONCURRENCY
            assert "dừng đồng bộ khẩn cấp" in (job["error_summary"] or "").lower()
    finally:
        app.dependency_overrides.clear()


def test_detach_pages_local_only_exclusion_blocks_resync_and_purges_orphan() -> None:
    fake_setup = FakeGraphForSetup()
    fake_analytics = FakeAnalyticsClient()
    client, _ = _build_client(fake_setup, fake_analytics)

    try:
        with client:
            t1 = client.post(
                "/api/v1/facebook/tokens",
                json={"name": "Tok 1", "access_token": "EAA_DETACH_LOCAL_0001"},
            ).json()["token"]
            t2 = client.post(
                "/api/v1/facebook/tokens",
                json={"name": "Tok 2", "access_token": "EAA_DETACH_LOCAL_0002"},
            ).json()["token"]

            pages = client.get("/api/v1/analytics/pages").json()["pages"]
            assert len(pages) == 2
            p1 = next(p for p in pages if p["fb_page_id"] == "1001")
            p2 = next(p for p in pages if p["fb_page_id"] == "1002")
            assert len(p1["linked_tokens"]) == 2

            # Preview returns both pages and 2 tokens (4 total pairs)
            prev = client.post(
                "/api/v1/analytics/pages/detach/preview",
                json={"page_ids": [p1["id"], p2["id"]]},
            )
            assert prev.status_code == 200, prev.text
            prev_data = prev.json()
            assert prev_data["total_pairs"] == 4
            assert len(prev_data["tokens"]) == 2

            # 1. Detach p1 from t1 ONLY (local_only) -> p1 stays on t2 with priority normalized to 1
            job1 = client.post(
                "/api/v1/analytics/pages/detach?inline=true",
                json={
                    "page_ids": [p1["id"]],
                    "token_ids": [t1["id"]],
                    "mode": "local_only",
                    "purge_orphan_pages": True,
                    "reason": "Tách thử local",
                },
            )
            assert job1.status_code == 202, job1.text
            j1 = job1.json()
            assert j1["status"] == "completed"
            assert j1["succeeded_items"] == 1
            assert j1["results"][0]["page_purged"] is False

            # Re-syncing Token 1 must NOT re-attach excluded Page 1001
            sync_t1 = client.post(f"/api/v1/facebook/tokens/{t1['id']}/sync")
            assert sync_t1.status_code == 200, sync_t1.text
            pages_after_sync = client.get("/api/v1/analytics/pages").json()["pages"]
            p1_after = next(p for p in pages_after_sync if p["fb_page_id"] == "1001")
            assert [lt["token_id"] for lt in p1_after["linked_tokens"]] == [t2["id"]]
            assert p1_after["linked_tokens"][0]["priority"] == 1

            # 2. Detach p2 from ALL tokens (local_only + purge_orphan_pages=True) -> p2 purged cleanly
            job2 = client.post(
                "/api/v1/analytics/pages/detach?inline=true",
                json={
                    "page_ids": [p2["id"]],
                    "token_ids": None,
                    "mode": "local_only",
                    "purge_orphan_pages": True,
                },
            )
            assert job2.status_code == 202, job2.text
            j2 = job2.json()
            assert j2["succeeded_items"] == 2
            assert any(r["page_purged"] is True for r in j2["results"])

            remaining_pages = client.get("/api/v1/analytics/pages").json()["pages"]
            assert [p["fb_page_id"] for p in remaining_pages] == ["1001"]
    finally:
        app.dependency_overrides.clear()


def test_detach_pages_meta_and_local_with_bm_admin_and_circuit_breaker() -> None:
    import json as _json
    from app.core.meta_rate_guard import UsageSnapshot, reset_guard_state
    from app.core.security import encrypt_secret, hash_secret
    from app.modules.facebook.bm_client import get_bm_client
    from app.modules.facebook.graph_client import MetaGraphError
    from app.modules.facebook.models import FbBmConnection, FbBmPage, FbBmSystemUser

    reset_guard_state()

    class FourPageGraphSetup(FakeGraphForSetup):
        def __init__(self) -> None:
            self.pages = [
                MetaManagedPage(
                    fb_page_id=f"300{i}",
                    name=f"Page BM {i}",
                    access_token=f"ptok_300{i}",
                    followers_count=1000 * i,
                    fan_count=900 * i,
                    tasks=["MANAGE", "CREATE_CONTENT", "ANALYZE"],
                )
                for i in range(1, 5)
            ]

    class FakeBmUnassignClient:
        def __init__(self, fail_on_page_id: str | None = None) -> None:
            self.calls: list[tuple[str, str, str, str | None]] = []
            self.fail_on_page_id = fail_on_page_id

        async def remove_page_assigned_user(
            self,
            admin_token: str,
            fb_page_id: str,
            system_user_id: str,
            *,
            business_id: str | None = None,
        ):
            self.calls.append((admin_token, fb_page_id, system_user_id, business_id))
            if self.fail_on_page_id and fb_page_id == self.fail_on_page_id:
                raise MetaGraphError(
                    "It looks like you were misusing this feature by going too fast. Temporarily blocked.",
                    code=368,
                    status_code=400,
                )
            return True, UsageSnapshot(max_pct=12.0, call_count=12.0)

    fake_setup = FourPageGraphSetup()
    fake_analytics = FakeAnalyticsClient()
    fake_bm = FakeBmUnassignClient(fail_on_page_id="3002")
    client, SessionLocal = _build_client(fake_setup, fake_analytics)
    app.dependency_overrides[get_bm_client] = lambda: fake_bm

    try:
        with client:
            tok = client.post(
                "/api/v1/facebook/tokens",
                json={"name": "Tok BM SU", "access_token": "EAA_BM_SU_TOKEN_9901"},
            ).json()["token"]
            su_id = tok["fb_user_id"]
            assert su_id == "su_9901"

            # Seed BM Admin connection owning this System User and all 4 pages
            with SessionLocal() as db:
                bm = FbBmConnection(
                    name="BM Chính Test",
                    business_id="999000111",
                    business_name="BM Chính Test",
                    admin_fb_user_id="admin_su_1",
                    admin_fb_user_name="Admin SU",
                    admin_role="ADMIN",
                    token_hash=hash_secret("EAA_ADMIN_BM_SECRET_TOKEN"),
                    encrypted_token=encrypt_secret("EAA_ADMIN_BM_SECRET_TOKEN"),
                    masked_token="EAA_...OKEN",
                    granted_scopes_json=_json.dumps(["business_management"]),
                    status="active",
                    is_locked=False,
                )
                db.add(bm)
                db.flush()
                db.add(
                    FbBmSystemUser(
                        bm_id=bm.id,
                        fb_system_user_id=su_id,
                        name="SU 9901",
                        role="EMPLOYEE",
                        assigned_page_ids_json=_json.dumps(["3001", "3002", "3003", "3004"]),
                    )
                )
                for i in range(1, 5):
                    db.add(
                        FbBmPage(
                            bm_id=bm.id,
                            fb_page_id=f"300{i}",
                            name=f"Page BM {i}",
                            assigned_users_json=_json.dumps([{"user_id": su_id, "tasks": ["MANAGE"]}]),
                        )
                    )
                db.commit()

            pages = client.get("/api/v1/analytics/pages").json()["pages"]
            assert len(pages) == 4
            assert pages[0]["linked_tokens"][0]["can_remote_unassign"] is True
            assert "BM Admin: BM Chính Test" in (pages[0]["linked_tokens"][0]["remote_unassign_via"] or "")

            # Preview confirms all 4 pairs support Meta remote unassign via BM Admin
            prev = client.post(
                "/api/v1/analytics/pages/detach/preview",
                json={"page_ids": [p["id"] for p in pages]},
            ).json()
            assert prev["remote_supported_pairs"] == 4
            assert prev["local_only_pairs"] == 0
            assert prev["estimated_seconds_safe"] > 0

            # Run detach across all 4 pages: 3001 OK, 3002 hits #368 -> Circuit Breaker skips 3003 & 3004!
            res = client.post(
                "/api/v1/analytics/pages/detach?inline=true",
                json={
                    "page_ids": [p["id"] for p in pages],
                    "mode": "meta_and_local",
                    "pace_preset": "safe",
                    "purge_orphan_pages": True,
                },
            )
            assert res.status_code == 202, res.text
            job = res.json()
            assert job["succeeded_items"] == 1
            assert job["failed_items"] == 1
            assert job["skipped_items"] == 2
            assert len(fake_bm.calls) == 2
            assert fake_bm.calls[0] == ("EAA_ADMIN_BM_SECRET_TOKEN", "3001", su_id, "999000111")
            assert fake_bm.calls[1] == ("EAA_ADMIN_BM_SECRET_TOKEN", "3002", su_id, "999000111")
            assert "circuit breaker" in (job["error_summary"] or "").lower()

            # Page 3001 was detached & purged; 3002/3003/3004 remain intact
            after_pages = client.get("/api/v1/analytics/pages").json()["pages"]
            assert sorted(p["fb_page_id"] for p in after_pages) == ["3002", "3003", "3004"]

            # Local BM cache also removed 3001 from su_9901 without needing another Meta scan
            with SessionLocal() as db:
                bsu = db.execute(select(FbBmSystemUser).where(FbBmSystemUser.fb_system_user_id == su_id)).scalar_one()
                assert "3001" not in _json.loads(bsu.assigned_page_ids_json)
                assert "3002" in _json.loads(bsu.assigned_page_ids_json)
    finally:
        app.dependency_overrides.clear()
        reset_guard_state()


def test_detach_pages_with_remove_from_bm_and_non_fatal_ig_error() -> None:
    import json as _json
    from app.core.meta_rate_guard import UsageSnapshot, reset_guard_state
    from app.core.security import encrypt_secret, hash_secret
    from app.modules.facebook.bm_client import get_bm_client
    from app.modules.facebook.graph_client import MetaGraphError
    from app.modules.facebook.models import FbBmConnection, FbBmPage, FbBmSystemUser

    reset_guard_state()

    class TwoPageGraphSetup(FakeGraphForSetup):
        def __init__(self) -> None:
            self.pages = [
                MetaManagedPage(
                    fb_page_id="4001",
                    name="Page Owned IG",
                    access_token="ptok_4001",
                    followers_count=5000,
                    fan_count=4500,
                    tasks=["MANAGE", "CREATE_CONTENT", "ANALYZE"],
                ),
                MetaManagedPage(
                    fb_page_id="4002",
                    name="Page Client Clean",
                    access_token="ptok_4002",
                    followers_count=3000,
                    fan_count=2800,
                    tasks=["MANAGE", "CREATE_CONTENT", "ANALYZE"],
                ),
            ]

    class FakeBmRemoveClient:
        def __init__(self) -> None:
            self.events: list[tuple[str, str]] = []

        async def remove_page_assigned_user(
            self,
            admin_token: str,
            fb_page_id: str,
            system_user_id: str,
            *,
            business_id: str | None = None,
        ):
            self.events.append(("unassign", fb_page_id))
            return True, UsageSnapshot(max_pct=10.0, call_count=10.0)

        async def remove_page_from_business(
            self,
            admin_token: str,
            business_id: str,
            fb_page_id: str,
        ):
            self.events.append(("bm_remove", fb_page_id))
            if fb_page_id == "4001":
                raise MetaGraphError(
                    "This Page can't be removed because it's already linked to an Instagram business profile.",
                    code=42001,
                    status_code=400,
                )
            return True, UsageSnapshot(max_pct=15.0, call_count=15.0)

    fake_setup = TwoPageGraphSetup()
    fake_analytics = FakeAnalyticsClient()
    fake_bm = FakeBmRemoveClient()
    client, SessionLocal = _build_client(fake_setup, fake_analytics)
    app.dependency_overrides[get_bm_client] = lambda: fake_bm

    try:
        with client:
            tok = client.post(
                "/api/v1/facebook/tokens",
                json={"name": "Tok BM Remove", "access_token": "EAA_BM_RM_TOKEN_8801"},
            ).json()["token"]
            su_id = tok["fb_user_id"]

            with SessionLocal() as db:
                bm = FbBmConnection(
                    name="BM Remove Test",
                    business_id="777000111",
                    business_name="BM Remove Test",
                    admin_fb_user_id="admin_su_rm",
                    admin_fb_user_name="Admin RM",
                    admin_role="ADMIN",
                    token_hash=hash_secret("EAA_ADMIN_RM_SECRET"),
                    encrypted_token=encrypt_secret("EAA_ADMIN_RM_SECRET"),
                    masked_token="EAA_...CRET",
                    granted_scopes_json=_json.dumps(["business_management"]),
                    status="active",
                    is_locked=False,
                )
                db.add(bm)
                db.flush()
                db.add(
                    FbBmSystemUser(
                        bm_id=bm.id,
                        fb_system_user_id=su_id,
                        name="SU 8801",
                        role="EMPLOYEE",
                        assigned_page_ids_json=_json.dumps(["4001", "4002"]),
                    )
                )
                db.add(
                    FbBmPage(
                        bm_id=bm.id,
                        fb_page_id="4001",
                        name="Page Owned IG",
                        ownership_type="owned",
                        assigned_users_json=_json.dumps([{"user_id": su_id, "tasks": ["MANAGE"]}]),
                    )
                )
                db.add(
                    FbBmPage(
                        bm_id=bm.id,
                        fb_page_id="4002",
                        name="Page Client Clean",
                        ownership_type="client",
                        assigned_users_json=_json.dumps([{"user_id": su_id, "tasks": ["MANAGE"]}]),
                    )
                )
                db.commit()

            pages = sorted(
                client.get("/api/v1/analytics/pages").json()["pages"],
                key=lambda p: p["fb_page_id"],
            )
            p_ids = [p["id"] for p in pages]

            # 1. Preview exposes BM metadata & owned count
            prev = client.post("/api/v1/analytics/pages/detach/preview", json={"page_ids": p_ids}).json()
            assert prev["bm_removable_pages_count"] == 2
            assert prev["bm_owned_pages_count"] == 1
            by_fb = {p["fb_page_id"]: p for p in prev["pages"]}
            assert by_fb["4001"]["bm_ownership_type"] == "owned"
            assert by_fb["4002"]["bm_ownership_type"] == "client"
            assert by_fb["4001"]["business_id"] == "777000111"

            # 2. Validation rejects local_only + remove_from_bm=True
            bad = client.post(
                "/api/v1/analytics/pages/detach?inline=true",
                json={"page_ids": p_ids, "mode": "local_only", "remove_from_bm": True},
            )
            assert bad.status_code == 400

            # 3. Execute meta_and_local + remove_from_bm=True
            res = client.post(
                "/api/v1/analytics/pages/detach?inline=true",
                json={
                    "page_ids": p_ids,
                    "mode": "meta_and_local",
                    "remove_from_bm": True,
                    "pace_preset": "safe",
                    "purge_orphan_pages": True,
                },
            )
            assert res.status_code == 202, res.text
            job = res.json()
            assert job["remove_from_bm"] is True
            assert job["total_items"] == 4
            assert job["succeeded_items"] == 3  # 4001 unassign, 4002 unassign, 4002 bm_remove
            assert job["failed_items"] == 1     # 4001 bm_remove (#42001)
            assert job["skipped_items"] == 0    # #42001 did NOT trip Circuit Breaker!

            # Order per page: unassign -> bm_remove
            assert fake_bm.events == [
                ("unassign", "4002"),
                ("bm_remove", "4002"),
                ("unassign", "4001"),
                ("bm_remove", "4001"),
            ] or fake_bm.events == [
                ("unassign", "4001"),
                ("bm_remove", "4001"),
                ("unassign", "4002"),
                ("bm_remove", "4002"),
            ]

            bm_results = {r["fb_page_id"]: r for r in job["results"] if r["action_type"] == "bm_remove"}
            assert bm_results["4001"]["status"] == "failed"
            assert bm_results["4001"]["error_code"] == 42001
            assert bm_results["4001"]["business_id"] == "777000111"
            assert "Instagram" in bm_results["4001"]["message"]
            assert bm_results["4002"]["status"] == "succeeded"
            assert bm_results["4002"]["bm_removed"] is True

            # Local BM cache purged 4002 (succeeded), kept 4001 (failed BM remove)
            with SessionLocal() as db:
                rem_bm_pages = [p.fb_page_id for p in db.execute(select(FbBmPage)).scalars().all()]
                assert rem_bm_pages == ["4001"]
    finally:
        app.dependency_overrides.clear()
        reset_guard_state()

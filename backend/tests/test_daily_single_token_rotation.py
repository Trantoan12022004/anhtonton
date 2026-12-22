from datetime import datetime, timedelta, timezone
from pathlib import Path
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.core.database import Base, get_db
from app.core.meta_rate_guard import reset_guard_state
from app.core.security import encrypt_secret
from app.core.time_utils import gmt7_today_str, to_gmt7_date_str
from app.main import app
from app.modules.analytics.models import FbPageState, FbReel
from app.modules.autopost.models import AutoPostItem
from app.modules.autopost.publisher import PublishedReelResult, get_reels_publisher
from app.modules.content.models import ContentItem
from app.modules.facebook.graph_client import MetaGraphError
from app.modules.facebook.models import FbPage, FbToken, FbTokenPage


def _setup_env(tmp_path: Path):
    reset_guard_state()
    db_path = tmp_path / "daily_single_token.db"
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


def _seed_cluster(
    TestingSession,
    tmp_path: Path,
    *,
    prefix: str = "C1",
    num_tokens: int = 4,
    num_pages: int = 4,
    num_contents: int = 12,
) -> dict:
    with TestingSession() as db:
        tokens = []
        for idx in range(1, num_tokens + 1):
            t = FbToken(
                name=f"{prefix}_Tok_{idx}",
                token_hash=f"hash_{prefix}_tok_{idx}",
                masked_token=f"EAA...{prefix}_{idx}",
                encrypted_token=encrypt_secret(f"EAA_USER_{prefix}_{idx}"),
                status="active",
                is_locked=False,
            )
            db.add(t)
            db.flush()
            tokens.append(t)

        pages = []
        for p_idx in range(1, num_pages + 1):
            p = FbPage(fb_page_id=f"fb_{prefix}_p_{p_idx}", name=f"{prefix} Page {p_idx}")
            db.add(p)
            db.flush()
            db.add(FbPageState(page_id=p.id))
            pages.append(p)

            for t_rank, tok in enumerate(tokens, start=1):
                db.add(
                    FbTokenPage(
                        token_id=tok.id,
                        page_id=p.id,
                        encrypted_page_access_token=encrypt_secret(f"ptok_{prefix}_{t_rank}_p{p_idx}"),
                        is_enabled=True,
                        priority=t_rank,
                    )
                )

        contents = []
        for c_idx in range(1, num_contents + 1):
            vf = tmp_path / f"{prefix}_clip_{c_idx}.mp4"
            vf.write_bytes(f"video-{prefix}-{c_idx}".encode())
            ci = ContentItem(
                title=f"{prefix} Clip {c_idx}",
                video_path=str(vf),
                caption=f"Cap {prefix} {c_idx}",
                status="ready",
            )
            db.add(ci)
            db.flush()
            contents.append(ci)

        db.commit()
        return {
            "token_ids": [t.id for t in tokens],
            "page_ids": [p.id for p in pages],
            "content_ids": [c.id for c in contents],
        }


def test_gmt7_date_rollover_boundary() -> None:
    # 2026-12-21 16:59:59 UTC == 2026-12-21 23:59:59 GMT+7
    before_midnight_vn = datetime(2026, 12, 21, 16, 59, 59, tzinfo=timezone.utc)
    # 2026-12-21 17:00:00 UTC == 2026-12-22 00:00:00 GMT+7
    after_midnight_vn = datetime(2026, 12, 21, 17, 0, 0, tzinfo=timezone.utc)
    assert to_gmt7_date_str(before_midnight_vn) == "2026-12-21"
    assert to_gmt7_date_str(after_midnight_vn) == "2026-12-22"


def test_daily_single_token_rotates_one_token_per_campaign_per_day_and_blocks_when_exhausted(
    tmp_path: Path,
) -> None:
    calls: list[tuple[str, str]] = []

    class RecordingPublisher:
        async def publish_reel(
            self,
            page_access_token: str,
            fb_page_id: str,
            video_path: Path,
            description: str,
            *,
            is_ai_generated: bool = False,
            defer_368_breaker: bool = False,
            on_progress=None,
        ) -> PublishedReelResult:
            calls.append((page_access_token, fb_page_id))
            return PublishedReelResult(
                fb_reel_id=f"reel_{len(calls)}",
                fb_post_id=f"post_{len(calls)}",
                permalink_url=f"https://www.facebook.com/reel/reel_{len(calls)}",
            )

        async def post_first_comment(self, *args, **kwargs) -> str:
            return "cmt_ok"

        async def aclose(self) -> None:
            return None

    client, TestingSession, engine = _setup_env(tmp_path)
    app.dependency_overrides[get_reels_publisher] = lambda: RecordingPublisher()
    try:
        seeded = _seed_cluster(TestingSession, tmp_path, num_tokens=3, num_pages=2, num_contents=10)
        res_s = client.put(
            "/api/v1/autopost/settings",
            json={
                "token_distribution_mode": "daily_single_token",
                "default_cooldown_hours": 0,
                "auto_set_avatar_on_first_post": False,
                "max_posts_per_token_per_hour": 0,
            },
        )
        assert res_s.status_code == 200
        assert res_s.json()["token_distribution_mode"] == "daily_single_token"

        today_gmt7 = gmt7_today_str()

        # Run 3 separate campaigns on the same GMT+7 day -> each must use a DISTINCT single token
        used_tokens_by_campaign: list[set[int]] = []
        for round_idx in range(3):
            c_offset = round_idx * 2
            res = client.post(
                "/api/v1/autopost/campaigns?inline=true",
                json={
                    "name": f"Daily Round {round_idx + 1}",
                    "pairs": [
                        {"page_id": seeded["page_ids"][0], "content_item_id": seeded["content_ids"][c_offset]},
                        {"page_id": seeded["page_ids"][1], "content_item_id": seeded["content_ids"][c_offset + 1]},
                    ],
                    "cooldown_hours": 0,
                    "comment_enabled": False,
                },
            )
            assert res.status_code == 201, res.text
            camp = res.json()
            assert camp["status"] == "completed"
            tids = {it["token_id"] for it in camp["items"]}
            assert len(tids) == 1, f"Expected 1 single token per campaign, got {tids}"
            used_tokens_by_campaign.append(tids)

        # Verify all 3 rounds used 3 distinct tokens in priority/LRU order
        assert [next(iter(s)) for s in used_tokens_by_campaign] == seeded["token_ids"]

        # Verify all 3 tokens are stamped with today's GMT+7 date
        toks_res = client.get("/api/v1/facebook/tokens")
        assert toks_res.status_code == 200
        toks_json = toks_res.json()
        assert all(t["used_today"] is True for t in toks_json)
        assert all(t["last_auto_post_date"] == today_gmt7 for t in toks_json)

        # 4th campaign on the SAME day without override -> Preview blocks & Create returns 409!
        prev_res = client.post(
            "/api/v1/autopost/campaigns/preview",
            json={
                "page_ids": seeded["page_ids"],
                "content_item_ids": seeded["content_ids"][6:8],
                "comment_enabled": False,
            },
        )
        assert prev_res.status_code == 200
        assert prev_res.json()["ready_count"] == 0
        assert prev_res.json()["blocked_count"] == 2
        assert "GMT+7" in (prev_res.json()["rows"][0]["warning"] or "")

        blocked_create = client.post(
            "/api/v1/autopost/campaigns?inline=true",
            json={
                "name": "Round 4 Blocked",
                "pairs": [
                    {"page_id": seeded["page_ids"][0], "content_item_id": seeded["content_ids"][6]},
                ],
                "cooldown_hours": 0,
                "comment_enabled": False,
            },
        )
        assert blocked_create.status_code == 409

        # Explicit preferred_token_id override MUST work even when all tokens are used today
        override_res = client.post(
            "/api/v1/autopost/campaigns?inline=true",
            json={
                "name": "Round 4 Override",
                "preferred_token_id": seeded["token_ids"][0],
                "pairs": [
                    {"page_id": seeded["page_ids"][0], "content_item_id": seeded["content_ids"][6]},
                ],
                "cooldown_hours": 0,
                "comment_enabled": False,
            },
        )
        assert override_res.status_code == 201, override_res.text
        assert override_res.json()["items"][0]["token_id"] == seeded["token_ids"][0]

        # Reset single token daily usage via API -> unblocks automatic selection for that token
        reset_one = client.post(f"/api/v1/facebook/tokens/{seeded['token_ids'][1]}/reset-daily-usage")
        assert reset_one.status_code == 200
        assert reset_one.json()["reset_count"] == 1

        after_reset = client.post(
            "/api/v1/autopost/campaigns?inline=true",
            json={
                "name": "Round 5 After Reset",
                "pairs": [
                    {"page_id": seeded["page_ids"][1], "content_item_id": seeded["content_ids"][7]},
                ],
                "cooldown_hours": 0,
                "comment_enabled": False,
            },
        )
        assert after_reset.status_code == 201, after_reset.text
        assert after_reset.json()["items"][0]["token_id"] == seeded["token_ids"][1]

        # Bulk reset clears all remaining used_today flags
        reset_all = client.post("/api/v1/facebook/tokens/reset-daily-usage")
        assert reset_all.status_code == 200
        assert reset_all.json()["reset_count"] == 3
        toks_after = client.get("/api/v1/facebook/tokens").json()
        assert all(t["used_today"] is False for t in toks_after)
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_daily_single_token_picks_longest_rested_lru_across_days(tmp_path: Path) -> None:
    client, TestingSession, engine = _setup_env(tmp_path)
    try:
        seeded = _seed_cluster(TestingSession, tmp_path, num_tokens=4, num_pages=2, num_contents=4)
        client.put(
            "/api/v1/autopost/settings",
            json={"token_distribution_mode": "daily_single_token"},
        )
        # Seed historical GMT+7 dates: Tok #3 rested longest (5 days ago)
        today_dt = datetime.now(timezone(timedelta(hours=7)))
        with TestingSession() as db:
            dates = [
                (today_dt - timedelta(days=1)).strftime("%Y-%m-%d"),  # Tok 1: yesterday
                (today_dt - timedelta(days=2)).strftime("%Y-%m-%d"),  # Tok 2: 2d ago
                (today_dt - timedelta(days=5)).strftime("%Y-%m-%d"),  # Tok 3: 5d ago (oldest!)
                (today_dt - timedelta(days=3)).strftime("%Y-%m-%d"),  # Tok 4: 3d ago
            ]
            for tid, dstr in zip(seeded["token_ids"], dates):
                tok = db.get(FbToken, tid)
                assert tok is not None
                tok.last_auto_post_date = dstr
            db.commit()

        prev = client.post(
            "/api/v1/autopost/campaigns/preview",
            json={
                "page_ids": seeded["page_ids"],
                "content_item_ids": seeded["content_ids"][:2],
                "comment_enabled": False,
            },
        )
        assert prev.status_code == 200
        rows = prev.json()["rows"]
        assert len(rows) == 2
        assert all(r["ready"] is True for r in rows)
        # Both pages must pick Token #3 (longest rested)
        assert {r["token_id"] for r in rows} == {seeded["token_ids"][2]}
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_daily_single_token_failover_backs_to_next_alive_token_and_sticks(tmp_path: Path) -> None:
    published_calls: list[tuple[str, str]] = []

    class FailFirstTokenOnPage2Publisher:
        async def publish_reel(
            self,
            page_access_token: str,
            fb_page_id: str,
            video_path: Path,
            description: str,
            *,
            is_ai_generated: bool = False,
            defer_368_breaker: bool = False,
            on_progress=None,
        ) -> PublishedReelResult:
            # Token #1 works on page 1, then dies (#190 expired) on page 2
            if "_1_" in page_access_token and fb_page_id.endswith("_p_2"):
                raise MetaGraphError(
                    "Error validating access token: Session has expired.",
                    code=190,
                    subcode=463,
                )
            published_calls.append((page_access_token, fb_page_id))
            return PublishedReelResult(
                fb_reel_id=f"reel_{len(published_calls)}",
                fb_post_id=f"post_{len(published_calls)}",
                permalink_url=f"https://www.facebook.com/reel/reel_{len(published_calls)}",
            )

        async def post_first_comment(self, *args, **kwargs) -> str:
            return "cmt_ok"

        async def aclose(self) -> None:
            return None

    client, TestingSession, engine = _setup_env(tmp_path)
    app.dependency_overrides[get_reels_publisher] = lambda: FailFirstTokenOnPage2Publisher()
    try:
        seeded = _seed_cluster(TestingSession, tmp_path, num_tokens=4, num_pages=4, num_contents=4)
        client.put(
            "/api/v1/autopost/settings",
            json={
                "token_distribution_mode": "daily_single_token",
                "default_cooldown_hours": 0,
                "auto_set_avatar_on_first_post": False,
                "max_posts_per_token_per_hour": 0,
            },
        )
        res = client.post(
            "/api/v1/autopost/campaigns?inline=true",
            json={
                "name": "Failover Sticky Test",
                "pairs": [
                    {"page_id": seeded["page_ids"][i], "content_item_id": seeded["content_ids"][i]}
                    for i in range(4)
                ],
                "cooldown_hours": 0,
                "comment_enabled": False,
            },
        )
        assert res.status_code == 201, res.text
        camp = res.json()
        assert camp["status"] == "completed"
        item_tokens = [it["token_id"] for it in camp["items"]]
        # Page 1 used Token #1; Token #1 died on Page 2 -> failed over to Token #2 and STUCK to Token #2 for Pages 2, 3, 4!
        assert item_tokens == [
            seeded["token_ids"][0],
            seeded["token_ids"][1],
            seeded["token_ids"][1],
            seeded["token_ids"][1],
        ]
        # Tokens #3 and #4 must remain completely untouched
        with TestingSession() as db:
            t1 = db.get(FbToken, seeded["token_ids"][0])
            t2 = db.get(FbToken, seeded["token_ids"][1])
            t3 = db.get(FbToken, seeded["token_ids"][2])
            t4 = db.get(FbToken, seeded["token_ids"][3])
            assert t1 is not None and t1.is_locked is True
            assert t2 is not None and t2.is_locked is False and t2.last_auto_post_date == gmt7_today_str()
            assert t3 is not None and t3.last_auto_post_date is None
            assert t4 is not None and t4.last_auto_post_date is None
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_daily_single_token_does_not_switch_token_on_hourly_quota_and_supports_two_clusters(
    tmp_path: Path,
) -> None:
    calls: list[tuple[str, str]] = []

    class RecordingPublisher:
        async def publish_reel(
            self,
            page_access_token: str,
            fb_page_id: str,
            video_path: Path,
            description: str,
            *,
            is_ai_generated: bool = False,
            defer_368_breaker: bool = False,
            on_progress=None,
        ) -> PublishedReelResult:
            calls.append((page_access_token, fb_page_id))
            return PublishedReelResult(
                fb_reel_id=f"reel_{len(calls)}",
                fb_post_id=f"post_{len(calls)}",
                permalink_url=f"https://www.facebook.com/reel/reel_{len(calls)}",
            )

        async def post_first_comment(self, *args, **kwargs) -> str:
            return "cmt_ok"

        async def aclose(self) -> None:
            return None

    client, TestingSession, engine = _setup_env(tmp_path)
    app.dependency_overrides[get_reels_publisher] = lambda: RecordingPublisher()
    try:
        c1 = _seed_cluster(TestingSession, tmp_path, prefix="A", num_tokens=3, num_pages=2, num_contents=2)
        c2 = _seed_cluster(TestingSession, tmp_path, prefix="B", num_tokens=3, num_pages=2, num_contents=2)

        # Hourly limit = 1 post/hour: in daily_single_token mode, it MUST NOT wake a 2nd token!
        client.put(
            "/api/v1/autopost/settings",
            json={
                "token_distribution_mode": "daily_single_token",
                "default_cooldown_hours": 0,
                "auto_set_avatar_on_first_post": False,
                "max_posts_per_token_per_hour": 1,
            },
        )
        res = client.post(
            "/api/v1/autopost/campaigns?inline=true",
            json={
                "name": "Two Clusters + Hourly Quota",
                "pairs": [
                    {"page_id": c1["page_ids"][0], "content_item_id": c1["content_ids"][0]},
                    {"page_id": c1["page_ids"][1], "content_item_id": c1["content_ids"][1]},
                    {"page_id": c2["page_ids"][0], "content_item_id": c2["content_ids"][0]},
                    {"page_id": c2["page_ids"][1], "content_item_id": c2["content_ids"][1]},
                ],
                "cooldown_hours": 0,
                "comment_enabled": False,
            },
        )
        assert res.status_code == 201, res.text
        items = res.json()["items"]
        assert [it["token_id"] for it in items] == [
            c1["token_ids"][0],
            c1["token_ids"][0],
            c2["token_ids"][0],
            c2["token_ids"][0],
        ]
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_per_campaign_token_mode_override_for_new_post_and_bulk_top_views(tmp_path: Path) -> None:
    calls: list[tuple[str, str]] = []

    class RecordingPublisher:
        async def publish_reel(
            self,
            page_access_token: str,
            fb_page_id: str,
            video_path: Path,
            description: str,
            *,
            is_ai_generated: bool = False,
            defer_368_breaker: bool = False,
            on_progress=None,
        ) -> PublishedReelResult:
            calls.append((page_access_token, fb_page_id))
            return PublishedReelResult(
                fb_reel_id=f"reel_{len(calls)}",
                fb_post_id=f"post_{len(calls)}",
                permalink_url=f"https://www.facebook.com/reel/reel_{len(calls)}",
            )

        async def post_first_comment(self, *args, **kwargs) -> str:
            return "cmt_ok"

        async def aclose(self) -> None:
            return None

    client, TestingSession, engine = _setup_env(tmp_path)
    app.dependency_overrides[get_reels_publisher] = lambda: RecordingPublisher()
    try:
        seeded = _seed_cluster(TestingSession, tmp_path, prefix="OV", num_tokens=3, num_pages=3, num_contents=6)

        # Keep global settings at default "round_robin" (just like existing user DB!)
        client.put(
            "/api/v1/autopost/settings",
            json={
                "token_distribution_mode": "round_robin",
                "default_cooldown_hours": 0,
                "auto_set_avatar_on_first_post": False,
                "max_posts_per_token_per_hour": 0,
            },
        )

        # 1) New Post with explicit per-campaign token_distribution_mode="daily_single_token"
        prev_daily = client.post(
            "/api/v1/autopost/campaigns/preview",
            json={
                "token_distribution_mode": "daily_single_token",
                "page_ids": seeded["page_ids"],
                "content_item_ids": seeded["content_ids"][:3],
                "comment_enabled": False,
            },
        )
        assert prev_daily.status_code == 200
        assert prev_daily.json()["token_distribution_mode"] == "daily_single_token"
        assert {r["token_id"] for r in prev_daily.json()["rows"]} == {seeded["token_ids"][0]}

        camp_daily = client.post(
            "/api/v1/autopost/campaigns?inline=true",
            json={
                "name": "Override Daily",
                "token_distribution_mode": "daily_single_token",
                "pairs": [
                    {"page_id": seeded["page_ids"][i], "content_item_id": seeded["content_ids"][i]}
                    for i in range(3)
                ],
                "cooldown_hours": 0,
                "comment_enabled": False,
            },
        )
        assert camp_daily.status_code == 201, camp_daily.text
        assert camp_daily.json()["token_distribution_mode"] == "daily_single_token"
        assert {it["token_id"] for it in camp_daily.json()["items"]} == {seeded["token_ids"][0]}

        # Seed FbReel for all 3 pages so Bulk Top View preview & create work with local videos
        with TestingSession() as db:
            for i, pid in enumerate(seeded["page_ids"]):
                ci = db.get(ContentItem, seeded["content_ids"][i])
                assert ci is not None
                ci.owner_page_id = pid
                ci.source_reels_url = f"https://www.facebook.com/reel/top_ov_{i}"
                db.add(
                    FbReel(
                        page_id=pid,
                        fb_reel_id=f"top_ov_{i}",
                        description=f"Top Reel {i}",
                        permalink_url=f"https://www.facebook.com/reel/top_ov_{i}",
                        views=10000 + i * 500,
                    )
                )
            db.commit()

        # 2) Bulk Top View preview with "daily_single_token" MUST skip Token #1 (used today) and pick ONLY Token #2!
        tv_prev_daily = client.post(
            "/api/v1/autopost/repost/bulk-top-views/preview",
            json={
                "token_distribution_mode": "daily_single_token",
                "period": "all",
            },
        )
        assert tv_prev_daily.status_code == 200
        assert tv_prev_daily.json()["token_distribution_mode"] == "daily_single_token"
        assert {r["token_id"] for r in tv_prev_daily.json()["rows"]} == {seeded["token_ids"][1]}
        assert all(r["token_name"] == "OV_Tok_2" for r in tv_prev_daily.json()["rows"])

        # 3) Bulk Top View preview with "round_robin" spreads across multiple tokens
        tv_prev_rr = client.post(
            "/api/v1/autopost/repost/bulk-top-views/preview",
            json={
                "token_distribution_mode": "round_robin",
                "period": "all",
            },
        )
        assert tv_prev_rr.status_code == 200
        assert len({r["token_id"] for r in tv_prev_rr.json()["rows"]}) >= 2

        # 4) Execute Bulk Top View with "daily_single_token" -> ALL 3 pages publish with ONLY Token #2!
        tv_run = client.post(
            "/api/v1/autopost/repost/bulk-top-views?inline=true",
            json={
                "token_distribution_mode": "daily_single_token",
                "period": "all",
                "cooldown_hours": 0,
                "comment_enabled": False,
            },
        )
        assert tv_run.status_code == 201, tv_run.text
        assert tv_run.json()["token_distribution_mode"] == "daily_single_token"
        assert {it["token_id"] for it in tv_run.json()["items"]} == {seeded["token_ids"][1]}

        # 5) GET /targets?token_distribution_mode=daily_single_token shows Token #3 next
        tgt_daily = client.get("/api/v1/autopost/targets?token_distribution_mode=daily_single_token")
        assert tgt_daily.status_code == 200
        assert {p["primary_token_id"] for p in tgt_daily.json()["pages"]} == {seeded["token_ids"][2]}
    finally:
        app.dependency_overrides.clear()
        engine.dispose()

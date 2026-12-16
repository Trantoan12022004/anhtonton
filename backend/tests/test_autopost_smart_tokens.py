from datetime import datetime, timedelta, timezone
from pathlib import Path
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.core.database import Base, get_db
from app.core.meta_rate_guard import reset_guard_state
from app.core.security import encrypt_secret
from app.main import app
from app.modules.analytics.models import FbPageState
from app.modules.autopost.models import AutoPostCampaign, AutoPostItem
from app.modules.autopost.publisher import PublishedReelResult, get_reels_publisher
from app.modules.content.models import ContentItem
from app.modules.facebook.graph_client import MetaGraphError
from app.modules.facebook.models import FbPage, FbToken, FbTokenPage


def _setup_env(tmp_path: Path):
    reset_guard_state()
    db_path = tmp_path / "smart_tokens.db"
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


def _seed_tokens_and_pages(
    TestingSession,
    tmp_path: Path,
    *,
    num_pages: int = 4,
    num_tokens: int = 2,
    single_token_page_indices: set[int] | None = None,
) -> dict:
    single_set = single_token_page_indices or set()
    with TestingSession() as db:
        tokens = []
        for idx in range(1, num_tokens + 1):
            t = FbToken(
                name=f"Token #{idx}",
                token_hash=f"hash_tok_{idx}",
                masked_token=f"EAA...{idx}",
                encrypted_token=encrypt_secret(f"EAA_USER_{idx}"),
                status="active",
                is_locked=False,
            )
            db.add(t)
            db.flush()
            tokens.append(t)

        pages = []
        contents = []
        for p_idx in range(1, num_pages + 1):
            p = FbPage(fb_page_id=f"fb_p_{p_idx}", name=f"Page {p_idx}")
            db.add(p)
            db.flush()
            db.add(FbPageState(page_id=p.id))
            pages.append(p)

            for t_rank, tok in enumerate(tokens, start=1):
                if p_idx in single_set and t_rank > 1:
                    continue
                db.add(
                    FbTokenPage(
                        token_id=tok.id,
                        page_id=p.id,
                        encrypted_page_access_token=encrypt_secret(f"ptok_{t_rank}_p{p_idx}"),
                        is_enabled=True,
                        priority=t_rank,
                    )
                )

            vf = tmp_path / f"clip_{p_idx}.mp4"
            vf.write_bytes(f"video-{p_idx}".encode())
            ci = ContentItem(
                title=f"Clip {p_idx}",
                video_path=str(vf),
                caption=f"Cap {p_idx}",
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


def test_round_robin_distributes_evenly_across_two_shared_tokens(tmp_path: Path) -> None:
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
                fb_reel_id=f"reel_{fb_page_id}",
                permalink_url=f"https://www.facebook.com/reel/reel_{fb_page_id}",
            )

        async def post_first_comment(self, *args, **kwargs) -> str:
            return "cmt_1"

        async def aclose(self) -> None:
            return None

    client, TestingSession, engine = _setup_env(tmp_path)
    app.dependency_overrides[get_reels_publisher] = lambda: RecordingPublisher()
    try:
        ids = _seed_tokens_and_pages(TestingSession, tmp_path, num_pages=4, num_tokens=2)
        # Ensure round_robin is default
        cfg = client.get("/api/v1/autopost/settings").json()
        assert cfg["token_distribution_mode"] == "round_robin"
        assert cfg["error_368_token_lock_threshold"] == 2

        pairs = [
            {"page_id": pid, "content_item_id": cid}
            for pid, cid in zip(ids["page_ids"], ids["content_ids"])
        ]
        res = client.post(
            "/api/v1/autopost/campaigns?inline=true",
            json={"pairs": pairs, "comment_enabled": False, "cooldown_hours": 0},
        )
        assert res.status_code == 201, res.text
        camp = res.json()
        assert camp["status"] == "completed"
        used_tokens = [it["token_id"] for it in camp["items"]]
        # 4 pages across 2 tokens -> exactly 2 each, alternating!
        assert used_tokens.count(ids["token_ids"][0]) == 2
        assert used_tokens.count(ids["token_ids"][1]) == 2
        assert used_tokens[0] != used_tokens[1]
    finally:
        reset_guard_state()
        app.dependency_overrides.clear()
        engine.dispose()


def test_quota_aware_failover_switches_to_free_token_immediately(tmp_path: Path) -> None:
    calls: list[tuple[str, str]] = []

    class RecordingPublisher:
        async def publish_reel(
            self, page_access_token: str, fb_page_id: str, video_path: Path, description: str, **kwargs
        ) -> PublishedReelResult:
            calls.append((page_access_token, fb_page_id))
            return PublishedReelResult(fb_reel_id=f"r_{fb_page_id}", permalink_url="https://fb.com/r")

        async def post_first_comment(self, *args, **kwargs) -> str:
            return "c1"

        async def aclose(self) -> None:
            return None

    client, TestingSession, engine = _setup_env(tmp_path)
    app.dependency_overrides[get_reels_publisher] = lambda: RecordingPublisher()
    try:
        ids = _seed_tokens_and_pages(TestingSession, tmp_path, num_pages=2, num_tokens=2)
        # Set priority_failover + cap 2 posts/hour/token, and pre-fill Token #1 with 2 posts in last 10m
        assert client.put(
            "/api/v1/autopost/settings",
            json={"token_distribution_mode": "priority_failover", "max_posts_per_token_per_hour": 2},
        ).status_code == 200
        with TestingSession() as db:
            dummy_camp = AutoPostCampaign(name="Past", status="completed", total_items=2, succeeded_items=2)
            db.add(dummy_camp)
            db.flush()
            now = datetime.now(timezone.utc)
            for idx in range(2):
                db.add(
                    AutoPostItem(
                        campaign_id=dummy_camp.id,
                        page_id=ids["page_ids"][0],
                        token_id=ids["token_ids"][0],
                        video_path="x.mp4",
                        status="published",
                        published_at=now - timedelta(minutes=10 - idx),
                    )
                )
            db.commit()

        res = client.post(
            "/api/v1/autopost/campaigns?inline=true",
            json={
                "pairs": [{"page_id": ids["page_ids"][1], "content_item_id": ids["content_ids"][1]}],
                "comment_enabled": False,
                "cooldown_hours": 0,
            },
        )
        assert res.status_code == 201, res.text
        camp = res.json()
        assert camp["status"] == "completed"
        # Token #1 was at hourly cap (2/2), so it automatically switched to free Token #2!
        assert camp["items"][0]["token_id"] == ids["token_ids"][1]
        assert calls[0][0].startswith("ptok_2_")
    finally:
        reset_guard_state()
        app.dependency_overrides.clear()
        engine.dispose()


def test_368_discrimination_page_level_vs_token_level_and_single_token_streak(tmp_path: Path) -> None:
    # Scenario A: Page 1 triggers #368 on BOTH Token #1 and Token #2 -> locks ONLY Page 1, BOTH tokens stay alive!
    class PageBlockedPublisher:
        async def publish_reel(
            self, page_access_token: str, fb_page_id: str, video_path: Path, description: str, **kwargs
        ) -> PublishedReelResult:
            if fb_page_id == "fb_p_1":
                raise MetaGraphError(
                    "For security reasons, your account has limited access to the site for a few days.",
                    code=368,
                    status_code=400,
                )
            return PublishedReelResult(fb_reel_id=f"ok_{fb_page_id}", permalink_url="https://fb.com/ok")

        async def post_first_comment(self, *args, **kwargs) -> str:
            return "c1"

        async def aclose(self) -> None:
            return None

    client, TestingSession, engine = _setup_env(tmp_path)
    app.dependency_overrides[get_reels_publisher] = lambda: PageBlockedPublisher()
    try:
        ids = _seed_tokens_and_pages(TestingSession, tmp_path, num_pages=2, num_tokens=2)
        res = client.post(
            "/api/v1/autopost/campaigns?inline=true",
            json={
                "pairs": [
                    {"page_id": ids["page_ids"][0], "content_item_id": ids["content_ids"][0]},
                    {"page_id": ids["page_ids"][1], "content_item_id": ids["content_ids"][1]},
                ],
                "comment_enabled": False,
                "cooldown_hours": 0,
            },
        )
        assert res.status_code == 201, res.text
        camp = res.json()
        assert camp["status"] == "partial"
        assert camp["items"][0]["status"] == "failed"
        assert camp["items"][0]["error_type"] == "page_error"
        assert camp["items"][1]["status"] == "published"

        with TestingSession() as db:
            # Both tokens MUST remain unlocked!
            assert db.get(FbToken, ids["token_ids"][0]).is_locked is False
            assert db.get(FbToken, ids["token_ids"][1]).is_locked is False
            # Page 1 MUST be locked as post_error!
            st1 = db.execute(select(FbPageState).where(FbPageState.page_id == ids["page_ids"][0])).scalar_one()
            assert st1.lock_type == "post_error"
    finally:
        reset_guard_state()
        app.dependency_overrides.clear()
        engine.dispose()

    # Scenario B (Elizabeth Brown case): Single-token page #1 hits #368 -> page isolated, token stays alive,
    # Page #2 succeeds -> streak reset! Then new campaign where 2 pages in a row hit #368 -> token locks!
    class ElizabethBrownPublisher:
        def __init__(self) -> None:
            self.block_pages: set[str] = {"fb_p_1"}

        async def publish_reel(
            self, page_access_token: str, fb_page_id: str, video_path: Path, description: str, **kwargs
        ) -> PublishedReelResult:
            if fb_page_id in self.block_pages:
                raise MetaGraphError(
                    "For security reasons, your account has limited access to the site for a few days.",
                    code=368,
                    status_code=400,
                )
            return PublishedReelResult(fb_reel_id=f"ok_{fb_page_id}", permalink_url="https://fb.com/ok")

        async def post_first_comment(self, *args, **kwargs) -> str:
            return "c1"

        async def aclose(self) -> None:
            return None

    pub_b = ElizabethBrownPublisher()
    (tmp_path / "sub_b").mkdir(parents=True, exist_ok=True)
    client2, TestingSession2, engine2 = _setup_env(tmp_path / "sub_b")
    app.dependency_overrides[get_reels_publisher] = lambda: pub_b
    try:
        ids2 = _seed_tokens_and_pages(
            TestingSession2, tmp_path / "sub_b", num_pages=4, num_tokens=1
        )
        # Round 1: Page 1 hits #368, Page 2 succeeds -> Token #1 stays unlocked!
        r1 = client2.post(
            "/api/v1/autopost/campaigns?inline=true",
            json={
                "pairs": [
                    {"page_id": ids2["page_ids"][0], "content_item_id": ids2["content_ids"][0]},
                    {"page_id": ids2["page_ids"][1], "content_item_id": ids2["content_ids"][1]},
                ],
                "comment_enabled": False,
                "cooldown_hours": 0,
            },
        )
        assert r1.status_code == 201, r1.text
        c1 = r1.json()
        assert c1["status"] == "partial"
        assert c1["items"][0]["error_type"] == "page_error"
        assert c1["items"][1]["status"] == "published"
        with TestingSession2() as db:
            assert db.get(FbToken, ids2["token_ids"][0]).is_locked is False

        # Round 2: Both Page 3 AND Page 4 hit #368 -> reaches threshold=2 -> Token #1 locks!
        pub_b.block_pages = {"fb_p_3", "fb_p_4"}
        r2 = client2.post(
            "/api/v1/autopost/campaigns?inline=true",
            json={
                "pairs": [
                    {"page_id": ids2["page_ids"][2], "content_item_id": ids2["content_ids"][2]},
                    {"page_id": ids2["page_ids"][3], "content_item_id": ids2["content_ids"][3]},
                ],
                "comment_enabled": False,
                "cooldown_hours": 0,
            },
        )
        assert r2.status_code == 201, r2.text
        c2 = r2.json()
        assert c2["status"] == "failed"
        assert c2["items"][0]["error_type"] == "page_error"
        assert c2["items"][1]["error_type"] == "token_error"
        with TestingSession2() as db:
            assert db.get(FbToken, ids2["token_ids"][0]).is_locked is True
    finally:
        reset_guard_state()
        app.dependency_overrides.clear()
        engine2.dispose()

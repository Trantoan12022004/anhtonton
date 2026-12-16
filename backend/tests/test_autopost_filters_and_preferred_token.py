import sys
from pathlib import Path
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.database import Base, get_db
from app.core.security import encrypt_secret
from app.main import app
from app.modules.analytics.models import FbPageState
from app.modules.autopost.publisher import PublishedReelResult, get_reels_publisher
from app.modules.content.models import ContentItem
from app.modules.facebook.graph_client import MetaGraphError
from app.modules.facebook.models import FbPage, FbToken, FbTokenPage


class FakePreferredTokenPublisher:
    def __init__(self, *, fail_tokens: set[str] | None = None) -> None:
        self.publish_calls: list[tuple[str, str]] = []
        self.fail_tokens = fail_tokens or set()

    async def publish_reel(
        self,
        page_access_token: str,
        fb_page_id: str,
        video_path: Path,
        description: str,
        **kwargs,
    ) -> PublishedReelResult:
        self.publish_calls.append((page_access_token, fb_page_id))
        if page_access_token in self.fail_tokens:
            raise MetaGraphError("Token expired", code=190, error_type="OAuthException")
        return PublishedReelResult(
            fb_reel_id=f"reel_{fb_page_id}_{len(self.publish_calls)}",
            permalink_url=f"https://www.facebook.com/reel/reel_{fb_page_id}",
            fb_post_id=f"{fb_page_id}_post_{len(self.publish_calls)}",
        )

    async def post_first_comment(self, *args, **kwargs) -> str:
        return "cmt_1"

    async def aclose(self) -> None:
        return None


def _setup_env(tmp_path: Path, *, fail_tokens: set[str] | None = None):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    fake_pub = FakePreferredTokenPublisher(fail_tokens=fail_tokens)

    def _override_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_reels_publisher] = lambda: fake_pub
    client = TestClient(app)

    video_file = tmp_path / "demo.mp4"
    video_file.write_bytes(b"\x00\x00\x00\x20ftypisom" + b"0" * 512)

    db = TestingSession()
    try:
        tok_primary = FbToken(
            name="Token Alpha (Chính)",
            token_hash="hash_alpha",
            encrypted_token=encrypt_secret("su_alpha"),
            masked_token="su_a...lpha",
            is_locked=False,
        )
        tok_backup = FbToken(
            name="Token Beta (Dự phòng)",
            token_hash="hash_beta",
            encrypted_token=encrypt_secret("su_beta"),
            masked_token="su_b...beta",
            is_locked=False,
        )
        page = FbPage(
            fb_page_id="page_high_view",
            name="Fanpage Triệu View",
            followers_count=45000,
            fan_count=42000,
        )
        db.add_all([tok_primary, tok_backup, page])
        db.flush()

        db.add_all(
            [
                FbTokenPage(
                    token_id=tok_primary.id,
                    page_id=page.id,
                    encrypted_page_access_token=encrypt_secret("ptok_alpha"),
                    priority=1,
                    is_enabled=True,
                ),
                FbTokenPage(
                    token_id=tok_backup.id,
                    page_id=page.id,
                    encrypted_page_access_token=encrypt_secret("ptok_beta"),
                    priority=2,
                    is_enabled=True,
                ),
            ]
        )
        db.add(
            FbPageState(
                page_id=page.id,
                reels_count=12,
                total_reel_views=250000,
                total_reel_engagements=8500,
                views_delta_24h=18500,
                viral_reels_count=3,
            )
        )
        ci = ContentItem(
            title="Video Test Ưu Tiên Token",
            video_path=str(video_file),
            caption="Test caption",
            first_chapter_url="",
            status="ready",
        )
        db.add(ci)
        db.commit()
        ids = {
            "tok_primary_id": tok_primary.id,
            "tok_backup_id": tok_backup.id,
            "page_id": page.id,
            "content_id": ci.id,
        }
    finally:
        db.close()

    return client, fake_pub, ids, engine


def test_autopost_targets_returns_tokens_and_view_metrics(tmp_path: Path) -> None:
    client, _pub, ids, engine = _setup_env(tmp_path)
    try:
        resp = client.get("/api/v1/autopost/targets")
        assert resp.status_code == 200, resp.text
        data = resp.json()

        token_names = [t["name"] for t in data["tokens"]]
        assert "Token Alpha (Chính)" in token_names
        assert "Token Beta (Dự phòng)" in token_names

        page = next(p for p in data["pages"] if p["id"] == ids["page_id"])
        assert sorted(page["linked_token_ids"]) == sorted(
            [ids["tok_primary_id"], ids["tok_backup_id"]]
        )
        assert page["total_reel_views"] == 250000
        assert page["views_delta_24h"] == 18500
        assert page["viral_reels_count"] == 3
        assert page["followers_count"] == 45000
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_preferred_token_id_prioritizes_backup_token_in_preview_and_publish(tmp_path: Path) -> None:
    client, fake_pub, ids, engine = _setup_env(tmp_path)
    try:
        # Preview with preferred_token_id = backup token (priority=2)
        prev = client.post(
            "/api/v1/autopost/campaigns/preview",
            json={
                "preferred_token_id": ids["tok_backup_id"],
                "page_ids": [ids["page_id"]],
                "content_item_ids": [ids["content_id"]],
                "comment_enabled": False,
            },
        )
        assert prev.status_code == 200, prev.text
        row = prev.json()["rows"][0]
        assert row["ready"] is True
        assert row["token_id"] == ids["tok_backup_id"]
        assert row["token_name"] == "Token Beta (Dự phòng)"
        assert row["backup_token_names"] == ["Token Alpha (Chính)"]

        # Create & execute inline -> must publish using ptok_beta!
        camp = client.post(
            "/api/v1/autopost/campaigns?inline=true",
            json={
                "preferred_token_id": ids["tok_backup_id"],
                "pairs": [{"page_id": ids["page_id"], "content_item_id": ids["content_id"]}],
                "comment_enabled": False,
                "delay_min_seconds": 0,
                "delay_max_seconds": 0,
            },
        )
        assert camp.status_code == 201, camp.text
        camp_data = camp.json()
        assert camp_data["status"] == "completed"
        assert camp_data["items"][0]["token_id"] == ids["tok_backup_id"]
        assert fake_pub.publish_calls == [("ptok_beta", "page_high_view")]
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_preferred_token_id_still_fails_over_when_preferred_token_errors(tmp_path: Path) -> None:
    client, fake_pub, ids, engine = _setup_env(tmp_path, fail_tokens={"ptok_beta"})
    try:
        camp = client.post(
            "/api/v1/autopost/campaigns?inline=true",
            json={
                "preferred_token_id": ids["tok_backup_id"],
                "pairs": [{"page_id": ids["page_id"], "content_item_id": ids["content_id"]}],
                "comment_enabled": False,
                "delay_min_seconds": 0,
                "delay_max_seconds": 0,
            },
        )
        assert camp.status_code == 201, camp.text
        camp_data = camp.json()
        assert camp_data["status"] == "completed"
        # First tried preferred ptok_beta (failed #190), then failed over to ptok_alpha!
        assert fake_pub.publish_calls == [
            ("ptok_beta", "page_high_view"),
            ("ptok_alpha", "page_high_view"),
        ]
        assert camp_data["items"][0]["token_id"] == ids["tok_primary_id"]
    finally:
        app.dependency_overrides.clear()
        engine.dispose()

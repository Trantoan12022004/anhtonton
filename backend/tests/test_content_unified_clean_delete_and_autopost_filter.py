from pathlib import Path
import sys
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import get_settings
from app.core.database import Base, get_db
from app.main import create_app
from app.modules.autopost.models import AutoPostCampaign, AutoPostItem
from app.modules.content.models import ContentSource
from app.modules.facebook.models import FbPage, FbToken, FbTokenPage
from app.modules.media.video_utils import thumbnail_cache_path


def _setup_env(tmp_path: Path, monkeypatch):
    db_file = tmp_path / "unified_test.db"
    media_dir = tmp_path / "media"
    app_data = tmp_path / "appdata"
    media_dir.mkdir(parents=True, exist_ok=True)
    app_data.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("MEDIA_DIR", str(media_dir))
    monkeypatch.setenv("APP_DATA_DIR", str(app_data))
    get_settings.cache_clear()

    engine = create_engine(
        f"sqlite:///{db_file.as_posix()}", connect_args={"check_same_thread": False}
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    app = create_app()

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    return app, TestingSessionLocal, media_dir


def test_unified_pagination_and_move_order(tmp_path: Path, monkeypatch):
    app, _session_factory, media_dir = _setup_env(tmp_path, monkeypatch)

    with TestClient(app) as client:
        proj = client.post("/api/v1/content/projects", json={"name": "Batch A"}).json()

        # Create 5 items + 2 waiting sources (total 7 unified entries)
        created_items = []
        for idx in range(1, 6):
            vf = media_dir / f"vid_{idx}.mp4"
            vf.write_bytes(f"video-{idx}".encode())
            res = client.post(
                "/api/v1/content",
                json={
                    "project_id": proj["id"] if idx <= 3 else None,
                    "title": f"Item {idx}",
                    "video_path": str(vf),
                    "preset_name": "Preset-X" if idx % 2 == 1 else "Preset-Y",
                    "batch_id": "b-01" if idx <= 2 else "b-02",
                    "origin_mode": "option2_auto" if idx <= 3 else "manual",
                },
            )
            assert res.status_code == 201
            created_items.append(res.json())

        for s_idx in range(1, 3):
            res_s = client.post(
                "/api/v1/content/sources",
                json={
                    "project_id": proj["id"] if s_idx == 1 else None,
                    "title": f"Waiting {s_idx}",
                    "origin_mode": "type2_caption_only",
                    "status": "waiting_video",
                },
            )
            assert res_s.status_code == 201

        # Page 1 (size 3)
        p1 = client.get("/api/v1/content/unified", params={"page": 1, "page_size": 3})
        assert p1.status_code == 200, p1.text
        d1 = p1.json()
        assert d1["total_filtered"] == 7
        assert d1["total_pages"] == 3
        assert d1["has_more"] is True
        assert len(d1["entries"]) == 3
        assert d1["summary"]["total"] == 7
        assert d1["summary"]["ready_count"] == 5
        assert d1["summary"]["waiting_count"] == 2
        assert d1["presets"] == ["Preset-X", "Preset-Y"]

        # Page 3 (size 3) -> last 1 entry (Waiting 2)
        p3 = client.get("/api/v1/content/unified", params={"page": 3, "page_size": 3})
        assert p3.status_code == 200
        d3 = p3.json()
        assert d3["page"] == 3
        assert d3["has_more"] is False
        assert len(d3["entries"]) == 1
        assert d3["entries"][0]["kind"] == "waiting_source"
        assert d3["entries"][0]["source"]["title"] == "Waiting 2"

        # Filter by project -> 3 items + 1 waiting source = 4
        pf = client.get(
            "/api/v1/content/unified",
            params={"project_id": str(proj["id"]), "page": 1, "page_size": 10},
        ).json()
        assert pf["total_filtered"] == 4
        assert pf["summary"]["total"] == 4

        # Move Item 2 up to top across global list
        move_res = client.post(
            "/api/v1/content/move-order",
            json={"kind": "item", "id": created_items[1]["id"], "direction": "up"},
        )
        assert move_res.status_code == 200
        after_move = client.get(
            "/api/v1/content/unified", params={"page": 1, "page_size": 3}
        ).json()
        assert after_move["entries"][0]["item"]["title"] == "Item 2"
        assert after_move["entries"][1]["item"]["title"] == "Item 1"


def test_clean_delete_removes_files_thumbs_empty_source_and_handles_autopost(
    tmp_path: Path, monkeypatch
):
    app, session_factory, media_dir = _setup_env(tmp_path, monkeypatch)
    cfg = get_settings()

    sample_file = media_dir / "sample_orig.mp4"
    v_a = media_dir / "render_a.mp4"
    v_b = media_dir / "render_b.mp4"
    sample_file.write_bytes(b"orig-sample-bytes")
    v_a.write_bytes(b"render-a-bytes")
    v_b.write_bytes(b"render-b-bytes")

    # Pre-create fake thumbnail files matching thumbnail_cache_path
    thumb_a = thumbnail_cache_path(v_a, cfg.resolved_thumbs_dir)
    thumb_a.write_bytes(b"jpg-a")
    thumb_sample = thumbnail_cache_path(sample_file, cfg.resolved_thumbs_dir)
    thumb_sample.write_bytes(b"jpg-sample")

    with TestClient(app) as client:
        src = client.post(
            "/api/v1/content/sources",
            json={
                "title": "Source Clean Test",
                "sample_video_path": str(sample_file),
                "origin_mode": "type2_caption_only",
            },
        ).json()

        att = client.post(
            f"/api/v1/content/sources/{src['id']}/attach-videos",
            json={"video_paths": [str(v_a), str(v_b)]},
        )
        assert att.status_code == 200
        item_a, item_b = att.json()["created_items"]

        # Delete first child cleanly -> v_a & thumb_a deleted, but sample_file & source survive for item_b
        del1 = client.delete(
            f"/api/v1/content/{item_a['id']}",
            params={
                "delete_video_file": "true",
                "delete_original_file": "true",
                "cleanup_empty_source": "true",
            },
        )
        assert del1.status_code == 200, del1.text
        d1 = del1.json()
        assert d1["deleted_files_count"] == 1
        assert d1["deleted_thumbs_count"] == 1
        assert d1["deleted_sources_count"] == 0
        assert not v_a.exists()
        assert not thumb_a.exists()
        assert sample_file.exists()
        assert v_b.exists()

        # Attach item_b to a pending AutoPostCampaign item and verify clean delete marks it skipped
        with session_factory() as db:
            page = FbPage(fb_page_id="pg_clean_1", name="Page Clean")
            db.add(page)
            db.flush()
            camp = AutoPostCampaign(name="Camp Clean", status="queued", total_items=1)
            db.add(camp)
            db.flush()
            ap_item = AutoPostItem(
                campaign_id=camp.id,
                page_id=page.id,
                content_item_id=item_b["id"],
                video_path=str(v_b),
                status="pending",
            )
            db.add(ap_item)
            db.commit()
            camp_id = camp.id
            ap_item_id = ap_item.id

        # Delete last child cleanly -> v_b, sample_file, thumb_sample, and empty ContentSource all gone
        del2 = client.delete(
            f"/api/v1/content/{item_b['id']}",
            params={
                "delete_video_file": "true",
                "delete_original_file": "true",
                "cleanup_empty_source": "true",
            },
        )
        assert del2.status_code == 200, del2.text
        d2 = del2.json()
        assert d2["deleted_sources_count"] == 1
        assert d2["deleted_files_count"] == 2
        assert not v_b.exists()
        assert not sample_file.exists()
        assert not thumb_sample.exists()

        with session_factory() as db:
            assert db.get(ContentSource, src["id"]) is None
            ap_after = db.get(AutoPostItem, ap_item_id)
            camp_after = db.get(AutoPostCampaign, camp_id)
            assert ap_after is not None and ap_after.status == "skipped"
            assert camp_after is not None and camp_after.skipped_items == 1


def test_autopost_preview_respects_content_classification_and_strategy(
    tmp_path: Path, monkeypatch
):
    app, session_factory, media_dir = _setup_env(tmp_path, monkeypatch)

    with TestClient(app) as client:
        p_alpha = client.post("/api/v1/content/projects", json={"name": "Alpha"}).json()
        p_beta = client.post("/api/v1/content/projects", json={"name": "Beta"}).json()

        for name, proj_id, preset in [
            ("Alpha Old", p_alpha["id"], "P1"),
            ("Beta Only", p_beta["id"], "P2"),
            ("Alpha New", p_alpha["id"], "P1"),
        ]:
            vf = media_dir / f"{name.replace(' ', '_')}.mp4"
            vf.write_bytes(b"video")
            r = client.post(
                "/api/v1/content",
                json={
                    "project_id": proj_id,
                    "title": name,
                    "video_path": str(vf),
                    "preset_name": preset,
                    "origin_mode": "option2_auto",
                },
            )
            assert r.status_code == 201

        with session_factory() as db:
            tok = FbToken(
                name="Token Test",
                token_hash="hash_test_token_123",
                encrypted_token="plain:EAAB_test_token",
                masked_token="EAAB...oken",
                status="active",
            )
            db.add(tok)
            db.flush()
            pg = FbPage(fb_page_id="fb_p_1", name="Target Page 1")
            db.add(pg)
            db.flush()
            db.add(
                FbTokenPage(
                    page_id=pg.id,
                    token_id=tok.id,
                    encrypted_page_access_token="plain:EAAB_page_token",
                    priority=1,
                )
            )
            db.commit()
            page_id = pg.id

        # Pick newest inside Project Alpha -> must pick "Alpha New"
        prev_newest = client.post(
            "/api/v1/autopost/campaigns/preview",
            json={
                "page_ids": [page_id],
                "content_project_id": str(p_alpha["id"]),
                "content_preset_name": "P1",
                "content_pick_strategy": "newest",
            },
        )
        assert prev_newest.status_code == 200, prev_newest.text
        rows_newest = prev_newest.json()["rows"]
        assert len(rows_newest) == 1
        assert rows_newest[0]["content_title"] == "Alpha New"

        # Pick from Project Beta -> must pick "Beta Only"
        prev_beta = client.post(
            "/api/v1/autopost/campaigns/preview",
            json={
                "page_ids": [page_id],
                "content_project_id": str(p_beta["id"]),
                "content_pick_strategy": "order_asc",
            },
        )
        assert prev_beta.status_code == 200, prev_beta.text
        rows_beta = prev_beta.json()["rows"]
        assert len(rows_beta) == 1
        assert rows_beta[0]["content_title"] == "Beta Only"

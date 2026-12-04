import json
from pathlib import Path
import shutil
import sys
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import get_settings, set_active_sync_media_dir
from app.core.database import Base, get_db
from app.main import create_app
from app.modules.content.models import ContentItem
from app.modules.facebook.models import FbToken, FbTokenGroup
from app.modules.stories.models import StoryCmsConfig, StorySiteIssue


def _make_app_for_db(db_file: Path):
    engine = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False},
        future=True,
    )
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)
    test_app = create_app()

    def override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    test_app.dependency_overrides[get_db] = override_get_db
    return test_app, TestingSession, engine


def test_one_folder_drive_sync_two_machines_path_rewrite_plaintext_tokens_and_backup(
    tmp_path: Path, monkeypatch
) -> None:
    app_data_a = tmp_path / "appdata_work"
    app_data_b = tmp_path / "appdata_home"
    drive_a = tmp_path / "G_MyDrive" / "AnhtontonData"
    drive_b = tmp_path / "H_MyDrive" / "AnhtontonData"
    external_dir = tmp_path / "Desktop"
    external_dir.mkdir(parents=True, exist_ok=True)

    db_a = app_data_a / "data" / "anhtonton.db"
    db_b = app_data_b / "data" / "anhtonton.db"
    db_a.parent.mkdir(parents=True, exist_ok=True)
    db_b.parent.mkdir(parents=True, exist_ok=True)

    app_a, SessionA, engine_a = _make_app_for_db(db_a)
    app_b, SessionB, engine_b = _make_app_for_db(db_b)

    try:
        # ---- MACHINE A (Work PC) ----
        monkeypatch.setattr(get_settings(), "app_data_dir", str(app_data_a))
        set_active_sync_media_dir(None)

        client_a = TestClient(app_a)
        cfg_res = client_a.patch(
            "/api/v1/sync/config",
            json={
                "sync_dir": str(drive_a),
                "device_name": "PC-CONGTY",
                "auto_sync_enabled": True,
                "auto_load_if_exists": True,
            },
        )
        assert cfg_res.status_code == 200, cfg_res.text
        assert Path(cfg_res.json()["status"]["media_dir"]).resolve() == (drive_a / "media").resolve()

        # Create 1 video directly inside Drive media folder (zero-copy) + 1 external Desktop video
        in_drive_vid = (drive_a / "media" / "studio" / "outputs" / "reel_in_drive.mp4").resolve()
        in_drive_vid.parent.mkdir(parents=True, exist_ok=True)
        in_drive_vid.write_bytes(b"fake-mp4-in-drive")

        ext_vid = (external_dir / "desktop_clip.mp4").resolve()
        ext_vid.write_bytes(b"fake-mp4-external-desktop")

        with SessionA() as db:
            grp = FbTokenGroup(name="Ca Sang", description="Work shift")
            db.add(grp)
            db.flush()
            db.add(
                FbToken(
                    group_id=grp.id,
                    name="Token Work 1",
                    app_label="App1",
                    encrypted_token="EAAG_REAL_PLAINTEXT_TOKEN_123456",
                    masked_token="EAAG...3456",
                    token_hash="hash_tok_1",
                )
            )
            db.add(
                StoryCmsConfig(
                    id=1,
                    api_base_url="https://cms.example.com/api",
                    website_domain="cms.example.com",
                    encrypted_api_token="CMS_PLAIN_TOKEN_999",
                    masked_api_token="CMS_..._999",
                    story_output_dir=str((drive_a / "media" / "story").resolve()),
                )
            )
            db.add(
                StorySiteIssue(
                    domain="broken.example.com",
                    sample_url="https://broken.example.com/ch-1",
                    issue_type="scrape_error",
                    source_mode="manual",
                    error_message="HTTP 403",
                )
            )
            db.add(
                ContentItem(
                    title="In Drive Video",
                    caption="Caption 1",
                    first_chapter_url="https://cms.example.com/ch1",
                    video_path=str(in_drive_vid),
                )
            )
            db.add(
                ContentItem(
                    title="External Desktop Video",
                    caption="Caption 2",
                    first_chapter_url="https://cms.example.com/ch2",
                    video_path=str(ext_vid),
                )
            )
            db.commit()

        # Save DB on Work PC
        save_res = client_a.post("/api/v1/sync/save")
        assert save_res.status_code == 200, save_res.text
        save_data = save_res.json()
        assert save_data["action"] == "saved"
        assert save_data["revision"] == 1
        assert save_data["copied_external_files"] == 1  # Only the external desktop video was copied!

        snap_file = drive_a / "workspace_db.json"
        assert snap_file.is_file()
        snap_raw = json.loads(snap_file.read_text(encoding="utf-8"))
        # Verify portable paths & plaintext tokens inside workspace_db.json
        saved_items = {r["title"]: r for r in snap_raw["tables"]["content_items"]}
        assert saved_items["In Drive Video"]["video_path"] == "@WORKSPACE_MEDIA/studio/outputs/reel_in_drive.mp4"
        assert saved_items["External Desktop Video"]["video_path"].startswith("@WORKSPACE_MEDIA/external_videos/")
        assert snap_raw["tables"]["fb_tokens"][0]["encrypted_token"] == "EAAG_REAL_PLAINTEXT_TOKEN_123456"

        # ---- Simulate Google Drive for Desktop mirroring drive_a -> drive_b (different drive letter!) ----
        shutil.copytree(drive_a, drive_b)

        # ---- MACHINE B (Home PC) ----
        monkeypatch.setattr(get_settings(), "app_data_dir", str(app_data_b))
        set_active_sync_media_dir(None)

        # Seed a dummy local item on Home PC to test pre-sync backup + restore-backup
        with SessionB() as db:
            db.add(
                StorySiteIssue(
                    domain="home-only-before-sync.example",
                    sample_url="https://home-only-before-sync.example/1",
                    issue_type="missing_chapters",
                    source_mode="manual",
                )
            )
            db.commit()

        client_b = TestClient(app_b)
        cfg_b = client_b.patch(
            "/api/v1/sync/config",
            json={
                "sync_dir": str(drive_b),
                "device_name": "LAPTOP-NHA",
                "auto_sync_enabled": True,
                "auto_load_if_exists": True,
            },
        )
        assert cfg_b.status_code == 200, cfg_b.text
        b_res = cfg_b.json()
        assert b_res["action"] == "loaded"
        assert b_res["revision"] == 1
        assert b_res["backup_path"] is not None
        assert Path(b_res["backup_path"]).is_file()
        assert b_res["status"]["state"] == "in_sync"

        # Verify all data, plaintext tokens, and rewritten drive_b video paths exist on Home PC!
        with SessionB() as db:
            tok = db.execute(select(FbToken)).scalar_one()
            assert tok.encrypted_token == "EAAG_REAL_PLAINTEXT_TOKEN_123456"

            cms_cfg = db.execute(select(StoryCmsConfig)).scalar_one()
            assert cms_cfg.encrypted_api_token == "CMS_PLAIN_TOKEN_999"
            assert Path(cms_cfg.story_output_dir).resolve() == (drive_b / "media" / "story").resolve()

            issues = db.execute(select(StorySiteIssue)).scalars().all()
            assert len(issues) == 1
            assert issues[0].domain == "broken.example.com"

            c_items = {c.title: c for c in db.execute(select(ContentItem)).scalars().all()}
            assert len(c_items) == 2
            p_in = Path(c_items["In Drive Video"].video_path)
            p_ext = Path(c_items["External Desktop Video"].video_path)
            assert p_in.is_file()
            assert p_ext.is_file()
            assert str(drive_b.resolve()).lower() in str(p_in.resolve()).lower()
            assert str(drive_b.resolve()).lower() in str(p_ext.resolve()).lower()

        # Verify if_auto=true respects auto_sync_enabled=False
        client_b.patch("/api/v1/sync/config", json={"auto_sync_enabled": False})
        skip_save = client_b.post("/api/v1/sync/save?reason=exit&if_auto=true")
        assert skip_save.status_code == 200
        assert skip_save.json()["action"] == "noop"

        # Verify restore-backup brings back Home PC's pre-sync state
        restore_res = client_b.post("/api/v1/sync/restore-backup")
        assert restore_res.status_code == 200, restore_res.text
        assert restore_res.json()["action"] == "restored"
        with SessionB() as db:
            restored_issues = db.execute(select(StorySiteIssue)).scalars().all()
            assert len(restored_issues) == 1
            assert restored_issues[0].domain == "home-only-before-sync.example"
    finally:
        set_active_sync_media_dir(None)
        engine_a.dispose()
        engine_b.dispose()

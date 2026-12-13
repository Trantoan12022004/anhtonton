import json
from pathlib import Path
import sys
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import get_settings, set_active_custom_media_dir
from app.core.database import Base, get_db
from app.main import create_app
from app.modules.content.models import ContentItem, ContentSource
from app.modules.health.storage_service import load_custom_media_dir_from_db
from app.modules.media.models import MediaSettings
from app.modules.media.service import ensure_default_media_setup, resolve_authorized_video_path
from app.modules.stories.models import StoryCmsConfig
from app.modules.stories.service import ensure_story_config
from app.modules.studio.models import StudioAutoItem, StudioAutoJob, StudioSettings


def _make_isolated_app(tmp_path: Path, monkeypatch):
    db_file = tmp_path / "storage_test.db"
    default_media = tmp_path / "default_media"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("MEDIA_DIR", str(default_media))
    monkeypatch.setenv("APP_DATA_DIR", str(tmp_path / "app_data"))
    set_active_custom_media_dir(None)
    get_settings.cache_clear()

    engine = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False},
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    test_app = create_app()

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    test_app.dependency_overrides[get_db] = override_get_db
    return test_app, TestingSessionLocal, default_media


def test_switch_storage_dir_without_moving_keeps_old_files_accessible(tmp_path, monkeypatch) -> None:
    test_app, SessionCls, default_media = _make_isolated_app(tmp_path, monkeypatch)
    custom_dir = tmp_path / "drive_d_content"

    try:
        # Seed default media file + DB rows
        cfg = get_settings()
        old_video = cfg.resolved_studio_outputs_dir / "batch-1" / "video1.mp4"
        old_video.parent.mkdir(parents=True, exist_ok=True)
        old_video.write_bytes(b"fake-mp4-data-old")

        with SessionCls() as db:
            ensure_default_media_setup(db)
            ensure_story_config(db)
            item = ContentItem(
                title="Old Video",
                video_path=str(old_video.resolve()),
                caption="cap",
                first_chapter_url="https://example.com/ch1",
            )
            db.add(item)
            db.commit()

        with TestClient(test_app) as client:
            res = client.post(
                "/api/v1/system/storage-dir",
                json={
                    "target_dir": str(custom_dir),
                    "reset_to_default": False,
                    "move_existing": False,
                },
            )
            assert res.status_code == 200, res.text
            body = res.json()
            assert body["is_custom"] is True
            assert Path(body["media_dir"]).resolve() == custom_dir.resolve()
            assert body["moved_files"] == 0
            assert body["settings"]["storage"]["is_custom_media_dir"] is True
            assert Path(body["settings"]["storage"]["media_dir"]).resolve() == custom_dir.resolve()

        # Runtime settings immediately point to custom_dir
        assert get_settings().resolved_media_dir.resolve() == custom_dir.resolve()
        assert get_settings().resolved_studio_outputs_dir.resolve() == (custom_dir / "studio" / "outputs").resolve()

        # Old file stayed intact & remains authorized for video streaming
        assert old_video.is_file()
        with SessionCls() as db:
            resolved_old = resolve_authorized_video_path(db, str(old_video.resolve()))
            assert resolved_old == old_video.resolve()

            # Default reels_download & story_output_dir moved to new root for future downloads
            mset = db.get(MediaSettings, 1)
            assert mset is not None
            assert Path(mset.reels_download_dir).resolve() == (custom_dir / "reels_download").resolve()

            scfg = db.get(StoryCmsConfig, 1)
            assert scfg is not None
            assert Path(scfg.story_output_dir).resolve() == (custom_dir / "story").resolve()

            # Simulate app restart: clear runtime & reload from DB
            set_active_custom_media_dir(None)
            restored = load_custom_media_dir_from_db(db)
            assert restored is not None and restored.resolve() == custom_dir.resolve()
            assert get_settings().resolved_media_dir.resolve() == custom_dir.resolve()
    finally:
        set_active_custom_media_dir(None)
        get_settings.cache_clear()


def test_switch_storage_dir_with_move_existing_rewrites_all_db_paths_and_resets(tmp_path, monkeypatch) -> None:
    test_app, SessionCls, default_media = _make_isolated_app(tmp_path, monkeypatch)
    custom_dir = tmp_path / "drive_e_content"

    try:
        cfg = get_settings()
        rendered_vid = cfg.resolved_studio_outputs_dir / "auto-1" / "out_1.mp4"
        rendered_vid.parent.mkdir(parents=True, exist_ok=True)
        rendered_vid.write_bytes(b"rendered-video-bytes-12345")

        orig_vid = cfg.resolved_reels_download_dir / "001.mp4"
        orig_vid.parent.mkdir(parents=True, exist_ok=True)
        orig_vid.write_bytes(b"original-reels-bytes-67890")

        # Transient thumb should stay excluded from migration
        thumb = cfg.resolved_thumbs_dir / "ignore_me.jpg"
        thumb.write_bytes(b"thumb")

        with SessionCls() as db:
            ensure_default_media_setup(db)
            ensure_story_config(db)

            src = ContentSource(
                title="Story 1",
                caption="cap",
                first_chapter_url="https://example.com/1",
                sample_video_path=str(orig_vid.resolve()),
            )
            db.add(src)
            db.flush()

            ci = ContentItem(
                source_id=src.id,
                title="Item 1",
                video_path=str(rendered_vid.resolve()),
                original_video_path=str(orig_vid.resolve()),
                caption="cap",
                first_chapter_url="https://example.com/1",
            )
            db.add(ci)

            auto_job = StudioAutoJob(
                batch_slug="auto-1",
                status="completed",
                preset_ids_json="[1]",
                total_items=1,
                completed_items=1,
                output_dir=str(rendered_vid.parent.resolve()),
            )
            db.add(auto_job)
            db.flush()

            auto_item = StudioAutoItem(
                job_id=auto_job.id,
                index_number=1,
                reels_url="https://www.facebook.com/reel/123",
                status="completed",
                downloaded_video_path=str(orig_vid.resolve()),
                rendered_outputs_json=json.dumps(
                    [{"preset_id": 1, "status": "completed", "output_video_path": str(rendered_vid.resolve())}]
                ),
            )
            db.add(auto_item)
            db.commit()
            ci_id, src_id, auto_item_id = ci.id, src.id, auto_item.id

        with TestClient(test_app) as client:
            res = client.post(
                "/api/v1/system/storage-dir",
                json={
                    "target_dir": str(custom_dir),
                    "reset_to_default": False,
                    "move_existing": True,
                },
            )
            assert res.status_code == 200, res.text
            body = res.json()
            assert body["moved_files"] == 2
            assert body["updated_db_records"] >= 4
            assert body["skipped_locked_files"] == 0

        new_rendered = (custom_dir / "studio" / "outputs" / "auto-1" / "out_1.mp4").resolve()
        new_orig = (custom_dir / "reels_download" / "001.mp4").resolve()
        assert new_rendered.is_file()
        assert new_rendered.read_bytes() == b"rendered-video-bytes-12345"
        assert new_orig.is_file()
        assert not rendered_vid.exists()
        assert not orig_vid.exists()
        assert not (custom_dir / ".thumbs" / "ignore_me.jpg").exists()

        with SessionCls() as db:
            ci_after = db.get(ContentItem, ci_id)
            assert ci_after is not None
            assert Path(ci_after.video_path).resolve() == new_rendered
            assert ci_after.original_video_path is not None
            assert Path(ci_after.original_video_path).resolve() == new_orig

            src_after = db.get(ContentSource, src_id)
            assert src_after is not None and src_after.sample_video_path is not None
            assert Path(src_after.sample_video_path).resolve() == new_orig

            ai_after = db.get(StudioAutoItem, auto_item_id)
            assert ai_after is not None
            parsed = json.loads(ai_after.rendered_outputs_json)
            assert Path(parsed[0]["output_video_path"]).resolve() == new_rendered

        # Now reset back to default WITHOUT moving
        with TestClient(test_app) as client:
            reset_res = client.post(
                "/api/v1/system/storage-dir",
                json={"reset_to_default": True, "move_existing": False},
            )
            assert reset_res.status_code == 200, reset_res.text
            rbody = reset_res.json()
            assert rbody["is_custom"] is False
            assert Path(rbody["media_dir"]).resolve() == default_media.resolve()

        with SessionCls() as db:
            st = db.get(StudioSettings, 1)
            assert st is not None
            assert st.custom_media_dir is None
    finally:
        set_active_custom_media_dir(None)
        get_settings.cache_clear()


def test_storage_dir_validation_and_active_job_guard(tmp_path, monkeypatch) -> None:
    test_app, SessionCls, default_media = _make_isolated_app(tmp_path, monkeypatch)

    try:
        with TestClient(test_app) as client:
            # 1. Reject relative path
            r1 = client.post(
                "/api/v1/system/storage-dir",
                json={"target_dir": "relative/folder", "move_existing": False},
            )
            assert r1.status_code == 400

            # 2. Reject moving into a subdirectory of current folder
            nested = default_media / "nested_child"
            r2 = client.post(
                "/api/v1/system/storage-dir",
                json={"target_dir": str(nested), "move_existing": True},
            )
            assert r2.status_code == 400

            # 3. Block when an Auto Pipeline job is running
            with SessionCls() as db:
                active_job = StudioAutoJob(
                    batch_slug="auto-live",
                    status="running",
                    preset_ids_json="[1]",
                    total_items=1,
                    output_dir=str(default_media / "studio" / "outputs" / "auto-live"),
                )
                db.add(active_job)
                db.commit()
                active_job_id = active_job.id

            # Mark task alive in auto_pipeline._auto_tasks_by_id so orphan recovery keeps it active
            from app.modules.studio import auto_pipeline

            class _AliveTask:
                def done(self) -> bool:
                    return False

            auto_pipeline._auto_tasks_by_id[active_job_id] = _AliveTask()  # type: ignore[assignment]
            try:
                r3 = client.post(
                    "/api/v1/system/storage-dir",
                    json={"target_dir": str(tmp_path / "other_drive"), "move_existing": False},
                )
                assert r3.status_code == 409
            finally:
                auto_pipeline._auto_tasks_by_id.pop(active_job_id, None)
    finally:
        set_active_custom_media_dir(None)
        get_settings.cache_clear()

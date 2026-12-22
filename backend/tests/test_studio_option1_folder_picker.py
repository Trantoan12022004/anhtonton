from pathlib import Path
import subprocess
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


def _make_sample_video(output_path: Path, color: str = "0x1d4ed8") -> None:
    cfg = get_settings()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        cfg.ffmpeg_path,
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"color=c={color}:s=360x640:d=1.0",
        "-f",
        "lavfi",
        "-i",
        "anullsrc=r=44100:cl=stereo",
        "-t",
        "1.0",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        str(output_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    assert res.returncode == 0, f"FFmpeg sample generation failed: {res.stderr}"


def test_folder_picker_unicode_reuse_subfolders_and_option1_batch(tmp_path: Path, monkeypatch) -> None:
    db_file = tmp_path / "opt1_folder_picker.db"
    media_dir = tmp_path / "media_root"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("MEDIA_DIR", str(media_dir))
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

    # Create a custom external folder with Vietnamese Unicode name, nested subfolder, and hidden dir
    custom_dir = tmp_path / "Kho Video Tiếng Việt"
    nested_dir = custom_dir / "batch_20261222" / "tap_01"
    hidden_dir = custom_dir / ".hidden_cache"
    top_video = custom_dir / "clip_chinh_01.mp4"
    sub_video = nested_dir / "clip_phu_02.mp4"
    hidden_video = hidden_dir / "ignore_me.mp4"
    _make_sample_video(top_video, "0x1e3a8a")
    _make_sample_video(sub_video, "0x065f46")
    _make_sample_video(hidden_video, "0x7c2d12")

    with TestClient(app) as client:
        # 1. Passing a file path instead of a directory must fail cleanly with 400
        bad_file_resp = client.post(
            "/api/v1/media/folders",
            json={"name": "Bad File", "dir_path": str(top_video), "reuse_existing": True},
        )
        assert bad_file_resp.status_code == 400

        # 2. Attaching a custom Vietnamese folder with quotes & empty name derives basename automatically
        add_resp = client.post(
            "/api/v1/media/folders",
            json={"name": "", "dir_path": f'"{custom_dir}"', "reuse_existing": True},
        )
        assert add_resp.status_code == 201, add_resp.text
        folder = add_resp.json()
        assert folder["name"] == "Kho Video Tiếng Việt"
        assert Path(folder["dir_path"]).resolve() == custom_dir.resolve()
        assert folder["video_count"] == 1  # top-level count

        # 3. Re-attaching same folder with different casing:
        #    - reuse_existing=False -> 409 Conflict
        #    - reuse_existing=True  -> returns existing bookmark id without error
        alt_case_path = str(custom_dir).swapcase() if sys.platform == "win32" else str(custom_dir)
        dup_strict = client.post(
            "/api/v1/media/folders",
            json={"name": "Dup Strict", "dir_path": alt_case_path, "reuse_existing": False},
        )
        assert dup_strict.status_code == 409

        dup_reuse = client.post(
            "/api/v1/media/folders",
            json={"name": "Dup Reuse", "dir_path": alt_case_path, "reuse_existing": True},
        )
        assert dup_reuse.status_code == 201, dup_reuse.text
        assert dup_reuse.json()["id"] == folder["id"]

        # 4. Listing videos: flat mode (default) returns 1 video; include_subfolders=true returns 2 (skips .hidden_cache)
        flat_list = client.get(f"/api/v1/media/videos?folder_id={folder['id']}&sort_by=name")
        assert flat_list.status_code == 200
        assert flat_list.json()["total_count"] == 1
        assert [v["name"] for v in flat_list.json()["videos"]] == ["clip_chinh_01.mp4"]

        deep_list = client.get(
            f"/api/v1/media/videos?folder_id={folder['id']}&sort_by=name&include_subfolders=true"
        )
        assert deep_list.status_code == 200
        deep_videos = deep_list.json()["videos"]
        assert deep_list.json()["total_count"] == 2
        assert [v["name"] for v in deep_videos] == ["clip_chinh_01.mp4", "clip_phu_02.mp4"]

        # 5. Thumbnail + HTTP Range streaming must work for BOTH top-level and subfolder videos!
        for v in deep_videos:
            thumb_r = client.get(v["thumbnail_url"])
            assert thumb_r.status_code == 200
            assert thumb_r.content[:2] == b"\xff\xd8"
            stream_r = client.get(v["stream_url"], headers={"Range": "bytes=0-255"})
            assert stream_r.status_code == 206
            assert len(stream_r.content) == 256

        # 6. Run Option 1 Batch Render using both videos picked from custom Unicode folder & subfolder
        client.patch("/api/v1/studio/settings", json={"use_nvenc": False})
        p_resp = client.post(
            "/api/v1/studio/presets",
            json={
                "name": "Preset Folder Test",
                "zoom_percent": 108.0,
                "speed": 1.05,
                "enhance_mode": "none",
            },
        )
        assert p_resp.status_code == 201, p_resp.text
        preset_id = p_resp.json()["id"]

        batch_resp = client.post(
            "/api/v1/studio/jobs/batch?inline=true",
            json={
                "video_paths": [v["path"] for v in deep_videos],
                "preset_ids": [preset_id],
                "max_concurrency": 2,
            },
        )
        assert batch_resp.status_code == 202, batch_resp.text
        job = batch_resp.json()
        assert job["status"] == "completed"
        assert job["total_items"] == 2
        assert job["completed_items"] == 2
        assert job["failed_items"] == 0
        for item in job["items"]:
            assert item["status"] == "completed"
            assert Path(item["output_video_path"]).is_file()
            assert item["content_item_id"] is not None

        # 7. Deleting custom folder bookmark works cleanly without touching files on disk
        del_folder = client.delete(f"/api/v1/media/folders/{folder['id']}")
        assert del_folder.status_code == 204
        assert top_video.is_file() and sub_video.is_file()

    engine.dispose()
    get_settings.cache_clear()

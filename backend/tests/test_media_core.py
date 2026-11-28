import subprocess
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
from app.main import app


def _generate_sample_mp4(target: Path, width: int = 360, height: int = 640, duration: float = 1.0) -> None:
    proc = subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"testsrc=duration={duration}:size={width}x{height}:rate=24",
            "-pix_fmt",
            "yuv420p",
            str(target),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"ffmpeg failed: {proc.stderr}"


def _make_client():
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
    return TestClient(app)


def test_media_library_probe_thumbnail_stream_rename_and_delete(tmp_path: Path) -> None:
    reels_dir = tmp_path / "reels_download"
    reels_dir.mkdir(parents=True, exist_ok=True)
    extra_dir = tmp_path / "custom_clips"
    extra_dir.mkdir(parents=True, exist_ok=True)

    vid1 = reels_dir / "1.mp4"
    vid2 = reels_dir / "2.mp4"
    vid10 = reels_dir / "10.mp4"
    _generate_sample_mp4(vid1, width=360, height=640, duration=1.0)
    _generate_sample_mp4(vid2, width=360, height=640, duration=1.2)
    _generate_sample_mp4(vid10, width=640, height=360, duration=0.8)

    client = _make_client()
    try:
        with client:
            # 1. Update reels_download_dir to tmp_path/reels_download
            cfg = client.patch(
                "/api/v1/media/settings",
                json={
                    "reels_download_dir": str(reels_dir),
                    "default_naming_mode": "continue",
                    "max_concurrent_downloads": 4,
                },
            )
            assert cfg.status_code == 200
            assert Path(cfg.json()["reels_download_dir"]).resolve() == reels_dir.resolve()

            # 2. List folders includes system reels_download with 3 videos
            folders = client.get("/api/v1/media/folders").json()
            reels_folder = next(f for f in folders if f["slug"] == "reels_download")
            assert reels_folder["is_system"] is True
            assert reels_folder["video_count"] == 3

            # Cannot delete system reels_download bookmark
            assert client.delete(f"/api/v1/media/folders/{reels_folder['id']}").status_code == 400

            # Add custom folder bookmark & delete it
            added_bm = client.post(
                "/api/v1/media/folders",
                json={"name": "Custom Clips", "dir_path": str(extra_dir)},
            )
            assert added_bm.status_code == 201
            assert client.delete(f"/api/v1/media/folders/{added_bm.json()['id']}").status_code == 204

            # 3. List videos with natural numeric sort (1, 2, 10) + ffprobe metadata
            res_list = client.get(f"/api/v1/media/videos?folder_id={reels_folder['id']}&sort_by=name")
            assert res_list.status_code == 200
            data = res_list.json()
            assert data["total_count"] == 3
            assert [v["name"] for v in data["videos"]] == ["1.mp4", "2.mp4", "10.mp4"]

            first_v = data["videos"][0]
            assert first_v["width"] == 360
            assert first_v["height"] == 640
            assert first_v["aspect_ratio"] == "9:16"
            assert first_v["duration_seconds"] is not None and first_v["duration_seconds"] >= 0.8

            # 4. First-frame thumbnail extraction returns valid JPEG
            thumb_res = client.get(first_v["thumbnail_url"])
            assert thumb_res.status_code == 200
            assert thumb_res.headers["content-type"] == "image/jpeg"
            assert thumb_res.content[:2] == b"\xff\xd8"  # JPEG SOI magic bytes

            # 5. HTTP Range streaming returns 206 Partial Content
            stream_res = client.get(first_v["stream_url"], headers={"Range": "bytes=0-1023"})
            assert stream_res.status_code == 206
            assert stream_res.headers["accept-ranges"] == "bytes"
            assert stream_res.headers["content-range"].startswith("bytes 0-1023/")
            assert len(stream_res.content) == 1024

            # 6. Path outside allowed roots is rejected with 403
            forbidden = client.get("/api/v1/media/videos/stream?path=C:/Windows/System32/cmd.exe")
            assert forbidden.status_code == 403

            # 7. Rename & bulk delete
            renamed = client.patch(
                "/api/v1/media/videos/rename",
                json={"path": first_v["path"], "new_name": "reel_01"},
            )
            assert renamed.status_code == 200
            assert renamed.json()["name"] == "reel_01.mp4"

            deleted = client.post(
                "/api/v1/media/videos/delete",
                json={"paths": [renamed.json()["path"], data["videos"][1]["path"]]},
            )
            assert deleted.status_code == 200
            assert deleted.json()["deleted_count"] == 2
            assert not (reels_dir / "reel_01.mp4").exists()
            assert (reels_dir / "10.mp4").exists()

            # 8. Replacing a deleted filename with a new video produces a brand-new cache-busted thumbnail_url
            old_thumb_url = first_v["thumbnail_url"]
            assert "&v=" in old_thumb_url
            new_vid1 = reels_dir / "1.mp4"
            _generate_sample_mp4(new_vid1, width=640, height=360, duration=1.5)
            after_replace = client.get(
                f"/api/v1/media/videos?folder_id={reels_folder['id']}&sort_by=name"
            ).json()
            replaced_v1 = next(v for v in after_replace["videos"] if v["name"] == "1.mp4")
            assert replaced_v1["thumbnail_url"] != old_thumb_url
            assert client.get(replaced_v1["thumbnail_url"]).status_code == 200
    finally:
        app.dependency_overrides.clear()

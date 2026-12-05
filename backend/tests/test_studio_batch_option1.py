from pathlib import Path
import re
import subprocess
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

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


def test_option1_batch_2_videos_x_2_presets_creates_4_videos_and_4_content_items(
    tmp_path, monkeypatch
):
    db_file = tmp_path / "batch_opt1_test.db"
    media_dir = tmp_path / "media"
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

    v1 = media_dir / "reels_download" / "001.mp4"
    v2 = media_dir / "reels_download" / "002.mp4"
    _make_sample_video(v1, "0x1e3a8a")
    _make_sample_video(v2, "0x065f46")

    with TestClient(app) as client:
        # Disable NVENC for deterministic headless test speed
        client.patch("/api/v1/studio/settings", json={"use_nvenc": False})

        p1 = client.post(
            "/api/v1/studio/presets",
            json={
                "name": "Preset Alpha",
                "zoom_percent": 110.0,
                "speed": 1.1,
                "enhance_mode": "none",
            },
        )
        assert p1.status_code == 201, p1.text
        preset1_id = p1.json()["id"]

        p2 = client.post(
            "/api/v1/studio/presets",
            json={
                "name": "Preset Beta",
                "zoom_percent": 120.0,
                "offset_y_percent": -5.0,
                "enhance_mode": "hd_fast",
            },
        )
        assert p2.status_code == 201, p2.text
        preset2_id = p2.json()["id"]

        # Start Option 1 Batch: 2 videos x 2 presets = 4 outputs (inline=true for test)
        batch_resp = client.post(
            "/api/v1/studio/jobs/batch?inline=true",
            json={
                "video_paths": [str(v1), str(v2)],
                "preset_ids": [preset1_id, preset2_id],
                "max_concurrency": 2,
            },
        )
        assert batch_resp.status_code == 202, batch_resp.text
        job = batch_resp.json()
        assert job["status"] == "completed"
        assert job["total_items"] == 4
        assert job["completed_items"] == 4
        assert job["failed_items"] == 0
        assert job["overall_progress_percent"] == 100.0
        assert len(job["items"]) == 4

        output_paths = set()
        content_ids = set()
        for item in job["items"]:
            assert item["status"] == "completed"
            assert item["progress_percent"] == 100.0
            assert item["output_video_path"] is not None
            assert Path(item["output_video_path"]).is_file()
            assert item["content_item_id"] is not None
            assert item["thumbnail_url"] is not None
            assert item["stream_url"] is not None
            output_paths.add(item["output_video_path"])
            content_ids.add(item["content_item_id"])

        assert len(output_paths) == 4
        assert len(content_ids) == 4

        # Verify all 4 independent items appear in Tab Content with empty caption & link
        content_resp = client.get(f"/api/v1/content?batch_id={job['batch_slug']}")
        assert content_resp.status_code == 200
        cdata = content_resp.json()
        assert cdata["summary"]["option1_count"] == 4
        assert len(cdata["items"]) == 4
        for ci in cdata["items"]:
            assert ci["origin_mode"] == "option1_batch"
            assert ci["caption"] == ""
            assert ci["first_chapter_url"] == ""
            assert ci["batch_id"] == job["batch_slug"]
            assert ci["video_exists"] is True
            assert ci["preset_name"] in {"Preset Alpha", "Preset Beta"}
            assert re.fullmatch(r"\d{8}_\d{6}\.mp4", ci["video_filename"])
            assert re.fullmatch(r"\d{8}_\d{6}", ci["title"])
            assert ci["original_video_exists"] is True
            assert ci["original_stream_url"] is not None
            orig_stream = client.get(ci["original_stream_url"], headers={"Range": "bytes=0-255"})
            assert orig_stream.status_code == 206

        # List & delete batch job history (must preserve Content items & output files)
        jobs_list = client.get("/api/v1/studio/jobs/batch").json()
        assert len(jobs_list) == 1
        assert jobs_list[0]["id"] == job["id"]

        del_resp = client.delete(f"/api/v1/studio/jobs/batch/{job['id']}")
        assert del_resp.status_code == 204
        assert client.get("/api/v1/studio/jobs/batch").json() == []
        # Content warehouse rows still intact
        assert len(client.get("/api/v1/content").json()["items"]) == 4

    engine.dispose()
    get_settings.cache_clear()

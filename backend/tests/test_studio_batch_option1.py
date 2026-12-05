from pathlib import Path
import re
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


def test_option1_batch_uses_settings_concurrency_and_serializes_heavy_ai(tmp_path, monkeypatch):
    import threading
    import time
    from app.modules.studio import pipeline as studio_pipeline
    from app.modules.studio.ai_queue import acquire_heavy_ai_slot
    from app.modules.studio.render_engine import RenderVideoResult
    from app.modules.studio.subtitle_engine import WordTiming

    db_file = tmp_path / "batch_opt1_conc.db"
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

    v1 = media_dir / "reels_download" / "c1.mp4"
    v2 = media_dir / "reels_download" / "c2.mp4"
    v3 = media_dir / "reels_download" / "c3.mp4"
    _make_sample_video(v1, "0x1e3a8a")
    _make_sample_video(v2, "0x065f46")
    _make_sample_video(v3, "0x7c2d12")

    metrics_lock = threading.Lock()
    active_render = 0
    peak_render = 0
    active_ai = 0
    peak_ai = 0

    def fake_transcribe(_video_path, model_size="small.en", speed=1.0):
        nonlocal active_ai, peak_ai
        with metrics_lock:
            active_ai += 1
            peak_ai = max(peak_ai, active_ai)
        time.sleep(0.08)
        with metrics_lock:
            active_ai -= 1
        return [WordTiming(word="hello", start=0.0, end=0.5)]

    def fake_render(*, input_video, output_video, spec, **kwargs):
        nonlocal active_render, peak_render, active_ai, peak_ai
        if spec.enhance_mode == "ai_realesrgan":
            with acquire_heavy_ai_slot():
                with metrics_lock:
                    active_ai += 1
                    peak_ai = max(peak_ai, active_ai)
                time.sleep(0.08)
                with metrics_lock:
                    active_ai -= 1

        with metrics_lock:
            active_render += 1
            peak_render = max(peak_render, active_render)
        time.sleep(0.12)
        with metrics_lock:
            active_render -= 1

        output_video.parent.mkdir(parents=True, exist_ok=True)
        output_video.write_bytes(input_video.read_bytes())
        return RenderVideoResult(
            output_path=output_video,
            subtitle_segments_count=1 if spec.subtitle_enabled else 0,
            encoder_used="libx264",
        )

    monkeypatch.setattr(studio_pipeline, "transcribe_video_to_words", fake_transcribe)
    monkeypatch.setattr(studio_pipeline, "render_video_with_preset", fake_render)

    with TestClient(app) as client:
        # Configure Settings to 3 concurrent jobs
        upd = client.patch(
            "/api/v1/studio/settings",
            json={"use_nvenc": False, "max_concurrent_video_jobs": 3},
        )
        assert upd.status_code == 200
        assert upd.json()["max_concurrent_video_jobs"] == 3

        # Preset with subtitle_enabled + ai_realesrgan must STILL run 3 threads in pipeline while AI serializes to 1
        p_resp = client.post(
            "/api/v1/studio/presets",
            json={
                "name": "Heavy AI + Sub",
                "subtitle_enabled": True,
                "enhance_mode": "ai_realesrgan",
            },
        )
        assert p_resp.status_code == 201, p_resp.text
        preset_id = p_resp.json()["id"]

        # Do NOT pass max_concurrency -> must read 3 from Settings
        batch_resp = client.post(
            "/api/v1/studio/jobs/batch?inline=true",
            json={
                "video_paths": [str(v1), str(v2), str(v3)],
                "preset_ids": [preset_id],
            },
        )
        assert batch_resp.status_code == 202, batch_resp.text
        job = batch_resp.json()
        assert job["status"] == "completed"
        assert job["max_concurrency"] == 3
        assert job["completed_items"] == 3
        assert peak_render >= 2
        assert peak_ai == 1

    engine.dispose()
    get_settings.cache_clear()

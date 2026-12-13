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


def test_option1_batch_cancel_mid_execution_stops_running_and_pending_items(tmp_path, monkeypatch):
    import threading
    import time
    from app.modules.studio import pipeline as studio_pipeline
    from app.modules.studio.render_engine import RenderCancelledError, RenderVideoResult

    db_file = tmp_path / "batch_opt1_cancel.db"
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

    v1 = media_dir / "reels_download" / "k1.mp4"
    v2 = media_dir / "reels_download" / "k2.mp4"
    v3 = media_dir / "reels_download" / "k3.mp4"
    _make_sample_video(v1, "0x1e3a8a")
    _make_sample_video(v2, "0x065f46")
    _make_sample_video(v3, "0x7c2d12")

    second_started = threading.Event()
    second_partial_path: list[Path] = []
    render_calls = 0

    def fake_render(*, input_video, output_video, spec, cancel_event=None, **kwargs):
        nonlocal render_calls
        render_calls += 1
        call_num = render_calls
        output_video.parent.mkdir(parents=True, exist_ok=True)
        if call_num == 1:
            output_video.write_bytes(input_video.read_bytes())
            return RenderVideoResult(
                output_path=output_video,
                subtitle_segments_count=0,
                encoder_used="libx264",
            )

        # Simulate a long-running second render writing a partial file
        output_video.write_bytes(b"partial-mp4-data")
        second_partial_path.append(output_video)
        second_started.set()
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            if cancel_event is not None and cancel_event.is_set():
                raise RenderCancelledError("Tiến trình render đã bị hủy.")
            time.sleep(0.02)
        raise AssertionError("Expected cancel_event to be set before timeout")

    monkeypatch.setattr(studio_pipeline, "render_video_with_preset", fake_render)

    with TestClient(app) as client:
        p_resp = client.post(
            "/api/v1/studio/presets",
            json={"name": "Cancel Test Preset", "enhance_mode": "none"},
        )
        assert p_resp.status_code == 201, p_resp.text
        preset_id = p_resp.json()["id"]

        start_resp = client.post(
            "/api/v1/studio/jobs/batch",
            json={
                "video_paths": [str(v1), str(v2), str(v3)],
                "preset_ids": [preset_id],
                "max_concurrency": 1,
            },
        )
        assert start_resp.status_code == 202, start_resp.text
        job_id = start_resp.json()["id"]

        assert second_started.wait(timeout=5.0), "Second video never started rendering"

        cancel_resp = client.post(f"/api/v1/studio/jobs/batch/{job_id}/cancel")
        assert cancel_resp.status_code == 200, cancel_resp.text
        cancelled_job = cancel_resp.json()
        assert cancelled_job["status"] == "cancelled"
        assert cancelled_job["completed_items"] == 1

        # Wait briefly for background worker cleanup to remove the partial file
        deadline = time.monotonic() + 3.0
        while second_partial_path and second_partial_path[0].exists() and time.monotonic() < deadline:
            time.sleep(0.05)

        assert second_partial_path and not second_partial_path[0].exists()
        assert render_calls == 2  # 3rd pending video must never start

        detail = client.get(f"/api/v1/studio/jobs/batch/{job_id}").json()
        assert detail["status"] == "cancelled"
        statuses = [it["status"] for it in detail["items"]]
        assert statuses == ["completed", "cancelled", "cancelled"]

        # Only the 1 completed video should exist in Tab Content
        content_items = client.get("/api/v1/content").json()["items"]
        assert len(content_items) == 1

        # Cancelled job can be deleted cleanly
        del_resp = client.delete(f"/api/v1/studio/jobs/batch/{job_id}")
        assert del_resp.status_code == 204

    engine.dispose()
    get_settings.cache_clear()


def test_option1_orphaned_running_batch_job_auto_recovers_to_cancelled(tmp_path, monkeypatch):
    from app.modules.studio.models import StudioBatchItem, StudioBatchJob

    db_file = tmp_path / "batch_opt1_orphan.db"
    media_dir = tmp_path / "media"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("MEDIA_DIR", str(media_dir))
    get_settings.cache_clear()

    engine = create_engine(
        f"sqlite:///{db_file.as_posix()}", connect_args={"check_same_thread": False}
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    with TestingSessionLocal() as seed_db:
        orphan = StudioBatchJob(
            batch_slug="batch-orphan-test",
            status="running",
            total_items=2,
            completed_items=0,
            failed_items=0,
            output_dir=str(media_dir / "studio_outputs" / "batch-orphan-test"),
            max_concurrency=2,
        )
        seed_db.add(orphan)
        seed_db.flush()
        seed_db.add(
            StudioBatchItem(
                job_id=orphan.id,
                source_video_path=str(media_dir / "a.mp4"),
                source_video_name="a.mp4",
                preset_id=None,
                preset_name="Preset A",
                status="running",
                progress_percent=42.0,
                progress_message="Đang render...",
            )
        )
        seed_db.add(
            StudioBatchItem(
                job_id=orphan.id,
                source_video_path=str(media_dir / "b.mp4"),
                source_video_name="b.mp4",
                preset_id=None,
                preset_name="Preset A",
                status="pending",
                progress_percent=0.0,
                progress_message="Đang chờ lượt render...",
            )
        )
        seed_db.commit()
        orphan_id = orphan.id

    app = create_app()

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db

    with TestClient(app) as client:
        jobs = client.get("/api/v1/studio/jobs/batch").json()
        assert len(jobs) == 1
        assert jobs[0]["id"] == orphan_id
        assert jobs[0]["status"] == "cancelled"
        assert [it["status"] for it in jobs[0]["items"]] == ["cancelled", "cancelled"]

        del_resp = client.delete(f"/api/v1/studio/jobs/batch/{orphan_id}")
        assert del_resp.status_code == 204

    engine.dispose()
    get_settings.cache_clear()

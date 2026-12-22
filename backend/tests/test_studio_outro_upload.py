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
from app.modules.media.video_utils import _probe_cache, probe_video_metadata


def _make_sample_video(output_path: Path, duration: float = 1.2) -> None:
    cfg = get_settings()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        cfg.ffmpeg_path,
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"color=c=0x1d4ed8:s=360x640:d={duration}",
        "-f",
        "lavfi",
        "-i",
        "anullsrc=r=44100:cl=stereo",
        "-t",
        str(duration),
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        str(output_path),
    ]
    res = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert res.returncode == 0, f"FFmpeg sample generation failed: {res.stderr}"


def _build_test_client(tmp_path: Path, monkeypatch, *, media_dir: Path, db_name: str):
    db_file = tmp_path / db_name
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
    return app, engine


def test_outro_upload_and_import_with_vietnamese_unicode_path(tmp_path: Path, monkeypatch) -> None:
    # 'Đ' in UTF-8 is 0xC4 0x90 — byte 0x90 previously crashed Windows cp1252 subprocess decoding.
    media_dir = tmp_path / "Người Dùng Đức Anh" / "Kho Media"
    app, engine = _build_test_client(
        tmp_path,
        monkeypatch,
        media_dir=media_dir,
        db_name="outro_unicode.db",
    )

    source_video = tmp_path / "Thư mục Đầu ra — Đã kiểm tra" / "Đoạn Outro cuối clip.mp4"
    _make_sample_video(source_video, duration=1.5)

    try:
        with TestClient(app) as client:
            # 1. Multipart upload into Vietnamese Unicode MEDIA_DIR
            with source_video.open("rb") as fh:
                resp = client.post(
                    "/api/v1/studio/outros",
                    data={"name": "Outro Tiếng Việt Đẹp"},
                    files={"file": ("Đoạn Outro cuối clip.mp4", fh, "video/mp4")},
                )
            assert resp.status_code == 201, resp.text
            uploaded = resp.json()
            assert uploaded["name"] == "Outro Tiếng Việt Đẹp"
            assert uploaded["width"] == 360
            assert uploaded["height"] == 640
            assert uploaded["duration_seconds"] is not None
            assert uploaded["duration_seconds"] >= 1.0
            assert Path(uploaded["file_path"]).is_file()

            # 2. Direct local path import (with surrounding quotes and empty name -> auto stem)
            resp2 = client.post(
                "/api/v1/studio/outros/from-path",
                json={"name": "", "file_path": f'"{source_video}"'},
            )
            assert resp2.status_code == 201, resp2.text
            imported = resp2.json()
            assert imported["name"] == "Đoạn Outro cuối clip"
            assert imported["width"] == 360
            assert imported["height"] == 640
            assert imported["duration_seconds"] is not None
            assert imported["duration_seconds"] >= 1.0
            assert Path(imported["file_path"]).is_file()
            assert Path(imported["file_path"]).resolve() != source_video.resolve()

            # 3. Corrupted bytes must be rejected with 400 and leave no orphan file on disk
            outros_dir = Path(uploaded["file_path"]).parent
            before_files = set(outros_dir.iterdir())
            bad_resp = client.post(
                "/api/v1/studio/outros",
                data={"name": "Broken Video"},
                files={"file": ("broken.mp4", b"not-a-real-video-file", "video/mp4")},
            )
            assert bad_resp.status_code == 400
            after_files = set(outros_dir.iterdir())
            assert after_files == before_files

            # 4. Non-existent path returns 404 and wrong-extension path returns 400
            missing_resp = client.post(
                "/api/v1/studio/outros/from-path",
                json={"name": "Missing", "file_path": str(tmp_path / "does_not_exist.mp4")},
            )
            assert missing_resp.status_code == 404

            bad_ext_file = tmp_path / "notes.txt"
            bad_ext_file.write_text("hello", encoding="utf-8")
            bad_ext_resp = client.post(
                "/api/v1/studio/outros/from-path",
                json={"name": "Text", "file_path": str(bad_ext_file)},
            )
            assert bad_ext_resp.status_code == 400
    finally:
        engine.dispose()


def test_outro_probe_falls_back_to_ffmpeg_when_ffprobe_missing(tmp_path: Path, monkeypatch) -> None:
    # Keep real ffmpeg_path, break ffprobe_path so probe_video_metadata must use ffmpeg -i fallback.
    real_ffmpeg = get_settings().ffmpeg_path
    media_dir = tmp_path / "Đường dẫn Outro Fallback"
    source_video = tmp_path / "outro_fallback_test.mp4"
    _make_sample_video(source_video, duration=1.4)

    monkeypatch.setenv("FFMPEG_PATH", real_ffmpeg)
    monkeypatch.setenv("FFPROBE_PATH", "nonexistent_ffprobe_binary_xyz_999")
    app, engine = _build_test_client(
        tmp_path,
        monkeypatch,
        media_dir=media_dir,
        db_name="outro_fallback.db",
    )

    try:
        _probe_cache.clear()
        direct_meta = probe_video_metadata(
            source_video,
            ffprobe_path="nonexistent_ffprobe_binary_xyz_999",
            ffmpeg_path=real_ffmpeg,
        )
        assert direct_meta.width == 360
        assert direct_meta.height == 640
        assert direct_meta.duration_seconds is not None
        assert direct_meta.duration_seconds >= 1.0

        with TestClient(app) as client:
            resp = client.post(
                "/api/v1/studio/outros/from-path",
                json={"name": "Fallback Outro", "file_path": str(source_video)},
            )
            assert resp.status_code == 201, resp.text
            body = resp.json()
            assert body["name"] == "Fallback Outro"
            assert body["width"] == 360
            assert body["height"] == 640
            assert body["duration_seconds"] is not None
            assert body["duration_seconds"] >= 1.0
    finally:
        engine.dispose()

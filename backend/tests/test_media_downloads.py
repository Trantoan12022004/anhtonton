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
from app.modules.media.downloader import (
    DownloadResult,
    ProgressCallback,
    VideoDownloadError,
    get_video_downloader,
)


def _create_tiny_mp4(target: Path) -> None:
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
            "testsrc=duration=0.6:size=360x640:rate=24",
            "-pix_fmt",
            "yuv420p",
            str(target),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"ffmpeg failed: {proc.stderr}"


class FakeVideoDownloader:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    async def download_highest_quality(
        self,
        url: str,
        output_dir: Path,
        stem_name: str,
        on_progress: ProgressCallback | None = None,
    ) -> DownloadResult:
        self.calls.append((url, stem_name))
        if "broken" in url:
            raise VideoDownloadError("Video không tồn tại hoặc ở chế độ riêng tư.")
        if on_progress:
            on_progress(50.0, 5000, 10000)
        output_dir.mkdir(parents=True, exist_ok=True)
        out_path = output_dir / f"{stem_name}.mp4"
        _create_tiny_mp4(out_path)
        if on_progress:
            on_progress(100.0, out_path.stat().st_size, out_path.stat().st_size)
        return DownloadResult(saved_path=out_path.resolve(), title=f"Reel {stem_name}", source_id=stem_name)


def _make_client(fake_dl: FakeVideoDownloader):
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
    app.dependency_overrides[get_video_downloader] = lambda: fake_dl
    return TestClient(app)


def test_shared_download_api_stt_naming_modes_and_resilience(tmp_path: Path) -> None:
    reels_dir = tmp_path / "reels_download"
    reels_dir.mkdir(parents=True, exist_ok=True)
    fake = FakeVideoDownloader()
    client = _make_client(fake)

    try:
        with client:
            client.patch(
                "/api/v1/media/settings",
                json={"reels_download_dir": str(reels_dir), "default_naming_mode": "continue"},
            )

            # 1. Batch 1: 3 links (2 good + 1 broken) -> saved as 1.mp4, 2 fails, 3.mp4 -> status partial
            j1 = client.post(
                "/api/v1/media/downloads?inline=true",
                json={
                    "urls": [
                        "https://www.facebook.com/reel/1793608068422373",
                        "https://www.facebook.com/reel/broken-link",
                        "https://www.facebook.com/reel/9999999999999999",
                    ]
                },
            )
            assert j1.status_code == 202
            d1 = j1.json()
            assert d1["status"] == "partial"
            assert d1["completed_items"] == 2
            assert d1["failed_items"] == 1
            assert [it["index_number"] for it in d1["items"]] == [1, 2, 3]
            assert d1["items"][0]["saved_filename"] == "1.mp4"
            assert d1["items"][0]["width"] == 360
            assert d1["items"][0]["height"] == 640
            assert d1["items"][1]["status"] == "failed"
            assert "riêng tư" in d1["items"][1]["error_message"]
            assert d1["items"][2]["saved_filename"] == "3.mp4"

            # Verify first-frame thumbnail & streaming work immediately for downloaded item
            assert client.get(d1["items"][0]["thumbnail_url"]).status_code == 200
            assert (
                client.get(d1["items"][0]["stream_url"], headers={"Range": "bytes=0-255"}).status_code
                == 206
            )

            # 2. Batch 2 with "continue" mode -> auto-continues at 4.mp4 (after max existing 3.mp4)
            j2 = client.post(
                "/api/v1/media/downloads?inline=true",
                json={
                    "urls": ["https://www.facebook.com/reel/444444444444"],
                    "naming_mode": "continue",
                },
            )
            assert j2.status_code == 202
            d2 = j2.json()
            assert d2["status"] == "completed"
            assert d2["items"][0]["index_number"] == 4
            assert d2["items"][0]["saved_filename"] == "4.mp4"
            assert (reels_dir / "4.mp4").is_file()

            # 3. Batch 3 with "batch_folder" mode -> creates batch_YYYYMMDD_HHMMSS/1.mp4
            j3 = client.post(
                "/api/v1/media/downloads?inline=true",
                json={
                    "urls": ["https://www.facebook.com/reel/555555555555"],
                    "naming_mode": "batch_folder",
                },
            )
            assert j3.status_code == 202
            d3 = j3.json()
            assert d3["status"] == "completed"
            assert Path(d3["output_dir"]).name.startswith("batch_")
            assert d3["items"][0]["saved_filename"] == "1.mp4"
            assert Path(d3["items"][0]["saved_path"]).is_file()

            # 4. Batch 4 with "overwrite" mode -> starts at 1.mp4 again
            j4 = client.post(
                "/api/v1/media/downloads?inline=true",
                json={
                    "urls": ["https://www.facebook.com/reel/666666666666"],
                    "naming_mode": "overwrite",
                },
            )
            assert j4.status_code == 202
            assert j4.json()["items"][0]["saved_filename"] == "1.mp4"

            # 5. History endpoint lists all 4 jobs newest-first
            history = client.get("/api/v1/media/downloads").json()
            assert len(history) == 4
            assert history[0]["id"] == j4.json()["id"]
    finally:
        app.dependency_overrides.clear()

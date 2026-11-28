import platform
import subprocess
import sys
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.modules.health.schemas import (
    DatabaseStatus,
    FfmpegStatus,
    HealthResponse,
    ModuleSummary,
)

REGISTERED_MODULES: list[ModuleSummary] = [
    ModuleSummary(
        id="health",
        name="System & Health",
        status="active",
        description="Kiểm tra trạng thái Backend, SQLite và FFmpeg local.",
    ),
    ModuleSummary(
        id="facebook",
        name="Facebook Pages & Token",
        status="active",
        description="Quản lý Nhóm Ca, System User Token (mã hóa local), quét Fanpage & kiểm tra đăng bài/thống kê thật.",
    ),
    ModuleSummary(
        id="analytics",
        name="Fanpage Analytics",
        status="active",
        description="Thống kê Fanpage, danh sách Reels, biểu đồ tăng trưởng view, trạng thái khóa Page & Auto-Sync.",
    ),
    ModuleSummary(
        id="autopost",
        name="Auto Post & Scheduler",
        status="planned",
        description="Tự động đăng bài & lập lịch đăng lên nhiều Fanpage qua Meta Graph API.",
    ),
    ModuleSummary(
        id="media",
        name="Media Studio",
        status="active",
        description="Thư viện Video dùng chung (frame đầu + hover zoom + xem preview), quản lý thư mục & xử lý FFmpeg.",
    ),
]


def check_database(db: Session) -> DatabaseStatus:
    try:
        db.execute(text("SELECT 1"))
        journal_mode = db.execute(text("PRAGMA journal_mode;")).scalar()
        return DatabaseStatus(
            connected=True,
            engine="sqlite",
            journal_mode=str(journal_mode) if journal_mode else None,
        )
    except Exception as exc:  # pragma: no cover - defensive fallback
        return DatabaseStatus(connected=False, engine="sqlite", error=str(exc))


def check_ffmpeg(binary: str) -> FfmpegStatus:
    try:
        proc = subprocess.run(
            [binary, "-version"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if proc.returncode == 0:
            first_line = (proc.stdout or "").splitlines()[0].strip() if proc.stdout else None
            return FfmpegStatus(available=True, binary=binary, version=first_line)
        return FfmpegStatus(
            available=False,
            binary=binary,
            error=(proc.stderr or f"Exited with code {proc.returncode}").strip(),
        )
    except FileNotFoundError:
        return FfmpegStatus(available=False, binary=binary, error="FFmpeg binary not found in PATH")
    except Exception as exc:  # pragma: no cover - defensive fallback
        return FfmpegStatus(available=False, binary=binary, error=str(exc))


def get_health_status(db: Session) -> HealthResponse:
    settings = get_settings()
    db_status = check_database(db)
    ffmpeg_status = check_ffmpeg(settings.ffmpeg_path)
    overall = "ok" if db_status.connected else "degraded"

    return HealthResponse(
        status=overall,
        app_name=settings.app_name,
        app_version=settings.app_version,
        environment=settings.app_env,
        python_version=sys.version.split()[0],
        os=f"{platform.system()} {platform.release()}",
        media_dir=str(settings.resolved_media_dir),
        max_concurrent_video_jobs=settings.max_concurrent_video_jobs,
        database=db_status,
        ffmpeg=ffmpeg_status,
        modules=REGISTERED_MODULES,
    )

import ctypes
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import get_active_custom_media_dir, get_settings
from app.modules.health.schemas import (
    ActiveJobsResponse,
    ClearCacheResponse,
    DatabaseStatus,
    FfmpegStatus,
    HardwareProfileOut,
    HealthResponse,
    ModuleSummary,
    StorageUsageOut,
    SystemSettingsOut,
    SystemSettingsUpdate,
)

REGISTERED_MODULES: list[ModuleSummary] = [
    ModuleSummary(
        id="health",
        name="Cài đặt hệ thống",
        status="active",
        description="Cấu hình hiệu năng, lưu trữ và dịch vụ nền cục bộ.",
    ),
    ModuleSummary(
        id="facebook",
        name="Facebook Pages & Token",
        status="active",
        description="Quản lý System User Token, quét Fanpage & kiểm tra quyền đăng bài.",
    ),
    ModuleSummary(
        id="analytics",
        name="Fanpage Analytics",
        status="active",
        description="Thống kê Fanpage, danh sách Reels, biểu đồ tăng trưởng view & Auto-Sync.",
    ),
    ModuleSummary(
        id="autopost",
        name="Auto Post & Scheduler",
        status="active",
        description="Tự động đăng bài & lập lịch đăng lên nhiều Fanpage qua Meta Graph API.",
    ),
    ModuleSummary(
        id="media",
        name="Media Studio",
        status="active",
        description="Thư viện Video dùng chung, biên tập hàng loạt theo Preset & xử lý FFmpeg.",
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
        kwargs: dict = {}
        if platform.system().lower() == "windows":
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        proc = subprocess.run(
            [binary, "-version"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
            **kwargs,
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


def _detect_ram_total_gb() -> float:
    if platform.system().lower() == "windows":
        try:
            class _MemoryStatusEx(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_uint32),
                    ("dwMemoryLoad", ctypes.c_uint32),
                    ("ullTotalPhys", ctypes.c_uint64),
                    ("ullAvailPhys", ctypes.c_uint64),
                    ("ullTotalPageFile", ctypes.c_uint64),
                    ("ullAvailPageFile", ctypes.c_uint64),
                    ("ullTotalVirtual", ctypes.c_uint64),
                    ("ullAvailVirtual", ctypes.c_uint64),
                    ("sullAvailExtendedVirtual", ctypes.c_uint64),
                ]

            stat = _MemoryStatusEx()
            stat.dwLength = ctypes.sizeof(_MemoryStatusEx)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):  # type: ignore[attr-defined]
                if stat.ullTotalPhys > 0:
                    return round(stat.ullTotalPhys / (1024**3), 1)
        except Exception:
            pass
    return 8.0


def _detect_nvidia_gpu() -> tuple[str | None, float | None]:
    try:
        kwargs: dict = {}
        if platform.system().lower() == "windows":
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        proc = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=name,memory.total",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
            **kwargs,
        )
        if proc.returncode != 0 or not proc.stdout:
            return None, None
        first_line = proc.stdout.strip().splitlines()[0].strip()
        if not first_line:
            return None, None
        parts = [p.strip() for p in first_line.split(",")]
        gpu_name = parts[0] if parts else None
        vram_gb: float | None = None
        if len(parts) >= 2:
            try:
                vram_mib = float(parts[1])
                if vram_mib > 0:
                    vram_gb = round(vram_mib / 1024.0, 1)
            except ValueError:
                vram_gb = None
        return gpu_name, vram_gb
    except Exception:
        return None, None


def detect_hardware_profile() -> HardwareProfileOut:
    from app.modules.studio.render_engine import is_nvenc_available

    cfg = get_settings()
    cpu_cores = max(1, os.cpu_count() or 2)
    ram_total_gb = _detect_ram_total_gb()
    gpu_name, gpu_vram_gb = _detect_nvidia_gpu()
    nvenc_available = is_nvenc_available(cfg.ffmpeg_path)
    vram_val = float(gpu_vram_gb or 0.0)

    max_allowed = 8
    if nvenc_available and vram_val >= 8.0 and ram_total_gb >= 16.0 and cpu_cores >= 8:
        recommended = 3
        reason = (
            f"Máy có GPU {gpu_name or 'NVENC'} ({vram_val:.1f} GB VRAM), {ram_total_gb:.0f} GB RAM "
            f"và {cpu_cores} luồng CPU — khuyến nghị 3 luồng song song để đạt tốc độ tối ưu (có thể mở tối đa 8 luồng)."
        )
    elif (nvenc_available and vram_val >= 4.0 and ram_total_gb >= 8.0 and cpu_cores >= 6) or (
        ram_total_gb >= 16.0 and cpu_cores >= 8
    ):
        recommended = 2
        gpu_note = (
            f"GPU {gpu_name or 'NVENC'} ({vram_val:.1f} GB VRAM)"
            if nvenc_available
            else "CPU đa nhân"
        )
        reason = (
            f"Cấu hình tầm trung ({cpu_cores} luồng CPU, {ram_total_gb:.0f} GB RAM, {gpu_note}) "
            "— khuyến nghị 2 luồng song song để giữ ổn định và không quá tải VRAM (có thể mở tối đa 8 luồng)."
        )
    else:
        recommended = 1
        reason = (
            f"Cấu hình hiện tại ({cpu_cores} luồng CPU, {ram_total_gb:.0f} GB RAM"
            f"{f', VRAM {vram_val:.1f} GB' if gpu_vram_gb else ''}) — khuyến nghị chạy 1 luồng để render ổn định (có thể mở tối đa 8 luồng)."
        )

    return HardwareProfileOut(
        cpu_cores=cpu_cores,
        ram_total_gb=ram_total_gb,
        gpu_name=gpu_name,
        gpu_vram_gb=gpu_vram_gb,
        nvenc_available=nvenc_available,
        recommended_concurrent_jobs=recommended,
        max_allowed_concurrent_jobs=max_allowed,
        recommendation_reason=reason,
    )


def _dir_size_bytes(root: Path, *, exclude_dirs: set[Path] | None = None) -> int:
    if not root.exists():
        return 0
    excluded = {p.resolve() for p in (exclude_dirs or set())}
    total = 0
    stack: list[Path] = [root]
    while stack:
        cur = stack.pop()
        try:
            resolved_cur = cur.resolve()
        except OSError:
            continue
        if resolved_cur in excluded:
            continue
        try:
            with os.scandir(resolved_cur) as it:
                for entry in it:
                    try:
                        if entry.is_symlink():
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(Path(entry.path))
                        elif entry.is_file(follow_symlinks=False):
                            total += entry.stat(follow_symlinks=False).st_size
                    except OSError:
                        continue
        except OSError:
            continue
    return total


def compute_storage_usage(db: Session | None = None) -> StorageUsageOut:
    cfg = get_settings()
    media_dir = cfg.resolved_media_dir
    default_media_dir = cfg.resolved_local_media_dir
    logs_dir = cfg.resolved_logs_dir
    thumbs_dir = cfg.resolved_thumbs_dir
    previews_dir = cfg.resolved_studio_previews_dir

    configured_custom: str | None = None
    if db is not None:
        try:
            from app.modules.studio.service import ensure_studio_settings

            st_row = ensure_studio_settings(db)
            raw_custom = (st_row.custom_media_dir or "").strip()
            configured_custom = raw_custom or None
        except Exception:
            configured_custom = None

    active_custom = get_active_custom_media_dir()
    is_custom = active_custom is not None and (
        os.path.normcase(str(media_dir.resolve())) != os.path.normcase(str(default_media_dir.resolve()))
    )
    unavailable = bool(configured_custom and active_custom is None)

    disk_total_gb = 0.0
    disk_free_gb = 0.0
    disk_used_percent = 0.0
    try:
        usage = shutil.disk_usage(media_dir)
        if usage.total > 0:
            disk_total_gb = round(usage.total / (1024**3), 1)
            disk_free_gb = round(usage.free / (1024**3), 1)
            disk_used_percent = round((usage.used / usage.total) * 100.0, 1)
    except OSError:
        pass

    cache_bytes = _dir_size_bytes(thumbs_dir) + _dir_size_bytes(previews_dir)
    media_bytes = _dir_size_bytes(media_dir, exclude_dirs={thumbs_dir, previews_dir})

    return StorageUsageOut(
        media_dir=str(media_dir),
        default_media_dir=str(default_media_dir),
        is_custom_media_dir=is_custom,
        configured_custom_media_dir=configured_custom,
        custom_media_dir_unavailable=unavailable,
        logs_dir=str(logs_dir),
        disk_total_gb=disk_total_gb,
        disk_free_gb=disk_free_gb,
        disk_used_percent=disk_used_percent,
        media_size_bytes=media_bytes,
        cache_size_bytes=cache_bytes,
    )


def get_health_status(db: Session) -> HealthResponse:
    from app.modules.studio.service import ensure_studio_settings

    settings = get_settings()
    db_status = check_database(db)
    ffmpeg_status = check_ffmpeg(settings.ffmpeg_path)
    overall = "ok" if db_status.connected else "degraded"
    max_jobs = settings.max_concurrent_video_jobs
    try:
        studio_row = ensure_studio_settings(db)
        max_jobs = int(studio_row.max_concurrent_video_jobs or settings.max_concurrent_video_jobs)
    except Exception:
        pass

    return HealthResponse(
        status=overall,
        app_name=settings.app_name,
        app_version=settings.app_version,
        environment=settings.app_env,
        python_version=sys.version.split()[0],
        os=f"{platform.system()} {platform.release()}",
        media_dir=str(settings.resolved_media_dir),
        max_concurrent_video_jobs=max_jobs,
        database=db_status,
        ffmpeg=ffmpeg_status,
        modules=REGISTERED_MODULES,
    )


def get_system_settings(db: Session) -> SystemSettingsOut:
    from app.modules.studio.service import ensure_studio_settings

    cfg = get_settings()
    studio_row = ensure_studio_settings(db)
    hardware = detect_hardware_profile()
    storage = compute_storage_usage(db)
    ffmpeg_status = check_ffmpeg(cfg.ffmpeg_path)
    configured_jobs = max(
        1,
        min(
            int(studio_row.max_concurrent_video_jobs or hardware.recommended_concurrent_jobs),
            hardware.max_allowed_concurrent_jobs,
        ),
    )

    return SystemSettingsOut(
        app_name=cfg.app_name,
        app_version=cfg.app_version,
        engine_ready=bool(ffmpeg_status.available),
        max_concurrent_video_jobs=configured_jobs,
        use_nvenc=bool(studio_row.use_nvenc and hardware.nvenc_available),
        whisper_model_default=studio_row.whisper_model_default or "small.en",
        hardware=hardware,
        storage=storage,
    )


def update_system_settings(db: Session, payload: SystemSettingsUpdate) -> SystemSettingsOut:
    from app.modules.studio.service import ensure_studio_settings

    studio_row = ensure_studio_settings(db)
    hardware = detect_hardware_profile()

    if payload.max_concurrent_video_jobs is not None:
        clamped = max(1, min(int(payload.max_concurrent_video_jobs), hardware.max_allowed_concurrent_jobs))
        studio_row.max_concurrent_video_jobs = clamped
    if payload.use_nvenc is not None:
        studio_row.use_nvenc = bool(payload.use_nvenc and hardware.nvenc_available)
    if payload.whisper_model_default is not None:
        studio_row.whisper_model_default = payload.whisper_model_default

    db.commit()
    db.refresh(studio_row)
    return get_system_settings(db)


def clear_temp_cache() -> ClearCacheResponse:
    cfg = get_settings()
    targets = [cfg.resolved_thumbs_dir, cfg.resolved_studio_previews_dir]
    freed_bytes = 0
    removed_files = 0

    for root in targets:
        if not root.exists():
            continue
        for item in list(root.rglob("*")):
            if item.is_file():
                try:
                    size = item.stat().st_size
                    item.unlink(missing_ok=True)
                    freed_bytes += size
                    removed_files += 1
                except OSError:
                    continue
        # Remove empty nested subdirectories cleanly, keeping root directory intact
        for sub in sorted((p for p in root.rglob("*") if p.is_dir()), reverse=True):
            try:
                sub.rmdir()
            except OSError:
                continue

    freed_mb = freed_bytes / (1024 * 1024)
    msg = (
        f"Đã dọn {removed_files} tệp bộ nhớ đệm tạm (giải phóng {freed_mb:.1f} MB)."
        if removed_files > 0
        else "Bộ nhớ đệm tạm đang trống, không có tệp cần dọn."
    )
    return ClearCacheResponse(
        freed_bytes=freed_bytes,
        removed_files=removed_files,
        message=msg,
    )


def get_active_jobs_status(db: Session) -> ActiveJobsResponse:
    from sqlalchemy import func, select
    from app.modules.stories.models import ScrapedStory
    from app.modules.studio.models import StudioAutoJob, StudioBatchJob

    auto_active = int(
        db.execute(
            select(func.count(StudioAutoJob.id)).where(
                StudioAutoJob.status.in_(("queued", "running", "pausing"))
            )
        ).scalar_one()
        or 0
    )
    batch_active = int(
        db.execute(
            select(func.count(StudioBatchJob.id)).where(
                StudioBatchJob.status.in_(("queued", "running"))
            )
        ).scalar_one()
        or 0
    )
    story_active = int(
        db.execute(
            select(func.count(ScrapedStory.id)).where(
                ScrapedStory.status.in_(("extracting", "scraping", "publishing"))
            )
        ).scalar_one()
        or 0
    )
    total = auto_active + batch_active + story_active
    return ActiveJobsResponse(
        has_active_jobs=total > 0,
        total_active_jobs=total,
        auto_pipeline_active=auto_active,
        batch_render_active=batch_active,
        story_scrape_active=story_active,
    )

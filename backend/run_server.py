"""Standalone entrypoint for the PyInstaller-packaged Anhtonton Studio backend."""

import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import subprocess
import sys

# Ensure backend package root is importable in both dev and frozen PyInstaller modes
if getattr(sys, "frozen", False):
    BASE_DIR = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent)).resolve()
else:
    BASE_DIR = Path(__file__).resolve().parent

if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))


def _patch_windows_no_window_subprocess() -> None:
    """Prevent flashing black CMD windows when spawning ffmpeg/ffprobe/yt-dlp/realesrgan from windowed .exe."""
    if sys.platform != "win32":
        return
    create_no_window = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    if not create_no_window:
        return
    orig_popen = subprocess.Popen

    class _NoWindowPopen(orig_popen):
        def __init__(self, *args, **kwargs):
            flags = kwargs.get("creationflags", 0) or 0
            kwargs["creationflags"] = flags | create_no_window
            super().__init__(*args, **kwargs)

    subprocess.Popen = _NoWindowPopen  # type: ignore[misc]


def _configure_logging() -> Path:
    from app.core.config import get_settings

    logs_dir = get_settings().resolved_logs_dir
    log_file = logs_dir / "backend.log"

    # Guard against sys.stdout/stderr being None in PyInstaller windowed mode
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")

    root_logger = logging.getLogger()
    root_logger.setLevel(logging.INFO)
    if not root_logger.handlers:
        handler = RotatingFileHandler(
            str(log_file),
            maxBytes=5 * 1024 * 1024,
            backupCount=3,
            encoding="utf-8",
        )
        formatter = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
        handler.setFormatter(formatter)
        root_logger.addHandler(handler)
    return log_file


def _run_alembic_upgrade() -> None:
    """Automatically migrate local SQLite schema to latest Alembic head on startup."""
    from alembic import command
    from alembic.config import Config
    from app.core.config import get_settings

    alembic_dir = BASE_DIR / "alembic"
    alembic_ini = BASE_DIR / "alembic.ini"
    if not alembic_dir.is_dir():
        logging.warning("Alembic directory not found at %s; skipping auto-migration.", alembic_dir)
        return

    cfg = Config(str(alembic_ini)) if alembic_ini.is_file() else Config()
    cfg.set_main_option("script_location", str(alembic_dir))
    cfg.set_main_option("sqlalchemy.url", get_settings().resolved_database_url)
    command.upgrade(cfg, "head")
    logging.info("Alembic upgrade head completed cleanly.")


def main() -> None:
    _patch_windows_no_window_subprocess()
    log_file = _configure_logging()
    logging.info("Starting Anhtonton Studio Backend (log: %s)", log_file)

    try:
        _run_alembic_upgrade()
    except Exception:
        logging.exception("Alembic auto-migration failed; falling back to init_db().")

    import uvicorn
    from app.core.config import get_settings
    from app.main import app

    settings = get_settings()
    logging.info(
        "Binding FastAPI server on http://%s:%s (APP_DATA_DIR=%s)",
        settings.api_host,
        settings.api_port,
        settings.resolved_app_data_root,
    )
    uvicorn.run(
        app,
        host=settings.api_host,
        port=settings.api_port,
        log_config=None,
        access_log=False,
    )


if __name__ == "__main__":
    main()

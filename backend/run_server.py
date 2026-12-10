"""Standalone entrypoint for the PyInstaller-packaged AutoReel Studio backend."""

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


def _migrate_legacy_lite_data_if_needed(
    legacy_user_data_dir: str | None = None,
    target_app_data_root: Path | None = None,
    target_db_path: Path | None = None,
) -> bool:
    """One-time safe copy of legacy shared Lite DB/assets into the isolated Lite userData folder."""
    from contextlib import closing
    import shutil
    import sqlite3
    from app.core.config import get_settings

    try:
        raw_legacy = legacy_user_data_dir if legacy_user_data_dir is not None else os.environ.get("LEGACY_LITE_USER_DATA_DIR", "")
        raw_legacy = (raw_legacy or "").strip()
        if not raw_legacy:
            return False

        settings = get_settings()
        legacy_root = Path(raw_legacy).resolve()
        dest_root = (target_app_data_root or settings.resolved_app_data_root).resolve()
        if legacy_root == dest_root:
            return False

        dest_db = target_db_path if target_db_path is not None else settings.resolved_database_path
        if dest_db is None or (dest_db.is_file() and dest_db.stat().st_size > 0):
            return False

        legacy_db = legacy_root / "data" / "anhtonton.db"
        if not legacy_db.is_file() or legacy_db.stat().st_size == 0:
            return False

        # Only migrate if legacy DB actually contains Lite license_state (avoid copying Full-only DB)
        src_uri = f"file:{legacy_db.as_posix()}?mode=ro"
        with closing(sqlite3.connect(src_uri, uri=True, timeout=5)) as src_conn:
            has_license = src_conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='license_state'"
            ).fetchone()
            if not has_license:
                logging.info(
                    "Legacy DB at %s has no license_state table; skipping Lite migration.",
                    legacy_db,
                )
                return False

            dest_db.parent.mkdir(parents=True, exist_ok=True)
            tmp_db = dest_db.with_suffix(".db.migrating")
            if tmp_db.exists():
                tmp_db.unlink()
            with closing(sqlite3.connect(tmp_db, timeout=30)) as dst_conn:
                src_conn.backup(dst_conn)
        os.replace(tmp_db, dest_db)

        for rel in ("filters", "icons", "outros"):
            src_assets = legacy_root / "data" / "media" / "studio" / rel
            dst_assets = dest_root / "data" / "media" / "studio" / rel
            if src_assets.is_dir():
                try:
                    shutil.copytree(src_assets, dst_assets, dirs_exist_ok=True)
                except Exception as exc:
                    logging.warning("Failed copying legacy studio %s assets: %s", rel, exc)

        logging.info("Migrated legacy Lite DB from %s to %s", legacy_db, dest_db)
        return True
    except Exception:
        logging.exception("Legacy Lite data migration failed; continuing with clean startup.")
        return False


def _read_alembic_versions(db_url: str) -> list[str]:
    """Read current revision IDs from alembic_version if the table exists."""
    import sqlalchemy as sa

    eng = sa.create_engine(db_url, future=True)
    try:
        with eng.connect() as conn:
            inspector = sa.inspect(conn)
            if "alembic_version" not in set(inspector.get_table_names()):
                return []
            rows = conn.execute(sa.text("SELECT version_num FROM alembic_version")).fetchall()
            return [str(r[0]) for r in rows if r and r[0]]
    finally:
        eng.dispose()


def _reconcile_orm_schema_on_url(db_url: str) -> list[str]:
    """Ensure all ORM tables and columns exist on the target database URL."""
    import sqlalchemy as sa
    import app.main  # noqa: F401 - register all ORM models on Base.metadata
    from app.core.database import Base, ensure_orm_schema_columns

    eng = sa.create_engine(db_url, future=True)
    try:
        Base.metadata.create_all(bind=eng)
        return ensure_orm_schema_columns(eng)
    finally:
        eng.dispose()


def _run_alembic_upgrade(
    alembic_dir: Path | None = None,
    alembic_ini: Path | None = None,
    db_url: str | None = None,
) -> None:
    """Automatically migrate local SQLite schema to latest Alembic head on startup."""
    from alembic import command
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    from app.core.config import get_settings

    script_dir = alembic_dir or (BASE_DIR / "alembic")
    ini_path = alembic_ini or (BASE_DIR / "alembic.ini")
    if not script_dir.is_dir():
        logging.warning("Alembic directory not found at %s; skipping auto-migration.", script_dir)
        return

    target_db_url = db_url or get_settings().resolved_database_url
    cfg = Config(str(ini_path)) if ini_path.is_file() else Config()
    cfg.set_main_option("script_location", str(script_dir))
    cfg.set_main_option("sqlalchemy.url", target_db_url)
    cfg.attributes["sqlalchemy.url"] = target_db_url
    cfg.attributes["configure_logger"] = False

    known_revs = {rev.revision for rev in ScriptDirectory.from_config(cfg).walk_revisions()}
    current_revs = _read_alembic_versions(target_db_url)
    unknown_revs = [rev for rev in current_revs if rev not in known_revs]

    if unknown_revs:
        logging.warning(
            "Detected incompatible Alembic revision(s) %s; reconciling ORM schema and stamping to head.",
            unknown_revs,
        )
        added_cols = _reconcile_orm_schema_on_url(target_db_url)
        command.stamp(cfg, "head", purge=True)
        logging.info(
            "Schema reconciliation completed (added %d column(s)) and stamped to head.",
            len(added_cols),
        )
        return

    command.upgrade(cfg, "head")
    logging.info("Alembic upgrade head completed cleanly.")


def main() -> None:
    _patch_windows_no_window_subprocess()
    log_file = _configure_logging()
    logging.info("Starting AutoReel Studio Backend (log: %s)", log_file)

    _migrate_legacy_lite_data_if_needed()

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

import logging
from pathlib import Path
import sqlite3
import sys

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
import sqlalchemy as sa
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

import app.main  # noqa: F401 - register all ORM models on Base.metadata
from app.core.database import Base, ensure_orm_schema_columns
from app.modules.autopost.models import AutoPostSettings
from app.modules.studio.models import StudioPreset
import run_server


def _backend_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _head_revision() -> str:
    cfg = Config(str(_backend_root() / "alembic.ini"))
    cfg.set_main_option("script_location", str(_backend_root() / "alembic"))
    return ScriptDirectory.from_config(cfg).get_current_head()


def test_ensure_orm_schema_columns_adds_missing_preset_and_autopost_columns(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy.db"
    db_url = f"sqlite:///{db_path.as_posix()}"
    eng = create_engine(db_url, future=True)
    try:
        Base.metadata.create_all(bind=eng)
    finally:
        eng.dispose()

    # Recreate studio_presets without export_config_json and auto_post_settings without newer columns
    with sqlite3.connect(db_path) as conn:
        conn.execute("PRAGMA foreign_keys=OFF")
        conn.execute("DROP TABLE studio_presets")
        conn.execute(
            """
            CREATE TABLE studio_presets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name VARCHAR(160) NOT NULL,
                description TEXT,
                filter_id INTEGER,
                filter_intensity FLOAT NOT NULL DEFAULT 100.0,
                outro_id INTEGER,
                zoom_percent FLOAT NOT NULL DEFAULT 100.0,
                offset_x_percent FLOAT NOT NULL DEFAULT 0.0,
                offset_y_percent FLOAT NOT NULL DEFAULT 0.0,
                background_mode VARCHAR(16) NOT NULL DEFAULT 'blur',
                speed FLOAT NOT NULL DEFAULT 1.0,
                enhance_mode VARCHAR(24) NOT NULL DEFAULT 'none',
                enhance_strength FLOAT NOT NULL DEFAULT 55.0,
                subtitle_enabled BOOLEAN NOT NULL DEFAULT 0,
                subtitle_model VARCHAR(32) NOT NULL DEFAULT 'small.en',
                subtitle_config_json TEXT NOT NULL DEFAULT '{}',
                overlays_json TEXT NOT NULL DEFAULT '[]',
                preview_video_path TEXT,
                created_at DATETIME NOT NULL,
                updated_at DATETIME NOT NULL
            )
            """
        )
        conn.execute(
            """
            INSERT INTO studio_presets (name, created_at, updated_at)
            VALUES ('Legacy Preset', '2026-12-01 00:00:00', '2026-12-01 00:00:00')
            """
        )

        conn.execute("DROP TABLE auto_post_settings")
        conn.execute(
            """
            CREATE TABLE auto_post_settings (
                id INTEGER PRIMARY KEY,
                default_cooldown_hours FLOAT NOT NULL DEFAULT 5.0,
                default_top_views_limit INTEGER NOT NULL DEFAULT 3,
                default_comment_enabled BOOLEAN NOT NULL DEFAULT 1,
                default_comment_prefix VARCHAR(120) NOT NULL DEFAULT 'FULL STORY',
                delay_min_seconds INTEGER NOT NULL DEFAULT 60,
                delay_max_seconds INTEGER NOT NULL DEFAULT 120,
                comment_delay_min_seconds INTEGER NOT NULL DEFAULT 30,
                comment_delay_max_seconds INTEGER NOT NULL DEFAULT 60,
                max_posts_per_token_per_hour INTEGER NOT NULL DEFAULT 8,
                updated_at DATETIME NOT NULL
            )
            """
        )
        conn.commit()

    eng = create_engine(db_url, future=True)
    try:
        added = ensure_orm_schema_columns(eng)
        assert "studio_presets.export_config_json" in added
        assert "auto_post_settings.proxy_enabled" in added
        assert "auto_post_settings.encrypted_proxy_url" in added
        assert "auto_post_settings.proxy_masked" in added
        assert "auto_post_settings.auto_set_avatar_on_first_post" in added

        inspector = sa.inspect(eng)
        preset_cols = {c["name"] for c in inspector.get_columns("studio_presets")}
        autopost_cols = {c["name"] for c in inspector.get_columns("auto_post_settings")}
        assert "export_config_json" in preset_cols
        assert {
            "proxy_enabled",
            "encrypted_proxy_url",
            "proxy_masked",
            "auto_set_avatar_on_first_post",
        }.issubset(autopost_cols)

        SessionLocal = sessionmaker(bind=eng, autoflush=False, autocommit=False)
        with SessionLocal() as db:
            legacy = db.execute(select(StudioPreset).where(StudioPreset.name == "Legacy Preset")).scalar_one()
            assert legacy.export_config_json == "{}"

            created = StudioPreset(name="New Preset", export_config_json='{"target_fps":"30"}')
            db.add(created)
            db.commit()
            db.refresh(created)
            created.name = "Updated Preset"
            db.commit()

            ap = AutoPostSettings(id=1)
            db.add(ap)
            db.commit()
    finally:
        eng.dispose()


def test_run_alembic_upgrade_recovers_from_unknown_lite_revision(tmp_path: Path) -> None:
    db_path = tmp_path / "shared_lite.db"
    db_url = f"sqlite:///{db_path.as_posix()}"

    # Start from common ancestor k1b2c3d4e5f6, then simulate Lite stamping unknown revision s8c9d0e1f2a3
    cfg = Config(str(_backend_root() / "alembic.ini"))
    cfg.set_main_option("script_location", str(_backend_root() / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    cfg.attributes["sqlalchemy.url"] = db_url
    cfg.attributes["configure_logger"] = False
    command.upgrade(cfg, "k1b2c3d4e5f6")

    with sqlite3.connect(db_path) as conn:
        conn.execute("UPDATE alembic_version SET version_num = 's8c9d0e1f2a3'")
        conn.commit()

    run_server._run_alembic_upgrade(
        alembic_dir=_backend_root() / "alembic",
        alembic_ini=_backend_root() / "alembic.ini",
        db_url=db_url,
    )

    eng = create_engine(db_url, future=True)
    try:
        inspector = sa.inspect(eng)
        preset_cols = {c["name"] for c in inspector.get_columns("studio_presets")}
        assert "export_config_json" in preset_cols
    finally:
        eng.dispose()

    with sqlite3.connect(db_path) as conn:
        revs = [r[0] for r in conn.execute("SELECT version_num FROM alembic_version").fetchall()]
        assert revs == [_head_revision()]


def test_alembic_upgrade_preserves_root_logging_handlers(tmp_path: Path) -> None:
    db_path = tmp_path / "logging_check.db"
    db_url = f"sqlite:///{db_path.as_posix()}"
    sentinel_handler = logging.NullHandler()
    root_logger = logging.getLogger()
    root_logger.addHandler(sentinel_handler)
    try:
        run_server._run_alembic_upgrade(
            alembic_dir=_backend_root() / "alembic",
            alembic_ini=_backend_root() / "alembic.ini",
            db_url=db_url,
        )
        assert sentinel_handler in root_logger.handlers
    finally:
        root_logger.removeHandler(sentinel_handler)

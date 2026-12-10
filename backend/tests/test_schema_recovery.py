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
from app.modules.license.models import LicenseState
from app.modules.studio.models import StudioPreset
import run_server


def _backend_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _head_revision() -> str:
    cfg = Config(str(_backend_root() / "alembic.ini"))
    cfg.set_main_option("script_location", str(_backend_root() / "alembic"))
    return ScriptDirectory.from_config(cfg).get_current_head()


def test_ensure_orm_schema_columns_adds_missing_preset_and_license_columns(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy_lite.db"
    db_url = f"sqlite:///{db_path.as_posix()}"
    eng = create_engine(db_url, future=True)
    try:
        Base.metadata.create_all(bind=eng)
    finally:
        eng.dispose()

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
                offset_y_percent FLOAT NOT NULL DEFAULT 0.0,
                background_mode VARCHAR(16) NOT NULL DEFAULT 'blur',
                speed FLOAT NOT NULL DEFAULT 1.0,
                enhance_mode VARCHAR(24) NOT NULL DEFAULT 'none',
                enhance_strength FLOAT NOT NULL DEFAULT 55.0,
                subtitle_enabled BOOLEAN NOT NULL DEFAULT 0,
                subtitle_model VARCHAR(32) NOT NULL DEFAULT 'small.en',
                subtitle_config_json TEXT NOT NULL DEFAULT '{}',
                overlays_json TEXT NOT NULL DEFAULT '[]',
                created_at DATETIME NOT NULL,
                updated_at DATETIME NOT NULL
            )
            """
        )
        conn.execute(
            """
            INSERT INTO studio_presets (name, created_at, updated_at)
            VALUES ('Legacy Lite Preset', '2026-12-01 00:00:00', '2026-12-01 00:00:00')
            """
        )

        conn.execute("DROP TABLE license_state")
        conn.execute(
            """
            CREATE TABLE license_state (
                id INTEGER PRIMARY KEY,
                machine_id VARCHAR(64) NOT NULL,
                device_name VARCHAR(160) NOT NULL DEFAULT 'PC',
                status VARCHAR(32) NOT NULL DEFAULT 'unregistered',
                updated_at DATETIME NOT NULL
            )
            """
        )
        conn.commit()

    eng = create_engine(db_url, future=True)
    try:
        added = ensure_orm_schema_columns(eng)
        assert "studio_presets.offset_x_percent" in added
        assert "studio_presets.preview_video_path" in added
        assert "license_state.tier" in added
        assert "license_state.entitlements_json" in added
        assert "license_state.sig_version" in added

        inspector = sa.inspect(eng)
        preset_cols = {c["name"] for c in inspector.get_columns("studio_presets")}
        license_cols = {c["name"] for c in inspector.get_columns("license_state")}
        assert {"offset_x_percent", "preview_video_path"}.issubset(preset_cols)
        assert {"tier", "entitlements_json", "sig_version"}.issubset(license_cols)

        SessionLocal = sessionmaker(bind=eng, autoflush=False, autocommit=False)
        with SessionLocal() as db:
            legacy = db.execute(select(StudioPreset).where(StudioPreset.name == "Legacy Lite Preset")).scalar_one()
            assert legacy.offset_x_percent == 0.0

            created = StudioPreset(name="New Lite Preset")
            db.add(created)
            db.commit()
            db.refresh(created)
            assert created.id is not None

            lic = LicenseState(id=1, machine_id="test-machine")
            db.add(lic)
            db.commit()
    finally:
        eng.dispose()


def test_run_alembic_upgrade_recovers_from_unknown_full_revision(tmp_path: Path) -> None:
    db_path = tmp_path / "shared_full.db"
    db_url = f"sqlite:///{db_path.as_posix()}"

    cfg = Config(str(_backend_root() / "alembic.ini"))
    cfg.set_main_option("script_location", str(_backend_root() / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    cfg.attributes["sqlalchemy.url"] = db_url
    cfg.attributes["configure_logger"] = False
    command.upgrade(cfg, "k1b2c3d4e5f6")

    with sqlite3.connect(db_path) as conn:
        conn.execute("UPDATE alembic_version SET version_num = 'q6a7b8c9d0e1'")
        conn.commit()

    run_server._run_alembic_upgrade(
        alembic_dir=_backend_root() / "alembic",
        alembic_ini=_backend_root() / "alembic.ini",
        db_url=db_url,
    )

    eng = create_engine(db_url, future=True)
    try:
        inspector = sa.inspect(eng)
        assert "license_usage_daily" in set(inspector.get_table_names())
        license_cols = {c["name"] for c in inspector.get_columns("license_state")}
        assert {"tier", "entitlements_json", "sig_version"}.issubset(license_cols)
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


def test_migrate_legacy_lite_data_copies_when_license_state_exists(tmp_path: Path) -> None:
    legacy_dir = tmp_path / "anhtonton-frontend"
    target_dir = tmp_path / "AutoReel Studio Lite"
    legacy_db = legacy_dir / "data" / "anhtonton.db"
    target_db = target_dir / "data" / "anhtonton.db"

    legacy_db.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(legacy_db) as conn:
        conn.execute("CREATE TABLE license_state (id INTEGER PRIMARY KEY, machine_id TEXT)")
        conn.execute("INSERT INTO license_state (id, machine_id) VALUES (1, 'M123')")
        conn.commit()

    legacy_icon = legacy_dir / "data" / "media" / "studio" / "icons" / "sample.png"
    legacy_icon.parent.mkdir(parents=True, exist_ok=True)
    legacy_icon.write_bytes(b"png-bytes")

    migrated = run_server._migrate_legacy_lite_data_if_needed(
        legacy_user_data_dir=str(legacy_dir),
        target_app_data_root=target_dir,
        target_db_path=target_db,
    )
    assert migrated is True
    assert target_db.is_file()
    with sqlite3.connect(target_db) as conn:
        row = conn.execute("SELECT machine_id FROM license_state WHERE id = 1").fetchone()
        assert row == ("M123",)
    assert (target_dir / "data" / "media" / "studio" / "icons" / "sample.png").read_bytes() == b"png-bytes"


def test_migrate_legacy_lite_data_skips_full_only_db(tmp_path: Path) -> None:
    legacy_dir = tmp_path / "anhtonton-frontend"
    target_dir = tmp_path / "AutoReel Studio Lite"
    legacy_db = legacy_dir / "data" / "anhtonton.db"
    target_db = target_dir / "data" / "anhtonton.db"

    legacy_db.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(legacy_db) as conn:
        conn.execute("CREATE TABLE studio_presets (id INTEGER PRIMARY KEY, name TEXT)")
        conn.execute("INSERT INTO studio_presets (id, name) VALUES (1, 'Full Preset')")
        conn.commit()

    migrated = run_server._migrate_legacy_lite_data_if_needed(
        legacy_user_data_dir=str(legacy_dir),
        target_app_data_root=target_dir,
        target_db_path=target_db,
    )
    assert migrated is False
    assert not target_db.exists()

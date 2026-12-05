import sys
from pathlib import Path
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import get_settings
from app.core.database import Base, get_db
from app.core.security import decrypt_secret, encrypt_secret, mask_secret
from app.main import app, create_app


def test_health_endpoint() -> None:
    with TestClient(app) as client:
        response = client.get("/api/v1/health")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["app_name"] == "AutoReel Studio"
    assert payload["database"]["connected"] is True
    assert payload["database"]["journal_mode"] == "wal"
    assert isinstance(payload["modules"], list)
    assert any(m["id"] == "health" for m in payload["modules"])


def test_secret_encryption_and_masking() -> None:
    sample_token = "EAAGm0PX4ZCpsBA_sample_system_user_token_123456"
    stored = encrypt_secret(sample_token)
    assert stored == sample_token
    assert decrypt_secret(stored) == sample_token
    assert mask_secret(sample_token) == "EAAG...3456"
    assert mask_secret("short") == "*****"


def test_system_settings_and_clear_cache(tmp_path, monkeypatch) -> None:
    db_file = tmp_path / "sys_settings_test.db"
    media_dir = tmp_path / "media"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("MEDIA_DIR", str(media_dir))
    get_settings.cache_clear()

    engine = create_engine(
        f"sqlite:///{db_file.as_posix()}", connect_args={"check_same_thread": False}
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    test_app = create_app()

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    test_app.dependency_overrides[get_db] = override_get_db

    cfg = get_settings()
    dummy_thumb = cfg.resolved_thumbs_dir / "temp_preview.jpg"
    dummy_thumb.write_bytes(b"1234567890" * 100)

    with TestClient(test_app) as client:
        res = client.get("/api/v1/system/settings")
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["app_name"] == "AutoReel Studio"
        assert data["hardware"]["cpu_cores"] >= 1
        assert data["hardware"]["ram_total_gb"] > 0
        assert data["hardware"]["recommended_concurrent_jobs"] >= 1
        assert data["hardware"]["max_allowed_concurrent_jobs"] >= 2
        assert data["storage"]["cache_size_bytes"] >= 1000

        upd = client.patch(
            "/api/v1/system/settings",
            json={
                "max_concurrent_video_jobs": 2,
                "whisper_model_default": "base.en",
            },
        )
        assert upd.status_code == 200, upd.text
        assert upd.json()["whisper_model_default"] == "base.en"
        assert upd.json()["max_concurrent_video_jobs"] <= data["hardware"]["max_allowed_concurrent_jobs"]

        cleared = client.post("/api/v1/system/clear-cache")
        assert cleared.status_code == 200, cleared.text
        c_payload = cleared.json()
        assert c_payload["removed_files"] >= 1
        assert c_payload["freed_bytes"] >= 1000
        assert not dummy_thumb.exists()

    engine.dispose()
    get_settings.cache_clear()

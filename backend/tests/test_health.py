import sys
from pathlib import Path
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.security import decrypt_secret, encrypt_secret, mask_secret
from app.main import app


def test_health_endpoint() -> None:
    with TestClient(app) as client:
        response = client.get("/api/v1/health")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["app_name"] == "Anhtonton Studio"
    assert payload["database"]["connected"] is True
    assert payload["database"]["journal_mode"] == "wal"
    assert isinstance(payload["modules"], list)
    assert any(m["id"] == "health" for m in payload["modules"])


def test_secret_encryption_and_masking() -> None:
    sample_token = "EAAGm0PX4ZCpsBA_sample_system_user_token_123456"
    encrypted = encrypt_secret(sample_token)
    assert encrypted != sample_token
    assert decrypt_secret(encrypted) == sample_token
    assert mask_secret(sample_token) == "EAAG...3456"
    assert mask_secret("short") == "*****"

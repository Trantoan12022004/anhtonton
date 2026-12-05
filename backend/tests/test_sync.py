from pathlib import Path
import sys
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.main import create_app


def test_google_drive_sync_endpoints_disabled_in_commercial_release() -> None:
    app = create_app()
    with TestClient(app) as client:
        assert client.get("/api/v1/sync/status").status_code == 404
        assert client.post("/api/v1/sync/save").status_code == 404

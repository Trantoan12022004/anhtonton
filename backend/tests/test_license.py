from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings
from app.core.database import Base, get_db
from app.main import create_app
from app.modules.license import service as license_service
from app.modules.license.models import LicenseState
from app.modules.license.sheets_license_client import (
    LicenseSheetError,
    compute_license_hmac,
)

TEST_SECRET = "unit-test-hmac-secret-2026"
TEST_MACHINE_ID = "ART-AAAA-BBBB-CCCC"
TEST_DEVICE_NAME = "TEST-PC"


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


class FakeLicenseSheetClient:
    def __init__(self, secret: str = TEST_SECRET) -> None:
        self.secret = secret
        self.fail_network = False
        self.override_signature: str | None = None
        self.plans: list[dict[str, Any]] = [
            {
                "plan_code": "plan_30d",
                "name": "Gói 30 ngày",
                "duration_days": 30,
                "price_label": "Liên hệ Admin",
                "description": "Mở khóa 30 ngày",
                "is_active": True,
                "sort_order": 1,
            }
        ]
        self.record: dict[str, Any] = {
            "machine_id": TEST_MACHINE_ID,
            "status": "unlicensed",
            "plan_code": "",
            "plan_name": "",
            "plan_days": 0,
            "activated_at": "",
            "expires_at": "",
            "revoked_at": "",
            "admin_note": "",
        }
        self.server_now: datetime = datetime.now(timezone.utc)

    def _signed_response(self) -> dict[str, Any]:
        st = _iso(self.server_now)
        sig = (
            self.override_signature
            if self.override_signature is not None
            else compute_license_hmac(
                secret=self.secret,
                machine_id=self.record.get("machine_id", TEST_MACHINE_ID),
                status=self.record.get("status", "unlicensed"),
                plan_code=self.record.get("plan_code"),
                activated_at=self.record.get("activated_at"),
                expires_at=self.record.get("expires_at"),
                revoked_at=self.record.get("revoked_at"),
                server_time=st,
            )
        )
        return {
            "ok": True,
            "server_time": st,
            "license": dict(self.record),
            "signature": sig,
        }

    async def fetch_plans(self, sheet_url: str) -> list[dict[str, Any]]:
        _ = sheet_url
        if self.fail_network:
            raise LicenseSheetError("Network offline")
        return list(self.plans)

    async def fetch_status(
        self,
        sheet_url: str,
        machine_id: str,
        app_edition: str,
        app_version: str,
    ) -> dict[str, Any]:
        _ = (sheet_url, app_edition, app_version)
        if self.fail_network:
            raise LicenseSheetError("Network offline")
        self.record["machine_id"] = machine_id
        return self._signed_response()

    async def submit_request(
        self,
        sheet_url: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        _ = sheet_url
        if self.fail_network:
            raise LicenseSheetError("Network offline")
        self.record.update(
            {
                "machine_id": payload["machine_id"],
                "user_name": payload["user_name"],
                "contact": payload["contact"],
                "user_note": payload.get("user_note", ""),
                "plan_code": payload.get("plan_code", "plan_30d"),
                "plan_name": "Gói 30 ngày",
                "plan_days": 30,
                "status": "pending",
                "requested_at": _iso(self.server_now),
            }
        )
        return self._signed_response()


def _build_env(tmp_path: Path, monkeypatch):
    db_file = tmp_path / "license_test.db"
    engine = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False},
        future=True,
    )
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(
        bind=engine, autoflush=False, autocommit=False, expire_on_commit=False
    )

    fake_client = FakeLicenseSheetClient()
    enforced_settings = Settings(
        license_sheet_url="https://script.google.com/macros/s/fake-test/exec",
        license_signing_secret=TEST_SECRET,
        license_enforcement_enabled=True,
        license_offline_grace_hours=24,
        license_check_cache_seconds=120,
    )

    monkeypatch.setattr(license_service, "get_settings", lambda: enforced_settings)
    monkeypatch.setattr(license_service, "get_license_sheet_client", lambda: fake_client)
    monkeypatch.setattr(
        license_service,
        "get_machine_identity",
        lambda: (TEST_MACHINE_ID, TEST_DEVICE_NAME),
    )

    app = create_app()

    def _override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    return TestClient(app), TestingSessionLocal, fake_client


def test_license_full_lifecycle_lock_request_approve_revoke(tmp_path: Path, monkeypatch) -> None:
    client, _SessionLocal, fake = _build_env(tmp_path, monkeypatch)

    # 1. Whitelisted endpoints stay open, business endpoints return 403 when unlicensed
    assert client.get("/api/v1/health").status_code == 200
    plans_res = client.get("/api/v1/license/plans")
    assert plans_res.status_code == 200
    assert plans_res.json()["plans"][0]["plan_code"] == "plan_30d"
    assert plans_res.json()["plans"][0]["duration_days"] == 30

    status_res = client.get("/api/v1/license/status")
    assert status_res.status_code == 200
    st = status_res.json()
    assert st["machine_id"] == TEST_MACHINE_ID
    assert st["status"] == "unlicensed"
    assert st["is_unlocked"] is False

    assert client.get("/api/v1/content/sources").status_code == 403
    assert client.get("/api/v1/media/folders").status_code == 403

    # 2. User submits 30-day activation request -> pending (still locked)
    req_res = client.post(
        "/api/v1/license/request",
        json={
            "plan_code": "plan_30d",
            "user_name": "Nguyen Van A",
            "contact": "0909123456",
            "user_note": "Can dung gap",
        },
    )
    assert req_res.status_code == 200
    assert req_res.json()["status"] == "pending"
    assert req_res.json()["is_unlocked"] is False
    assert client.get("/api/v1/content/sources").status_code == 403

    # 3. Admin approves 30 days -> force check unlocks immediately
    now = datetime.now(timezone.utc)
    fake.server_now = now
    fake.record.update(
        {
            "status": "active",
            "plan_code": "plan_30d",
            "plan_name": "Gói 30 ngày",
            "plan_days": 30,
            "activated_at": _iso(now),
            "expires_at": _iso(now + timedelta(days=30)),
            "revoked_at": "",
        }
    )
    unlocked_res = client.get("/api/v1/license/status?force=true")
    assert unlocked_res.status_code == 200
    u_data = unlocked_res.json()
    assert u_data["status"] == "active"
    assert u_data["is_unlocked"] is True
    assert u_data["days_remaining"] == 30

    # Business APIs are now unlocked
    assert client.get("/api/v1/content/sources").status_code == 200

    # 4. Admin revokes -> force check locks immediately
    fake.record.update(
        {
            "status": "revoked",
            "revoked_at": _iso(now + timedelta(minutes=5)),
            "admin_note": "Tam khoa tai khoan",
        }
    )
    revoked_res = client.get("/api/v1/license/status?force=true")
    assert revoked_res.status_code == 200
    assert revoked_res.json()["status"] == "revoked"
    assert revoked_res.json()["is_unlocked"] is False
    assert client.get("/api/v1/content/sources").status_code == 403


def test_license_rejects_bad_hmac_db_tampering_and_machine_copy(tmp_path: Path, monkeypatch) -> None:
    client, SessionLocal, fake = _build_env(tmp_path, monkeypatch)
    now = datetime.now(timezone.utc)
    fake.server_now = now
    fake.record.update(
        {
            "status": "active",
            "plan_code": "plan_30d",
            "plan_days": 30,
            "activated_at": _iso(now),
            "expires_at": _iso(now + timedelta(days=30)),
            "revoked_at": "",
        }
    )

    # Bad HMAC from spoofed server must NOT unlock
    fake.override_signature = "0" * 64
    bad_res = client.get("/api/v1/license/status?force=true")
    assert bad_res.status_code == 200
    assert bad_res.json()["is_unlocked"] is False
    assert client.get("/api/v1/content/sources").status_code == 403

    # Valid HMAC unlocks
    fake.override_signature = None
    assert client.get("/api/v1/license/status?force=true").json()["is_unlocked"] is True
    assert client.get("/api/v1/content/sources").status_code == 200

    # Tampering SQLite expiry locally invalidates local integrity signature -> locked
    with SessionLocal() as db:
        row = db.get(LicenseState, 1)
        assert row is not None
        row.expires_at = _iso(now + timedelta(days=3650))
        db.commit()
    assert client.get("/api/v1/content/sources").status_code == 403

    # Re-verify cleanly, then simulate copying DB to another machine -> locked
    assert client.get("/api/v1/license/status?force=true").json()["is_unlocked"] is True
    monkeypatch.setattr(
        license_service,
        "get_machine_identity",
        lambda: ("ART-9999-8888-7777", "OTHER-PC"),
    )
    assert client.get("/api/v1/content/sources").status_code == 403


def test_license_offline_grace_and_clock_tampering(tmp_path: Path, monkeypatch) -> None:
    client, SessionLocal, fake = _build_env(tmp_path, monkeypatch)
    now = datetime.now(timezone.utc)
    fake.server_now = now
    fake.record.update(
        {
            "status": "active",
            "plan_code": "plan_30d",
            "plan_days": 30,
            "activated_at": _iso(now),
            "expires_at": _iso(now + timedelta(days=30)),
            "revoked_at": "",
        }
    )
    assert client.get("/api/v1/license/status?force=true").json()["is_unlocked"] is True

    # Network goes offline within 24h grace period -> stays unlocked with offline_grace_active=True
    fake.fail_network = True
    offline_res = client.get("/api/v1/license/status?force=true")
    assert offline_res.status_code == 200
    assert offline_res.json()["is_unlocked"] is True
    assert offline_res.json()["offline_grace_active"] is True
    assert client.get("/api/v1/content/sources").status_code == 200

    # Simulate rolling Windows clock backward by 2 hours -> clock_tampered locks app
    monkeypatch.setattr(license_service, "_utcnow", lambda: now - timedelta(hours=2))
    tamper_res = client.get("/api/v1/license/status?force=true")
    assert tamper_res.status_code == 200
    assert tamper_res.json()["is_unlocked"] is False
    assert tamper_res.json()["clock_tampered"] is True
    assert client.get("/api/v1/content/sources").status_code == 403

    # Simulate offline > 24h grace window (25h later) -> locks app
    monkeypatch.setattr(license_service, "_utcnow", lambda: now + timedelta(hours=25))
    expired_grace = client.get("/api/v1/license/status?force=true")
    assert expired_grace.status_code == 200
    assert expired_grace.json()["is_unlocked"] is False
    assert client.get("/api/v1/content/sources").status_code == 403

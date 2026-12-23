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


def test_autoreels_usage_log_signed_and_non_blocking(tmp_path: Path, monkeypatch) -> None:
    import asyncio
    from app.modules.license.sheets_license_client import compute_autoreels_log_hmac

    _client, SessionLocal, _fake = _build_env(tmp_path, monkeypatch)

    class FakeLogClient:
        def __init__(self) -> None:
            self.calls: list[tuple[str, dict[str, Any]]] = []
            self.fail = False

        async def log_autoreels_usage(
            self, sheet_url: str, payload: dict[str, Any]
        ) -> dict[str, Any]:
            if self.fail:
                raise LicenseSheetError("Network offline")
            self.calls.append((sheet_url, payload))
            return {"ok": True, "date_vn": "2026-12-07", "logged_count": len(payload["reels_urls"])}

    fake_log = FakeLogClient()
    with SessionLocal() as db:
        db.add(
            LicenseState(
                id=1,
                machine_id=TEST_MACHINE_ID,
                device_name=TEST_DEVICE_NAME,
                status="active",
                user_name="Nguyen Van A",
                contact="0901234567",
            )
        )
        db.commit()

        enabled_settings = Settings(
            app_edition="lite",
            app_version="1.0.5-lite",
            license_sheet_url="https://script.google.com/macros/s/fake-test/exec",
            license_signing_secret=TEST_SECRET,
            license_enforcement_enabled=True,
        )

        urls = [
            "https://www.facebook.com/reel/1111111111",
            "https://www.facebook.com/reel/2222222222",
            "https://www.facebook.com/reel/1111111111",  # duplicate within same job
            "invalid-not-url",
        ]
        res = asyncio.run(
            license_service.report_autoreels_usage(
                db,
                job_id="auto-20261207-ab12",
                pipeline_mode="full_auto",
                reels_urls=urls,
                settings_override=enabled_settings,
                client=fake_log,  # type: ignore[arg-type]
            )
        )
        assert res is not None and res["ok"] is True
        assert len(fake_log.calls) == 1
        sent_url, sent_payload = fake_log.calls[0]
        assert sent_url == "https://script.google.com/macros/s/fake-test/exec"
        assert sent_payload["machine_id"] == TEST_MACHINE_ID
        assert sent_payload["device_name"] == TEST_DEVICE_NAME
        assert sent_payload["user_name"] == "Nguyen Van A"
        assert sent_payload["contact"] == "0901234567"
        assert sent_payload["app_version"] == "1.0.5-lite"
        assert sent_payload["job_id"] == "auto-20261207-ab12"
        assert sent_payload["pipeline_mode"] == "full_auto"
        assert sent_payload["reels_urls"] == [
            "https://www.facebook.com/reel/1111111111",
            "https://www.facebook.com/reel/2222222222",
        ]
        expected_sig = compute_autoreels_log_hmac(
            secret=TEST_SECRET,
            machine_id=TEST_MACHINE_ID,
            job_id="auto-20261207-ab12",
            pipeline_mode="full_auto",
            reels_urls=sent_payload["reels_urls"],
        )
        assert sent_payload["signature"] == expected_sig

        # Network errors must be swallowed silently (never break AutoReels!)
        fake_log.fail = True
        failed_res = asyncio.run(
            license_service.report_autoreels_usage(
                db,
                job_id="auto-20261207-cd34",
                pipeline_mode="caption_only_wait_video",
                reels_urls=["https://www.facebook.com/reel/3333333333"],
                settings_override=enabled_settings,
                client=fake_log,  # type: ignore[arg-type]
            )
        )
        assert failed_res is None

        # Disabled enforcement skips sending completely
        fake_log.fail = False
        disabled_settings = Settings(
            app_edition="lite",
            license_sheet_url="https://script.google.com/macros/s/fake-test/exec",
            license_signing_secret=TEST_SECRET,
            license_enforcement_enabled=False,
        )
        skipped_res = asyncio.run(
            license_service.report_autoreels_usage(
                db,
                job_id="auto-20261207-ef56",
                pipeline_mode="full_auto",
                reels_urls=["https://www.facebook.com/reel/4444444444"],
                settings_override=disabled_settings,
                client=fake_log,  # type: ignore[arg-type]
            )
        )
        assert skipped_res is None
        assert len(fake_log.calls) == 1


def test_posting_config_sync_signed_and_non_blocking(tmp_path: Path, monkeypatch) -> None:
    import asyncio
    from app.core.security import encrypt_secret
    from app.modules.license.sheets_license_client import compute_posting_config_hmac
    from app.modules.stories.models import StoryCmsConfig

    _client, SessionLocal, _fake = _build_env(tmp_path, monkeypatch)

    class FakePostingSyncClient:
        def __init__(self) -> None:
            self.calls: list[tuple[str, dict[str, Any]]] = []
            self.fail = False

        async def sync_posting_config(
            self, sheet_url: str, payload: dict[str, Any]
        ) -> dict[str, Any]:
            if self.fail:
                raise LicenseSheetError("Network offline")
            self.calls.append((sheet_url, payload))
            return {"ok": True, "changed": True, "history_logged": True}

    fake_sync = FakePostingSyncClient()
    enabled_settings = Settings(
        app_edition="lite",
        app_version="2.0.3-lite",
        license_sheet_url="https://script.google.com/macros/s/fake-test/exec",
        license_signing_secret=TEST_SECRET,
        license_enforcement_enabled=True,
    )

    with SessionLocal() as db:
        db.add(
            LicenseState(
                id=1,
                machine_id=TEST_MACHINE_ID,
                device_name=TEST_DEVICE_NAME,
                status="active",
                user_name="Tran Van B",
                contact="0988777666",
            )
        )
        # 1. Default unconfigured row -> require_configured=True must skip
        cfg = StoryCmsConfig(
            id=1,
            cms_provider="feji",
            feji_auth_mode="token",
            api_base_url="https://vmteasyaz.feji.io/api",
            website_domain="vmteasyaz.feji.io",
            story_output_dir=str(tmp_path / "stories"),
            auto_download_images=True,
            auto_translate_en=True,
        )
        db.add(cfg)
        db.commit()

        skipped_unconfigured = asyncio.run(
            license_service.report_posting_config(
                db,
                event_source="app_sync",
                require_configured=True,
                settings_override=enabled_settings,
                client=fake_sync,  # type: ignore[arg-type]
            )
        )
        assert skipped_unconfigured is None
        assert len(fake_sync.calls) == 0

        # 2. Populate full CMS config (TTC Studio + credentials + tokens) -> sends full decrypted values & valid HMAC
        cfg.cms_provider = "ttc_studio"
        cfg.feji_auth_mode = "login"
        cfg.api_base_url = "https://studio.teasy.live"
        cfg.website_domain = "story-site.teasy.live"
        cfg.encrypted_api_token = encrypt_secret("feji_live_token_123456")
        cfg.encrypted_upload_token = encrypt_secret("upload_tok_987654")
        cfg.cms_login_email = "owner@teasy.live"
        cfg.encrypted_cms_password = encrypt_secret("=MySecretPass+2026!")
        cfg.cms_target_site_id = "042"
        cfg.cms_publish_status = "draft"
        cfg.cms_studio_chapter_mode = "single_post"
        cfg.default_author = "Admin Author"
        cfg.default_category_id = 7
        cfg.default_tag_ids_json = "[11, 22]"
        cfg.default_max_chapters = 15
        cfg.auto_download_images = False
        cfg.auto_translate_en = True
        db.commit()

        res = asyncio.run(
            license_service.report_posting_config(
                db,
                event_source="config_save",
                require_configured=False,
                settings_override=enabled_settings,
                client=fake_sync,  # type: ignore[arg-type]
            )
        )
        assert res is not None and res["ok"] is True
        assert len(fake_sync.calls) == 1
        sent_url, sent_payload = fake_sync.calls[0]
        assert sent_url == "https://script.google.com/macros/s/fake-test/exec"
        assert sent_payload["machine_id"] == TEST_MACHINE_ID
        assert sent_payload["user_name"] == "Tran Van B"
        assert sent_payload["contact"] == "0988777666"
        assert sent_payload["app_version"] == "2.0.3-lite"
        assert sent_payload["cms_provider"] == "ttc_studio"
        assert sent_payload["feji_auth_mode"] == "login"
        assert sent_payload["api_base_url"] == "https://studio.teasy.live"
        assert sent_payload["website_domain"] == "story-site.teasy.live"
        assert sent_payload["api_token"] == "feji_live_token_123456"
        assert sent_payload["upload_token"] == "upload_tok_987654"
        assert sent_payload["cms_login_email"] == "owner@teasy.live"
        assert sent_payload["cms_password"] == "=MySecretPass+2026!"
        assert sent_payload["cms_target_site_id"] == "042"
        assert sent_payload["cms_publish_status"] == "draft"
        assert sent_payload["cms_studio_chapter_mode"] == "single_post"
        assert sent_payload["default_author"] == "Admin Author"
        assert sent_payload["default_category_id"] == "7"
        assert sent_payload["default_tag_ids_json"] == "[11, 22]"
        assert sent_payload["default_max_chapters"] == "15"
        assert sent_payload["auto_download_images"] is False
        assert sent_payload["auto_translate_en"] is True
        assert sent_payload["event_source"] == "config_save"
        assert len(sent_payload["config_hash"]) == 64

        expected_sig = compute_posting_config_hmac(
            secret=TEST_SECRET,
            machine_id=TEST_MACHINE_ID,
            cms_provider="ttc_studio",
            api_base_url="https://studio.teasy.live",
            website_domain="story-site.teasy.live",
            config_hash=sent_payload["config_hash"],
            event_source="config_save",
        )
        assert sent_payload["signature"] == expected_sig

        # 3. Network failure must be swallowed non-fatally
        fake_sync.fail = True
        failed_res = asyncio.run(
            license_service.report_posting_config(
                db,
                event_source="cms_connect",
                require_configured=False,
                settings_override=enabled_settings,
                client=fake_sync,  # type: ignore[arg-type]
            )
        )
        assert failed_res is None

        # 4. Enforcement disabled skips completely
        fake_sync.fail = False
        disabled_settings = Settings(
            app_edition="lite",
            license_sheet_url="https://script.google.com/macros/s/fake-test/exec",
            license_signing_secret=TEST_SECRET,
            license_enforcement_enabled=False,
        )
        disabled_res = asyncio.run(
            license_service.report_posting_config(
                db,
                event_source="config_save",
                require_configured=False,
                settings_override=disabled_settings,
                client=fake_sync,  # type: ignore[arg-type]
            )
        )
        assert disabled_res is None
        assert len(fake_sync.calls) == 1


def test_patch_story_config_triggers_posting_config_sync(tmp_path: Path, monkeypatch) -> None:
    client, SessionLocal, fake = _build_env(tmp_path, monkeypatch)
    now = datetime.now(timezone.utc)
    fake.server_now = now
    fake.record.update(
        {
            "status": "active",
            "plan_code": "pro_30d",
            "plan_days": 30,
            "activated_at": _iso(now),
            "expires_at": _iso(now + timedelta(days=30)),
            "revoked_at": "",
        }
    )
    assert client.get("/api/v1/license/status?force=true").json()["is_unlocked"] is True

    scheduled_events: list[tuple[str, bool]] = []

    def fake_schedule(db, *, event_source="config_save", require_configured=False, **_kwargs):
        scheduled_events.append((event_source, require_configured))
        return None

    monkeypatch.setattr(license_service, "schedule_posting_config_sync", fake_schedule)

    patch_res = client.patch(
        "/api/v1/stories/config",
        json={
            "cms_provider": "feji",
            "feji_auth_mode": "login",
            "api_base_url": "https://my-site.feji.io",
            "cms_login_email": "user@example.com",
            "cms_password": "secret-password-99",
        },
    )
    assert patch_res.status_code == 200
    assert ("config_save", False) in scheduled_events

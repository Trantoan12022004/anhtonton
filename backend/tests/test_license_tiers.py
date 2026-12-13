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
from app.modules.license.entitlements import canonicalize_entitlements_json, resolve_entitlements_dict
from app.modules.license.models import LicenseState, LicenseUsageDaily
from app.modules.license.sheets_license_client import (
    compute_license_hmac,
    compute_license_hmac_v2,
)
from app.modules.studio.models import StudioAutoJob, StudioPreset

TEST_SECRET = "tiered-license-unit-test-secret"
TEST_MACHINE_ID = "ART-TIER-TEST-0001"
TEST_DEVICE_NAME = "TIER-PC"


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


class FakeTierSheetClient:
    def __init__(self, secret: str = TEST_SECRET) -> None:
        self.secret = secret
        self.server_now = datetime.now(timezone.utc)
        self.record: dict[str, Any] = {
            "machine_id": TEST_MACHINE_ID,
            "status": "active",
            "plan_code": "basic_30d",
            "plan_name": "Basic · 1 Tháng",
            "plan_days": 30,
            "tier": "basic",
            "activated_at": _iso(self.server_now - timedelta(days=1)),
            "expires_at": _iso(self.server_now + timedelta(days=29)),
            "revoked_at": "",
        }
        self.today_usage: dict[str, Any] = {
            "date_vn": license_service.vn_today_str(),
            "auto_reels_links": 0,
            "auto_reels_jobs": 0,
            "stories_scraped": 0,
            "videos_rendered": 0,
        }
        self.legacy_v1_mode = False
        self.custom_entitlements: dict[str, Any] | None = None
        self.raw_entitlements_json_override: str | None = None

    async def fetch_status(
        self,
        sheet_url: str,
        machine_id: str,
        app_edition: str,
        app_version: str,
    ) -> dict[str, Any]:
        _ = (sheet_url, app_edition, app_version)
        self.record["machine_id"] = machine_id
        st = _iso(self.server_now)
        if self.legacy_v1_mode:
            sig = compute_license_hmac(
                secret=self.secret,
                machine_id=machine_id,
                status=self.record["status"],
                plan_code=self.record["plan_code"],
                activated_at=self.record["activated_at"],
                expires_at=self.record["expires_at"],
                revoked_at=self.record.get("revoked_at", ""),
                server_time=st,
            )
            return {
                "ok": True,
                "server_time": st,
                "license": dict(self.record),
                "signature": sig,
            }

        tier = str(self.record.get("tier") or "basic")
        ent_dict = resolve_entitlements_dict(tier, self.custom_entitlements)
        ent_json = (
            self.raw_entitlements_json_override
            if self.raw_entitlements_json_override is not None
            else canonicalize_entitlements_json(tier, ent_dict)
        )
        sig = compute_license_hmac_v2(
            secret=self.secret,
            machine_id=machine_id,
            status=self.record["status"],
            plan_code=self.record["plan_code"],
            tier=tier,
            entitlements_canonical=ent_json,
            activated_at=self.record["activated_at"],
            expires_at=self.record["expires_at"],
            revoked_at=self.record.get("revoked_at", ""),
            server_time=st,
        )
        return {
            "ok": True,
            "server_time": st,
            "sig_version": 2,
            "license": dict(self.record),
            "tier": tier,
            "entitlements": ent_dict,
            "entitlements_json": ent_json,
            "today_usage": dict(self.today_usage),
            "signature": sig,
        }

    async def report_usage(self, sheet_url: str, payload: dict[str, Any]) -> dict[str, Any]:
        _ = (sheet_url, payload)
        return {"ok": True}


def _setup_tier_env(tmp_path: Path, monkeypatch):
    db_file = tmp_path / "tiers_test.db"
    engine = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False},
        future=True,
    )
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(
        bind=engine, autoflush=False, autocommit=False, expire_on_commit=False
    )

    fake_client = FakeTierSheetClient()
    enforced_settings = Settings(
        app_edition="lite",
        app_version="1.0.10-lite",
        license_sheet_url="https://script.google.com/macros/s/fake-tier/exec",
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

    def _override_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_db
    return TestClient(app), SessionLocal, fake_client


def test_default_plans_and_legacy_plan30d_migration(tmp_path: Path, monkeypatch) -> None:
    client, SessionLocal, fake = _setup_tier_env(tmp_path, monkeypatch)

    # Default fallback plans when sheet is unconfigured returns 10 plans across 4 tiers (including 6-month 180d plans)
    assert len(license_service.DEFAULT_PLANS) == 10
    assert [p.plan_code for p in license_service.DEFAULT_PLANS] == [
        "trial_1d",
        "basic_30d",
        "basic_90d",
        "basic_180d",
        "pro_30d",
        "pro_90d",
        "pro_180d",
        "studio_30d",
        "studio_90d",
        "studio_180d",
    ]

    # Simulate legacy server returning plan_30d v1 -> maps cleanly to basic_30d / basic tier
    fake.legacy_v1_mode = True
    old_activated = _iso(datetime.now(timezone.utc) - timedelta(days=5))
    old_expires = _iso(datetime.now(timezone.utc) + timedelta(days=25))
    fake.record.update(
        {
            "plan_code": "plan_30d",
            "plan_name": "Gói 30 ngày",
            "plan_days": 30,
            "activated_at": old_activated,
            "expires_at": old_expires,
        }
    )
    res = client.get("/api/v1/license/status?force=true")
    assert res.status_code == 200
    data = res.json()
    assert data["is_unlocked"] is True
    assert data["plan_code"] == "basic_30d"
    assert data["tier"] == "basic"
    assert data["activated_at"] == old_activated
    assert data["expires_at"] == old_expires
    assert data["entitlements"]["auto_reels_daily_limit"] == 50
    assert data["entitlements"]["auto_reels_max_urls_per_job"] == 8
    assert data["entitlements"]["auto_reels_max_presets_per_job"] == 2
    assert data["entitlements"]["max_concurrency"] == 2
    assert data["entitlements"]["stories_daily_limit"] == 50
    assert data["entitlements"]["allow_ai_subtitles"] is True


def test_hmac_v2_and_local_tier_tampering_rejected(tmp_path: Path, monkeypatch) -> None:
    client, SessionLocal, fake = _setup_tier_env(tmp_path, monkeypatch)
    fake.record.update({"plan_code": "basic_30d", "plan_name": "Basic · 1 Tháng", "tier": "basic"})
    res = client.get("/api/v1/license/status?force=true")
    assert res.status_code == 200
    assert res.json()["is_unlocked"] is True
    assert res.json()["tier"] == "basic"

    # Attempt to tamper SQLite locally from basic -> studio
    with SessionLocal() as db:
        row = db.get(LicenseState, 1)
        assert row is not None
        row.tier = "studio"
        row.entitlements_json = canonicalize_entitlements_json("studio", None)
        db.commit()

    # Protected business API must block immediately
    assert client.get("/api/v1/content/sources").status_code == 403


def test_tier_enforcement_across_trial_basic_pro_studio(tmp_path: Path, monkeypatch) -> None:
    client, SessionLocal, fake = _setup_tier_env(tmp_path, monkeypatch)

    with SessionLocal() as db:
        p1 = StudioPreset(name="P1 no sub", enhance_mode="hd_fast", subtitle_enabled=False)
        p2 = StudioPreset(name="P2 no sub", enhance_mode="none", subtitle_enabled=False)
        p_sub = StudioPreset(name="P3 whisper", enhance_mode="none", subtitle_enabled=True)
        db.add_all([p1, p2, p_sub])
        db.commit()
        p1_id, p2_id, p_sub_id = p1.id, p2.id, p_sub.id

    # 1. TRIAL TIER: 5 reels/day, 3 urls/job, 1 preset/reels, 1 thread, no whisper, 5 stories/day
    fake.record.update({"plan_code": "trial_1d", "plan_name": "Trial", "tier": "trial", "plan_days": 1})
    st_trial = client.get("/api/v1/license/status?force=true").json()
    assert st_trial["tier"] == "trial"
    assert st_trial["entitlements"]["allow_ai_subtitles"] is False

    # Trial: creating preset with Whisper fails 403
    r_sub_preset = client.post(
        "/api/v1/studio/presets",
        json={"name": "Trial Whisper", "subtitle_enabled": True},
    )
    assert r_sub_preset.status_code == 403
    assert r_sub_preset.json()["detail"]["code"] == "FEATURE_NOT_IN_PLAN"

    # Trial: 4 URLs in 1 Auto job > 3 limit -> 403 PLAN_LIMIT_EXCEEDED
    r_4urls = client.post(
        "/api/v1/studio/jobs/auto-pipeline",
        json={
            "reels_urls": [
                "https://fb.com/reel/1",
                "https://fb.com/reel/2",
                "https://fb.com/reel/3",
                "https://fb.com/reel/4",
            ],
            "preset_ids": [p1_id],
            "max_concurrency": 1,
        },
    )
    assert r_4urls.status_code == 403
    assert r_4urls.json()["detail"]["code"] == "PLAN_LIMIT_EXCEEDED"

    # Trial: 2 presets > 1 limit -> 403
    r_2presets = client.post(
        "/api/v1/studio/jobs/auto-pipeline",
        json={"reels_urls": ["https://fb.com/reel/1"], "preset_ids": [p1_id, p2_id], "max_concurrency": 1},
    )
    assert r_2presets.status_code == 403

    # Trial: Whisper preset blocked in Auto Pipeline
    r_whisper_job = client.post(
        "/api/v1/studio/jobs/auto-pipeline",
        json={"reels_urls": ["https://fb.com/reel/1"], "preset_ids": [p_sub_id], "max_concurrency": 1},
    )
    assert r_whisper_job.status_code == 403
    assert r_whisper_job.json()["detail"]["code"] == "FEATURE_NOT_IN_PLAN"

    # Trial: Story scrape limit (5/day)
    with SessionLocal() as db:
        for _ in range(5):
            from app.modules.stories.schemas import StoryScrapeRequest
            from app.modules.stories.service import create_scrape_record

            create_scrape_record(db, StoryScrapeRequest(url="https://example.com/truyen/1"))
        try:
            create_scrape_record(db, StoryScrapeRequest(url="https://example.com/truyen/6"))
            raise AssertionError("Expected 6th trial story to be blocked")
        except Exception as exc:
            assert getattr(exc, "status_code", None) == 403

    # 2. BASIC TIER: max 2 threads, 8 urls/job, 2 presets, Whisper allowed
    fake.record.update({"plan_code": "basic_30d", "plan_name": "Basic", "tier": "basic", "plan_days": 30})
    client.get("/api/v1/license/status?force=true")
    with SessionLocal() as db:
        # 3 threads rejected for Basic
        try:
            license_service.enforce_auto_pipeline_entitlements(
                db,
                urls_count=8,
                presets_count=2,
                requested_concurrency=3,
                uses_ai_subtitles=True,
                uses_hd_fast=True,
            )
            raise AssertionError("Expected 3 threads to be rejected on Basic")
        except Exception as exc:
            assert getattr(exc, "status_code", None) == 403
        # 2 threads, 8 urls, 2 presets, Whisper OK
        conc = license_service.enforce_auto_pipeline_entitlements(
            db,
            urls_count=8,
            presets_count=2,
            requested_concurrency=2,
            uses_ai_subtitles=True,
            uses_hd_fast=True,
        )
        assert conc == 2

    # 3. PRO TIER: max 5 threads, 20 urls/job, 5 presets, 150/day
    fake.record.update({"plan_code": "pro_30d", "plan_name": "Pro", "tier": "pro", "plan_days": 30})
    client.get("/api/v1/license/status?force=true")
    with SessionLocal() as db:
        assert (
            license_service.enforce_auto_pipeline_entitlements(
                db,
                urls_count=20,
                presets_count=5,
                requested_concurrency=5,
                uses_ai_subtitles=True,
                uses_hd_fast=True,
            )
            == 5
        )
        try:
            license_service.enforce_auto_pipeline_entitlements(
                db,
                urls_count=20,
                presets_count=5,
                requested_concurrency=6,
                uses_ai_subtitles=True,
                uses_hd_fast=True,
            )
            raise AssertionError("Expected 6 threads to fail on Pro")
        except Exception as exc:
            assert getattr(exc, "status_code", None) == 403

    # 4. STUDIO TIER: unlimited URLs/presets/daily & 8 threads
    fake.record.update({"plan_code": "studio_30d", "plan_name": "Studio", "tier": "studio", "plan_days": 30})
    client.get("/api/v1/license/status?force=true")
    with SessionLocal() as db:
        assert (
            license_service.enforce_auto_pipeline_entitlements(
                db,
                urls_count=500,
                presets_count=50,
                requested_concurrency=8,
                uses_ai_subtitles=True,
                uses_hd_fast=True,
            )
            == 8
        )


def test_usage_sync_anti_reset_and_active_jobs_health(tmp_path: Path, monkeypatch) -> None:
    client, SessionLocal, fake = _setup_tier_env(tmp_path, monkeypatch)
    fake.today_usage["auto_reels_links"] = 48
    fake.record.update({"plan_code": "basic_30d", "tier": "basic"})

    res = client.get("/api/v1/license/status?force=true")
    assert res.status_code == 200
    assert res.json()["usage_today"]["auto_reels_links"] == 48

    # Deleting local row & syncing again restores server count 48 -> prevents DB delete reset!
    with SessionLocal() as db:
        row = db.query(LicenseUsageDaily).first()
        assert row is not None and row.auto_reels_links == 48
        db.delete(row)
        db.commit()

    res2 = client.get("/api/v1/license/status?force=true")
    assert res2.json()["usage_today"]["auto_reels_links"] == 48

    # Health active-jobs endpoint returns False when idle, True when an Auto job is running
    idle_res = client.get("/api/v1/health/active-jobs")
    assert idle_res.status_code == 200
    assert idle_res.json()["has_active_jobs"] is False

    with SessionLocal() as db:
        db.add(
            StudioAutoJob(
                batch_slug="auto-test-busy",
                status="running",
                preset_ids_json="[1]",
                total_items=3,
                max_concurrency=2,
                output_dir=str(tmp_path),
            )
        )
        db.commit()

    busy_res = client.get("/api/v1/health/active-jobs")
    assert busy_res.status_code == 200
    assert busy_res.json()["has_active_jobs"] is True
    assert busy_res.json()["auto_pipeline_active"] == 1


def test_studio_only_full_features_toggle_and_backward_compat(tmp_path: Path, monkeypatch) -> None:
    import json as _json

    client, _SessionLocal, fake = _setup_tier_env(tmp_path, monkeypatch)

    # 1. Pro tier (even if someone tries to force allow_full_features=True) stays strictly Lite
    fake.record.update({"plan_code": "pro_30d", "plan_name": "Pro · 1 Tháng", "tier": "pro"})
    fake.custom_entitlements = {"allow_full_features": True}
    pro_status = client.get("/api/v1/license/status?force=true").json()
    assert pro_status["is_unlocked"] is True
    assert pro_status["tier"] == "pro"
    assert pro_status["entitlements"]["allow_full_features"] is False
    assert pro_status["full_features_enabled"] is False

    # Full-only routes return 403 FULL_FEATURES_REQUIRED on Pro tier
    for full_url in ("/api/v1/facebook/pages", "/api/v1/analytics/pages", "/api/v1/autopost/settings"):
        r = client.get(full_url)
        assert r.status_code == 403, f"Expected 403 for {full_url}, got {r.status_code}"
        assert r.json()["detail"]["code"] == "FULL_FEATURES_REQUIRED"
    # Lite routes still work cleanly
    assert client.get("/api/v1/content/sources").status_code == 200

    # 2. Studio tier defaults to Full mode ON -> all Full routes unlock (200)
    fake.custom_entitlements = None
    fake.record.update({"plan_code": "studio_30d", "plan_name": "Studio · 1 Tháng", "tier": "studio"})
    studio_full = client.get("/api/v1/license/status?force=true").json()
    assert studio_full["tier"] == "studio"
    assert studio_full["entitlements"]["allow_full_features"] is True
    assert studio_full["full_features_enabled"] is True

    assert client.get("/api/v1/facebook/pages").status_code == 200
    assert client.get("/api/v1/analytics/pages").status_code == 200
    assert client.get("/api/v1/autopost/settings").status_code == 200

    # 3. Admin toggles this Studio machine back to Lite (allow_full_features=False)
    fake.custom_entitlements = {"allow_full_features": False}
    studio_lite = client.get("/api/v1/license/status?force=true").json()
    assert studio_lite["tier"] == "studio"
    assert studio_lite["entitlements"]["allow_full_features"] is False
    assert studio_lite["full_features_enabled"] is False

    r_blocked = client.get("/api/v1/autopost/settings")
    assert r_blocked.status_code == 403
    assert r_blocked.json()["detail"]["code"] == "FULL_FEATURES_REQUIRED"
    assert client.get("/api/v1/content/sources").status_code == 200

    # 4. Backward-compatibility: older Apps Script payload omitting allow_full_features still passes HMAC v2
    fake.custom_entitlements = None
    legacy_ent = resolve_entitlements_dict("studio", None)
    legacy_ent.pop("allow_full_features", None)
    fake.raw_entitlements_json_override = _json.dumps(legacy_ent, separators=(",", ":"), sort_keys=True)
    studio_compat = client.get("/api/v1/license/status?force=true").json()
    assert studio_compat["is_unlocked"] is True
    assert studio_compat["full_features_enabled"] is True
    assert client.get("/api/v1/facebook/pages").status_code == 200

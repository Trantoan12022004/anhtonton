import sys
from pathlib import Path
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.database import Base, get_db
from app.main import app
from app.modules.facebook.bm_client import (
    MetaBmPageItem,
    MetaBmSystemUserItem,
    get_bm_client,
)
from app.modules.facebook.graph_client import MetaGraphError
from app.modules.facebook.models import FbPage, FbToken


class FakeBmClient:
    def __init__(self) -> None:
        self.admin_token = "EAAB_BM_ADMIN_TOKEN_001"
        self.emp_token = "EAAB_BM_EMP_TOKEN_002"
        self.business_id = "biz_999001"
        self.business_name = "BM DRAMA VIP"

        self.system_users = [
            MetaBmSystemUserItem("su_admin", "Admin Master", "ADMIN", "2026-01-01T00:00:00Z"),
            MetaBmSystemUserItem("su_bot1", "Ops Team 1", "EMPLOYEE", "2026-02-01T00:00:00Z"),
            MetaBmSystemUserItem("su_bot2", "Ops Team 2", "EMPLOYEE", "2026-02-02T00:00:00Z"),
        ]
        self.pages = [
            MetaBmPageItem("pg_1", "Page Đã Gán 1", "owned", "Media", followers_count=54000, fan_count=50000),
            MetaBmPageItem("pg_2", "Page Sẵn Sàng Cao FL", "owned", "Entertainment", followers_count=128500, fan_count=120000),
            MetaBmPageItem("pg_3", "Page Sẵn Sàng 2", "client", "Blog", followers_count=9200, fan_count=9000),
            MetaBmPageItem("pg_4", "Page Yếu Cần Loại", "owned", "Media", followers_count=320, fan_count=300),
            MetaBmPageItem("pg_5", "Page Chưa Chỉ Định 5", "owned", "Media", followers_count=41000, fan_count=40000),
        ]
        self.su_pages: dict[str, dict[str, list[str]]] = {
            "su_bot1": {"pg_1": ["MANAGE", "CREATE_CONTENT", "ANALYZE"]},
        }

    async def fetch_me(self, token: str) -> tuple[str, str]:
        if token == self.admin_token:
            return "su_admin", "Admin Master"
        if token == self.emp_token:
            return "su_bot1", "Ops Team 1"
        raise MetaGraphError("Invalid OAuth token", code=190)

    async def fetch_permissions(self, token: str) -> list[str]:
        return ["business_management", "pages_show_list", "pages_manage_metadata"]

    async def fetch_businesses(self, token: str) -> list[tuple[str, str]]:
        return [(self.business_id, self.business_name)]

    async def fetch_business_detail(self, token: str, business_id: str) -> tuple[str, str]:
        if business_id == "wrong_page_id":
            return business_id, "Some Other Node"
        return business_id, self.business_name

    async def fetch_system_users(self, token: str, business_id: str) -> list[MetaBmSystemUserItem]:
        if business_id != self.business_id:
            raise MetaGraphError(
                "(#100) Tried accessing nonexisting field (system_users)",
                code=100,
            )
        return list(self.system_users)

    async def fetch_system_user_assigned_pages(self, token: str, su_id: str, business_id: str):
        return list((self.su_pages.get(su_id) or {}).items())

    async def fetch_bm_pages(self, token: str, business_id: str) -> list[MetaBmPageItem]:
        return list(self.pages)


def _setup_client():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    fake_bm = FakeBmClient()
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_bm_client] = lambda: fake_bm
    return TestClient(app), fake_bm, TestingSessionLocal


def test_bm_readonly_sync_users_pages_and_local_exclude_persistence():
    client, fake_bm, SessionLocal = _setup_client()
    try:
        # 1. Non-ADMIN token must be rejected
        bad = client.post(
            "/api/v1/facebook/bm/connections",
            json={"access_token": fake_bm.emp_token},
        )
        assert bad.status_code == 400
        assert "ADMIN" in bad.json()["detail"]

        # 2. Pasting System User ID instead of Business ID gives clear guidance
        wrong_su = client.post(
            "/api/v1/facebook/bm/connections",
            json={"access_token": fake_bm.admin_token, "business_id": "su_admin"},
        )
        assert wrong_su.status_code == 400
        assert "business_id" in wrong_su.json()["detail"]

        # 3. Connect BM with valid ADMIN token (read-only sync)
        created = client.post(
            "/api/v1/facebook/bm/connections",
            json={"name": "BM Chính", "access_token": fake_bm.admin_token},
        )
        assert created.status_code == 201, created.text
        data = created.json()
        bm_id = data["connection"]["id"]
        assert data["system_users_count"] == 3
        assert data["pages_count"] == 5
        assert data["unassigned_pages_count"] == 4
        assert "apps_count" not in data

        # Verify total isolation from Tab 1/2 (FbToken & FbPage tables untouched)
        with SessionLocal() as db:
            assert db.execute(select(FbToken)).scalars().all() == []
            assert db.execute(select(FbPage)).scalars().all() == []

        # 4. System Users list includes each user's owned/assigned pages
        su_list = client.get(f"/api/v1/facebook/bm/connections/{bm_id}/system-users")
        assert su_list.status_code == 200
        sus = {s["fb_system_user_id"]: s for s in su_list.json()}
        assert sus["su_bot1"]["pages_count"] == 1
        assert sus["su_bot1"]["pages"][0]["fb_page_id"] == "pg_1"
        assert "apps" not in sus["su_bot1"]

        # 5. Unassigned pages sorted by followers_desc by default
        unassigned = client.get(
            f"/api/v1/facebook/bm/connections/{bm_id}/pages",
            params={"assignment_filter": "unassigned", "sort_by": "followers_desc"},
        )
        assert unassigned.status_code == 200
        pids = [p["fb_page_id"] for p in unassigned.json()]
        assert pids == ["pg_2", "pg_5", "pg_3", "pg_4"]

        # 6. Local exclude ("Loại") persists strictly across BM re-syncs
        ex = client.post(
            f"/api/v1/facebook/bm/connections/{bm_id}/pages/pg_4/exclude",
            json={"exclude": True, "reason": "FL thấp"},
        )
        assert ex.status_code == 200
        assert ex.json()["is_excluded"] is True

        resync = client.post(f"/api/v1/facebook/bm/connections/{bm_id}/sync")
        assert resync.status_code == 200
        assert resync.json()["excluded_pages_count"] == 1
        assert resync.json()["unassigned_pages_count"] == 3

        excluded_list = client.get(
            f"/api/v1/facebook/bm/connections/{bm_id}/pages",
            params={"assignment_filter": "excluded"},
        )
        assert [p["fb_page_id"] for p in excluded_list.json()] == ["pg_4"]

        # Bulk exclude & restore
        bulk_ex = client.post(
            f"/api/v1/facebook/bm/connections/{bm_id}/pages/bulk-exclude",
            json={"fb_page_ids": ["pg_3", "pg_5"], "exclude": True},
        )
        assert bulk_ex.status_code == 200
        assert bulk_ex.json()["updated_count"] == 2

        bulk_restore = client.post(
            f"/api/v1/facebook/bm/connections/{bm_id}/pages/bulk-exclude",
            json={"fb_page_ids": ["pg_3"], "exclude": False},
        )
        assert bulk_restore.status_code == 200
        assert bulk_restore.json()["updated_count"] == 1

        # 7. BM Apps list is supported; removed legacy BM endpoints still return 404/405
        apps_resp = client.get(f"/api/v1/facebook/bm/connections/{bm_id}/apps")
        assert apps_resp.status_code == 200
        assert isinstance(apps_resp.json(), list)
        assert client.post(
            f"/api/v1/facebook/bm/connections/{bm_id}/system-users",
            json={"name": "Nope", "role": "EMPLOYEE"},
        ).status_code in (404, 405)
        assert client.post(
            f"/api/v1/facebook/bm/connections/{bm_id}/pages/bulk-assign",
            json={"fb_system_user_id": "su_bot1", "fb_page_ids": ["pg_2"]},
        ).status_code == 404
        assert client.post(
            f"/api/v1/facebook/bm/connections/{bm_id}/pages/bulk-remove",
            json={"fb_system_user_id": "su_bot1", "fb_page_ids": ["pg_1"]},
        ).status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_bm_business_id_url_extraction_and_app_scoped_su_matching():
    client, fake_bm, _ = _setup_client()
    fake_bm.business_id = "99900123456789"

    async def app_scoped_fetch_me(token: str) -> tuple[str, str]:
        return "122098765432100", "Admin Master"

    fake_bm.fetch_me = app_scoped_fetch_me  # type: ignore[method-assign]
    try:
        res = client.post(
            "/api/v1/facebook/bm/connections",
            json={
                "access_token": fake_bm.admin_token,
                "business_id": f"https://business.facebook.com/settings/system-users?business_id={fake_bm.business_id}",
            },
        )
        assert res.status_code == 201, res.text
        assert res.json()["connection"]["business_id"] == fake_bm.business_id
        assert res.json()["connection"]["admin_fb_user_id"] == "su_admin"
    finally:
        app.dependency_overrides.clear()


def test_human_bm_admin_connection_exchange_60_days_and_token_update():
    from app.modules.facebook.bm_client import MetaBmBusinessUserItem

    client, fake_bm, _SessionLocal = _setup_client()
    human_admin_short = "EAA_HUMAN_ADMIN_SHORT_111"
    human_admin_long = "EAA_HUMAN_ADMIN_LONG_60D_222"
    human_emp_tok = "EAA_HUMAN_EMP_TOKEN_333"
    exchange_calls: list[tuple[str, str, str]] = []

    orig_fetch_me = fake_bm.fetch_me

    async def custom_fetch_me(token: str) -> tuple[str, str]:
        if token in (human_admin_short, human_admin_long):
            return "human_uid_admin", "Nguyen Van Admin"
        if token == human_emp_tok:
            return "human_uid_emp", "Tran Thi Emp"
        return await orig_fetch_me(token)

    async def fake_fetch_business_users(token: str, business_id: str):
        return [
            MetaBmBusinessUserItem(fb_user_id="human_uid_admin", name="Nguyen Van Admin", role="ADMIN"),
            MetaBmBusinessUserItem(fb_user_id="human_uid_emp", name="Tran Thi Emp", role="EMPLOYEE"),
        ]

    async def fake_exchange(short_token: str, fb_app_id: str, app_secret: str):
        exchange_calls.append((short_token, fb_app_id, app_secret))
        return human_admin_long, 60 * 86400

    fake_bm.fetch_me = custom_fetch_me  # type: ignore[method-assign]
    fake_bm.fetch_business_users = fake_fetch_business_users  # type: ignore[attr-defined]
    fake_bm.exchange_long_lived_user_token = fake_exchange  # type: ignore[attr-defined]

    try:
        # 1. Human EMPLOYEE user token must still be rejected
        bad = client.post(
            "/api/v1/facebook/bm/connections",
            json={"access_token": human_emp_tok},
        )
        assert bad.status_code == 400
        assert "ADMIN" in bad.json()["detail"]

        # 2. Human ADMIN user token with exchange_long_lived=True exchanges to 60-day token & connects!
        created = client.post(
            "/api/v1/facebook/bm/connections",
            json={
                "name": "BM Human Way2",
                "access_token": human_admin_short,
                "exchange_long_lived": True,
                "fb_app_id": "444555666",
                "app_secret": "app_secret_way2_xyz",
            },
        )
        assert created.status_code == 201, created.text
        data = created.json()
        bm_id = data["connection"]["id"]
        assert data["connection"]["admin_role"] == "HUMAN_ADMIN"
        assert data["connection"]["is_human_admin"] is True
        assert data["connection"]["admin_fb_user_name"] == "Nguyen Van Admin"
        assert "60 ngày" in data["message"]
        assert exchange_calls == [(human_admin_short, "444555666", "app_secret_way2_xyz")]

        # App secret was persisted and masked
        apps_res = client.get(f"/api/v1/facebook/bm/connections/{bm_id}/apps")
        assert apps_res.status_code == 200
        assert len(apps_res.json()) == 1
        assert apps_res.json()[0]["has_app_secret"] is True
        assert "app_secret_way2_xyz" not in str(apps_res.json()[0])

        # Exclude 1 page locally
        client.post(
            f"/api/v1/facebook/bm/connections/{bm_id}/pages/pg_4/exclude",
            json={"exclude": True, "reason": "Test keep across token update"},
        )

        # 3. Update BM Token (reusing saved app_secret for 60-day exchange) preserves local exclusions!
        updated = client.patch(
            f"/api/v1/facebook/bm/connections/{bm_id}",
            json={
                "access_token": human_admin_short,
                "exchange_long_lived": True,
                "fb_app_id": "444555666",
            },
        )
        assert updated.status_code == 200, updated.text
        assert updated.json()["is_human_admin"] is True
        assert updated.json()["excluded_pages_count"] == 1
        assert len(exchange_calls) == 2
    finally:
        app.dependency_overrides.clear()

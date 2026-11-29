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
    MetaBmAppItem,
    MetaBmPageItem,
    MetaBmSystemUserItem,
    compute_appsecret_proof,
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
        self.primary_app_id = "app_1001"
        self.valid_app_secret = "secret_valid_app_1001"

        self.system_users = [
            MetaBmSystemUserItem("su_admin", "Admin Master", "ADMIN", "2026-01-01T00:00:00Z"),
            MetaBmSystemUserItem("su_bot1", "BotS1", "EMPLOYEE", "2026-02-01T00:00:00Z"),
            MetaBmSystemUserItem("su_bot2", "BotS2", "EMPLOYEE", "2026-02-02T00:00:00Z"),
        ]
        self.apps = [
            MetaBmAppItem("app_1001", "Anhtonton Auto App", "owned"),
            MetaBmAppItem("app_2002", "Partner App 2", "client"),
        ]
        self.pages = [
            MetaBmPageItem("pg_1", "Page Đã Gán 1", "owned", "Media", followers_count=54000, fan_count=50000),
            MetaBmPageItem("pg_2", "Page Sẵn Sàng Cao FL", "owned", "Entertainment", followers_count=128500, fan_count=120000),
            MetaBmPageItem("pg_3", "Page Sẵn Sàng 2", "client", "Blog", followers_count=9200, fan_count=9000),
            MetaBmPageItem("pg_4", "Page Yếu Cần Loại", "owned", "Media", followers_count=320, fan_count=300),
            MetaBmPageItem("pg_5", "Page Chưa Chỉ Định 5", "owned", "Media", followers_count=41000, fan_count=40000),
        ]
        # Initial assignments: su_bot1 owns pg_1; app_1001 has su_bot1
        self.su_pages: dict[str, dict[str, list[str]]] = {
            "su_bot1": {"pg_1": ["MANAGE", "CREATE_CONTENT", "ANALYZE"]},
        }
        self.app_users: dict[str, list[dict]] = {
            "app_1001": [{"user_id": "su_bot1", "name": "BotS1", "tasks": ["MANAGE"]}],
            "app_2002": [],
        }
        self.fail_on_assign_page_id: str | None = None
        self.assign_calls: list[tuple[str, str]] = []
        self.remove_calls: list[tuple[str, str]] = []

    async def fetch_me(self, token: str) -> tuple[str, str]:
        if token == self.admin_token:
            return "su_admin", "Admin Master"
        if token == self.emp_token:
            return "su_bot1", "BotS1"
        raise MetaGraphError("Invalid OAuth token", code=190)

    async def fetch_permissions(self, token: str) -> list[str]:
        return ["business_management", "pages_show_list", "pages_manage_metadata"]

    async def fetch_token_app_info(self, token: str, app_secret: str | None = None):
        if app_secret is not None and app_secret != self.valid_app_secret:
            raise MetaGraphError("Invalid appsecret_proof provided in the API argument", code=100)
        return self.apps[0]

    async def verify_app_secret_for_token(self, token: str, expected_app_id: str, app_secret: str) -> bool:
        await self.fetch_token_app_info(token, app_secret=app_secret)
        return expected_app_id == self.primary_app_id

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

    async def create_system_user(self, token: str, business_id: str, name: str, role: str = "EMPLOYEE"):
        new_su = MetaBmSystemUserItem(f"su_new_{len(self.system_users) + 1}", name, role)
        self.system_users.append(new_su)
        return new_su

    async def fetch_system_user_assigned_pages(self, token: str, su_id: str, business_id: str):
        return list((self.su_pages.get(su_id) or {}).items())

    async def fetch_bm_pages(self, token: str, business_id: str) -> list[MetaBmPageItem]:
        return list(self.pages)

    async def fetch_bm_apps(self, token: str, business_id: str) -> list[MetaBmAppItem]:
        return list(self.apps)

    async def fetch_app_detail(self, token: str, app_id: str) -> MetaBmAppItem:
        return MetaBmAppItem(app_id, f"Manual App {app_id}", "manual")

    async def fetch_app_assigned_users(self, token: str, app_id: str, business_id: str):
        return list(self.app_users.get(app_id, []))

    async def assign_user_to_page(self, token: str, fb_page_id: str, su_id: str, business_id: str, tasks=None):
        self.assign_calls.append((fb_page_id, su_id))
        if self.fail_on_assign_page_id == fb_page_id:
            raise MetaGraphError(
                "It looks like you were misusing this feature by going too fast. You’ve been temporarily blocked from using it.",
                code=368,
            )
        self.su_pages.setdefault(su_id, {})[fb_page_id] = list(tasks or ["MANAGE"])
        return True

    async def remove_user_from_page(self, token: str, fb_page_id: str, su_id: str, business_id: str):
        self.remove_calls.append((fb_page_id, su_id))
        if su_id in self.su_pages:
            self.su_pages[su_id].pop(fb_page_id, None)
        return True

    async def assign_user_to_app(self, token: str, fb_app_id: str, su_id: str, business_id: str, tasks=None):
        su_name = next((s.name for s in self.system_users if s.fb_system_user_id == su_id), su_id)
        cur = [u for u in self.app_users.get(fb_app_id, []) if u["user_id"] != su_id]
        cur.append({"user_id": su_id, "name": su_name, "tasks": list(tasks or ["MANAGE"])})
        self.app_users[fb_app_id] = cur
        return True

    async def remove_user_from_app(self, token: str, fb_app_id: str, su_id: str, business_id: str):
        self.app_users[fb_app_id] = [
            u for u in self.app_users.get(fb_app_id, []) if u["user_id"] != su_id
        ]
        return True

    async def generate_system_user_token(
        self,
        admin_token: str,
        su_id: str,
        app_id: str,
        app_secret: str,
        scopes: list[str],
        *,
        expiring_token: bool = False,
    ) -> str:
        expected_proof = compute_appsecret_proof(admin_token, self.valid_app_secret)
        got_proof = compute_appsecret_proof(admin_token, app_secret)
        if got_proof != expected_proof:
            raise MetaGraphError("Invalid appsecret_proof provided in the API argument", code=100)
        return f"EAAB_GEN_{su_id}_{app_id}_999999"


def _build_client(fake_bm: FakeBmClient):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)

    def override_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_bm_client] = lambda: fake_bm
    return TestClient(app), TestingSession


def test_bm_admin_independent_flow_exclude_gen_token_and_368_stop():
    fake_bm = FakeBmClient()
    client, TestingSession = _build_client(fake_bm)
    try:
        # 1. EMPLOYEE token must be rejected
        emp_res = client.post(
            "/api/v1/facebook/bm/connections",
            json={"name": "Try Emp", "access_token": fake_bm.emp_token},
        )
        assert emp_res.status_code == 400
        assert "ADMIN" in emp_res.json()["detail"]

        # 2. ADMIN token succeeds and scans SUs, Apps, Pages
        adm_res = client.post(
            "/api/v1/facebook/bm/connections",
            json={"name": "BM Chính", "access_token": fake_bm.admin_token},
        )
        assert adm_res.status_code == 201, adm_res.text
        sync_data = adm_res.json()
        bm_id = sync_data["connection"]["id"]
        assert sync_data["connection"]["admin_role"] == "ADMIN"
        assert sync_data["connection"]["primary_app_id"] == "app_1001"
        assert sync_data["system_users_count"] == 3
        assert sync_data["apps_count"] == 2
        assert sync_data["pages_count"] == 5
        assert sync_data["unassigned_pages_count"] == 4

        # Tab 1/2 independence check: fb_tokens & fb_pages remain completely untouched!
        with TestingSession() as db:
            assert len(db.execute(select(FbToken)).scalars().all()) == 0
            assert len(db.execute(select(FbPage)).scalars().all()) == 0

        # 3. Check unassigned pages sorted by followers_count DESC
        unassigned = client.get(
            f"/api/v1/facebook/bm/connections/{bm_id}/pages?assignment_filter=unassigned"
        ).json()
        assert [p["fb_page_id"] for p in unassigned] == ["pg_2", "pg_5", "pg_3", "pg_4"]
        assert unassigned[0]["followers_count"] == 128500

        # 4. Local Exclude ("Loại") hides pg_4 locally WITHOUT calling Meta remove!
        ex = client.post(
            f"/api/v1/facebook/bm/connections/{bm_id}/pages/pg_4/exclude",
            json={"exclude": True, "reason": "Page hiệu quả kém"},
        )
        assert ex.status_code == 200
        assert ex.json()["is_excluded"] is True
        assert len(fake_bm.remove_calls) == 0

        # Re-sync BM preserves excluded state
        client.post(f"/api/v1/facebook/bm/connections/{bm_id}/sync")
        unassigned_after = client.get(
            f"/api/v1/facebook/bm/connections/{bm_id}/pages?assignment_filter=unassigned"
        ).json()
        assert [p["fb_page_id"] for p in unassigned_after] == ["pg_2", "pg_5", "pg_3"]

        excluded_list = client.get(
            f"/api/v1/facebook/bm/connections/{bm_id}/pages?assignment_filter=excluded"
        ).json()
        assert [p["fb_page_id"] for p in excluded_list] == ["pg_4"]

        # 5. App Secret verification rejects wrong secret and saves valid secret
        bad_sec = client.post(
            f"/api/v1/facebook/bm/connections/{bm_id}/apps/app_1001/secret",
            json={"app_secret": "wrong_secret_1234", "verify_with_meta": True},
        )
        assert bad_sec.status_code == 400

        good_sec = client.post(
            f"/api/v1/facebook/bm/connections/{bm_id}/apps/app_1001/secret",
            json={"app_secret": fake_bm.valid_app_secret, "verify_with_meta": True},
        )
        assert good_sec.status_code == 200
        assert good_sec.json()["app_secret_verified"] is True

        # Assign su_bot2 to app_1001 and Gen Token -> returns access_token for Copy modal, still 0 in fb_tokens!
        as_app = client.post(
            f"/api/v1/facebook/bm/connections/{bm_id}/apps/app_1001/assign-user",
            json={"fb_system_user_id": "su_bot2", "tasks": ["MANAGE"]},
        )
        assert as_app.status_code == 200

        gen = client.post(
            f"/api/v1/facebook/bm/connections/{bm_id}/system-users/su_bot2/generate-token",
            json={"fb_app_id": "app_1001"},
        )
        assert gen.status_code == 200, gen.text
        assert gen.json()["access_token"] == "EAAB_GEN_su_bot2_app_1001_999999"
        with TestingSession() as db:
            assert len(db.execute(select(FbToken)).scalars().all()) == 0

        # 6. Bulk assign with Meta #368 protection: pg_3 triggers #368 -> pg_2 succeeds, pg_3 fails, pg_5 STOPPED immediately!
        fake_bm.fail_on_assign_page_id = "pg_3"
        batch = client.post(
            f"/api/v1/facebook/bm/connections/{bm_id}/pages/bulk-assign",
            json={
                "fb_system_user_id": "su_bot2",
                "fb_page_ids": ["pg_2", "pg_3", "pg_5"],
                "delay_seconds": 0.0,
            },
        )
        assert batch.status_code == 200, batch.text
        b_data = batch.json()
        assert b_data["succeeded_count"] == 1
        assert b_data["failed_count"] == 1
        assert b_data["stopped_count"] == 1
        assert b_data["stopped_due_to_block"] is True
        assert [r["status"] for r in b_data["results"]] == ["succeeded", "failed", "stopped"]
        # Confirm pg_5 API was NEVER even called after #368!
        assert [c[0] for c in fake_bm.assign_calls] == ["pg_2", "pg_3"]

        # Verify System Users list reflects BotS2's newly assigned pg_2
        sus = client.get(f"/api/v1/facebook/bm/connections/{bm_id}/system-users").json()
        bot2 = next(s for s in sus if s["fb_system_user_id"] == "su_bot2")
        assert [p["fb_page_id"] for p in bot2["pages"]] == ["pg_2"]
        assert [a["fb_app_id"] for a in bot2["apps"]] == ["app_1001"]
    finally:
        app.dependency_overrides.clear()


def test_bm_admin_business_id_url_extraction_and_wrong_id_errors():
    fake_bm = FakeBmClient()
    client, _ = _build_client(fake_bm)
    try:
        # 1. Passing System User ID as Business ID returns explicit guidance
        su_err = client.post(
            "/api/v1/facebook/bm/connections",
            json={
                "name": "Wrong SU ID",
                "access_token": fake_bm.admin_token,
                "business_id": "su_admin",
            },
        )
        assert su_err.status_code == 400
        assert "Người dùng hệ thống" in su_err.json()["detail"]
        assert "business_id=" in su_err.json()["detail"]

        # 2. Passing another non-BM node ID that triggers Meta #100 system_users explains clearly
        node_err = client.post(
            "/api/v1/facebook/bm/connections",
            json={
                "name": "Wrong Node ID",
                "access_token": fake_bm.admin_token,
                "business_id": "wrong_page_id",
            },
        )
        assert node_err.status_code == 400
        assert "không phải là ID Business Manager hợp lệ" in node_err.json()["detail"]

        # 3. Pasting a full Business Settings URL extracts ?business_id=... cleanly
        # Also verify app-scoped /me ID (122098...) matches BM-scoped system_users ID (su_admin) via unique name!
        fake_bm.business_id = "123456789012345"
        orig_fetch_me = fake_bm.fetch_me

        async def fetch_me_app_scoped(token: str) -> tuple[str, str]:
            if token == fake_bm.admin_token:
                return "122098966839567498", "Admin Master"
            return await orig_fetch_me(token)

        fake_bm.fetch_me = fetch_me_app_scoped  # type: ignore[method-assign]
        ok = client.post(
            "/api/v1/facebook/bm/connections",
            json={
                "name": "Via URL",
                "access_token": fake_bm.admin_token,
                "business_id": "https://business.facebook.com/settings/system-users?business_id=123456789012345&nav_ref=foo",
            },
        )
        assert ok.status_code == 201, ok.text
        assert ok.json()["connection"]["business_id"] == "123456789012345"
        assert ok.json()["connection"]["admin_fb_user_id"] == "su_admin"
    finally:
        app.dependency_overrides.clear()

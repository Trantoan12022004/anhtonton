import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.database import Base, get_db
from app.main import app
from app.modules.analytics.models import (
    FbPageSnapshot,
    FbPageState,
    FbReel,
    FbReelSnapshot,
)
from app.modules.facebook.graph_client import (
    MetaGraphError,
    MetaInsightsProbe,
    MetaManagedPage,
    MetaSystemUser,
    get_graph_client,
)
from app.modules.facebook.models import FbPage, FbToken, FbTokenPage


class FakeMetaGraphClient:
    def __init__(self) -> None:
        self.users: dict[str, MetaSystemUser] = {}
        self.permissions: dict[str, list[str]] = {}
        self.pages_by_token: dict[str, list[MetaManagedPage]] = {}
        self.sync_errors: dict[str, MetaGraphError] = {}
        self.post_errors: dict[str, MetaGraphError] = {}
        self.insights_errors: dict[str, MetaGraphError] = {}
        self.rename_errors: dict[str, MetaGraphError] = {}
        self.published_calls: list[dict[str, Any]] = []
        self.deleted_posts: list[str] = []
        self.rename_calls: list[dict[str, Any]] = []

    async def fetch_system_user(self, token: str) -> MetaSystemUser:
        if token in self.sync_errors:
            raise self.sync_errors[token]
        if token not in self.users:
            raise MetaGraphError("Invalid OAuth access token.", code=190)
        return self.users[token]

    async def fetch_permissions(self, token: str) -> list[str]:
        return self.permissions.get(
            token,
            ["pages_show_list", "pages_read_engagement", "pages_manage_posts", "read_insights"],
        )

    async def fetch_managed_pages(self, token: str) -> list[MetaManagedPage]:
        if token in self.sync_errors:
            raise self.sync_errors[token]
        return list(self.pages_by_token.get(token, []))

    async def publish_test_post(
        self,
        page_access_token: str,
        fb_page_id: str,
        message: str,
        *,
        published: bool = False,
    ) -> str:
        if page_access_token in self.post_errors:
            raise self.post_errors[page_access_token]
        post_id = f"{fb_page_id}_post_{len(self.published_calls) + 1}"
        self.published_calls.append(
            {
                "page_access_token": page_access_token,
                "fb_page_id": fb_page_id,
                "message": message,
                "published": published,
                "post_id": post_id,
            }
        )
        return post_id

    async def delete_post(self, page_access_token: str, post_id: str) -> bool:
        self.deleted_posts.append(post_id)
        return True

    async def probe_page_insights(
        self, page_access_token: str, fb_page_id: str
    ) -> MetaInsightsProbe:
        if page_access_token in self.insights_errors:
            raise self.insights_errors[page_access_token]
        return MetaInsightsProbe(
            metrics_tested=["page_post_engagements"],
            sample_metrics=[
                {
                    "name": "page_post_engagements",
                    "period": "day",
                    "value": 128,
                    "end_time": "2026-11-27T08:00:00+0000",
                }
            ],
        )

    async def rename_page(
        self, page_access_token: str, fb_page_id: str, new_name: str
    ) -> bool:
        if fb_page_id in self.rename_errors:
            raise self.rename_errors[fb_page_id]
        self.rename_calls.append(
            {
                "page_access_token": page_access_token,
                "fb_page_id": fb_page_id,
                "new_name": new_name,
            }
        )
        return True


def _make_test_client(fake_graph: FakeMetaGraphClient):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_graph_client] = lambda: fake_graph
    return TestClient(app), TestingSessionLocal


def _clear_overrides() -> None:
    app.dependency_overrides.clear()


def _make_pages(prefix_token: str, page_numbers: list[int]) -> list[MetaManagedPage]:
    return [
        MetaManagedPage(
            fb_page_id=f"pg_{n}",
            name=f"Fanpage {n}",
            access_token=f"{prefix_token}_page_{n}",
            category="Entertainment",
            followers_count=1000 * n,
            fan_count=900 * n,
            tasks=["MANAGE", "CREATE_CONTENT", "ANALYZE"],
        )
        for n in page_numbers
    ]


def test_groups_tokens_flexible_pages_and_coverage() -> None:
    fake = FakeMetaGraphClient()
    tok_s = "EAAS_SANG_TOKEN_SECRET_0001"
    tok_c = "EAAC_CHIEU_TOKEN_SECRET_0002"
    tok_d = "EAAD_DEM_TOKEN_SECRET_0003"
    tok_s_dup = "EAAS_SANG_DUP_SECRET_0004"

    for raw, uid, uname in [
        (tok_s, "su_1", "SU Sang"),
        (tok_c, "su_2", "SU Chieu"),
        (tok_d, "su_3", "SU Dem"),
        (tok_s_dup, "su_4", "SU Sang Extra"),
    ]:
        fake.users[raw] = MetaSystemUser(id=uid, name=uname)

    # Arbitrary counts: 4 pages on Sang & Chieu, 3 pages on Dem -> Page 4 missing Dem
    fake.pages_by_token[tok_s] = _make_pages("s", [1, 2, 3, 4])
    fake.pages_by_token[tok_c] = _make_pages("c", [1, 2, 3, 4])
    fake.pages_by_token[tok_d] = _make_pages("d", [1, 2, 3])
    # Extra token in Sang also manages Page 1 (duplicate within same group)
    fake.pages_by_token[tok_s_dup] = _make_pages("sdup", [1, 5])

    client, SessionLocal = _make_test_client(fake)
    try:
        with client:
            g_s = client.post("/api/v1/facebook/groups", json={"name": "Sáng", "color": "#f59e0b"}).json()
            g_c = client.post("/api/v1/facebook/groups", json={"name": "Chiều", "color": "#6366f1"}).json()
            g_d = client.post("/api/v1/facebook/groups", json={"name": "Đêm", "color": "#8b5cf6"}).json()

            # Invalid token rejected cleanly
            bad_res = client.post(
                "/api/v1/facebook/tokens",
                json={"name": "Bad", "access_token": "INVALID_TOKEN_VALUE_123", "group_id": g_s["id"]},
            )
            assert bad_res.status_code == 400

            # Add valid tokens
            r1 = client.post(
                "/api/v1/facebook/tokens",
                json={"name": "Sáng 1", "app_label": "App Sáng", "access_token": tok_s, "group_id": g_s["id"]},
            )
            assert r1.status_code == 201
            assert r1.json()["synced_page_count"] == 4
            assert tok_s not in r1.text  # Never expose raw token

            # Duplicate token rejected with 409
            dup_res = client.post(
                "/api/v1/facebook/tokens",
                json={"name": "Trùng", "access_token": tok_s, "group_id": g_s["id"]},
            )
            assert dup_res.status_code == 409

            assert client.post(
                "/api/v1/facebook/tokens",
                json={"name": "Chiều 1", "app_label": "App Chiều", "access_token": tok_c, "group_id": g_c["id"]},
            ).status_code == 201
            assert client.post(
                "/api/v1/facebook/tokens",
                json={"name": "Đêm 1", "app_label": "App Đêm", "access_token": tok_d, "group_id": g_d["id"]},
            ).status_code == 201
            assert client.post(
                "/api/v1/facebook/tokens",
                json={"name": "Sáng 2", "app_label": "App Sáng", "access_token": tok_s_dup, "group_id": g_s["id"]},
            ).status_code == 201

            # Verify stored as plaintext for seamless personal multi-PC sync
            with SessionLocal() as db:
                stored = db.execute(select(FbToken).where(FbToken.name == "Sáng 1")).scalar_one()
                assert stored.encrypted_token == tok_s
                links = db.execute(select(FbTokenPage).where(FbTokenPage.token_id == stored.id)).scalars().all()
                assert len(links) == 4
                assert any(link.encrypted_page_access_token == "s_page_1" for link in links)

            # Master pages overview (5 unique pages total)
            overview = client.get("/api/v1/facebook/pages?expected_tokens=3").json()
            assert overview["total_pages"] == 5
            by_id = {p["fb_page_id"]: p for p in overview["pages"]}

            # Page 2 & 3 have 3 tokens across 3 groups -> complete
            assert by_id["pg_2"]["coverage_status"] == "complete"
            assert by_id["pg_2"]["token_count"] == 3
            assert by_id["pg_2"]["missing_group_names"] == []

            # Page 4 has 2 tokens (Sáng, Chiều) -> missing Đêm
            assert by_id["pg_4"]["coverage_status"] == "missing"
            assert by_id["pg_4"]["missing_group_names"] == ["Đêm"]

            # Page 1 has 4 tokens including duplicate in Sáng -> excess_or_duplicate
            assert by_id["pg_1"]["coverage_status"] == "excess_or_duplicate"
            assert by_id["pg_1"]["duplicate_group_names"] == ["Sáng"]

            # Deleting group keeps tokens (moves them to ungrouped)
            del_g = client.delete(f"/api/v1/facebook/groups/{g_d['id']}")
            assert del_g.status_code == 204
            ungrouped = client.get("/api/v1/facebook/tokens?ungrouped_only=true").json()
            assert len(ungrouped) == 1
            assert ungrouped[0]["name"] == "Đêm 1"
    finally:
        _clear_overrides()


def test_verify_auto_lock_unlock_and_batch_verify() -> None:
    fake = FakeMetaGraphClient()
    tok_ok = "EAA_OK_TOKEN_1111111111"
    tok_post_fail = "EAA_POST_FAIL_2222222222"
    tok_insights_fail = "EAA_INSIGHTS_FAIL_3333333333"

    fake.users[tok_ok] = MetaSystemUser(id="u1", name="SU OK")
    fake.users[tok_post_fail] = MetaSystemUser(id="u2", name="SU PostFail")
    fake.users[tok_insights_fail] = MetaSystemUser(id="u3", name="SU InsightsFail")

    fake.pages_by_token[tok_ok] = _make_pages("ok", [1, 2])
    fake.pages_by_token[tok_post_fail] = _make_pages("pfail", [1])
    fake.pages_by_token[tok_insights_fail] = _make_pages("ifail", [1])

    fake.post_errors["pfail_page_1"] = MetaGraphError("Missing pages_manage_posts", code=200)
    fake.insights_errors["ifail_page_1"] = MetaGraphError("Missing read_insights", code=190)

    client, _ = _make_test_client(fake)
    try:
        with client:
            grp = client.post("/api/v1/facebook/groups", json={"name": "Chiều"}).json()
            t1 = client.post(
                "/api/v1/facebook/tokens",
                json={"name": "Token OK", "access_token": tok_ok, "group_id": grp["id"]},
            ).json()["token"]
            t2 = client.post(
                "/api/v1/facebook/tokens",
                json={"name": "Token Post Fail", "access_token": tok_post_fail, "group_id": grp["id"]},
            ).json()["token"]
            t3 = client.post(
                "/api/v1/facebook/tokens",
                json={"name": "Token Insights Fail", "access_token": tok_insights_fail, "group_id": grp["id"]},
            ).json()["token"]

            # 1. Single verify: OK token posts unpublished + deletes + reads insights
            v1 = client.post(
                f"/api/v1/facebook/tokens/{t1['id']}/verify",
                json={
                    "test_post": True,
                    "post_mode": "unpublished",
                    "auto_delete_post": True,
                    "test_insights": True,
                },
            )
            assert v1.status_code == 200
            v1_data = v1.json()
            assert v1_data["success"] is True
            assert v1_data["locked_now"] is False
            assert v1_data["post_check"]["status"] == "passed"
            assert v1_data["post_check"]["published"] is False
            assert v1_data["post_check"]["deleted"] is True
            assert v1_data["insights_check"]["status"] == "passed"
            assert v1_data["insights_check"]["sample_metrics"][0]["value"] == 128

            # 2. Method A check: Token with broken insights passes when only testing post (does NOT lock)
            v3_post_only = client.post(
                f"/api/v1/facebook/tokens/{t3['id']}/verify",
                json={"test_post": True, "test_insights": False},
            )
            assert v3_post_only.status_code == 200
            assert v3_post_only.json()["success"] is True
            assert v3_post_only.json()["token"]["is_locked"] is False

            # 3. Failing post test auto-locks token with locked_at + lock_reason
            v2 = client.post(
                f"/api/v1/facebook/tokens/{t2['id']}/verify",
                json={"test_post": True, "test_insights": True, "auto_lock_on_error": True},
            )
            assert v2.status_code == 200
            v2_data = v2.json()
            assert v2_data["success"] is False
            assert v2_data["locked_now"] is True
            assert v2_data["token"]["is_locked"] is True
            assert v2_data["token"]["locked_at"] is not None
            assert "pages_manage_posts" in v2_data["token"]["lock_reason"]

            # Direct verify on locked token returns 409 until unlocked
            locked_attempt = client.post(
                f"/api/v1/facebook/tokens/{t2['id']}/verify",
                json={"test_post": True, "test_insights": False},
            )
            assert locked_attempt.status_code == 409

            # 4. Batch verify skips locked token by default, locks t3 when testing insights
            batch = client.post(
                "/api/v1/facebook/tokens/verify-batch",
                json={
                    "group_id": grp["id"],
                    "include_locked": False,
                    "test_post": True,
                    "test_insights": True,
                },
            )
            assert batch.status_code == 200
            b_data = batch.json()
            assert b_data["total_requested"] == 3
            assert b_data["skipped_locked_count"] == 1
            assert b_data["checked_count"] == 2
            assert b_data["passed_count"] == 1
            assert b_data["failed_count"] == 1
            assert b_data["locked_count"] == 1  # t3 locked now because insights failed

            # 5. Unlock & re-verify: fix t2 error first, unlock with verify_after_unlock=True
            fake.post_errors.pop("pfail_page_1")
            unlock_ok = client.post(
                f"/api/v1/facebook/tokens/{t2['id']}/unlock",
                json={
                    "verify_after_unlock": True,
                    "test_post": True,
                    "test_insights": True,
                },
            )
            assert unlock_ok.status_code == 200
            u_data = unlock_ok.json()
            assert u_data["token"]["is_locked"] is False
            assert u_data["token"]["locked_at"] is None
            assert u_data["verify_result"]["success"] is True

            # 6. Batch verify with include_locked=True re-checks t3 (still failing -> stays locked)
            batch_inc = client.post(
                "/api/v1/facebook/tokens/verify-batch",
                json={
                    "token_ids": [t3["id"]],
                    "include_locked": True,
                    "test_post": False,
                    "test_insights": True,
                },
            )
            assert batch_inc.status_code == 200
            assert batch_inc.json()["skipped_locked_count"] == 0
            assert batch_inc.json()["checked_count"] == 1
            assert batch_inc.json()["locked_count"] == 1
    finally:
        _clear_overrides()


def test_unlinked_pages_purged_on_sync_delete_and_overview() -> None:
    fake = FakeMetaGraphClient()
    tok_1 = "EAA_PURGE_TOK_111111111111"
    tok_2 = "EAA_PURGE_TOK_222222222222"

    fake.users[tok_1] = MetaSystemUser(id="su_p1", name="Bot 1")
    fake.users[tok_2] = MetaSystemUser(id="su_p2", name="Bot 2")

    # Page 1 is shared by tok_1 and tok_2; Page 2 is only on tok_1; Page 3 is only on tok_2
    fake.pages_by_token[tok_1] = _make_pages("p1", [1, 2])
    fake.pages_by_token[tok_2] = _make_pages("p2", [1, 3])

    client, SessionLocal = _make_test_client(fake)
    try:
        with client:
            t1 = client.post(
                "/api/v1/facebook/tokens",
                json={"name": "Bot 1", "access_token": tok_1},
            ).json()["token"]
            t2 = client.post(
                "/api/v1/facebook/tokens",
                json={"name": "Bot 2", "access_token": tok_2},
            ).json()["token"]

            # Seed Analytics rows on pg_2 and pg_3, plus a pre-existing orphan page pg_99
            now = datetime.now(timezone.utc)
            with SessionLocal() as db:
                for fb_pid in ("pg_2", "pg_3"):
                    p = db.execute(select(FbPage).where(FbPage.fb_page_id == fb_pid)).scalar_one()
                    db.add(FbPageState(page_id=p.id, reels_count=1, total_reel_views=50))
                    db.add(FbPageSnapshot(page_id=p.id, captured_at=now, followers_count=100, reels_count=1, total_reel_views=50))
                    reel = FbReel(page_id=p.id, fb_reel_id=f"reel_{fb_pid}", views=50)
                    db.add(reel)
                    db.flush()
                    db.add(FbReelSnapshot(reel_id=reel.id, captured_at=now, views=50))
                orphan = FbPage(fb_page_id="pg_99", name="Legacy Orphan 99")
                db.add(orphan)
                db.commit()

            # 1. Opening overview immediately purges pre-existing 0-token orphan pg_99
            ov0 = client.get("/api/v1/facebook/pages?expected_tokens=2").json()
            assert {p["fb_page_id"] for p in ov0["pages"]} == {"pg_1", "pg_2", "pg_3"}

            # 2. Remove pg_1 AND pg_2 from tok_1 on Meta, then re-sync tok_1
            fake.pages_by_token[tok_1] = []
            sync1 = client.post(f"/api/v1/facebook/tokens/{t1['id']}/sync")
            assert sync1.status_code == 200
            assert sync1.json()["removed_page_count"] == 2

            # pg_1 must STAY (still linked to tok_2); pg_2 must be COMPLETELY PURGED with its analytics
            ov1 = client.get("/api/v1/facebook/pages?expected_tokens=2").json()
            assert {p["fb_page_id"] for p in ov1["pages"]} == {"pg_1", "pg_3"}
            with SessionLocal() as db:
                assert db.execute(select(FbPage).where(FbPage.fb_page_id == "pg_2")).scalar_one_or_none() is None
                assert db.execute(select(FbReel).where(FbReel.fb_reel_id == "reel_pg_2")).scalar_one_or_none() is None

            # 3. Deleting tok_2 removes remaining pg_1 and pg_3 + analytics from system completely
            del2 = client.delete(f"/api/v1/facebook/tokens/{t2['id']}")
            assert del2.status_code == 204
            ov2 = client.get("/api/v1/facebook/pages?expected_tokens=2").json()
            assert ov2["total_pages"] == 0
            assert ov2["pages"] == []
            with SessionLocal() as db:
                assert db.execute(select(FbPage)).scalars().all() == []
                assert db.execute(select(FbPageState)).scalars().all() == []
                assert db.execute(select(FbReel)).scalars().all() == []
                assert db.execute(select(FbReelSnapshot)).scalars().all() == []
    finally:
        _clear_overrides()


def test_page_token_priority_ordering_and_promote_primary() -> None:
    fake = FakeMetaGraphClient()
    tok_1 = "EAA_PRIO_TOKEN_ONE_1111"
    tok_2 = "EAA_PRIO_TOKEN_TWO_2222"
    tok_3 = "EAA_PRIO_TOKEN_THREE_3333"
    fake.users[tok_1] = MetaSystemUser(id="su_p1", name="SU P1")
    fake.users[tok_2] = MetaSystemUser(id="su_p2", name="SU P2")
    fake.users[tok_3] = MetaSystemUser(id="su_p3", name="SU P3")
    fake.pages_by_token[tok_1] = _make_pages("p1", [1, 2])
    fake.pages_by_token[tok_2] = _make_pages("p2", [1])
    fake.pages_by_token[tok_3] = _make_pages("p3", [1])

    client, _ = _make_test_client(fake)
    try:
        with client:
            t1 = client.post(
                "/api/v1/facebook/tokens",
                json={"name": "Token 1", "access_token": tok_1},
            ).json()["token"]
            t2 = client.post(
                "/api/v1/facebook/tokens",
                json={"name": "Token 2", "access_token": tok_2},
            ).json()["token"]
            t3 = client.post(
                "/api/v1/facebook/tokens",
                json={"name": "Token 3", "access_token": tok_3},
            ).json()["token"]

            ov = client.get("/api/v1/facebook/pages").json()
            assert ov["expected_token_count"] == 1
            pg1 = next(p for p in ov["pages"] if p["fb_page_id"] == "pg_1")
            assert [(a["token_id"], a["priority"], a["role_label"]) for a in pg1["assignments"]] == [
                (t1["id"], 1, "Chính"),
                (t2["id"], 2, "Dự phòng #2"),
                (t3["id"], 3, "Dự phòng #3"),
            ]

            # Reorder priorities on Page 1 -> T3 becomes Primary (#1)
            reordered = client.put(
                f"/api/v1/facebook/pages/{pg1['id']}/token-priorities",
                json={"token_ids_in_order": [t3["id"], t1["id"], t2["id"]]},
            )
            assert reordered.status_code == 200
            assert [(a["token_id"], a["priority"]) for a in reordered.json()["assignments"]] == [
                (t3["id"], 1),
                (t1["id"], 2),
                (t2["id"], 3),
            ]

            # Promote T2 as Primary across all its managed pages
            promoted = client.post(f"/api/v1/facebook/tokens/{t2['id']}/set-primary")
            assert promoted.status_code == 200
            assert promoted.json()["updated_pages_count"] == 1

            ov2 = client.get("/api/v1/facebook/pages").json()
            pg1_after = next(p for p in ov2["pages"] if p["fb_page_id"] == "pg_1")
            assert [a["token_id"] for a in pg1_after["assignments"]] == [t2["id"], t3["id"], t1["id"]]

            # Delete primary T2 -> remaining priorities re-normalize cleanly to 1, 2
            assert client.delete(f"/api/v1/facebook/tokens/{t2['id']}").status_code == 204
            ov3 = client.get("/api/v1/facebook/pages").json()
            pg1_del = next(p for p in ov3["pages"] if p["fb_page_id"] == "pg_1")
            assert [(a["token_id"], a["priority"], a["role_label"]) for a in pg1_del["assignments"]] == [
                (t3["id"], 1, "Chính"),
                (t1["id"], 2, "Dự phòng #2"),
            ]
    finally:
        _clear_overrides()


def test_assign_pages_to_token_catalog_preview_execute_sync_and_circuit_breaker() -> None:
    import json as _json
    from app.core.meta_rate_guard import UsageSnapshot, reset_guard_state
    from app.core.security import encrypt_secret, hash_secret
    from app.modules.facebook.bm_client import get_bm_client
    from app.modules.facebook.models import (
        FbBmConnection,
        FbBmPage,
        FbBmSystemUser,
        FbTokenPageExclusion,
    )

    reset_guard_state()
    fake = FakeMetaGraphClient()
    tok = "EAA_ASSIGN_TOKEN_000111222"
    fake.users[tok] = MetaSystemUser(id="su_assign_1", name="SU Assign 1")
    fake.pages_by_token[tok] = _make_pages("asg", [1])  # Initially only pg_1

    class FakeBmAssignClient:
        def __init__(self) -> None:
            self.calls: list[dict[str, Any]] = []
            self.fail_on_pid: str | None = None

        async def assign_page_user(
            self,
            admin_token: str,
            fb_page_id: str,
            system_user_id: str,
            *,
            business_id: str | None = None,
            tasks: list[str] | None = None,
        ):
            self.calls.append(
                {
                    "admin_token": admin_token,
                    "fb_page_id": fb_page_id,
                    "system_user_id": system_user_id,
                    "business_id": business_id,
                    "tasks": list(tasks or []),
                }
            )
            if self.fail_on_pid and fb_page_id == self.fail_on_pid:
                raise MetaGraphError(
                    "Temporarily blocked going too fast",
                    code=368,
                    status_code=400,
                )
            # Reflect newly assigned page in Meta /me/accounts so post-job auto-sync picks it up!
            existing_ids = {p.fb_page_id for p in fake.pages_by_token[tok]}
            if fb_page_id not in existing_ids:
                num = int(fb_page_id.split("_")[-1])
                fake.pages_by_token[tok].append(_make_pages("asg", [num])[0])
            return True, UsageSnapshot(max_pct=12.0, call_count=12.0)

    fake_bm = FakeBmAssignClient()
    client, SessionLocal = _make_test_client(fake)
    app.dependency_overrides[get_bm_client] = lambda: fake_bm
    try:
        with client:
            t_res = client.post(
                "/api/v1/facebook/tokens",
                json={"name": "Token Assign 1", "access_token": tok},
            )
            assert t_res.status_code == 201
            token_id = t_res.json()["token"]["id"]

            # Seed BM Admin with pg_1 (assigned), pg_2 (unassigned + locally excluded), pg_3 (unassigned), pg_4 (unassigned)
            with SessionLocal() as db:
                bm = FbBmConnection(
                    name="BM Assign Test",
                    business_id="888000111",
                    business_name="BM Assign Test",
                    admin_fb_user_id="admin_su_asg",
                    admin_fb_user_name="Admin Assign",
                    admin_role="ADMIN",
                    token_hash=hash_secret("EAA_ADMIN_ASG_SECRET"),
                    encrypted_token=encrypt_secret("EAA_ADMIN_ASG_SECRET"),
                    masked_token="EAA_...CRET",
                    granted_scopes_json=_json.dumps(["business_management"]),
                    status="active",
                    is_locked=False,
                )
                db.add(bm)
                db.flush()
                db.add(
                    FbBmSystemUser(
                        bm_id=bm.id,
                        fb_system_user_id="su_assign_1",
                        name="SU Assign 1",
                        role="EMPLOYEE",
                        assigned_page_ids_json=_json.dumps(["pg_1"]),
                    )
                )
                for n in (1, 2, 3, 4):
                    db.add(
                        FbBmPage(
                            bm_id=bm.id,
                            fb_page_id=f"pg_{n}",
                            name=f"Fanpage {n}",
                            ownership_type="owned",
                            followers_count=1000 * n,
                            assigned_users_json=_json.dumps(
                                [{"user_id": "su_assign_1", "tasks": ["MANAGE"]}] if n == 1 else []
                            ),
                        )
                    )
                db.add(
                    FbTokenPageExclusion(
                        token_id=token_id,
                        fb_page_id="pg_2",
                        page_name="Fanpage 2",
                        reason="Old local detach",
                    )
                )
                db.commit()

            # 1. Catalog lists all 4 BM pages & Token Assign 1
            cat = client.get("/api/v1/facebook/pages/assign/catalog").json()
            assert cat["has_active_bm_admin"] is True
            assert len(cat["pages"]) == 4
            assert cat["tokens"][0]["can_remote_assign"] is True

            # 2. Preview for pg_1 (already assigned), pg_2 (new), pg_3 (new)
            prev = client.post(
                "/api/v1/facebook/pages/assign/preview",
                json={"fb_page_ids": ["pg_1", "pg_2", "pg_3"], "token_ids": [token_id]},
            ).json()
            assert prev["total_requested_pairs"] == 3
            assert prev["already_assigned_count"] == 1
            assert prev["new_pairs_count"] == 2
            assert prev["remote_supported_count"] == 2

            # 3. Execute inline assign -> skips pg_1, assigns pg_2 & pg_3, clears exclusion, auto-syncs token!
            r1 = client.post(
                "/api/v1/facebook/pages/assign?inline=true",
                json={
                    "fb_page_ids": ["pg_1", "pg_2", "pg_3"],
                    "token_ids": [token_id],
                    "tasks": ["MANAGE", "CREATE_CONTENT", "ANALYZE"],
                    "pace_preset": "safe",
                    "auto_sync_tokens": True,
                },
            )
            assert r1.status_code == 202, r1.text
            job1 = r1.json()
            assert job1["status"] == "completed"
            assert job1["succeeded_items"] == 2
            assert job1["skipped_items"] == 1
            assert job1["failed_items"] == 0
            assert [c["fb_page_id"] for c in fake_bm.calls] == ["pg_2", "pg_3"]

            # Post-job auto-sync pulled pg_2 & pg_3 into FbTokenPage + cleared pg_2 exclusion + updated BM cache!
            ov = client.get("/api/v1/facebook/pages").json()
            assert {p["fb_page_id"] for p in ov["pages"]} == {"pg_1", "pg_2", "pg_3"}
            with SessionLocal() as db:
                assert (
                    db.execute(
                        select(FbTokenPageExclusion).where(
                            FbTokenPageExclusion.token_id == token_id,
                            FbTokenPageExclusion.fb_page_id == "pg_2",
                        )
                    ).scalar_one_or_none()
                    is None
                )
                bsu = db.execute(
                    select(FbBmSystemUser).where(FbBmSystemUser.fb_system_user_id == "su_assign_1")
                ).scalar_one()
                assert set(_json.loads(bsu.assigned_page_ids_json)) == {"pg_1", "pg_2", "pg_3"}

            # 4. Circuit Breaker #368 on pg_4 stops immediately
            fake_bm.fail_on_pid = "pg_4"
            r2 = client.post(
                "/api/v1/facebook/pages/assign?inline=true",
                json={
                    "fb_page_ids": ["pg_4", "pg_5"],
                    "token_ids": [token_id],
                    "auto_sync_tokens": False,
                },
            )
            assert r2.status_code == 202, r2.text
            job2 = r2.json()
            assert job2["failed_items"] == 1
            assert job2["skipped_items"] == 1
            assert "circuit breaker" in (job2["error_summary"] or "").lower()
    finally:
        _clear_overrides()
        reset_guard_state()


def test_batch_fast_assign_chunks_partial_failure_and_circuit_breaker() -> None:
    import json as _json
    from app.core.meta_rate_guard import UsageSnapshot, reset_guard_state
    from app.core.security import encrypt_secret, hash_secret
    from app.modules.facebook.bm_client import MetaBatchAssignItemResult, get_bm_client
    from app.modules.facebook.models import FbBmConnection, FbBmPage, FbBmSystemUser

    reset_guard_state()
    fake = FakeMetaGraphClient()
    tok = "EAA_BATCH_FAST_TOKEN_0001"
    fake.users[tok] = MetaSystemUser(id="su_batch_1", name="SU Batch 1")
    fake.pages_by_token[tok] = []

    class FakeBatchBmClient:
        def __init__(self) -> None:
            self.batch_calls: list[list[str]] = []
            self.fail_non_abort_pids: set[str] = {"pg_10"}
            self.cooldown_on_call_idx: int | None = None

        async def assign_page_users_batch(
            self,
            admin_token: str,
            items: list[dict],
            *,
            tasks: list[str] | None = None,
        ):
            call_num = len(self.batch_calls) + 1
            pids = [str(it["fb_page_id"]) for it in items]
            self.batch_calls.append(pids)
            out: list[MetaBatchAssignItemResult] = []
            for it in items:
                pid = str(it["fb_page_id"])
                su_id = str(it["system_user_id"])
                if pid in self.fail_non_abort_pids:
                    out.append(
                        MetaBatchAssignItemResult(
                            fb_page_id=pid,
                            system_user_id=su_id,
                            success=False,
                            error_code=100,
                            error_message="Meta Error #100: Page not eligible",
                            is_abort_error=False,
                        )
                    )
                else:
                    out.append(
                        MetaBatchAssignItemResult(
                            fb_page_id=pid,
                            system_user_id=su_id,
                            success=True,
                        )
                    )
                    num = int(pid.split("_")[-1])
                    if not any(p.fb_page_id == pid for p in fake.pages_by_token[tok]):
                        fake.pages_by_token[tok].append(_make_pages("bf", [num])[0])
            cd_reason = None
            if self.cooldown_on_call_idx is not None and call_num == self.cooldown_on_call_idx:
                cd_reason = "Meta X-Business-Use-Case-Usage đạt 55% (vượt ngưỡng an toàn 50%)."
            return out, UsageSnapshot(max_pct=20.0, call_count=20.0), cd_reason

    fake_bm = FakeBatchBmClient()
    client, SessionLocal = _make_test_client(fake)
    app.dependency_overrides[get_bm_client] = lambda: fake_bm
    try:
        with client:
            t_res = client.post(
                "/api/v1/facebook/tokens",
                json={"name": "Token Batch Fast", "access_token": tok},
            )
            assert t_res.status_code == 201
            token_id = t_res.json()["token"]["id"]

            with SessionLocal() as db:
                bm = FbBmConnection(
                    name="BM Batch Test",
                    business_id="999000111",
                    business_name="BM Batch Test",
                    admin_fb_user_id="human_admin_batch",
                    admin_fb_user_name="Human Admin Batch",
                    admin_role="HUMAN_ADMIN",
                    token_hash=hash_secret("EAA_HUMAN_ADMIN_BATCH_SECRET"),
                    encrypted_token=encrypt_secret("EAA_HUMAN_ADMIN_BATCH_SECRET"),
                    masked_token="EAA_...CRET",
                    granted_scopes_json=_json.dumps(["business_management"]),
                    status="active",
                    is_locked=False,
                )
                db.add(bm)
                db.flush()
                db.add(
                    FbBmSystemUser(
                        bm_id=bm.id,
                        fb_system_user_id="su_batch_1",
                        name="SU Batch 1",
                        role="EMPLOYEE",
                        assigned_page_ids_json="[]",
                    )
                )
                for n in range(1, 56):
                    db.add(
                        FbBmPage(
                            bm_id=bm.id,
                            fb_page_id=f"pg_{n}",
                            name=f"Batch Page {n}",
                            ownership_type="owned",
                            followers_count=100 + n,
                            assigned_users_json="[]",
                        )
                    )
                db.commit()

            pids_45 = [f"pg_{n}" for n in range(1, 46)]
            prev = client.post(
                "/api/v1/facebook/pages/assign/preview",
                json={"fb_page_ids": pids_45, "token_ids": [token_id]},
            ).json()
            assert prev["max_pairs_per_job"] == 500
            assert prev["exceeds_batch_limit"] is False
            assert prev["estimated_seconds_batch_fast"] > 0
            assert prev["estimated_seconds_batch_fast"] < prev["estimated_seconds_safe"]

            res = client.post(
                "/api/v1/facebook/pages/assign?inline=true",
                json={
                    "fb_page_ids": pids_45,
                    "token_ids": [token_id],
                    "pace_preset": "batch_fast",
                    "auto_sync_tokens": True,
                },
            )
            assert res.status_code == 202, res.text
            job = res.json()
            assert job["status"] == "completed"
            assert job["succeeded_items"] == 44
            assert job["failed_items"] == 1
            assert job["skipped_items"] == 0
            assert [len(c) for c in fake_bm.batch_calls] == [20, 20, 5]

            ov = client.get("/api/v1/facebook/pages").json()
            assert ov["total_pages"] == 44

            # Circuit Breaker on cooldown stops remaining chunks
            fake_bm.batch_calls.clear()
            fake_bm.fail_non_abort_pids.clear()
            fake_bm.cooldown_on_call_idx = 1
            res2 = client.post(
                "/api/v1/facebook/pages/assign?inline=true",
                json={
                    "fb_page_ids": [f"pg_{n}" for n in range(46, 56)]
                    + [f"pg_{n}" for n in range(100, 115)],
                    "token_ids": [token_id],
                    "pace_preset": "batch_fast",
                    "auto_sync_tokens": False,
                },
            )
            assert res2.status_code == 202, res2.text
            job2 = res2.json()
            assert [len(c) for c in fake_bm.batch_calls] == [20]
            assert job2["succeeded_items"] == 20
            assert job2["skipped_items"] == 5
            assert "circuit breaker" in (job2["error_summary"] or "").lower()
    finally:
        _clear_overrides()
        reset_guard_state()


def test_distribute_balanced_flexible_max_pages_per_token() -> None:
    import json as _json
    from app.core.meta_rate_guard import reset_guard_state
    from app.core.security import encrypt_secret, hash_secret
    from app.modules.facebook.models import FbBmConnection, FbBmPage, FbBmSystemUser

    reset_guard_state()
    fake = FakeMetaGraphClient()
    tok_a = "EAA_DIST_TOKEN_AAA_1111"
    tok_b = "EAA_DIST_TOKEN_BBB_2222"
    fake.users[tok_a] = MetaSystemUser(id="su_dist_a", name="SU Dist A")
    fake.users[tok_b] = MetaSystemUser(id="su_dist_b", name="SU Dist B")
    fake.pages_by_token[tok_a] = _make_pages("da", [1])
    fake.pages_by_token[tok_b] = []

    client, SessionLocal = _make_test_client(fake)
    try:
        with client:
            t_a = client.post(
                "/api/v1/facebook/tokens",
                json={"name": "Token Dist A", "access_token": tok_a},
            ).json()["token"]
            t_b = client.post(
                "/api/v1/facebook/tokens",
                json={"name": "Token Dist B", "access_token": tok_b},
            ).json()["token"]

            with SessionLocal() as db:
                bm = FbBmConnection(
                    name="BM Dist Test",
                    business_id="777000111",
                    business_name="BM Dist Test",
                    admin_fb_user_id="human_admin_dist",
                    admin_fb_user_name="Human Admin Dist",
                    admin_role="HUMAN_ADMIN",
                    token_hash=hash_secret("EAA_ADMIN_DIST_SECRET"),
                    encrypted_token=encrypt_secret("EAA_ADMIN_DIST_SECRET"),
                    masked_token="EAA_...CRET",
                    granted_scopes_json=_json.dumps(["business_management"]),
                    status="active",
                    is_locked=False,
                )
                db.add(bm)
                db.flush()
                for sid, sname in (("su_dist_a", "SU Dist A"), ("su_dist_b", "SU Dist B")):
                    db.add(
                        FbBmSystemUser(
                            bm_id=bm.id,
                            fb_system_user_id=sid,
                            name=sname,
                            role="EMPLOYEE",
                            assigned_page_ids_json="[]",
                        )
                    )
                for n in range(1, 9):
                    db.add(
                        FbBmPage(
                            bm_id=bm.id,
                            fb_page_id=f"pg_{n}",
                            name=f"Dist Page {n}",
                            ownership_type="owned",
                            followers_count=100 * n,
                            assigned_users_json="[]",
                        )
                    )
                db.commit()

            prev = client.post(
                "/api/v1/facebook/pages/assign/preview",
                json={
                    "fb_page_ids": [f"pg_{n}" for n in range(1, 9)],
                    "token_ids": [t_a["id"], t_b["id"]],
                    "distribution_mode": "distribute_balanced",
                    "max_pages_per_token": 3,
                },
            )
            assert prev.status_code == 200, prev.text
            pdata = prev.json()
            assert pdata["distribution_mode"] == "distribute_balanced"
            assert pdata["max_pages_per_token"] == 3
            assert pdata["already_assigned_count"] == 1
            assert pdata["new_pairs_count"] == 5
            assert pdata["skipped_by_cap_count"] == 2

            new_pairs = [p for p in pdata["pairs"] if not p["already_assigned"]]
            assert len({p["fb_page_id"] for p in new_pairs}) == 5
            count_a = sum(1 for p in new_pairs if p["token_id"] == t_a["id"])
            count_b = sum(1 for p in new_pairs if p["token_id"] == t_b["id"])
            assert count_a == 2
            assert count_b == 3
    finally:
        _clear_overrides()
        reset_guard_state()


def test_auto_provision_employee_system_user_by_human_admin_and_7day_guidance() -> None:
    import hashlib
    import hmac
    import json as _json
    from app.core.meta_rate_guard import UsageSnapshot, reset_guard_state
    from app.core.security import encrypt_secret, hash_secret
    from app.modules.facebook.bm_client import (
        MetaBatchAssignItemResult,
        MetaBmAppItem,
        MetaBmSystemUserItem,
        compute_appsecret_proof,
        get_bm_client,
    )
    from app.modules.facebook.models import FbBmConnection, FbBmPage

    reset_guard_state()
    expected_proof = hmac.new(b"my_secret_123", b"EAA_TOKEN_ABC", hashlib.sha256).hexdigest()
    assert compute_appsecret_proof("EAA_TOKEN_ABC", "my_secret_123") == expected_proof

    fake_graph = FakeMetaGraphClient()

    class FakeAutoProvisionBmClient:
        def __init__(self) -> None:
            self.created_sus: list[tuple[str, str]] = []
            self.app_assigns: list[tuple[str, str]] = []
            self.token_gen_calls: list[dict] = []
            self.batch_calls: list[list[str]] = []

        async def fetch_business_apps(self, token: str, business_id: str) -> list[MetaBmAppItem]:
            return [
                MetaBmAppItem(
                    fb_app_id="555666777888",
                    name="AutoReels BM App",
                    ownership_type="owned",
                )
            ]

        async def create_system_user(
            self, admin_token: str, business_id: str, name: str, role: str = "EMPLOYEE"
        ) -> MetaBmSystemUserItem:
            if role.upper() == "ADMIN":
                raise MetaGraphError(
                    "Admin system users must be active for at least 7 days before creating another admin system user",
                    code=200,
                    status_code=400,
                )
            sid = f"su_emp_{len(self.created_sus) + 1}"
            self.created_sus.append((name, role.upper()))
            return MetaBmSystemUserItem(fb_system_user_id=sid, name=name, role=role.upper())

        async def assign_app_to_system_user(
            self, admin_token: str, fb_app_id: str, system_user_id: str, *, business_id=None, tasks=None
        ) -> bool:
            self.app_assigns.append((fb_app_id, system_user_id))
            return True

        async def generate_system_user_token(
            self, admin_token: str, system_user_id: str, fb_app_id: str, app_secret: str, scopes: list[str]
        ) -> str:
            self.token_gen_calls.append(
                {
                    "su_id": system_user_id,
                    "app_id": fb_app_id,
                    "app_secret": app_secret,
                    "scopes": list(scopes),
                }
            )
            gen_tok = f"EAA_PERM_EMP_{system_user_id}_{len(self.token_gen_calls)}"
            fake_graph.users[gen_tok] = MetaSystemUser(id=system_user_id, name=f"Auto {system_user_id}")
            fake_graph.pages_by_token[gen_tok] = []
            return gen_tok

        async def assign_page_users_batch(
            self, admin_token: str, items: list[dict], *, tasks=None
        ):
            self.batch_calls.append([str(it["fb_page_id"]) for it in items])
            latest_su = str(items[0]["system_user_id"])
            latest_tok = next(
                (t for t, u in fake_graph.users.items() if u.id == latest_su), None
            )
            res: list[MetaBatchAssignItemResult] = []
            for it in items:
                pid = str(it["fb_page_id"])
                res.append(
                    MetaBatchAssignItemResult(
                        fb_page_id=pid,
                        system_user_id=latest_su,
                        success=True,
                    )
                )
                if latest_tok:
                    num = int(pid.split("_")[-1])
                    fake_graph.pages_by_token[latest_tok].append(_make_pages("ap", [num])[0])
            return res, UsageSnapshot(max_pct=15.0, call_count=15.0), None

    fake_bm = FakeAutoProvisionBmClient()
    client, SessionLocal = _make_test_client(fake_graph)
    app.dependency_overrides[get_bm_client] = lambda: fake_bm
    try:
        with client:
            grp = client.post("/api/v1/facebook/groups", json={"name": "Auto Group"}).json()
            with SessionLocal() as db:
                bm = FbBmConnection(
                    name="BM Human Auto Provision",
                    business_id="123450000",
                    business_name="BM Human Auto Provision",
                    admin_fb_user_id="human_admin_0",
                    admin_fb_user_name="BM Human Owner",
                    admin_role="HUMAN_ADMIN",
                    token_hash=hash_secret("EAA_BM_HUMAN_ADMIN_TOK"),
                    encrypted_token=encrypt_secret("EAA_BM_HUMAN_ADMIN_TOK"),
                    masked_token="EAA_..._TOK",
                    granted_scopes_json=_json.dumps(["business_management"]),
                    status="active",
                    is_locked=False,
                )
                db.add(bm)
                db.flush()
                bm_id = bm.id
                for n in range(1, 31):
                    db.add(
                        FbBmPage(
                            bm_id=bm.id,
                            fb_page_id=f"pg_{n}",
                            name=f"Auto Page {n}",
                            ownership_type="owned",
                            followers_count=5000 - n,
                            assigned_users_json="[]",
                        )
                    )
                db.commit()

            # 1. Explicit ADMIN role hitting Meta 7-day rule returns clear Vietnamese guidance to use EMPLOYEE
            r_admin_err = client.post(
                f"/api/v1/facebook/bm/connections/{bm_id}/auto-provision-token?inline=true",
                json={
                    "fb_app_id": "555666777888",
                    "app_secret": "super_secret_meta_app_key_999",
                    "system_user_mode": "create",
                    "new_system_user_name": "Blocked Admin SU",
                    "new_system_user_role": "ADMIN",
                },
            )
            assert r_admin_err.status_code == 400
            assert "EMPLOYEE" in r_admin_err.json()["detail"]

            # 2. Default role (omitted -> EMPLOYEE) succeeds cleanly via HUMAN_ADMIN, creates permanent token & batch-assigns 25 pages!
            r1 = client.post(
                f"/api/v1/facebook/bm/connections/{bm_id}/auto-provision-token?inline=true",
                json={
                    "fb_app_id": "555666777888",
                    "app_secret": "super_secret_meta_app_key_999",
                    "save_app_secret": True,
                    "app_name": "AutoReels BM App",
                    "system_user_mode": "create",
                    "new_system_user_name": "Worker SU 01",
                    "token_name": "Worker Token 01",
                    "group_id": grp["id"],
                    "assign_pages_mode": "unassigned_n",
                    "assign_page_count": 25,
                    "pace_preset": "batch_fast",
                    "auto_sync_tokens": True,
                },
            )
            assert r1.status_code == 201, r1.text
            d1 = r1.json()
            assert fake_bm.created_sus == [("Worker SU 01", "EMPLOYEE")]
            assert d1["system_user_created"] is True
            assert d1["system_user_id"] == "su_emp_1"
            assert d1["token"]["name"] == "Worker Token 01"
            assert d1["token"]["group_id"] == grp["id"]
            assert d1["assigned_pages_queued"] == 25
            assert d1["assign_job"]["status"] == "completed"
            assert d1["assign_job"]["succeeded_items"] == 25
            assert [len(c) for c in fake_bm.batch_calls] == [20, 5]
            assert d1["token"]["page_count"] == 25

            # 3. 2nd run reuses saved App Secret and assigns remaining 5 unassigned pages (assign_page_count=0 -> all)
            fake_bm.batch_calls.clear()
            r2 = client.post(
                f"/api/v1/facebook/bm/connections/{bm_id}/auto-provision-token?inline=true",
                json={
                    "fb_app_id": "555666777888",
                    "system_user_mode": "create",
                    "new_system_user_name": "Worker SU 02",
                    "assign_pages_mode": "unassigned_n",
                    "assign_page_count": 0,
                    "pace_preset": "batch_fast",
                    "auto_sync_tokens": True,
                },
            )
            assert r2.status_code == 201, r2.text
            d2 = r2.json()
            assert d2["assigned_pages_queued"] == 5
            assert d2["assign_job"]["succeeded_items"] == 5
            assert [len(c) for c in fake_bm.batch_calls] == [5]
            assert fake_bm.token_gen_calls[-1]["app_secret"] == "super_secret_meta_app_key_999"
    finally:
        _clear_overrides()
        reset_guard_state()


def test_cross_app_scoped_system_user_id_auto_mapping_on_assign() -> None:
    import json as _json
    from app.core.meta_rate_guard import UsageSnapshot, reset_guard_state
    from app.core.security import encrypt_secret, hash_secret
    from app.modules.facebook.bm_client import MetaBatchAssignItemResult, get_bm_client
    from app.modules.facebook.models import FbBmConnection, FbBmPage, FbBmSystemUser

    reset_guard_state()
    fake = FakeMetaGraphClient()
    tok_name_match = "EAA_APP_B_WORKER_ONE_111"
    tok_page_overlap = "EAA_APP_B_WORKER_TWO_222"
    # App-B-scoped IDs returned by /me on the target System User Tokens
    fake.users[tok_name_match] = MetaSystemUser(id="app_b_su_999", name="Worker Bot 01")
    fake.pages_by_token[tok_name_match] = []
    fake.users[tok_page_overlap] = MetaSystemUser(id="app_b_su_888", name="Renamed Local SU")
    fake.pages_by_token[tok_page_overlap] = _make_pages("ov", [1])

    class StrictAppAScopedBmClient:
        """Simulates Meta Graph API strictly rejecting App-B-scoped IDs with #100!"""

        def __init__(self) -> None:
            self.valid_app_a_su_ids = {"app_a_su_111", "app_a_su_222"}
            self.received_pairs: list[tuple[str, str]] = []

        async def assign_page_users_batch(self, admin_token: str, items: list[dict], *, tasks=None):
            out: list[MetaBatchAssignItemResult] = []
            for it in items:
                pid = str(it["fb_page_id"])
                su_id = str(it["system_user_id"])
                self.received_pairs.append((pid, su_id))
                if su_id not in self.valid_app_a_su_ids:
                    out.append(
                        MetaBatchAssignItemResult(
                            fb_page_id=pid,
                            system_user_id=su_id,
                            success=False,
                            error_code=100,
                            error_message="[Meta #100] (#100) Param user is not a valid app-scoped ID.",
                        )
                    )
                else:
                    out.append(
                        MetaBatchAssignItemResult(
                            fb_page_id=pid,
                            system_user_id=su_id,
                            success=True,
                        )
                    )
            return out, UsageSnapshot(max_pct=10.0, call_count=10.0), None

    fake_bm = StrictAppAScopedBmClient()
    client, SessionLocal = _make_test_client(fake)
    app.dependency_overrides[get_bm_client] = lambda: fake_bm
    try:
        with client:
            t1 = client.post(
                "/api/v1/facebook/tokens",
                json={"name": "Token Worker 01", "access_token": tok_name_match},
            ).json()["token"]
            t2 = client.post(
                "/api/v1/facebook/tokens",
                json={"name": "Token Worker 02", "access_token": tok_page_overlap},
            ).json()["token"]

            with SessionLocal() as db:
                bm = FbBmConnection(
                    name="BM App A Human Admin",
                    business_id="666777888",
                    business_name="BM App A Human Admin",
                    admin_fb_user_id="human_admin_app_a",
                    admin_fb_user_name="Human Admin",
                    admin_role="HUMAN_ADMIN",
                    token_hash=hash_secret("EAA_APP_A_HUMAN_ADMIN"),
                    encrypted_token=encrypt_secret("EAA_APP_A_HUMAN_ADMIN"),
                    masked_token="EAA_...DMIN",
                    granted_scopes_json=_json.dumps(["business_management"]),
                    status="active",
                    is_locked=False,
                )
                db.add(bm)
                db.flush()
                # App-A-scoped System Users synced by BM Admin Token
                db.add(
                    FbBmSystemUser(
                        bm_id=bm.id,
                        fb_system_user_id="app_a_su_111",
                        name="Worker Bot 01",
                        role="EMPLOYEE",
                        assigned_page_ids_json="[]",
                    )
                )
                db.add(
                    FbBmSystemUser(
                        bm_id=bm.id,
                        fb_system_user_id="app_a_su_222",
                        name="Different Meta Name",
                        role="EMPLOYEE",
                        assigned_page_ids_json=_json.dumps(["pg_1"]),
                    )
                )
                for n in (1, 2, 3):
                    db.add(
                        FbBmPage(
                            bm_id=bm.id,
                            fb_page_id=f"pg_{n}",
                            name=f"CrossApp Page {n}",
                            ownership_type="owned",
                            followers_count=100 * n,
                            assigned_users_json=_json.dumps(
                                [{"user_id": "app_a_su_222", "tasks": ["MANAGE"]}] if n == 1 else []
                            ),
                        )
                    )
                db.commit()

            # 1. Preview resolves App-A-scoped IDs automatically (by name for t1, by page overlap for t2)
            prev = client.post(
                "/api/v1/facebook/pages/assign/preview",
                json={"fb_page_ids": ["pg_2"], "token_ids": [t1["id"], t2["id"]]},
            ).json()
            su_by_tid = {p["token_id"]: p["fb_user_id"] for p in prev["pairs"]}
            assert su_by_tid[t1["id"]] == "app_a_su_111"
            assert su_by_tid[t2["id"]] == "app_a_su_222"

            # 2. Execute batch_fast sends App-A-scoped IDs -> 0 Meta #100 errors, 2/2 succeeded!
            res = client.post(
                "/api/v1/facebook/pages/assign?inline=true",
                json={
                    "fb_page_ids": ["pg_2"],
                    "token_ids": [t1["id"], t2["id"]],
                    "pace_preset": "batch_fast",
                    "auto_sync_tokens": False,
                },
            )
            assert res.status_code == 202, res.text
            job = res.json()
            assert job["status"] == "completed"
            assert job["succeeded_items"] == 2
            assert job["failed_items"] == 0
            assert set(fake_bm.received_pairs) == {
                ("pg_2", "app_a_su_111"),
                ("pg_2", "app_a_su_222"),
            }
    finally:
        _clear_overrides()
        reset_guard_state()

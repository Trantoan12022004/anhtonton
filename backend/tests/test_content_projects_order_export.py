from io import BytesIO
from pathlib import Path
import sys
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import get_settings
from app.core.database import Base, get_db
from app.main import create_app


def _setup_client(tmp_path: Path, monkeypatch):
    db_file = tmp_path / "content_features.db"
    media_dir = tmp_path / "media"
    media_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("MEDIA_DIR", str(media_dir))
    get_settings.cache_clear()

    engine = create_engine(
        f"sqlite:///{db_file.as_posix()}", connect_args={"check_same_thread": False}
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    app = create_app()

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    return app, media_dir


def test_content_projects_sequential_order_mixed_bulk_delete_and_excel_bundle_export(
    tmp_path: Path, monkeypatch
):
    app, media_dir = _setup_client(tmp_path, monkeypatch)
    v1 = media_dir / "20261210_111111.mp4"
    v2 = media_dir / "20261210_222222.mp4"
    v3 = media_dir / "20261210_333333.mp4"
    v1.write_bytes(b"fake-video-1")
    v2.write_bytes(b"fake-video-2")
    v3.write_bytes(b"fake-video-3")

    with TestClient(app) as client:
        # 1. Create two projects
        r_p1 = client.post(
            "/api/v1/content/projects",
            json={"name": "US Romance", "description": "Kênh truyện Mỹ", "color": "#10B981"},
        )
        assert r_p1.status_code == 201, r_p1.text
        proj1 = r_p1.json()
        assert proj1["name"] == "US Romance"

        r_p2 = client.post("/api/v1/content/projects", json={"name": "Draft Bin", "color": "#F59E0B"})
        assert r_p2.status_code == 201
        proj2 = r_p2.json()

        # 2. Create 3 ContentItems + 1 waiting ContentSource sequentially
        i1 = client.post(
            "/api/v1/content",
            json={
                "project_id": proj1["id"],
                "title": "Alpha Story",
                "video_path": str(v1),
                "caption": "Câu chuyện cực cuốn\nhttps://cms.example.com/alpha-ch1",
                "first_chapter_url": "https://cms.example.com/alpha-ch1",
                "source_story_url": "https://src.example.com/alpha",
                "source_reels_url": "https://fb.com/reel/1",
                "total_chapters": 12,
                "preset_name": "Preset A",
            },
        ).json()
        i2 = client.post(
            "/api/v1/content",
            json={
                "project_id": proj1["id"],
                "title": "Beta Story",
                "video_path": str(v2),
                "caption": "Tình tiết gay cấn\nhttps://cms.example.com/beta-ch1",
                "first_chapter_url": "https://cms.example.com/beta-ch1",
                "total_chapters": 8,
                "preset_name": "Preset B",
            },
        ).json()
        i3 = client.post(
            "/api/v1/content",
            json={
                "title": "Gamma Unassigned",
                "video_path": str(v3),
                "caption": "Chưa gán dự án",
                "first_chapter_url": "https://cms.example.com/gamma-ch1",
            },
        ).json()
        s1 = client.post(
            "/api/v1/content/sources",
            json={
                "project_id": proj1["id"],
                "title": "Waiting Source 1",
                "caption": "Chờ gắn video\nhttps://cms.example.com/wait-ch1",
                "first_chapter_url": "https://cms.example.com/wait-ch1",
                "origin_mode": "type2_caption_only",
                "status": "waiting_video",
            },
        ).json()

        # Verify default sequential order (order_asc): i1, i2, i3
        r_list = client.get("/api/v1/content", params={"sort_by": "order_asc"})
        assert r_list.status_code == 200
        ids_asc = [it["id"] for it in r_list.json()["items"]]
        assert ids_asc == [i1["id"], i2["id"], i3["id"]]

        # Verify project filtering
        r_proj1 = client.get(
            "/api/v1/content", params={"project_id": str(proj1["id"]), "sort_by": "order_asc"}
        )
        assert [it["id"] for it in r_proj1.json()["items"]] == [i1["id"], i2["id"]]
        r_unassigned = client.get("/api/v1/content", params={"project_id": "unassigned"})
        assert [it["id"] for it in r_unassigned.json()["items"]] == [i3["id"]]

        # Verify manual reorder: swap i2 before i1
        r_reord = client.post(
            "/api/v1/content/reorder",
            json={
                "entries": [
                    {"kind": "item", "id": i2["id"]},
                    {"kind": "item", "id": i1["id"]},
                    {"kind": "source", "id": s1["id"]},
                ]
            },
        )
        assert r_reord.status_code == 200
        assert r_reord.json()["affected_count"] == 3

        r_proj1_after = client.get(
            "/api/v1/content", params={"project_id": str(proj1["id"]), "sort_by": "order_asc"}
        )
        assert [it["id"] for it in r_proj1_after.json()["items"]] == [i2["id"], i1["id"]]

        # 3. Verify Excel export (.xlsx) respects exact order & 14 columns
        r_xlsx = client.post(
            "/api/v1/content/export-excel",
            json={
                "project_id": str(proj1["id"]),
                "sort_by": "order_asc",
                "include_waiting_sources": True,
            },
        )
        assert r_xlsx.status_code == 200
        assert "spreadsheetml" in r_xlsx.headers["content-type"]
        wb = load_workbook(BytesIO(r_xlsx.content))
        ws = wb.active
        assert ws is not None
        headers = [ws.cell(row=1, column=c).value for c in range(1, 15)]
        assert headers[0] == "STT"
        assert headers[1] == "Tên file video"
        assert headers[4] == "Caption (đã bỏ link cũ)"
        assert headers[5] == "Link Chương 1 (CMS)"
        assert headers[6] == "Caption đầy đủ (Caption + Link)"
        # Row 2 = i2 (reordered first), Row 3 = i1, Row 4 = s1 (waiting source)
        assert ws.cell(row=2, column=2).value == "20261210_222222.mp4"
        assert ws.cell(row=2, column=5).value == "Tình tiết gay cấn"
        assert ws.cell(row=2, column=6).value == "https://cms.example.com/beta-ch1"
        assert ws.cell(row=2, column=12).value == "US Romance"
        assert ws.cell(row=3, column=2).value == "20261210_111111.mp4"
        assert ws.cell(row=3, column=5).value == "Câu chuyện cực cuốn"
        assert ws.cell(row=4, column=4).value == "Waiting Source 1"
        assert ws.cell(row=4, column=2).value in ("", None)

        # 4. Verify Folder Bundle Export (Videos + Excel in 1 folder, 001_ prefix 1-to-1)
        bundle_dir = tmp_path / "exported_bundle"
        r_bundle = client.post(
            "/api/v1/content/export-bundle",
            json={
                "project_id": str(proj1["id"]),
                "sort_by": "order_asc",
                "include_waiting_sources": True,
                "target_dir": str(bundle_dir),
                "prefix_sequence": True,
                "excel_filename": "us_romance.xlsx",
            },
        )
        assert r_bundle.status_code == 200, r_bundle.text
        b_res = r_bundle.json()
        assert b_res["exported_videos_count"] == 2
        assert b_res["skipped_no_video_count"] == 1
        assert b_res["total_rows"] == 3
        assert (bundle_dir / "001_20261210_222222.mp4").is_file()
        assert (bundle_dir / "002_20261210_111111.mp4").is_file()
        excel_on_disk = Path(b_res["excel_path"])
        assert excel_on_disk.is_file()

        wb_disk = load_workbook(excel_on_disk)
        ws_disk = wb_disk.active
        assert ws_disk is not None
        assert ws_disk.cell(row=2, column=2).value == "001_20261210_222222.mp4"
        assert ws_disk.cell(row=3, column=2).value == "002_20261210_111111.mp4"

        # 5. Bulk assign project (move i3 into proj2)
        r_assign = client.post(
            "/api/v1/content/bulk-assign-project",
            json={"item_ids": [i3["id"]], "source_ids": [], "project_id": proj2["id"]},
        )
        assert r_assign.status_code == 200
        assert r_assign.json()["affected_count"] == 1

        # 6. Delete proj2 while keeping contents -> i3 becomes unassigned
        r_del_p2 = client.delete(f"/api/v1/content/projects/{proj2['id']}?delete_contents=false")
        assert r_del_p2.status_code == 200
        i3_after = client.get(f"/api/v1/content/{i3['id']}").json()
        assert i3_after["project_id"] is None

        # 7. Mixed bulk delete (i3 item + s1 waiting source) with physical file delete
        r_mix = client.post(
            "/api/v1/content/bulk-delete-mixed",
            json={
                "item_ids": [i3["id"]],
                "source_ids": [s1["id"]],
                "delete_video_files": True,
            },
        )
        assert r_mix.status_code == 200
        assert r_mix.json()["affected_count"] == 2
        assert r_mix.json()["deleted_files_count"] == 1
        assert not v3.exists()
        assert v1.exists()
        assert v2.exists()

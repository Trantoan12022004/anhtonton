import json
from pathlib import Path
import sqlite3
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db
from app.main import app
from app.modules.studio.lut_utils import convert_capcut_png_lut_to_cube, is_valid_capcut_lut_png


def _build_identity_or_warm_lut_png(dest: Path, warm_shift: int = 20) -> Path:
    """Create a valid 512x512 (8x8 tiles of 64x64) CapCut-compatible LUT PNG."""
    im = Image.new("RGB", (512, 512))
    px = im.load()
    for b in range(64):
        qy, qx = divmod(b, 8)
        for g in range(64):
            for r in range(64):
                ro = min(255, int(r * 255 / 63) + warm_shift)
                go = int(g * 255 / 63)
                bo = max(0, int(b * 255 / 63) - warm_shift // 2)
                px[qx * 64 + r, qy * 64 + g] = (ro, go, bo)
    dest.parent.mkdir(parents=True, exist_ok=True)
    im.save(dest, format="PNG")
    return dest


def _build_test_client(tmp_path: Path) -> TestClient:
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)

    def _override_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_db
    return TestClient(app)


def test_capcut_png_lut_validation_and_cube_conversion(tmp_path: Path) -> None:
    lut_png = _build_identity_or_warm_lut_png(tmp_path / "filter.png", warm_shift=18)
    ok, dim = is_valid_capcut_lut_png(lut_png)
    assert ok is True
    assert dim == 64

    # A flat white 512x512 mask must be rejected
    bad_mask = tmp_path / "mask.png"
    Image.new("RGB", (512, 512), (240, 240, 240)).save(bad_mask)
    ok_bad, _ = is_valid_capcut_lut_png(bad_mask)
    assert ok_bad is False

    cube_out = tmp_path / "out.cube"
    size = convert_capcut_png_lut_to_cube(lut_png, cube_out, title="Warm Test", lut_size=17)
    assert size == 17
    lines = [l for l in cube_out.read_text(encoding="utf-8").splitlines() if l.strip()]
    assert any("LUT_3D_SIZE 17" in l for l in lines)
    # 4 header lines + 17^3 color rows
    assert len(lines) == 4 + 17 ** 3


def test_capcut_cache_scan_vip_and_free_custom_import_and_preview_frame(
    tmp_path: Path, monkeypatch
) -> None:
    # Isolate studio media storage inside tmp_path
    from app.core import config as cfg_mod

    monkeypatch.setattr(cfg_mod.get_settings(), "media_dir", str(tmp_path / "media"))

    # Build a realistic fake CapCut PC Cache containing 1 VIP cached filter + 1 Free cached filter + 1 uncached filter
    capcut_cache = tmp_path / "CapCutCache"
    eff_root = capcut_cache / "effect"
    _build_identity_or_warm_lut_png(
        eff_root / "7637064956524956945" / "abc123" / "AmazingFeature" / "image" / "filter.png",
        warm_shift=25,
    )
    _build_identity_or_warm_lut_png(
        eff_root / "7665561196531141909" / "def456" / "AmazingFeature_HLightFilter" / "image" / "filter_bg.png",
        warm_shift=10,
    )
    # Also add a non-LUT face mask dir that should be ignored
    mask_dir = eff_root / "9999999999" / "zzz" / "AmazingFeature" / "image"
    mask_dir.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (512, 512), (200, 150, 150)).save(mask_dir / "faceMask.png")

    rp_dir = capcut_cache / "ressdk_db" / "12345"
    rp_dir.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(rp_dir / "rp.db")
    con.execute("CREATE TABLE http_cache (id INTEGER PRIMARY KEY, url TEXT, response_body TEXT)")
    payload = {
        "data": {
            "effect_item_list": [
                {
                    "common_attr": {
                        "effect_id": "7637064956524956945",
                        "title": "Neon Tide",
                        "business_info": {"json_str": json.dumps({"is_vip": True})},
                        "cover_url": {"small": ""},
                    }
                },
                {
                    "common_attr": {
                        "effect_id": "7665561196531141909",
                        "title": "Cool Skin",
                        "business_info": {"json_str": json.dumps({"is_vip": False})},
                        "cover_url": {"small": ""},
                    }
                },
                {
                    "common_attr": {
                        "effect_id": "7777777777777777777",
                        "title": "Uncached VIP Filter",
                        "business_info": {"json_str": json.dumps({"is_vip": True})},
                        "cover_url": {"small": ""},
                    }
                },
            ]
        }
    }
    con.execute(
        "INSERT INTO http_cache (url, response_body) VALUES (?, ?)",
        ("/artist/v1/effect/get_resources_by_category_id_ABC_filter_capcutpc_msstore", json.dumps(payload)),
    )
    con.commit()
    con.close()

    client = _build_test_client(tmp_path)
    try:
        with client:
            # 1. Initial GET seeds built-in filters
            r_init = client.get("/api/v1/studio/filters")
            assert r_init.status_code == 200
            assert len(r_init.json()) >= 6

            # 2. Scan CapCut cache -> imports BOTH VIP ("Neon Tide") and Free ("Cool Skin") cached LUTs, ignores uncached & masks
            r_scan = client.post(
                "/api/v1/studio/filters/scan-capcut",
                params={"capcut_cache_dir": str(capcut_cache)},
            )
            assert r_scan.status_code == 200
            scan_data = r_scan.json()
            assert scan_data["matched_capcut_filters"] == 2
            assert scan_data["imported_new"] == 2

            by_name = {f["name"]: f for f in scan_data["filters"]}
            assert "Neon Tide" in by_name
            assert by_name["Neon Tide"]["is_vip_tag"] is True
            assert by_name["Neon Tide"]["source_type"] == "capcut_cache"
            assert Path(by_name["Neon Tide"]["lut_cube_path"]).is_file()
            assert "Cool Skin" in by_name
            assert "Uncached VIP Filter" not in by_name

            neon_id = by_name["Neon Tide"]["id"]

            # 3. Cover endpoint serves image bytes
            r_cov = client.get(f"/api/v1/studio/filters/{neon_id}/cover")
            assert r_cov.status_code == 200
            assert len(r_cov.content) > 500

            # 4. Preview frame with FFmpeg lut3d at 100% and 50% intensity
            r_prev_full = client.get(
                "/api/v1/studio/filters/preview-frame",
                params={"filter_id": neon_id, "intensity": 100},
            )
            assert r_prev_full.status_code == 200
            assert r_prev_full.headers["content-type"] == "image/jpeg"
            assert len(r_prev_full.content) > 1000

            r_prev_half = client.get(
                "/api/v1/studio/filters/preview-frame",
                params={"filter_id": neon_id, "intensity": 50},
            )
            assert r_prev_half.status_code == 200
            assert len(r_prev_half.content) > 1000

            # 5. Custom LUT .png import + delete
            custom_png = _build_identity_or_warm_lut_png(tmp_path / "my_custom_lut.png", warm_shift=30)
            r_imp = client.post(
                "/api/v1/studio/filters/import",
                data={"name": "My Gold LUT", "category": "Custom"},
                files={"lut_file": ("my_custom_lut.png", custom_png.read_bytes(), "image/png")},
            )
            assert r_imp.status_code == 201
            imp_id = r_imp.json()["id"]
            assert r_imp.json()["source_type"] == "custom"

            r_del = client.delete(f"/api/v1/studio/filters/{imp_id}")
            assert r_del.status_code == 204
    finally:
        app.dependency_overrides.clear()

import io
from pathlib import Path
import subprocess
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core import config as cfg_mod
from app.core.database import Base, get_db
from app.main import app
from app.modules.studio.render_engine import RenderPresetSpec, render_video_with_preset
from app.modules.studio.schemas import CanvasOverlayItem, SubtitleConfigSchema
from app.modules.studio.subtitle_engine import WordTiming, generate_ass_subtitles_for_video


def _build_test_client() -> TestClient:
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


def _create_sample_vertical_mp4(dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        cfg_mod.get_settings().ffmpeg_path,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        "testsrc2=size=360x640:rate=24:duration=2",
        "-f",
        "lavfi",
        "-i",
        "sine=frequency=440:duration=2",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        str(dest),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    assert res.returncode == 0, res.stderr
    return dest


def test_ass_subtitle_generation_with_word_highlight_and_speed(tmp_path: Path) -> None:
    words = [
        WordTiming("Hello", 0.0, 0.4),
        WordTiming("world", 0.4, 0.9),
        WordTiming("from", 0.9, 1.2),
        WordTiming("studio", 1.2, 1.8),
    ]
    ass_out = tmp_path / "sub.ass"
    count = generate_ass_subtitles_for_video(
        tmp_path / "unused.mp4",
        ass_out,
        config=SubtitleConfigSchema(pos_y_percent=78, highlight_active_word=True, max_words_per_line=4),
        precomputed_words=words,
    )
    assert count == 1
    text = ass_out.read_text(encoding="utf-8-sig")
    assert "[Events]" in text
    assert r"\pos(540,1498)" in text
    assert "Hello" in text and "studio" in text


def test_presets_icons_crud_and_full_ffmpeg_render_pipeline(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(cfg_mod.get_settings(), "media_dir", str(tmp_path / "media"))
    sample_mp4 = _create_sample_vertical_mp4(tmp_path / "media" / "reels_download" / "sample.mp4")

    # Build a small icon image with a solid white background + red circle
    ico_im = Image.new("RGB", (128, 128), (255, 255, 255))
    draw = ImageDraw.Draw(ico_im)
    draw.ellipse((24, 24, 104, 104), fill=(220, 30, 50))
    ico_buf = io.BytesIO()
    ico_im.save(ico_buf, format="PNG")

    client = _build_test_client()
    try:
        with client:
            # 1. Fetch filters (seeds builtins)
            filters = client.get("/api/v1/studio/filters").json()
            assert len(filters) >= 6
            first_filter_id = filters[0]["id"]

            # 2. Upload an icon (without rembg model download so unit test runs fast offline)
            r_ico = client.post(
                "/api/v1/studio/icons",
                data={"name": "Red Badge", "remove_bg": "false"},
                files={"file": ("badge.png", ico_buf.getvalue(), "image/png")},
            )
            assert r_ico.status_code == 201
            ico_data = r_ico.json()
            icon_id = ico_data["id"]

            r_ico_img = client.get(f"/api/v1/studio/icons/{icon_id}/image")
            assert r_ico_img.status_code == 200
            assert r_ico_img.headers["content-type"] == "image/png"

            # 3. Create Preset with Filter + Zoom + Offset Y + Speed + HD Fast + Text + Icon
            preset_payload = {
                "name": "Reels Viral HD",
                "filter_id": first_filter_id,
                "filter_intensity": 80,
                "zoom_percent": 112,
                "offset_y_percent": 6,
                "background_mode": "blur",
                "speed": 1.15,
                "enhance_mode": "hd_fast",
                "enhance_strength": 60,
                "subtitle_enabled": False,
                "subtitle_model": "base.en",
                "overlays": [
                    {
                        "id": "txt_1",
                        "kind": "text",
                        "x_percent": 50,
                        "y_percent": 15,
                        "text": "PART 1 - MUST WATCH",
                        "font_size": 42,
                        "text_color": "#FFFFFF",
                        "bg_color": "#E11D48",
                        "bg_opacity": 0.85,
                    },
                    {
                        "id": "ico_1",
                        "kind": "icon",
                        "x_percent": 82,
                        "y_percent": 16,
                        "icon_id": icon_id,
                        "width_percent": 20,
                    },
                ],
            }
            r_create = client.post("/api/v1/studio/presets", json=preset_payload)
            assert r_create.status_code == 201
            preset = r_create.json()
            preset_id = preset["id"]
            assert preset["filter_id"] == first_filter_id
            assert len(preset["overlays"]) == 2

            # 4. Duplicate & update preset
            r_dup = client.post(f"/api/v1/studio/presets/{preset_id}/duplicate")
            assert r_dup.status_code == 201
            dup_id = r_dup.json()["id"]
            assert "(Copy)" in r_dup.json()["name"]

            r_upd = client.patch(f"/api/v1/studio/presets/{dup_id}", json={"speed": 1.25})
            assert r_upd.status_code == 200
            assert r_upd.json()["speed"] == 1.25

            # 5. Real FFmpeg test-render via API!
            r_ren = client.post(
                f"/api/v1/studio/presets/{preset_id}/test-render",
                json={"video_path": str(sample_mp4)},
            )
            assert r_ren.status_code == 200, r_ren.text
            ren = r_ren.json()
            out_file = Path(ren["output_path"])
            assert out_file.is_file()
            assert out_file.stat().st_size > 2000
            # hd_fast on 360x640 vertical video upscales cleanly to 1080w
            assert ren["width"] == 1080
            assert ren["stream_url"].startswith("/api/v1/media/videos/stream")

            # 6. Direct render_video_with_preset with precomputed ASS subtitles + fixed_width text + stretched icon + progress callback
            progress_ticks: list[float] = []
            sub_out = tmp_path / "with_subs.mp4"
            sub_res = render_video_with_preset(
                ffmpeg_path=cfg_mod.get_settings().ffmpeg_path,
                ffprobe_path=cfg_mod.get_settings().ffprobe_path,
                input_video=sample_mp4,
                output_video=sub_out,
                spec=RenderPresetSpec(
                    subtitle_enabled=True,
                    subtitle_config=SubtitleConfigSchema(pos_y_percent=75),
                    overlays=[
                        CanvasOverlayItem(
                            id="t1",
                            kind="text",
                            text="Hello resized box",
                            x_percent=50,
                            y_percent=20,
                            max_width_percent=75,
                            fixed_width=True,
                        ),
                        CanvasOverlayItem(
                            id="i1",
                            kind="icon",
                            icon_id=icon_id,
                            x_percent=75,
                            y_percent=30,
                            width_percent=30,
                            height_percent=12,
                        ),
                    ],
                    icon_paths_by_id={icon_id: Path(ico_data["file_path"])},
                    use_nvenc=False,
                ),
                precomputed_words=[
                    WordTiming("Testing", 0.1, 0.7),
                    WordTiming("subtitles", 0.7, 1.4),
                ],
                on_progress=lambda pct, _msg: progress_ticks.append(pct),
            )
            assert sub_res.output_path.is_file()
            assert sub_res.subtitle_segments_count == 1
            assert progress_ticks and progress_ticks[-1] == 100.0

            # 6b. Async test-render-jobs API reports 100% progress + result & persists per-preset preview
            r_job = client.post(
                f"/api/v1/studio/presets/{preset_id}/test-render-jobs?inline=true",
                json={"video_path": str(sample_mp4)},
            )
            assert r_job.status_code == 202, r_job.text
            job_data = r_job.json()
            assert job_data["status"] == "done"
            assert job_data["progress_percent"] == 100.0
            assert job_data["result"] is not None
            r_poll = client.get(f"/api/v1/studio/test-render-jobs/{job_data['job_id']}")
            assert r_poll.status_code == 200
            assert r_poll.json()["progress_percent"] == 100.0

            # Verify preset now persists its own dedicated preview video (while duplicated preset has none)
            r_p_get = client.get(f"/api/v1/studio/presets/{preset_id}")
            assert r_p_get.status_code == 200
            p_after = r_p_get.json()
            assert p_after["preview_video_path"] is not None
            assert Path(p_after["preview_video_path"]).is_file()
            assert p_after["preview_stream_url"] is not None
            assert p_after["preview_thumbnail_url"] is not None

            r_dup_get = client.get(f"/api/v1/studio/presets/{dup_id}")
            assert r_dup_get.status_code == 200
            assert r_dup_get.json()["preview_video_path"] is None

            # 6c. Upload a 2-second Video Outro, attach to preset, and verify concatenated duration (~4s)
            outro_mp4 = _create_sample_vertical_mp4(tmp_path / "outro_src.mp4")
            r_outro = client.post(
                "/api/v1/studio/outros",
                data={"name": "CTA Outro"},
                files={"file": ("cta_outro.mp4", outro_mp4.read_bytes(), "video/mp4")},
            )
            assert r_outro.status_code == 201, r_outro.text
            outro_id = r_outro.json()["id"]
            assert r_outro.json()["duration_seconds"] is not None

            r_attach = client.patch(
                f"/api/v1/studio/presets/{preset_id}",
                json={"outro_id": outro_id, "speed": 1.0},
            )
            assert r_attach.status_code == 200
            assert r_attach.json()["outro_id"] == outro_id
            assert r_attach.json()["outro_name"] == "CTA Outro"

            r_outro_job = client.post(
                f"/api/v1/studio/presets/{preset_id}/test-render-jobs?inline=true",
                json={"video_path": str(sample_mp4)},
            )
            assert r_outro_job.status_code == 202, r_outro_job.text
            outro_res = r_outro_job.json()["result"]
            assert outro_res is not None
            # 2s main + 2s outro -> ~4.0s total duration
            assert (outro_res["duration_seconds"] or 0) >= 3.5

            assert client.delete(f"/api/v1/studio/outros/{outro_id}").status_code == 204

            # 7. Cleanup delete
            assert client.delete(f"/api/v1/studio/presets/{dup_id}").status_code == 204
            assert client.delete(f"/api/v1/studio/icons/{icon_id}").status_code == 204
    finally:
        app.dependency_overrides.clear()


def test_three_tier_split_banner_italic_cta_and_2d_video_transform(
    tmp_path: Path, monkeypatch
) -> None:
    """Verify CapCut-style 3-tier layout:
    - Shrunk/offset main video (zoom < 100%, offset_x + offset_y)
    - Full-width 100% Top Banner (dynamic video_frame + cover crop)
    - Full-width 100% Bottom Banner (story_cover with cover crop)
    - Bold-Italic thick-outline CTA Text with transparent background + drop shadow
    - Live /api/v1/studio/video-frame preview endpoint
    """
    monkeypatch.setattr(cfg_mod.get_settings(), "media_dir", str(tmp_path / "media"))
    sample_mp4 = _create_sample_vertical_mp4(tmp_path / "media" / "reels_download" / "split_src.mp4")

    cover_path = tmp_path / "story_cover.png"
    cov_im = Image.new("RGB", (600, 400), (40, 80, 140))
    ImageDraw.Draw(cov_im).rectangle((80, 60, 520, 340), fill=(210, 150, 90))
    cov_im.save(cover_path, format="PNG")

    client = _build_test_client()
    try:
        with client:
            # 1. Video frame preview endpoint returns real JPEG at requested timestamp %
            r_vf = client.get(
                "/api/v1/studio/video-frame",
                params={"video_path": str(sample_mp4), "time_percent": 50.0},
            )
            assert r_vf.status_code == 200
            assert r_vf.headers["content-type"] == "image/jpeg"
            assert len(r_vf.content) > 500

            # 2. Save 3-tier Preset with full-width 100% banners, cover crop, italic/stroke CTA, and 2D video drag
            payload = {
                "name": "3-Tier Story Reel",
                "zoom_percent": 82.0,
                "offset_x_percent": 4.0,
                "offset_y_percent": -5.0,
                "background_mode": "black",
                "overlays": [
                    {
                        "id": "banner_top",
                        "kind": "icon",
                        "x_percent": 50,
                        "y_percent": 6.5,
                        "width_percent": 100,
                        "height_percent": 13,
                        "z_index": 1,
                        "image_source": "video_frame",
                        "frame_time_percent": 10,
                        "fit_mode": "cover",
                        "crop_x_percent": 50,
                        "crop_y_percent": 30,
                    },
                    {
                        "id": "banner_bottom",
                        "kind": "icon",
                        "x_percent": 50,
                        "y_percent": 87.5,
                        "width_percent": 100,
                        "height_percent": 25,
                        "z_index": 2,
                        "image_source": "story_cover",
                        "frame_time_percent": 85,
                        "fit_mode": "cover",
                        "crop_x_percent": 50,
                        "crop_y_percent": 40,
                    },
                    {
                        "id": "cta_txt",
                        "kind": "text",
                        "x_percent": 50,
                        "y_percent": 81,
                        "z_index": 5,
                        "text": "Click the\nPINNED LINK\nto read the full story",
                        "font_name": "Arial Black",
                        "font_size": 56,
                        "bold": True,
                        "italic": True,
                        "uppercase": False,
                        "shadow_enabled": True,
                        "line_height": 1.1,
                        "text_color": "#FFFFFF",
                        "bg_color": "#000000",
                        "bg_opacity": 0.0,
                        "stroke_color": "#000000",
                        "stroke_width": 14,
                        "max_width_percent": 94,
                    },
                ],
            }
            r_create = client.post("/api/v1/studio/presets", json=payload)
            assert r_create.status_code == 201, r_create.text
            p = r_create.json()
            assert p["zoom_percent"] == 82.0
            assert p["offset_x_percent"] == 4.0
            assert p["offset_y_percent"] == -5.0
            assert p["overlays"][0]["width_percent"] == 100.0
            assert p["overlays"][0]["image_source"] == "video_frame"
            assert p["overlays"][0]["fit_mode"] == "cover"
            assert p["overlays"][2]["italic"] is True
            assert p["overlays"][2]["stroke_width"] == 14

            # 3. Real FFmpeg render with story_cover_path provided (simulating Option 2 Auto Pipeline)
            out_mp4 = tmp_path / "three_tier_out.mp4"
            res = render_video_with_preset(
                ffmpeg_path=cfg_mod.get_settings().ffmpeg_path,
                ffprobe_path=cfg_mod.get_settings().ffprobe_path,
                input_video=sample_mp4,
                output_video=out_mp4,
                spec=RenderPresetSpec(
                    zoom_percent=82.0,
                    offset_x_percent=4.0,
                    offset_y_percent=-5.0,
                    background_mode="black",
                    overlays=[CanvasOverlayItem(**o) for o in payload["overlays"]],
                    story_cover_path=cover_path,
                    use_nvenc=False,
                ),
            )
            assert res.output_path.is_file()
            assert res.output_path.stat().st_size > 2000
    finally:
        app.dependency_overrides.clear()


def test_bundled_studio_defaults_seed_filters_icons_outros_presets_once(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(cfg_mod.get_settings(), "media_dir", str(tmp_path / "media"))
    client = _build_test_client()
    try:
        with client:
            presets = client.get("/api/v1/studio/presets").json()
            filters = client.get("/api/v1/studio/filters").json()
            icons = client.get("/api/v1/studio/icons").json()
            outros = client.get("/api/v1/studio/outros").json()

            # 6 parametric builtins + 51 bundled filters = 57 filters total
            assert len(filters) >= 57
            flt_by_name = {f["name"]: f for f in filters}
            for expected_name in (
                "Neon Tide",
                "Cool Skin",
                "Calm",
                "Sunless Sky",
                "Cloud Glow",
                "Moody Blue City",
                "Kodak 2383 Cinema",
                "Fuji Pro Neg Hi",
                "Cold Porcelain",
                "Korean Glass Skin",
            ):
                assert expected_name in flt_by_name
                assert Path(flt_by_name[expected_name]["lut_cube_path"]).is_file()
                assert flt_by_name[expected_name]["cover_url"] is not None

            # 3 icons and 1 outro copied into studio media directory
            assert len(icons) == 3
            for ico in icons:
                assert Path(ico["file_path"]).is_file()
            icon_ids = {ico["id"] for ico in icons}

            assert len(outros) == 1
            assert outros[0]["name"] == "video_ghep_san"
            assert Path(outros[0]["file_path"]).is_file()
            outro_id = outros[0]["id"]

            # 6 presets with remapped filter_id, outro_id, and overlay icon_id
            expected_presets = {
                "Preset 2",
                "Preset 3",
                "Preset 2 (Copy)",
                "Warm Film",
                "Fuji Pro Neg Hi",
                "Fuji Pro Neg Hi (Copy)",
            }
            assert len(presets) == len(expected_presets)
            preset_by_name = {p["name"]: p for p in presets}
            assert set(preset_by_name.keys()) == expected_presets

            p2 = preset_by_name["Preset 2"]
            assert p2["filter_id"] == flt_by_name["Neon Tide"]["id"]
            assert p2["outro_id"] == outro_id
            p2_icon_overlays = [ov for ov in p2["overlays"] if ov["kind"] == "icon"]
            assert p2_icon_overlays and p2_icon_overlays[0]["icon_id"] in icon_ids

            p3 = preset_by_name["Preset 3"]
            assert p3["filter_id"] == flt_by_name["Neon Tide"]["id"]
            assert p3["outro_id"] == outro_id

            p2_copy = preset_by_name["Preset 2 (Copy)"]
            assert p2_copy["filter_id"] == flt_by_name["Noir B&W"]["id"]
            assert p2_copy["outro_id"] == outro_id

            p_warm = preset_by_name["Warm Film"]
            assert p_warm["filter_id"] == flt_by_name["Warm Film"]["id"]
            assert p_warm["outro_id"] == outro_id

            p_fuji = preset_by_name["Fuji Pro Neg Hi"]
            assert p_fuji["filter_id"] == flt_by_name["Fuji Pro Neg Hi"]["id"]
            assert p_fuji["outro_id"] == outro_id

            # Idempotency check: deleting a bundled preset must NOT re-seed it on next API call
            del_res = client.delete(f"/api/v1/studio/presets/{p2_copy['id']}")
            assert del_res.status_code == 204
            after_del = client.get("/api/v1/studio/presets").json()
            assert {p["name"] for p in after_del} == expected_presets - {"Preset 2 (Copy)"}
    finally:
        app.dependency_overrides.clear()


def test_preset_export_config_fps_cq_strip_metadata_color_motion_audio_and_timed_overlay(
    tmp_path: Path, monkeypatch
) -> None:
    """Verify full end-to-end persistence and real FFmpeg render of new Studio export & editing options."""
    import json as _json

    monkeypatch.setattr(cfg_mod.get_settings(), "media_dir", str(tmp_path / "media"))
    ff = cfg_mod.get_settings().ffmpeg_path
    fp = cfg_mod.get_settings().ffprobe_path

    # Create a 2s 24fps vertical video with explicit legacy metadata tags
    src_mp4 = tmp_path / "media" / "reels_download" / "meta_src.mp4"
    src_mp4.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            ff,
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=360x640:rate=24:duration=2",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=2",
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            "-metadata",
            "title=OLD_SOURCE_TITLE",
            "-metadata",
            "artist=OLD_CAMERA_TAG",
            str(src_mp4),
        ],
        check=True,
        capture_output=True,
    )

    client = _build_test_client()
    try:
        with client:
            export_cfg = {
                "target_fps": "30",
                "output_resolution": "720x1280",
                "quality_cq_crf": 23,
                "strip_metadata": True,
                "horizontal_flip": True,
                "brightness": 0.04,
                "contrast": 1.06,
                "saturation": 1.1,
                "vignette_strength": 35.0,
                "motion_zoom_mode": "zoom_in",
                "motion_zoom_percent": 6.0,
                "trim_start_seconds": 0.2,
                "trim_end_seconds": 0.2,
                "fade_in_seconds": 0.2,
                "fade_out_seconds": 0.2,
                "audio_volume_percent": 110,
                "audio_normalize_loudness": True,
                "audio_voice_clarity": True,
            }
            r_create = client.post(
                "/api/v1/studio/presets",
                json={
                    "name": "Reels Pro Clean 30fps",
                    "zoom_percent": 100.0,
                    "speed": 1.0,
                    "overlays": [
                        {
                            "id": "hook_top",
                            "kind": "text",
                            "text": "WAIT FOR IT",
                            "x_percent": 50,
                            "y_percent": 18,
                            "start_seconds": 0.0,
                            "end_seconds": 1.0,
                        }
                    ],
                    "export_config": export_cfg,
                },
            )
            assert r_create.status_code == 201, r_create.text
            created = r_create.json()
            preset_id = created["id"]
            assert created["export_config"]["target_fps"] == "30"
            assert created["export_config"]["output_resolution"] == "720x1280"
            assert created["export_config"]["quality_cq_crf"] == 23
            assert created["export_config"]["strip_metadata"] is True
            assert created["export_config"]["horizontal_flip"] is True
            assert created["overlays"][0]["start_seconds"] == 0.0
            assert created["overlays"][0]["end_seconds"] == 1.0

            # Duplicate must preserve export_config & timed overlays
            r_dup = client.post(f"/api/v1/studio/presets/{preset_id}/duplicate")
            assert r_dup.status_code == 201
            dup = r_dup.json()
            assert dup["export_config"]["target_fps"] == "30"
            assert dup["export_config"]["audio_normalize_loudness"] is True

            # Real FFmpeg render via inline test-render-jobs
            r_job = client.post(
                f"/api/v1/studio/presets/{preset_id}/test-render-jobs?inline=true",
                json={"video_path": str(src_mp4)},
            )
            assert r_job.status_code == 202, r_job.text
            job_data = r_job.json()
            assert job_data["status"] == "done", job_data
            res = job_data["result"]
            assert res is not None
            out_path = Path(res["output_path"])
            assert out_path.is_file()
            assert res["width"] == 720
            assert res["height"] == 1280
            # 2.0s trimmed by 0.2s start + 0.2s end -> ~1.6s
            assert 1.2 <= (res["duration_seconds"] or 0.0) <= 1.85

            # Inspect rendered MP4 with ffprobe: FPS == 30 and old metadata stripped!
            probe = subprocess.run(
                [fp, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(out_path)],
                check=True,
                capture_output=True,
                text=True,
            )
            pdata = _json.loads(probe.stdout)
            tags = (pdata.get("format") or {}).get("tags") or {}
            tags_str = _json.dumps(tags)
            assert "OLD_SOURCE_TITLE" not in tags_str
            assert "OLD_CAMERA_TAG" not in tags_str
            v_stream = next(s for s in pdata["streams"] if s.get("codec_type") == "video")
            fps_parts = str(v_stream.get("avg_frame_rate") or "0/1").split("/")
            fps_val = float(fps_parts[0]) / max(1.0, float(fps_parts[1]))
            assert 29.0 <= fps_val <= 31.0
    finally:
        app.dependency_overrides.clear()

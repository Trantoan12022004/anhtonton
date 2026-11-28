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

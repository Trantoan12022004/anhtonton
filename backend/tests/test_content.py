from pathlib import Path
import subprocess
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import get_settings
from app.core.database import Base, get_db
from app.main import create_app


def _make_sample_video(output_path: Path) -> None:
    cfg = get_settings()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        cfg.ffmpeg_path,
        "-y",
        "-f",
        "lavfi",
        "-i",
        "color=c=0x1e3a8a:s=360x640:d=1.0",
        "-f",
        "lavfi",
        "-i",
        "anullsrc=r=44100:cl=stereo",
        "-t",
        "1.0",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        str(output_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    assert res.returncode == 0, f"FFmpeg sample generation failed: {res.stderr}"


def test_content_warehouse_crud_filtering_media_streaming_and_safe_file_delete(
    tmp_path, monkeypatch
):
    db_file = tmp_path / "content_test.db"
    media_dir = tmp_path / "media"
    external_dir = tmp_path / "external_exports"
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

    vid1 = media_dir / "studio" / "outputs" / "batch_01" / "clip_a__warm.mp4"
    vid2 = external_dir / "clip_b__cool.mp4"
    _make_sample_video(vid1)
    _make_sample_video(vid2)

    with TestClient(app) as client:
        # 1. Create Option 1 item (empty caption & first_chapter_url)
        r1 = client.post(
            "/api/v1/content",
            json={
                "video_path": str(vid1),
                "preset_id": 1,
                "preset_name": "Warm Film",
                "batch_id": "batch-20261128-01",
                "origin_mode": "option1_batch",
            },
        )
        assert r1.status_code == 201, r1.text
        item1 = r1.json()
        assert item1["title"] == "clip_a__warm"
        assert item1["caption"] == ""
        assert item1["first_chapter_url"] == ""
        assert item1["video_exists"] is True
        assert item1["video_width"] == 360
        assert item1["video_height"] == 640
        assert item1["thumbnail_url"] is not None
        assert item1["stream_url"] is not None

        # 2. Create Option 2 item from an external folder (with caption + ch1 link)
        r2 = client.post(
            "/api/v1/content",
            json={
                "title": "The Hidden Heir",
                "video_path": str(vid2),
                "caption": "She walked away from the altar...\nhttps://story.example.com/hidden-heir/chapter-1",
                "first_chapter_url": "https://story.example.com/hidden-heir/chapter-1",
                "source_reels_url": "https://www.facebook.com/reel/1234567890",
                "source_story_url": "https://raw.example.com/story/99",
                "total_chapters": 42,
                "preset_id": 2,
                "preset_name": "Cool Cinema",
                "batch_id": "auto-20261128-02",
                "origin_mode": "option2_auto",
            },
        )
        assert r2.status_code == 201, r2.text
        item2 = r2.json()
        assert item2["total_chapters"] == 42
        assert item2["video_exists"] is True

        # Verify media thumbnail & Range stream work even for external folder via ContentItem authorization
        thumb_resp = client.get(item2["thumbnail_url"])
        assert thumb_resp.status_code == 200
        assert thumb_resp.headers["content-type"].startswith("image/")

        stream_resp = client.get(item2["stream_url"], headers={"Range": "bytes=0-1023"})
        assert stream_resp.status_code == 206
        assert len(stream_resp.content) == 1024

        # 3. List & filter
        list_all = client.get("/api/v1/content").json()
        assert list_all["summary"]["total"] == 2
        assert list_all["summary"]["ready_count"] == 2
        assert list_all["summary"]["option1_count"] == 1
        assert list_all["summary"]["option2_count"] == 1
        assert set(list_all["presets"]) == {"Warm Film", "Cool Cinema"}

        filtered = client.get("/api/v1/content?origin_mode=option2_auto&search=Hidden").json()
        assert len(filtered["items"]) == 1
        assert filtered["items"][0]["id"] == item2["id"]

        # 4. Patch caption, link, status
        patched = client.patch(
            f"/api/v1/content/{item1['id']}",
            json={
                "caption": "Updated caption",
                "first_chapter_url": "https://story.example.com/manual/ch-1",
                "status": "used",
            },
        )
        assert patched.status_code == 200
        assert patched.json()["status"] == "used"
        assert patched.json()["caption"] == "Updated caption"

        # 5. Bulk status update
        bulk_st = client.post(
            "/api/v1/content/bulk-status",
            json={"ids": [item1["id"], item2["id"]], "status": "archived"},
        )
        assert bulk_st.status_code == 200
        assert bulk_st.json()["affected_count"] == 2

        # 6. Safety guard: if two content items share the same video_path, deleting one with delete_video_file=true keeps the file
        r3 = client.post(
            "/api/v1/content",
            json={"title": "Shared Ref", "video_path": str(vid1), "origin_mode": "manual"},
        )
        item3 = r3.json()
        del_shared = client.delete(f"/api/v1/content/{item3['id']}?delete_video_file=true")
        assert del_shared.status_code == 200
        assert del_shared.json()["deleted_files_count"] == 0
        assert vid1.exists()

        # 7. Deleting the last reference with delete_video_file=true removes the file
        del_last = client.delete(f"/api/v1/content/{item1['id']}?delete_video_file=true")
        assert del_last.status_code == 200
        assert del_last.json()["deleted_files_count"] == 1
        assert not vid1.exists()

        # 8. Bulk delete keeping physical file
        bulk_del = client.post(
            "/api/v1/content/bulk-delete",
            json={"ids": [item2["id"]], "delete_video_files": False},
        )
        assert bulk_del.status_code == 200
        assert bulk_del.json()["affected_count"] == 1
        assert bulk_del.json()["deleted_files_count"] == 0
        assert vid2.exists()

    engine.dispose()
    get_settings.cache_clear()


def test_content_source_with_sample_video_and_multi_video_attach(tmp_path, monkeypatch):
    db_file = tmp_path / "content_sources_test.db"
    media_dir = tmp_path / "media"
    external_dir = tmp_path / "external_videos"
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

    sample_vid = external_dir / "sample_source_reel.mp4"
    att1 = external_dir / "edit_variant_1.mp4"
    att2 = external_dir / "edit_variant_2.mp4"
    _make_sample_video(sample_vid)
    _make_sample_video(att1)
    _make_sample_video(att2)

    with TestClient(app) as client:
        # 1. Create Type 2 ContentSource waiting for videos, WITH sample reference video
        src_resp = client.post(
            "/api/v1/content/sources",
            json={
                "title": "Billionaire Comeback",
                "caption": "She signed the divorce papers...\nhttps://story.example.com/billionaire/ch-1",
                "first_chapter_url": "https://story.example.com/billionaire/ch-1",
                "source_reels_url": "https://www.facebook.com/reel/99887766",
                "total_chapters": 55,
                "sample_video_path": str(sample_vid),
                "origin_mode": "type2_caption_only",
                "status": "waiting_video",
            },
        )
        assert src_resp.status_code == 201, src_resp.text
        src = src_resp.json()
        assert src["status"] == "waiting_video"
        assert src["sample_video_exists"] is True
        assert src["sample_thumbnail_url"] is not None
        assert src["sample_stream_url"] is not None
        assert src["video_count"] == 0

        # Sample reference video must be streamable & thumbnailable via media endpoint
        assert client.get(src["sample_thumbnail_url"]).status_code == 200
        assert client.get(src["sample_stream_url"], headers={"Range": "bytes=0-511"}).status_code == 206

        # 2. Attach 2 videos at once -> creates 2 ready ContentItems inheriting caption & link, source turns 'ready'
        att_resp = client.post(
            f"/api/v1/content/sources/{src['id']}/attach-videos",
            json={"video_paths": [str(att1), str(att2)], "preset_name": "CapCut Ngoài"},
        )
        assert att_resp.status_code == 200, att_resp.text
        att_data = att_resp.json()
        assert len(att_data["created_items"]) == 2
        assert att_data["source"]["status"] == "ready"
        assert att_data["source"]["video_count"] == 2
        assert all(i["source_id"] == src["id"] for i in att_data["created_items"])
        assert all(i["owner_page_id"] is None for i in att_data["created_items"])
        assert all(i["original_video_exists"] is True for i in att_data["created_items"])
        assert all(i["original_stream_url"] is not None for i in att_data["created_items"])
        orig_range = client.get(
            att_data["created_items"][0]["original_stream_url"],
            headers={"Range": "bytes=0-255"},
        )
        assert orig_range.status_code == 206
        assert all(
            i["first_chapter_url"] == "https://story.example.com/billionaire/ch-1"
            for i in att_data["created_items"]
        )

        # Manual "used" mode on a 0-video ContentSource persists
        src2_resp = client.post(
            "/api/v1/content/sources",
            json={
                "title": "Zero Video Used Test",
                "caption": "Caption only",
                "first_chapter_url": "https://story.example.com/used/ch-1",
                "origin_mode": "type2_caption_only",
                "status": "waiting_video",
            },
        )
        assert src2_resp.status_code == 201
        src2_id = src2_resp.json()["id"]
        mark_used = client.patch(f"/api/v1/content/sources/{src2_id}", json={"status": "used"})
        assert mark_used.status_code == 200
        assert mark_used.json()["status"] == "used"

        # 3. Updating source caption syncs to attached children
        upd = client.patch(
            f"/api/v1/content/sources/{src['id']}",
            json={"caption": "Updated master caption", "sync_children_caption": True},
        )
        assert upd.status_code == 200
        assert all(i["caption"] == "Updated master caption" for i in upd.json()["items"])

        # 4. List unassigned_only returns both newly attached videos
        unassigned = client.get("/api/v1/content?unassigned_only=true").json()["items"]
        assert len(unassigned) == 2

    engine.dispose()
    get_settings.cache_clear()

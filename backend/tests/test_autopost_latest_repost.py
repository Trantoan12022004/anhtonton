from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.main import app
from app.modules.analytics.models import FbPageState, FbReel
from app.modules.content.models import ContentItem
from tests.test_autopost import _build_client, _seed_token_pages_and_content


def test_per_page_latest_posts_hybrid_ordering_dedup_and_period(tmp_path: Path):
    client, TestingSession, _fake_pub = _build_client(tmp_path)
    try:
        tg_id, _tok_id, p1_id, _p2_id, c1_id, _c2_id = _seed_token_pages_and_content(client, tmp_path)

        # Publish c1 to Page 1 via AutoPost (creates AutoPostItem published NOW, not yet in fb_reels)
        r_pub = client.post(
            "/api/v1/autopost/campaigns?inline=true",
            json={
                "token_group_id": tg_id,
                "pairs": [{"page_id": p1_id, "content_item_id": c1_id}],
                "cooldown_hours": 0.0,
                "comment_enabled": True,
            },
        )
        assert r_pub.status_code == 201, r_pub.text
        pub_item = r_pub.json()["items"][0]
        assert pub_item["status"] == "published"
        published_fb_reel_id = pub_item["fb_reel_id"]

        # Seed an OLDER high-view FbReel (10 days ago, 50,000 views) on Page 1
        now = datetime.now(timezone.utc)
        with TestingSession() as db:
            db.add(
                FbReel(
                    page_id=p1_id,
                    fb_reel_id="old_viral_reel_10d",
                    description="Viral 10 ngày trước\nhttps://cms.example.com/viral-10d",
                    permalink_url="https://www.facebook.com/reel/old_viral_reel_10d",
                    views=50000,
                    views_delta_24h=1200,
                    published_at=now - timedelta(days=10),
                )
            )
            db.commit()

        # 1. Top views still puts the 50k-view reel #1
        r_tv = client.get(f"/api/v1/autopost/pages/{p1_id}/top-views?limit=5&sort_by=top_views")
        assert r_tv.status_code == 200
        tv_data = r_tv.json()
        assert tv_data["sort_by"] == "top_views"
        assert tv_data["items"][0]["fb_reel_id"] == "old_viral_reel_10d"

        # 2. Latest puts the freshly AutoPosted item #1 (even before Analytics Sync!)
        r_latest = client.get(f"/api/v1/autopost/pages/{p1_id}/latest-posts?limit=5")
        assert r_latest.status_code == 200
        latest_data = r_latest.json()
        assert latest_data["sort_by"] == "latest"
        assert len(latest_data["items"]) == 2
        first, second = latest_data["items"][0], latest_data["items"][1]
        assert first["source_kind"] == "autopost_history"
        assert first["fb_reel_id"] == published_fb_reel_id
        assert first["content_item_id"] == c1_id
        assert first["has_local_content"] is True
        assert first["video_exists"] is True
        assert second["source_kind"] == "fb_reel"
        assert second["fb_reel_id"] == "old_viral_reel_10d"
        assert second["can_auto_download"] is True

        # 3. Period filter 7d hides the 10-day-old reel, keeping only the fresh post
        r_7d = client.get(f"/api/v1/autopost/pages/{p1_id}/top-views?limit=5&period=7d&sort_by=latest")
        assert r_7d.status_code == 200
        assert len(r_7d.json()["items"]) == 1
        assert r_7d.json()["items"][0]["fb_reel_id"] == published_fb_reel_id

        # 4. Once Analytics syncs the published AutoPost reel into fb_reels, it deduplicates into 1 item
        with TestingSession() as db:
            db.add(
                FbReel(
                    page_id=p1_id,
                    fb_reel_id=published_fb_reel_id,
                    description="Synced copy of AutoPost reel",
                    permalink_url=f"https://www.facebook.com/reel/{published_fb_reel_id}",
                    views=3200,
                    published_at=now + timedelta(seconds=2),
                )
            )
            db.commit()

        r_dedup = client.get(f"/api/v1/autopost/pages/{p1_id}/latest-posts?limit=5")
        assert r_dedup.status_code == 200
        dedup_items = r_dedup.json()["items"]
        assert len(dedup_items) == 2
        assert dedup_items[0]["fb_reel_id"] == published_fb_reel_id
        assert dedup_items[0]["source_kind"] == "fb_reel"
        assert dedup_items[0]["views"] == 3200
        assert dedup_items[0]["has_local_content"] is True
        assert dedup_items[0]["content_item_id"] == c1_id

        # 5. Single repost with mode_hint='latest_posts' creates a latest_posts campaign
        r_single = client.post(
            "/api/v1/autopost/repost/single?inline=true",
            json={
                "page_id": p1_id,
                "token_group_id": tg_id,
                "reel_id": dedup_items[0]["reel_id"],
                "content_item_id": dedup_items[0]["content_item_id"],
                "mode_hint": "latest_posts",
                "cooldown_hours": 0.0,
            },
        )
        assert r_single.status_code == 201, r_single.text
        camp = r_single.json()
        assert camp["mode"] == "latest_posts"
        assert camp["status"] == "completed"
        assert camp["succeeded_items"] == 1
    finally:
        app.dependency_overrides.clear()


def test_bulk_latest_repost_hybrid_local_and_auto_download_and_skip_locked(tmp_path: Path):
    client, TestingSession, fake_pub = _build_client(tmp_path)
    try:
        tg_id, _tok_id, p1_id, p2_id, c1_id, _c2_id = _seed_token_pages_and_content(client, tmp_path)

        # Page 1: publish c1 via AutoPost (local video exists, NOT synced to fb_reels)
        r_pub1 = client.post(
            "/api/v1/autopost/campaigns?inline=true",
            json={
                "token_group_id": tg_id,
                "pairs": [{"page_id": p1_id, "content_item_id": c1_id}],
                "cooldown_hours": 0.0,
                "comment_enabled": False,
            },
        )
        assert r_pub1.status_code == 201, r_pub1.text

        # Page 2: has TWO synced FbReels (no local files):
        # - Older reel (5 days ago) with 100,000 views
        # - Newer reel (1 hour ago) with only 250 views
        now = datetime.now(timezone.utc)
        with TestingSession() as db:
            db.add(
                FbReel(
                    page_id=p2_id,
                    fb_reel_id="p2_old_high_views",
                    description="Bài cũ nhiều view\nhttps://cms.example.com/old-high",
                    permalink_url="https://www.facebook.com/reel/p2_old_high_views",
                    views=100000,
                    published_at=now - timedelta(days=5),
                )
            )
            db.add(
                FbReel(
                    page_id=p2_id,
                    fb_reel_id="p2_newest_reel",
                    description="Bài mới nhất của Page 2\nhttps://cms.example.com/p2-newest",
                    permalink_url="https://www.facebook.com/reel/p2_newest_reel",
                    views=250,
                    published_at=now - timedelta(hours=1),
                )
            )
            db.commit()

        # Preview bulk-latest: Page 1 ready local (autopost_history), Page 2 auto-download (p2_newest_reel!)
        r_prev = client.post(
            "/api/v1/autopost/repost/bulk-latest/preview",
            json={"token_group_id": tg_id, "period": "all"},
        )
        assert r_prev.status_code == 200, r_prev.text
        prev = r_prev.json()
        assert prev["selection_mode"] == "latest"
        assert prev["eligible_count"] == 2
        assert prev["ready_local_count"] == 1
        assert prev["auto_download_count"] == 1

        row_by_page = {row["page_id"]: row for row in prev["rows"]}
        assert row_by_page[p1_id]["source_kind"] == "autopost_history"
        assert row_by_page[p1_id]["has_local_video"] is True
        assert row_by_page[p1_id]["will_auto_download"] is False

        assert row_by_page[p2_id]["source_kind"] == "fb_reel"
        assert row_by_page[p2_id]["fb_reel_id"] == "p2_newest_reel"
        assert row_by_page[p2_id]["has_local_video"] is False
        assert row_by_page[p2_id]["will_auto_download"] is True

        # Execute bulk-latest inline
        fake_pub.published_calls.clear()
        r_run = client.post(
            "/api/v1/autopost/repost/bulk-latest?inline=true",
            json={
                "token_group_id": tg_id,
                "period": "all",
                "cooldown_hours": 5.0,
                "delay_min_seconds": 0,
                "delay_max_seconds": 0,
                "comment_enabled": True,
                "comment_prefix": "FULL STORY",
            },
        )
        assert r_run.status_code == 201, r_run.text
        camp = r_run.json()
        assert camp["mode"] == "latest_posts"
        assert camp["status"] == "completed"
        assert camp["succeeded_items"] == 2
        assert "Đăng lại bài mới nhất" in camp["name"]

        # Verify Page 2 used the NEWEST reel caption, not the old 100k-view reel
        p2_item = next(it for it in camp["items"] if it["page_id"] == p2_id)
        assert "Bài mới nhất của Page 2" in p2_item["caption_used"]
        assert p2_item["comment_id"] is not None

        # Verify locked/cooldown pages are skipped cleanly on next preview
        r_prev_locked = client.post(
            "/api/v1/autopost/repost/bulk-top-views/preview",
            json={"token_group_id": tg_id, "selection_mode": "latest", "period": "all"},
        )
        assert r_prev_locked.status_code == 200
        locked_prev = r_prev_locked.json()
        assert locked_prev["eligible_count"] == 0
        assert locked_prev["skipped_locked_count"] == 2

        # Also test owned ContentItem fallback (source_kind='content_warehouse') when no AutoPostItem/FbReel exists
        with TestingSession() as db:
            # Unlock Page 1 manually and clear its lock for testing
            st1 = db.query(FbPageState).filter(FbPageState.page_id == p1_id).one()
            st1.lock_type = "none"
            st1.locked_until = None
            v_owned = tmp_path / "owned_only.mp4"
            v_owned.write_bytes(b"\x00\x00\x00\x18ftypmp42owned")
            db.add(
                ContentItem(
                    owner_page_id=p1_id,
                    title="Owned Warehouse Latest",
                    video_path=str(v_owned),
                    caption="Bài thuộc Kho Content mới nhất\nhttps://cms.example.com/owned-latest",
                    first_chapter_url="https://cms.example.com/owned-latest",
                    status="used",
                    posted_count=2,
                    last_posted_at=now + timedelta(hours=2),
                )
            )
            db.commit()

        r_owned_prev = client.post(
            "/api/v1/autopost/repost/bulk-latest/preview",
            json={"token_group_id": tg_id, "page_ids": [p1_id], "period": "all"},
        )
        assert r_owned_prev.status_code == 200
        owned_row = r_owned_prev.json()["rows"][0]
        assert owned_row["eligible"] is True
        assert owned_row["source_kind"] == "content_warehouse"
        assert "Bài thuộc Kho Content mới nhất" in owned_row["caption_preview"]
    finally:
        app.dependency_overrides.clear()

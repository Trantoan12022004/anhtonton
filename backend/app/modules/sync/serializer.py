from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
from typing import Any
from sqlalchemy import DateTime, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import Base
from app.core.security import decrypt_secret

WORKSPACE_MEDIA_TOKEN = "@WORKSPACE_MEDIA/"

# Ordered parent-first for clean FK-safe export & import
SYNCED_TABLE_NAMES: list[str] = [
    "fb_token_groups",
    "fb_tokens",
    "fb_pages",
    "fb_token_pages",
    "fb_token_page_exclusions",
    "fb_bm_connections",
    "fb_bm_apps",
    "fb_bm_system_users",
    "fb_bm_pages",
    "fb_page_groups",
    "fb_page_states",
    "analytics_settings",
    "fb_page_snapshots",
    "fb_reels",
    "fb_reel_snapshots",
    "story_site_profiles",
    "story_cms_configs",
    "scraped_stories",
    "story_chapters",
    "story_site_issues",
    "studio_settings",
    "studio_color_filters",
    "studio_icon_assets",
    "studio_outro_assets",
    "studio_presets",
    "content_sources",
    "content_items",
    "auto_post_settings",
    "auto_post_campaigns",
    "auto_post_items",
]

SECRET_COLUMNS: dict[str, set[str]] = {
    "fb_tokens": {"encrypted_token"},
    "fb_token_pages": {"encrypted_page_access_token"},
    "fb_bm_connections": {"encrypted_token"},
    "fb_bm_apps": {"encrypted_app_secret"},
    "story_cms_configs": {"encrypted_api_token", "encrypted_upload_token", "encrypted_cms_password"},
    "auto_post_settings": {"encrypted_proxy_url"},
}

FILE_PATH_COLUMNS: dict[str, set[str]] = {
    "auto_post_items": {"video_path"},
    "content_sources": {"sample_video_path"},
    "content_items": {"video_path"},
    "scraped_stories": {"cover_local_path"},
    "studio_color_filters": {"lut_cube_path", "cover_local_path"},
    "studio_icon_assets": {"file_path"},
    "studio_outro_assets": {"file_path"},
    "studio_presets": {"preview_video_path"},
}

DIR_PATH_COLUMNS: dict[str, set[str]] = {
    "scraped_stories": {"output_dir"},
}


def _is_subpath(child: Path, parent: Path) -> bool:
    try:
        c_norm = os.path.normcase(str(child.resolve()))
        p_norm = os.path.normcase(str(parent.resolve()))
        return os.path.commonpath([c_norm, p_norm]) == p_norm
    except Exception:
        return False


def _rel_posix(child: Path, parent: Path) -> str:
    return Path(os.path.relpath(str(child.resolve()), str(parent.resolve()))).as_posix()


def _copy_file_if_changed(src: Path, dst: Path) -> bool:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.is_file():
        try:
            s_stat = src.stat()
            d_stat = dst.stat()
            if s_stat.st_size == d_stat.st_size and abs(s_stat.st_mtime - d_stat.st_mtime) < 2.0:
                return False
        except OSError:
            pass
    shutil.copy2(src, dst)
    return True


def _copy_dir_incremental(src_dir: Path, dst_dir: Path) -> int:
    copied = 0
    if not src_dir.is_dir():
        return 0
    for root, _dirs, files in os.walk(src_dir):
        rel_root = Path(root).relative_to(src_dir)
        for fname in files:
            s = Path(root) / fname
            d = dst_dir / rel_root / fname
            try:
                if _copy_file_if_changed(s, d):
                    copied += 1
            except OSError:
                continue
    return copied


def _to_portable_file_path(
    raw_path: str | None,
    *,
    media_root: Path,
    local_media_root: Path,
    stats: dict[str, int],
) -> str | None:
    if not raw_path or not isinstance(raw_path, str):
        return raw_path
    cleaned = raw_path.strip()
    if not cleaned:
        return raw_path
    if cleaned.startswith(WORKSPACE_MEDIA_TOKEN):
        return cleaned

    p = Path(cleaned)
    # 1. Already inside Drive workspace media_root -> zero copy!
    if _is_subpath(p, media_root):
        rel = _rel_posix(p, media_root)
        return f"{WORKSPACE_MEDIA_TOKEN}{rel}"

    # 2. Existing file inside old local media_dir -> copy preserving relative path
    if p.is_file() and _is_subpath(p, local_media_root):
        rel = _rel_posix(p, local_media_root)
        dst = (media_root / Path(rel)).resolve()
        try:
            if _copy_file_if_changed(p, dst):
                stats["copied_external_files"] += 1
        except OSError:
            pass
        return f"{WORKSPACE_MEDIA_TOKEN}{rel}"

    # 3. Existing external file (e.g., Desktop/Downloads video) -> copy into external_videos/
    if p.is_file():
        short_hash = hashlib.sha1(os.path.normcase(str(p.resolve())).encode("utf-8")).hexdigest()[:10]
        safe_name = f"{short_hash}_{p.name}"
        rel = f"external_videos/{safe_name}"
        dst = (media_root / "external_videos" / safe_name).resolve()
        try:
            if _copy_file_if_changed(p, dst):
                stats["copied_external_files"] += 1
        except OSError:
            pass
        return f"{WORKSPACE_MEDIA_TOKEN}{rel}"

    return raw_path


def _to_portable_dir_path(
    raw_path: str | None,
    *,
    media_root: Path,
    local_media_root: Path,
    stats: dict[str, int],
) -> str | None:
    if not raw_path or not isinstance(raw_path, str):
        return raw_path
    cleaned = raw_path.strip()
    if not cleaned:
        return raw_path
    if cleaned.startswith(WORKSPACE_MEDIA_TOKEN):
        return cleaned

    p = Path(cleaned)
    if _is_subpath(p, media_root):
        return f"{WORKSPACE_MEDIA_TOKEN}{_rel_posix(p, media_root)}"
    if p.is_dir() and _is_subpath(p, local_media_root):
        rel = _rel_posix(p, local_media_root)
        dst = (media_root / Path(rel)).resolve()
        stats["copied_external_files"] += _copy_dir_incremental(p, dst)
        return f"{WORKSPACE_MEDIA_TOKEN}{rel}"
    return raw_path


def _from_portable_path(raw_path: str | None, *, media_root: Path) -> str | None:
    if not raw_path or not isinstance(raw_path, str):
        return raw_path
    if raw_path.startswith(WORKSPACE_MEDIA_TOKEN):
        rel = raw_path[len(WORKSPACE_MEDIA_TOKEN) :].lstrip("/")
        if not rel:
            return str(media_root.resolve())
        return str((media_root / Path(rel)).resolve())
    return raw_path


def _rewrite_chapter_elements_json(
    raw_json: str | None,
    *,
    mode: str,
    media_root: Path,
    local_media_root: Path,
    stats: dict[str, int],
) -> str | None:
    if not raw_json:
        return raw_json
    try:
        elements = json.loads(raw_json)
    except json.JSONDecodeError:
        return raw_json
    if not isinstance(elements, list):
        return raw_json
    changed = False
    for el in elements:
        if isinstance(el, dict) and el.get("local_path"):
            old_lp = el["local_path"]
            if mode == "export":
                new_lp = _to_portable_file_path(
                    old_lp,
                    media_root=media_root,
                    local_media_root=local_media_root,
                    stats=stats,
                )
            else:
                new_lp = _from_portable_path(old_lp, media_root=media_root)
            if new_lp != old_lp:
                el["local_path"] = new_lp
                changed = True
    return json.dumps(elements, ensure_ascii=False) if changed else raw_json


def _serialize_cell(value: Any) -> Any:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.isoformat()
    return value


def _deserialize_cell(value: Any, column: Any) -> Any:
    if value is None:
        return None
    if isinstance(column.type, DateTime) and isinstance(value, str):
        try:
            dt = datetime.fromisoformat(value)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt
        except ValueError:
            return None
    return value


def compute_local_counts(db: Session) -> dict[str, int]:
    mapping = {
        "tokens": "fb_tokens",
        "pages": "fb_pages",
        "content_items": "content_items",
        "presets": "studio_presets",
        "stories": "scraped_stories",
        "site_issues": "story_site_issues",
        "campaigns": "auto_post_campaigns",
    }
    counts: dict[str, int] = {}
    for key, tbl_name in mapping.items():
        if tbl_name not in Base.metadata.tables:
            counts[key] = 0
            continue
        try:
            val = db.execute(text(f"SELECT COUNT(*) FROM {tbl_name}")).scalar()
            counts[key] = int(val or 0)
        except Exception:
            counts[key] = 0
    return counts


def export_workspace_snapshot(
    db: Session,
    *,
    sync_dir: Path,
    device_name: str,
    next_revision: int,
) -> tuple[dict[str, Any], dict[str, Any], int]:
    """Export all synced tables to a portable JSON dict + manifest dict.
    Returns (snapshot_dict, manifest_dict, copied_external_files).
    """
    settings = get_settings()
    media_root = (sync_dir / "media").resolve()
    media_root.mkdir(parents=True, exist_ok=True)
    local_media_root = settings.resolved_local_media_dir

    stats = {"copied_external_files": 0}
    tables_payload: dict[str, list[dict[str, Any]]] = {}

    for tbl_name in SYNCED_TABLE_NAMES:
        table = Base.metadata.tables.get(tbl_name)
        if table is None:
            continue
        rows = db.execute(table.select()).mappings().all()
        secret_cols = SECRET_COLUMNS.get(tbl_name, set())
        file_cols = FILE_PATH_COLUMNS.get(tbl_name, set())
        dir_cols = DIR_PATH_COLUMNS.get(tbl_name, set())

        exported_rows: list[dict[str, Any]] = []
        for row_map in rows:
            rec: dict[str, Any] = {}
            for col in table.columns:
                cname = col.name
                val = row_map[cname]
                if cname in secret_cols and isinstance(val, str) and val:
                    val = decrypt_secret(val)
                elif tbl_name == "story_cms_configs" and cname == "story_output_dir":
                    val = f"{WORKSPACE_MEDIA_TOKEN}story"
                elif tbl_name == "studio_settings" and cname in ("capcut_cache_dir", "realesrgan_bin_path", "custom_media_dir"):
                    val = None
                elif cname in file_cols:
                    val = _to_portable_file_path(
                        val,
                        media_root=media_root,
                        local_media_root=local_media_root,
                        stats=stats,
                    )
                elif cname in dir_cols:
                    val = _to_portable_dir_path(
                        val,
                        media_root=media_root,
                        local_media_root=local_media_root,
                        stats=stats,
                    )
                elif tbl_name == "story_chapters" and cname == "content_elements_json":
                    val = _rewrite_chapter_elements_json(
                        val,
                        mode="export",
                        media_root=media_root,
                        local_media_root=local_media_root,
                        stats=stats,
                    )
                rec[cname] = _serialize_cell(val)
            exported_rows.append(rec)
        tables_payload[tbl_name] = exported_rows

    now_iso = datetime.now(timezone.utc).isoformat()
    counts = compute_local_counts(db)
    manifest = {
        "schema_version": 1,
        "revision": next_revision,
        "updated_at": now_iso,
        "device_name": device_name,
        "counts": counts,
    }
    snapshot = {
        "manifest": manifest,
        "tables": tables_payload,
    }
    return snapshot, manifest, stats["copied_external_files"]


def import_workspace_snapshot(
    db: Session,
    snapshot: dict[str, Any],
    *,
    sync_dir: Path,
) -> dict[str, Any]:
    """Atomically replace all synced tables from snapshot, rewriting @WORKSPACE_MEDIA/ to local sync_dir/media."""
    media_root = (sync_dir / "media").resolve()
    media_root.mkdir(parents=True, exist_ok=True)
    local_media_root = get_settings().resolved_local_media_dir

    tables_data = snapshot.get("tables")
    if not isinstance(tables_data, dict):
        raise ValueError("File workspace_db.json không hợp lệ (thiếu mục 'tables').")

    # Preserve machine-local Studio paths before replacing studio_settings
    preserved_studio_local: dict[str, str | None] = {
        "capcut_cache_dir": None,
        "realesrgan_bin_path": None,
        "custom_media_dir": None,
    }
    if "studio_settings" in Base.metadata.tables:
        st_tbl = Base.metadata.tables["studio_settings"]
        cur_st = db.execute(st_tbl.select()).mappings().first()
        if cur_st is not None:
            preserved_studio_local["capcut_cache_dir"] = cur_st.get("capcut_cache_dir")
            preserved_studio_local["realesrgan_bin_path"] = cur_st.get("realesrgan_bin_path")
            preserved_studio_local["custom_media_dir"] = cur_st.get("custom_media_dir")

    dummy_stats = {"copied_external_files": 0}
    try:
        db.execute(text("PRAGMA foreign_keys=OFF;"))

        # Clear in reverse dependency order
        for tbl_name in reversed(SYNCED_TABLE_NAMES):
            table = Base.metadata.tables.get(tbl_name)
            if table is None:
                continue
            db.execute(table.delete())

        # Insert in parent-first order
        for tbl_name in SYNCED_TABLE_NAMES:
            table = Base.metadata.tables.get(tbl_name)
            if table is None:
                continue
            raw_rows = tables_data.get(tbl_name)
            if not isinstance(raw_rows, list) or not raw_rows:
                continue

            file_cols = FILE_PATH_COLUMNS.get(tbl_name, set())
            dir_cols = DIR_PATH_COLUMNS.get(tbl_name, set())
            valid_cols = {c.name: c for c in table.columns}

            prepared_rows: list[dict[str, Any]] = []
            for raw_rec in raw_rows:
                if not isinstance(raw_rec, dict):
                    continue
                rec: dict[str, Any] = {}
                for cname, col in valid_cols.items():
                    if cname not in raw_rec:
                        continue
                    val = raw_rec[cname]
                    if tbl_name == "story_cms_configs" and cname == "story_output_dir":
                        story_dir = (media_root / "story").resolve()
                        story_dir.mkdir(parents=True, exist_ok=True)
                        val = str(story_dir)
                    elif tbl_name == "studio_settings" and cname in ("capcut_cache_dir", "realesrgan_bin_path", "custom_media_dir"):
                        val = preserved_studio_local[cname]
                    elif tbl_name == "auto_post_campaigns" and cname == "status" and val == "running":
                        val = "paused"
                    elif cname in file_cols or cname in dir_cols:
                        val = _from_portable_path(val, media_root=media_root)
                    elif tbl_name == "story_chapters" and cname == "content_elements_json":
                        val = _rewrite_chapter_elements_json(
                            val,
                            mode="import",
                            media_root=media_root,
                            local_media_root=local_media_root,
                            stats=dummy_stats,
                        )
                    rec[cname] = _deserialize_cell(val, col)
                prepared_rows.append(rec)

            if prepared_rows:
                db.execute(table.insert(), prepared_rows)

        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        try:
            db.execute(text("PRAGMA foreign_keys=ON;"))
        except Exception:
            pass

    from app.core.proxy import load_meta_proxy_from_db

    load_meta_proxy_from_db(db)
    return snapshot.get("manifest") or {}

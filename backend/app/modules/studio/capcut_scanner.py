from dataclasses import dataclass
import json
import os
from pathlib import Path
import sqlite3
from typing import Any
import httpx

from app.modules.studio.lut_utils import is_valid_capcut_lut_png


@dataclass
class DiscoveredCapcutFilter:
    effect_id: str
    title: str
    category: str | None
    is_vip_tag: bool
    lut_source_path: Path
    lut_kind: str  # "png" | "cube"
    cover_url: str | None = None


def get_default_capcut_cache_dir() -> Path:
    local_app = os.environ.get("LOCALAPPDATA")
    if local_app:
        return Path(local_app) / "CapCut" / "User Data" / "Cache"
    return Path.home() / "AppData" / "Local" / "CapCut" / "User Data" / "Cache"


def _parse_is_vip(common_attr: dict[str, Any]) -> bool:
    binfo = common_attr.get("business_info")
    if isinstance(binfo, dict):
        jstr = binfo.get("json_str")
        if isinstance(jstr, str) and jstr:
            try:
                parsed = json.loads(jstr)
                return bool(parsed.get("is_vip"))
            except Exception:
                return '"is_vip":true' in jstr.lower()
    return False


def _pick_cover_url(common_attr: dict[str, Any]) -> str | None:
    cover = common_attr.get("cover_url")
    if isinstance(cover, dict):
        for key in ("static_img", "large", "medium", "small"):
            val = cover.get(key)
            if isinstance(val, str) and val.startswith(("http://", "https://")):
                return val
    elif isinstance(cover, str) and cover.startswith(("http://", "https://")):
        return cover
    return None


def _load_rp_db_filter_metadata(cache_dir: Path) -> dict[str, dict[str, Any]]:
    """Read CapCut's local rp.db http_cache (read-only) to map effect_id -> title, cover, is_vip."""
    meta_by_id: dict[str, dict[str, Any]] = {}
    ressdk_dir = cache_dir / "ressdk_db"
    if not ressdk_dir.is_dir():
        return meta_by_id

    for db_path in sorted(ressdk_dir.glob("*/rp.db")):
        con: sqlite3.Connection | None = None
        try:
            con = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True, timeout=3.0)
            rows = con.execute(
                "SELECT url, response_body FROM http_cache WHERE url LIKE '%_filter_%'"
            ).fetchall()
        except Exception:
            if con is not None:
                con.close()
            continue

        try:
            for url, body in rows:
                if "get_panel_info" in str(url):
                    continue
                try:
                    data = json.loads(body)
                except Exception:
                    continue
                items = (data.get("data") or {}).get("effect_item_list") or []
                if not isinstance(items, list):
                    continue
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    ca = item.get("common_attr")
                    if not isinstance(ca, dict):
                        continue
                    # effect_type == 12 is CapCut's color filter category, also accept any item in _filter_ panel
                    eid = str(ca.get("effect_id") or ca.get("id") or "").strip()
                    title = str(ca.get("title") or ca.get("name") or "").strip()
                    if not eid or not title:
                        continue
                    meta_by_id[eid] = {
                        "title": title,
                        "cover_url": _pick_cover_url(ca),
                        "is_vip": _parse_is_vip(ca),
                        "category": str(ca.get("category_name") or "CapCut Filter").strip() or "CapCut Filter",
                    }
        finally:
            con.close()

    return meta_by_id


def _find_best_lut_in_effect_dir(effect_dir: Path) -> tuple[Path, str] | None:
    """Locate the primary color LUT (.cube or 512x512 filter*.png) inside a cached CapCut effect dir."""
    # 1. Direct .cube files if present
    for cube in sorted(effect_dir.rglob("*.cube")):
        if cube.is_file() and cube.stat().st_size > 200:
            return cube, "cube"

    # 2. Prioritized CapCut LUT filenames (filter.png, filter_bg.png, *lut*.png)
    candidates: list[tuple[int, Path]] = []
    for png in effect_dir.rglob("*.png"):
        if not png.is_file():
            continue
        lname = png.name.lower()
        # Exclude teeth whitening LUTs and obvious non-color face masks
        if any(skip in lname for skip in ("teeth", "mask", "blusher", "makeup", "highlight", "stereo")):
            continue
        priority = 50
        if lname == "filter.png":
            priority = 1
        elif lname == "filter_bg.png":
            priority = 2
        elif "lut" in lname or "filter" in lname:
            priority = 5
        candidates.append((priority, png))

    candidates.sort(key=lambda item: (item[0], str(item[1])))
    for _, png_path in candidates:
        ok, _ = is_valid_capcut_lut_png(png_path)
        if ok:
            return png_path, "png"

    return None


def _is_non_color_beauty_or_curves_effect(effect_dir: Path) -> bool:
    """Reject CapCut internal face/skin/beauty/curves effects that happen to bundle helper LUTs."""
    for sub in effect_dir.rglob("*"):
        lname = sub.name.lower()
        if any(
            marker in lname
            for marker in (
                "curves",
                "blusher",
                "makeup",
                "facedetect",
                "skinseg",
                "eyedetail",
                "brighten.png",
                "alexa logc",
                "teeth_lut",
            )
        ):
            return True
    for cj in effect_dir.rglob("content.json"):
        try:
            txt = cj.read_text(encoding="utf-8", errors="ignore").lower()
            if '"facedetect"' in txt or '"skinseg"' in txt:
                return True
        except Exception:
            pass
    return False


def scan_capcut_cached_filters(cache_dir: Path) -> tuple[list[DiscoveredCapcutFilter], int, int]:
    """Scan local CapCut PC Cache for ALL locally cached color LUT filters (both free and VIP).

    Returns (discovered_filters, scanned_effect_dirs, skipped_non_lut).
    """
    effect_root = cache_dir / "effect"
    if not effect_root.is_dir():
        return [], 0, 0

    rp_meta = _load_rp_db_filter_metadata(cache_dir)
    discovered: list[DiscoveredCapcutFilter] = []
    scanned = 0
    skipped = 0

    for eff_dir in sorted(effect_root.iterdir()):
        if not eff_dir.is_dir():
            continue
        scanned += 1
        eid = eff_dir.name
        meta = rp_meta.get(eid)

        if meta is None:
            # Fallback only for pure standalone color filter folders (filter.png + filter.frag, no face/beauty/curves)
            has_pure_filter = any(eff_dir.rglob("filter.png")) and any(eff_dir.rglob("filter.frag"))
            if not has_pure_filter or _is_non_color_beauty_or_curves_effect(eff_dir):
                skipped += 1
                continue

        found = _find_best_lut_in_effect_dir(eff_dir)
        if found is None:
            skipped += 1
            continue

        lut_path, lut_kind = found
        title = meta["title"] if meta else f"CapCut Filter {eid[-6:]}"
        category = meta["category"] if meta else "CapCut Cache"
        is_vip = bool(meta["is_vip"]) if meta else False
        cover_url = meta["cover_url"] if meta else None

        discovered.append(
            DiscoveredCapcutFilter(
                effect_id=eid,
                title=title,
                category=category,
                is_vip_tag=is_vip,
                lut_source_path=lut_path,
                lut_kind=lut_kind,
                cover_url=cover_url,
            )
        )

    return discovered, scanned, skipped


def download_cover_image(url: str, dest_dir: Path, stem: str = "cover") -> Path | None:
    """Download CapCut filter illustration cover locally so it stays available offline."""
    try:
        with httpx.Client(timeout=12.0, follow_redirects=True) as client:
            resp = client.get(url)
        if resp.status_code != 200 or len(resp.content) < 200:
            return None
        ctype = (resp.headers.get("content-type") or "").lower()
        ext = ".webp"
        if "png" in ctype or ".png" in url.lower():
            ext = ".png"
        elif "jpeg" in ctype or "jpg" in ctype or ".jpg" in url.lower():
            ext = ".jpg"
        dest_dir.mkdir(parents=True, exist_ok=True)
        out = (dest_dir / f"{stem}{ext}").resolve()
        out.write_bytes(resp.content)
        return out
    except Exception:
        return None

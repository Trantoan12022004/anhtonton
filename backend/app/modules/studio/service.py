import asyncio
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import time
from urllib.parse import quote
import uuid
from fastapi import HTTPException, status
from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import BACKEND_ROOT, get_settings
from app.core.database import SessionLocal
from app.modules.media import service as media_service
from app.modules.media.video_utils import probe_video_metadata
from app.modules.studio.capcut_scanner import (
    download_cover_image,
    get_default_capcut_cache_dir,
    scan_capcut_cached_filters,
)
from app.modules.studio.icon_service import is_rembg_available, process_and_save_icon
from app.modules.studio.lut_utils import (
    BUILTIN_FILTER_SPECS,
    apply_lut_to_image_ffmpeg,
    build_preview_cache_key,
    convert_capcut_png_lut_to_cube,
    ensure_sample_reference_image,
    slugify_filter,
    validate_and_save_cube_bytes,
    write_parametric_cube,
)
from app.modules.studio.models import (
    StudioColorFilter,
    StudioIconAsset,
    StudioOutroAsset,
    StudioPreset,
    StudioSettings,
)
from app.modules.studio.render_engine import (
    RenderPresetSpec,
    extract_video_frame_at_percent,
    is_nvenc_available,
    render_video_with_preset,
)
from app.modules.studio.schemas import (
    CanvasOverlayItem,
    CapcutScanResultOut,
    ColorFilterOut,
    IconAssetOut,
    OutroAssetOut,
    PresetTestRenderOut,
    PresetTestRenderRequest,
    RealesrganInstallOut,
    StudioPresetCreate,
    StudioPresetOut,
    StudioPresetUpdate,
    StudioSettingsOut,
    StudioSettingsUpdate,
    SubtitleConfigSchema,
    TestRenderJobOut,
    VideoEditExportConfigSchema,
)
from app.modules.studio.subtitle_engine import WordTiming, is_faster_whisper_available
from app.modules.studio.upscale_engine import find_realesrgan_binary, install_realesrgan_windows


def ensure_studio_settings(db: Session) -> StudioSettings:
    row = db.execute(select(StudioSettings).where(StudioSettings.id == 1)).scalar_one_or_none()
    if row is None:
        row = StudioSettings(id=1, capcut_cache_dir=str(get_default_capcut_cache_dir()))
        db.add(row)
        db.commit()
        db.refresh(row)
    return row


def get_studio_settings_out(db: Session) -> StudioSettingsOut:
    row = ensure_studio_settings(db)
    cfg = get_settings()
    cache_dir = Path(row.capcut_cache_dir) if row.capcut_cache_dir else get_default_capcut_cache_dir()
    esr_bin = find_realesrgan_binary(row.realesrgan_bin_path)
    return StudioSettingsOut(
        capcut_cache_dir=str(cache_dir),
        capcut_cache_exists=(cache_dir / "effect").is_dir() or cache_dir.is_dir(),
        realesrgan_bin_path=str(esr_bin) if esr_bin else row.realesrgan_bin_path,
        realesrgan_available=esr_bin is not None,
        whisper_available=is_faster_whisper_available(),
        rembg_available=is_rembg_available(),
        nvenc_available=is_nvenc_available(cfg.ffmpeg_path),
        whisper_model_default=row.whisper_model_default or "small.en",
        use_nvenc=bool(row.use_nvenc),
        max_concurrent_video_jobs=int(row.max_concurrent_video_jobs or 2),
        updated_at=row.updated_at,
    )


def update_studio_settings(db: Session, payload: StudioSettingsUpdate) -> StudioSettingsOut:
    row = ensure_studio_settings(db)
    if payload.capcut_cache_dir is not None:
        cleaned = payload.capcut_cache_dir.strip()
        row.capcut_cache_dir = cleaned or str(get_default_capcut_cache_dir())
    if payload.realesrgan_bin_path is not None:
        row.realesrgan_bin_path = payload.realesrgan_bin_path.strip() or None
    if payload.whisper_model_default is not None:
        row.whisper_model_default = payload.whisper_model_default
    if payload.use_nvenc is not None:
        row.use_nvenc = payload.use_nvenc
    if payload.max_concurrent_video_jobs is not None:
        from app.modules.license.service import get_effective_entitlements

        _, ent = get_effective_entitlements(db)
        row.max_concurrent_video_jobs = max(
            1,
            min(int(payload.max_concurrent_video_jobs), min(8, int(ent.max_concurrency))),
        )
    db.commit()
    db.refresh(row)
    return get_studio_settings_out(db)


async def install_realesrgan_tool(db: Session) -> RealesrganInstallOut:
    try:
        bin_path = await asyncio.to_thread(install_realesrgan_windows)
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)) from exc
    row = ensure_studio_settings(db)
    row.realesrgan_bin_path = str(bin_path)
    db.commit()
    return RealesrganInstallOut(
        installed=True,
        bin_path=str(bin_path),
        message=f"Đã cài đặt Real-ESRGAN Vulkan GPU tại: {bin_path}",
    )


def _serialize_filter(row: StudioColorFilter) -> ColorFilterOut:
    cover_url: str | None = None
    if row.cover_local_path and Path(row.cover_local_path).is_file():
        st = Path(row.cover_local_path).stat()
        cover_url = f"/api/v1/studio/filters/{row.id}/cover?v={st.st_mtime_ns}_{st.st_size}"
    return ColorFilterOut(
        id=row.id,
        name=row.name,
        slug=row.slug,
        source_type=row.source_type,
        capcut_effect_id=row.capcut_effect_id,
        category=row.category,
        is_vip_tag=row.is_vip_tag,
        lut_cube_path=row.lut_cube_path,
        lut_size=row.lut_size,
        cover_url=cover_url,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _unique_slug(db: Session, desired_name: str, prefix: str = "") -> str:
    base = slugify_filter(f"{prefix}-{desired_name}" if prefix else desired_name)
    cand = base
    suffix = 2
    while (
        db.execute(select(StudioColorFilter.id).where(StudioColorFilter.slug == cand)).scalar_one_or_none()
        is not None
    ):
        cand = f"{base}-{suffix}"
        suffix += 1
    return cand


def ensure_builtin_filters(db: Session) -> None:
    """Seed free built-in .cube filters once so the user can test immediately even before caching CapCut filters."""
    settings = get_settings()
    filters_root = settings.resolved_studio_filters_dir
    previews_root = settings.resolved_studio_previews_dir
    ref_img = ensure_sample_reference_image(previews_root)

    existing_slugs = set(db.execute(select(StudioColorFilter.slug)).scalars().all())
    added = False

    for slug, name, category, transform in BUILTIN_FILTER_SPECS:
        full_slug = f"builtin-{slug}"
        if full_slug in existing_slugs:
            continue
        fdir = filters_root / full_slug
        cube_path = fdir / "filter.cube"
        lut_size = write_parametric_cube(cube_path, name, transform, lut_size=17)

        cover_path = fdir / "cover.jpg"
        try:
            apply_lut_to_image_ffmpeg(settings.ffmpeg_path, ref_img, cube_path, cover_path, intensity=100.0)
        except Exception:
            shutil.copyfile(ref_img, cover_path)

        db.add(
            StudioColorFilter(
                name=name,
                slug=full_slug,
                source_type="builtin",
                capcut_effect_id=None,
                category=category,
                is_vip_tag=False,
                lut_cube_path=str(cube_path.resolve()),
                cover_local_path=str(cover_path.resolve()),
                lut_size=lut_size,
            )
        )
        added = True

    if added:
        db.commit()


def ensure_bundled_studio_defaults(db: Session) -> None:
    """Seed bundled color filters, icons, outro, and presets once per studio media directory."""
    ensure_builtin_filters(db)
    settings = get_settings()
    studio_dir = settings.resolved_studio_dir
    marker = studio_dir / ".studio_defaults_v2_seeded"
    if marker.is_file():
        return

    bundle_dir = BACKEND_ROOT / "app" / "modules" / "studio" / "bundled_assets"
    manifest_path = bundle_dir / "manifest.json"
    if not manifest_path.is_file():
        return

    # Upgrade local reference photo and builtin filter covers once for v2
    bundled_ref = bundle_dir / "reference_photo.jpg"
    if bundled_ref.is_file() and bundled_ref.stat().st_size > 1000:
        previews_root = settings.resolved_studio_previews_dir
        previews_root.mkdir(parents=True, exist_ok=True)
        ref_dst = previews_root / "_studio_reference.jpg"
        try:
            shutil.copy2(bundled_ref, ref_dst)
            for row_b in (
                db.execute(
                    select(StudioColorFilter).where(StudioColorFilter.slug.like("builtin-%"))
                )
                .scalars()
                .all()
            ):
                cube_p = Path(row_b.lut_cube_path)
                if cube_p.is_file():
                    cov_p = Path(row_b.cover_local_path) if row_b.cover_local_path else (cube_p.parent / "cover.jpg")
                    try:
                        apply_lut_to_image_ffmpeg(settings.ffmpeg_path, ref_dst, cube_p, cov_p, intensity=100.0)
                    except Exception:
                        pass
        except Exception:
            pass

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception:
        return

    changed = False

    # 1. Seed bundled color filters (skip if already imported by CapCut scan or previous run)
    filters_root = settings.resolved_studio_filters_dir
    filter_id_by_name: dict[str, int] = {
        r.name.lower(): r.id
        for r in db.execute(select(StudioColorFilter)).scalars().all()
    }
    for f_spec in manifest.get("filters") or []:
        f_name = str(f_spec.get("name") or "").strip()
        f_slug_base = str(f_spec.get("slug") or slugify_filter(f_name)).strip()
        if not f_name or not f_slug_base:
            continue
        full_slug = f"bundled-{f_slug_base}"
        existing_filter = db.execute(
            select(StudioColorFilter).where(
                (StudioColorFilter.slug == full_slug)
                | (func.lower(StudioColorFilter.name) == f_name.lower())
            )
        ).scalar_one_or_none()
        if existing_filter is not None:
            filter_id_by_name[f_name.lower()] = existing_filter.id
            continue

        src_cube = bundle_dir / str(f_spec.get("cube_rel") or "")
        if not src_cube.is_file():
            continue
        fdir = filters_root / full_slug
        fdir.mkdir(parents=True, exist_ok=True)
        dest_cube = (fdir / "filter.cube").resolve()
        shutil.copy2(src_cube, dest_cube)

        dest_cover_str: str | None = None
        cov_rel = f_spec.get("cover_rel")
        if cov_rel:
            src_cov = bundle_dir / str(cov_rel)
            if src_cov.is_file():
                dest_cov = (fdir / src_cov.name).resolve()
                shutil.copy2(src_cov, dest_cov)
                dest_cover_str = str(dest_cov)

        row_flt = StudioColorFilter(
            name=f_name,
            slug=full_slug,
            source_type="builtin",
            capcut_effect_id=None,
            category=f_spec.get("category"),
            is_vip_tag=bool(f_spec.get("is_vip_tag", False)),
            lut_cube_path=str(dest_cube),
            cover_local_path=dest_cover_str,
            lut_size=int(f_spec.get("lut_size") or 33),
        )
        db.add(row_flt)
        db.flush()
        filter_id_by_name[f_name.lower()] = row_flt.id
        changed = True

    # 2. Seed bundled icon assets
    icons_root = settings.resolved_studio_icons_dir
    icon_id_by_name: dict[str, int] = {
        r.name: r.id for r in db.execute(select(StudioIconAsset)).scalars().all()
    }
    for i_spec in manifest.get("icons") or []:
        i_name = str(i_spec.get("name") or "").strip()
        if not i_name:
            continue
        if i_name in icon_id_by_name:
            continue
        src_ico = bundle_dir / str(i_spec.get("file_rel") or "")
        if not src_ico.is_file():
            continue
        dest_ico = (icons_root / src_ico.name).resolve()
        shutil.copy2(src_ico, dest_ico)
        row_ico = StudioIconAsset(
            name=i_name,
            file_path=str(dest_ico),
            width=int(i_spec.get("width") or 0),
            height=int(i_spec.get("height") or 0),
            has_removed_bg=bool(i_spec.get("has_removed_bg", False)),
        )
        db.add(row_ico)
        db.flush()
        icon_id_by_name[i_name] = row_ico.id
        changed = True

    # 3. Seed bundled outro assets
    outros_root = settings.resolved_studio_outros_dir
    outro_id_by_name: dict[str, int] = {
        r.name: r.id for r in db.execute(select(StudioOutroAsset)).scalars().all()
    }
    for o_spec in manifest.get("outros") or []:
        o_name = str(o_spec.get("name") or "").strip()
        if not o_name or o_name in outro_id_by_name:
            continue
        src_out = bundle_dir / str(o_spec.get("file_rel") or "")
        if not src_out.is_file():
            continue
        dest_out = (outros_root / src_out.name).resolve()
        shutil.copy2(src_out, dest_out)
        row_out = StudioOutroAsset(
            name=o_name,
            file_path=str(dest_out),
            duration_seconds=o_spec.get("duration_seconds"),
            width=o_spec.get("width"),
            height=o_spec.get("height"),
            size_bytes=dest_out.stat().st_size,
        )
        db.add(row_out)
        db.flush()
        outro_id_by_name[o_name] = row_out.id
        changed = True

    # 4. Seed bundled presets (with remapped filter_id, outro_id, and overlay icon_id)
    existing_preset_names = set(db.execute(select(StudioPreset.name)).scalars().all())
    for p_spec in manifest.get("presets") or []:
        p_name = str(p_spec.get("name") or "").strip()
        if not p_name or p_name in existing_preset_names:
            continue

        flt_name = str(p_spec.get("filter_name") or "").strip()
        mapped_filter_id = filter_id_by_name.get(flt_name.lower()) if flt_name else None
        out_name = str(p_spec.get("outro_name") or "").strip()
        mapped_outro_id = outro_id_by_name.get(out_name) if out_name else None

        raw_overlays = p_spec.get("overlays") or []
        mapped_overlays: list[dict] = []
        for ov in raw_overlays:
            if not isinstance(ov, dict):
                continue
            ov_item = dict(ov)
            ov_icon_name = ov_item.pop("icon_name", None)
            if ov_icon_name:
                ov_item["icon_id"] = icon_id_by_name.get(str(ov_icon_name))
            mapped_overlays.append(ov_item)

        db.add(
            StudioPreset(
                name=p_name,
                description=p_spec.get("description"),
                filter_id=mapped_filter_id,
                filter_intensity=float(p_spec.get("filter_intensity", 100.0)),
                outro_id=mapped_outro_id,
                zoom_percent=float(p_spec.get("zoom_percent", 100.0)),
                offset_x_percent=float(p_spec.get("offset_x_percent", 0.0)),
                offset_y_percent=float(p_spec.get("offset_y_percent", 0.0)),
                background_mode=str(p_spec.get("background_mode") or "blur"),
                speed=float(p_spec.get("speed", 1.0)),
                enhance_mode=str(p_spec.get("enhance_mode") or "none"),
                enhance_strength=float(p_spec.get("enhance_strength", 40.0)),
                subtitle_enabled=bool(p_spec.get("subtitle_enabled", False)),
                subtitle_model=str(p_spec.get("subtitle_model") or "small.en"),
                subtitle_config_json=json.dumps(
                    p_spec.get("subtitle_config") or {}, ensure_ascii=False
                ),
                overlays_json=json.dumps(mapped_overlays, ensure_ascii=False),
                preview_video_path=None,
            )
        )
        existing_preset_names.add(p_name)
        changed = True

    if changed:
        db.commit()
    try:
        marker.write_text("v2\n", encoding="utf-8")
    except Exception:
        pass


def list_color_filters(
    db: Session,
    *,
    source_type: str | None = None,
    search: str | None = None,
) -> list[ColorFilterOut]:
    ensure_bundled_studio_defaults(db)
    stmt = select(StudioColorFilter)
    if source_type and source_type != "all":
        stmt = stmt.where(StudioColorFilter.source_type == source_type)
    rows = db.execute(stmt.order_by(desc(StudioColorFilter.source_type == "capcut_cache"), StudioColorFilter.name.asc())).scalars().all()
    if search and search.strip():
        q = search.strip().lower()
        rows = [r for r in rows if q in r.name.lower() or (r.category and q in r.category.lower())]
    return [_serialize_filter(r) for r in rows]


def scan_and_import_capcut_filters(db: Session, *, capcut_cache_dir_override: str | None = None) -> CapcutScanResultOut:
    ensure_builtin_filters(db)
    settings = get_settings()
    st_row = ensure_studio_settings(db)
    if capcut_cache_dir_override and capcut_cache_dir_override.strip():
        st_row.capcut_cache_dir = capcut_cache_dir_override.strip()
        db.commit()

    cache_dir = Path(st_row.capcut_cache_dir) if st_row.capcut_cache_dir else get_default_capcut_cache_dir()
    discovered, scanned_dirs, skipped_non_lut = scan_capcut_cached_filters(cache_dir)

    filters_root = settings.resolved_studio_filters_dir
    ref_img = ensure_sample_reference_image(settings.resolved_studio_previews_dir)

    imported_new = 0
    updated_existing = 0

    for item in discovered:
        existing = db.execute(
            select(StudioColorFilter).where(StudioColorFilter.capcut_effect_id == item.effect_id)
        ).scalar_one_or_none()
        was_bundled_upgrade = False
        if existing is None:
            existing = db.execute(
                select(StudioColorFilter).where(
                    func.lower(StudioColorFilter.name) == item.title.lower(),
                    StudioColorFilter.capcut_effect_id.is_(None),
                )
            ).scalar_one_or_none()
            was_bundled_upgrade = existing is not None

        slug = existing.slug if existing else _unique_slug(db, item.title, prefix="capcut")
        fdir = filters_root / slug
        fdir.mkdir(parents=True, exist_ok=True)
        cube_path = (fdir / "filter.cube").resolve()

        try:
            if item.lut_kind == "cube":
                lut_size = validate_and_save_cube_bytes(item.lut_source_path.read_bytes(), cube_path)
            else:
                lut_size = convert_capcut_png_lut_to_cube(
                    item.lut_source_path, cube_path, title=item.title, lut_size=33
                )
        except Exception:
            skipped_non_lut += 1
            continue

        # Save CapCut cover illustration locally (or generate LUT preview fallback if signed URL expired)
        cover_local: Path | None = (
            Path(existing.cover_local_path)
            if existing and existing.cover_local_path and Path(existing.cover_local_path).is_file()
            else None
        )
        if cover_local is None and item.cover_url:
            cover_local = download_cover_image(item.cover_url, fdir, stem="cover")
        if cover_local is None:
            fallback_cover = (fdir / "cover.jpg").resolve()
            try:
                apply_lut_to_image_ffmpeg(settings.ffmpeg_path, ref_img, cube_path, fallback_cover, intensity=100.0)
                cover_local = fallback_cover
            except Exception:
                cover_local = None

        if existing is None:
            db.add(
                StudioColorFilter(
                    name=item.title,
                    slug=slug,
                    source_type="capcut_cache",
                    capcut_effect_id=item.effect_id,
                    category=item.category,
                    is_vip_tag=item.is_vip_tag,
                    lut_cube_path=str(cube_path),
                    cover_local_path=str(cover_local) if cover_local else None,
                    lut_size=lut_size,
                )
            )
            imported_new += 1
        else:
            existing.name = item.title
            existing.source_type = "capcut_cache"
            existing.capcut_effect_id = item.effect_id
            existing.category = item.category
            existing.is_vip_tag = item.is_vip_tag
            existing.lut_cube_path = str(cube_path)
            existing.lut_size = lut_size
            if cover_local:
                existing.cover_local_path = str(cover_local)
            if was_bundled_upgrade:
                imported_new += 1
            else:
                updated_existing += 1

    db.commit()
    all_filters = list_color_filters(db)

    if not (cache_dir / "effect").is_dir():
        msg = f"Không tìm thấy thư mục CapCut Cache tại '{cache_dir}'. Hãy kiểm tra lại đường dẫn CapCut PC."
    elif len(discovered) == 0:
        msg = (
            f"Đã quét {scanned_dirs} thư mục effect nhưng chưa có filter màu nào được CapCut cache cục bộ. "
            "Hãy mở CapCut PC, bấm chọn tải các filter bạn thích rồi bấm Quét lại."
        )
    else:
        msg = (
            f"Quét thành công {len(discovered)} bộ filter màu CapCut đã cache "
            f"(thêm mới {imported_new}, cập nhật {updated_existing})."
        )

    return CapcutScanResultOut(
        capcut_cache_dir=str(cache_dir),
        scanned_effect_dirs=scanned_dirs,
        matched_capcut_filters=len(discovered),
        imported_new=imported_new,
        updated_existing=updated_existing,
        skipped_non_lut=skipped_non_lut,
        message=msg,
        filters=all_filters,
    )


def import_custom_filter(
    db: Session,
    *,
    name: str,
    category: str | None,
    lut_filename: str,
    lut_bytes: bytes,
    cover_filename: str | None = None,
    cover_bytes: bytes | None = None,
) -> ColorFilterOut:
    cleaned_name = name.strip()
    if not cleaned_name:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Tên filter không được để trống.")

    settings = get_settings()
    slug = _unique_slug(db, cleaned_name, prefix="custom")
    fdir = settings.resolved_studio_filters_dir / slug
    fdir.mkdir(parents=True, exist_ok=True)
    cube_path = (fdir / "filter.cube").resolve()

    ext = Path(lut_filename or "").suffix.lower()
    try:
        if ext == ".cube":
            lut_size = validate_and_save_cube_bytes(lut_bytes, cube_path)
        elif ext in (".png", ".jpg", ".jpeg", ".webp"):
            tmp_png = fdir / f"source{ext}"
            tmp_png.write_bytes(lut_bytes)
            lut_size = convert_capcut_png_lut_to_cube(tmp_png, cube_path, title=cleaned_name, lut_size=33)
            tmp_png.unlink(missing_ok=True)
        else:
            raise ValueError("Chỉ hỗ trợ file LUT định dạng .cube hoặc ảnh LUT .png (512x512 / 256x256).")
    except ValueError as exc:
        shutil.rmtree(fdir, ignore_errors=True)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    cover_path: Path | None = None
    if cover_bytes and len(cover_bytes) > 100:
        c_ext = Path(cover_filename or "cover.jpg").suffix.lower()
        if c_ext not in (".jpg", ".jpeg", ".png", ".webp"):
            c_ext = ".jpg"
        cover_path = (fdir / f"cover{c_ext}").resolve()
        cover_path.write_bytes(cover_bytes)
    else:
        ref_img = ensure_sample_reference_image(settings.resolved_studio_previews_dir)
        cover_path = (fdir / "cover.jpg").resolve()
        try:
            apply_lut_to_image_ffmpeg(settings.ffmpeg_path, ref_img, cube_path, cover_path, intensity=100.0)
        except Exception:
            shutil.copyfile(ref_img, cover_path)

    row = StudioColorFilter(
        name=cleaned_name,
        slug=slug,
        source_type="custom",
        capcut_effect_id=None,
        category=(category or "Custom LUT").strip() or "Custom LUT",
        is_vip_tag=False,
        lut_cube_path=str(cube_path),
        cover_local_path=str(cover_path) if cover_path else None,
        lut_size=lut_size,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _serialize_filter(row)


def get_filter_or_404(db: Session, filter_id: int) -> StudioColorFilter:
    row = db.execute(select(StudioColorFilter).where(StudioColorFilter.id == filter_id)).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy bộ filter màu.")
    return row


def delete_color_filter(db: Session, filter_id: int) -> None:
    row = get_filter_or_404(db, filter_id)
    if row.source_type == "builtin":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Không thể xóa filter mặc định có sẵn của hệ thống.",
        )
    fdir = Path(row.lut_cube_path).parent
    db.delete(row)
    db.commit()
    settings = get_settings()
    try:
        if fdir.resolve().is_relative_to(settings.resolved_studio_filters_dir.resolve()):
            shutil.rmtree(fdir, ignore_errors=True)
    except Exception:
        pass


def get_filter_cover_path(db: Session, filter_id: int) -> Path:
    row = get_filter_or_404(db, filter_id)
    if row.cover_local_path and Path(row.cover_local_path).is_file():
        return Path(row.cover_local_path)
    settings = get_settings()
    ref_img = ensure_sample_reference_image(settings.resolved_studio_previews_dir)
    out = Path(row.lut_cube_path).parent / "cover.jpg"
    try:
        apply_lut_to_image_ffmpeg(settings.ffmpeg_path, ref_img, Path(row.lut_cube_path), out, intensity=100.0)
        row.cover_local_path = str(out.resolve())
        db.commit()
        return out
    except Exception:
        return ref_img


def render_filter_preview_frame(
    db: Session,
    *,
    filter_id: int | None,
    video_path: str | None,
    intensity: float = 100.0,
) -> Path:
    """Return a JPEG frame (from a chosen video or default studio sample) with the selected LUT applied."""
    settings = get_settings()
    previews_dir = settings.resolved_studio_previews_dir

    if video_path and video_path.strip():
        src_img = media_service.get_video_thumbnail_path(db, video_path.strip())
    else:
        src_img = ensure_sample_reference_image(previews_dir)

    if filter_id is None or intensity <= 0.0:
        return src_img

    row = get_filter_or_404(db, filter_id)
    cube_path = Path(row.lut_cube_path)
    if not cube_path.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File LUT .cube không tồn tại trên đĩa.")

    cache_key = build_preview_cache_key(src_img, cube_path, intensity)
    cached_out = previews_dir / f"flt_{row.id}_{cache_key}.jpg"
    if cached_out.is_file() and cached_out.stat().st_size > 200:
        return cached_out

    try:
        return apply_lut_to_image_ffmpeg(
            settings.ffmpeg_path,
            src_img,
            cube_path,
            cached_out,
            intensity=intensity,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)) from exc


def render_video_frame_preview(
    db: Session,
    *,
    video_path: str | None,
    time_percent: float = 5.0,
) -> Path:
    """Return a cached JPEG frame extracted at `time_percent`% of the given video for live Canvas preview."""
    settings = get_settings()
    previews_dir = settings.resolved_studio_previews_dir

    if not video_path or not video_path.strip():
        return ensure_sample_reference_image(previews_dir)

    vp = Path(video_path.strip())
    if not vp.is_file():
        return ensure_sample_reference_image(previews_dir)

    pct = round(max(0.0, min(100.0, float(time_percent))), 1)
    st = vp.stat()
    key = hashlib.sha256(f"{vp.resolve()}|{st.st_mtime_ns}|{st.st_size}|{pct:.1f}".encode("utf-8")).hexdigest()[:16]
    cached_out = previews_dir / f"vframe_{key}.jpg"
    if cached_out.is_file() and cached_out.stat().st_size > 200:
        return cached_out

    meta = probe_video_metadata(vp, settings.ffprobe_path)
    dur = float(meta.duration_seconds or 0.0)
    extracted = extract_video_frame_at_percent(settings.ffmpeg_path, vp, dur, pct, cached_out)
    if extracted is not None:
        return extracted
    return media_service.get_video_thumbnail_path(db, str(vp))


# --- Icon Library ---


def _serialize_icon(row: StudioIconAsset) -> IconAssetOut:
    v = ""
    p = Path(row.file_path)
    if p.is_file():
        st = p.stat()
        v = f"?v={st.st_mtime_ns}_{st.st_size}"
    return IconAssetOut(
        id=row.id,
        name=row.name,
        file_path=row.file_path,
        width=row.width,
        height=row.height,
        has_removed_bg=row.has_removed_bg,
        image_url=f"/api/v1/studio/icons/{row.id}/image{v}",
        created_at=row.created_at,
    )


def list_icon_assets(db: Session) -> list[IconAssetOut]:
    ensure_bundled_studio_defaults(db)
    rows = db.execute(select(StudioIconAsset).order_by(desc(StudioIconAsset.id))).scalars().all()
    return [_serialize_icon(r) for r in rows]


async def upload_icon_asset(
    db: Session,
    *,
    name: str,
    raw_bytes: bytes,
    remove_bg: bool = False,
) -> IconAssetOut:
    cleaned = name.strip() or "Icon"
    if len(raw_bytes) < 32:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="File ảnh icon không hợp lệ.")
    settings = get_settings()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    filename = f"{slugify_filter(cleaned, 40)}_{stamp}.png"
    dest_path = (settings.resolved_studio_icons_dir / filename).resolve()

    try:
        w, h, removed = await asyncio.to_thread(
            process_and_save_icon, raw_bytes, dest_path, remove_bg=remove_bg
        )
    except Exception as exc:
        dest_path.unlink(missing_ok=True)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Không thể xử lý ảnh icon: {exc}",
        ) from exc

    row = StudioIconAsset(
        name=cleaned,
        file_path=str(dest_path),
        width=w,
        height=h,
        has_removed_bg=removed,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _serialize_icon(row)


def get_icon_image_path(db: Session, icon_id: int) -> Path:
    row = db.execute(select(StudioIconAsset).where(StudioIconAsset.id == icon_id)).scalar_one_or_none()
    if row is None or not Path(row.file_path).is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy icon.")
    return Path(row.file_path)


def delete_icon_asset(db: Session, icon_id: int) -> None:
    row = db.execute(select(StudioIconAsset).where(StudioIconAsset.id == icon_id)).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy icon.")
    p = Path(row.file_path)
    db.delete(row)
    db.commit()
    p.unlink(missing_ok=True)


# --- Video Outro Library ---


def _serialize_outro(row: StudioOutroAsset) -> OutroAssetOut:
    p = Path(row.file_path)
    ver = ""
    if p.is_file():
        st = p.stat()
        ver = f"&v={st.st_mtime_ns}_{st.st_size}"
    encoded_p = quote(str(p), safe="")
    return OutroAssetOut(
        id=row.id,
        name=row.name,
        file_path=row.file_path,
        duration_seconds=row.duration_seconds,
        width=row.width,
        height=row.height,
        size_bytes=row.size_bytes,
        thumbnail_url=f"/api/v1/media/videos/thumbnail?path={encoded_p}{ver}",
        stream_url=f"/api/v1/media/videos/stream?path={encoded_p}{ver}",
        created_at=row.created_at,
    )


def list_outro_assets(db: Session) -> list[OutroAssetOut]:
    ensure_bundled_studio_defaults(db)
    rows = db.execute(select(StudioOutroAsset).order_by(desc(StudioOutroAsset.id))).scalars().all()
    return [_serialize_outro(r) for r in rows]


def get_outro_or_404(db: Session, outro_id: int) -> StudioOutroAsset:
    row = db.execute(select(StudioOutroAsset).where(StudioOutroAsset.id == outro_id)).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy video Outro.")
    return row


ALLOWED_OUTRO_EXTS = (".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v")


def _probe_and_register_outro(
    db: Session,
    *,
    cleaned_name: str,
    dest: Path,
) -> OutroAssetOut:
    cfg = get_settings()
    meta = probe_video_metadata(dest, cfg.ffprobe_path, ffmpeg_path=cfg.ffmpeg_path)
    if meta.duration_seconds is None and meta.width is None:
        # Retry once after a short pause in case Windows Defender / Antivirus temporarily locked the new file
        time.sleep(0.35)
        meta = probe_video_metadata(dest, cfg.ffprobe_path, ffmpeg_path=cfg.ffmpeg_path)
    if meta.duration_seconds is None and meta.width is None:
        dest.unlink(missing_ok=True)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Không đọc được thông tin video từ file Outro vừa tải lên. "
                "Kiểm tra lại file có bị hỏng/thiếu luồng video không (thử chuyển sang .mp4 H.264) "
                "hoặc kiểm tra trình diệt virus có đang chặn ffmpeg/ffprobe."
            ),
        )

    row = StudioOutroAsset(
        name=cleaned_name,
        file_path=str(dest),
        duration_seconds=meta.duration_seconds,
        width=meta.width,
        height=meta.height,
        size_bytes=dest.stat().st_size,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _serialize_outro(row)


def upload_outro_asset(
    db: Session,
    *,
    name: str,
    original_filename: str,
    raw_bytes: bytes,
) -> OutroAssetOut:
    cleaned = name.strip() or Path(original_filename or "Outro").stem or "Outro"
    ext = Path(original_filename or ".mp4").suffix.lower()
    if ext not in ALLOWED_OUTRO_EXTS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Video Outro phải có định dạng .mp4, .mov, .mkv, .webm, .avi hoặc .m4v.",
        )
    if len(raw_bytes) < 512:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="File video Outro rỗng hoặc hỏng.")

    cfg = get_settings()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    dest = (cfg.resolved_studio_outros_dir / f"{slugify_filter(cleaned, 40)}_{stamp}{ext}").resolve()
    dest.write_bytes(raw_bytes)
    return _probe_and_register_outro(db, cleaned_name=cleaned, dest=dest)


def import_outro_from_path(
    db: Session,
    *,
    name: str,
    file_path: str,
) -> OutroAssetOut:
    """Import a local video file directly into the Outro library (avoids Chromium FormData limits/quirks)."""
    raw_clean = (file_path or "").strip().strip('"').strip("'")
    if not raw_clean:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Vui lòng chọn file video Outro hợp lệ.",
        )
    src = Path(raw_clean)
    if not src.is_absolute():
        src = (get_settings().resolved_media_dir / src).resolve()
    else:
        src = src.resolve()
    if not src.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Không tìm thấy file video Outro tại: '{src}'.",
        )
    ext = src.suffix.lower()
    if ext not in ALLOWED_OUTRO_EXTS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Video Outro phải có định dạng .mp4, .mov, .mkv, .webm, .avi hoặc .m4v.",
        )
    try:
        size = src.stat().st_size
    except OSError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Không đọc được file video Outro: {exc}",
        ) from exc
    if size < 512:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File video Outro rỗng hoặc hỏng (kích thước quá nhỏ).",
        )

    cleaned = (name or "").strip() or src.stem or "Outro"
    cfg = get_settings()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    dest = (cfg.resolved_studio_outros_dir / f"{slugify_filter(cleaned, 40)}_{stamp}{ext}").resolve()
    try:
        shutil.copy2(src, dest)
    except OSError as exc:
        dest.unlink(missing_ok=True)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Không sao chép được file Outro vào kho Studio: {exc}",
        ) from exc
    return _probe_and_register_outro(db, cleaned_name=cleaned, dest=dest)


def delete_outro_asset(db: Session, outro_id: int) -> None:
    row = get_outro_or_404(db, outro_id)
    p = Path(row.file_path)
    db.delete(row)
    db.commit()
    p.unlink(missing_ok=True)


# --- Studio Presets ---


def _parse_subtitle_cfg(raw_json: str | None) -> SubtitleConfigSchema:
    try:
        data = json.loads(raw_json or "{}")
        if isinstance(data, dict):
            return SubtitleConfigSchema(**data)
    except Exception:
        pass
    return SubtitleConfigSchema()


def _parse_overlays(raw_json: str | None) -> list[CanvasOverlayItem]:
    try:
        data = json.loads(raw_json or "[]")
        if isinstance(data, list):
            return [CanvasOverlayItem(**item) for item in data if isinstance(item, dict)]
    except Exception:
        pass
    return []


def _parse_export_cfg(raw_json: str | None) -> VideoEditExportConfigSchema:
    try:
        data = json.loads(raw_json or "{}")
        if isinstance(data, dict):
            return VideoEditExportConfigSchema(**data)
    except Exception:
        pass
    return VideoEditExportConfigSchema()


def _serialize_preset(db: Session, row: StudioPreset) -> StudioPresetOut:
    filter_name: str | None = None
    if row.filter_id is not None:
        filter_name = db.execute(
            select(StudioColorFilter.name).where(StudioColorFilter.id == row.filter_id)
        ).scalar_one_or_none()
    outro_name: str | None = None
    if row.outro_id is not None:
        outro_name = db.execute(
            select(StudioOutroAsset.name).where(StudioOutroAsset.id == row.outro_id)
        ).scalar_one_or_none()

    prev_path: str | None = None
    prev_thumb: str | None = None
    prev_stream: str | None = None
    prev_dur: float | None = None
    prev_size = 0
    if row.preview_video_path and Path(row.preview_video_path).is_file():
        p = Path(row.preview_video_path)
        st = p.stat()
        cfg = get_settings()
        meta = probe_video_metadata(p, cfg.ffprobe_path)
        encoded_p = quote(str(p), safe="")
        ver = f"{st.st_mtime_ns}_{st.st_size}"
        prev_path = str(p)
        prev_thumb = f"/api/v1/media/videos/thumbnail?path={encoded_p}&v={ver}"
        prev_stream = f"/api/v1/media/videos/stream?path={encoded_p}&v={ver}"
        prev_dur = meta.duration_seconds
        prev_size = st.st_size

    return StudioPresetOut(
        id=row.id,
        name=row.name,
        description=row.description,
        filter_id=row.filter_id,
        filter_name=filter_name,
        filter_intensity=row.filter_intensity,
        outro_id=row.outro_id,
        outro_name=outro_name,
        zoom_percent=row.zoom_percent,
        offset_x_percent=float(getattr(row, "offset_x_percent", 0.0) or 0.0),
        offset_y_percent=row.offset_y_percent,
        background_mode=row.background_mode,
        speed=row.speed,
        enhance_mode=row.enhance_mode,
        enhance_strength=row.enhance_strength,
        subtitle_enabled=row.subtitle_enabled,
        subtitle_model=row.subtitle_model,
        subtitle_config=_parse_subtitle_cfg(row.subtitle_config_json),
        overlays=_parse_overlays(row.overlays_json),
        export_config=_parse_export_cfg(getattr(row, "export_config_json", "{}")),
        preview_video_path=prev_path,
        preview_thumbnail_url=prev_thumb,
        preview_stream_url=prev_stream,
        preview_duration_seconds=prev_dur,
        preview_size_bytes=prev_size,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def list_presets(db: Session) -> list[StudioPresetOut]:
    ensure_bundled_studio_defaults(db)
    rows = db.execute(select(StudioPreset).order_by(desc(StudioPreset.updated_at), desc(StudioPreset.id))).scalars().all()
    return [_serialize_preset(db, r) for r in rows]


def get_preset_or_404(db: Session, preset_id: int) -> StudioPreset:
    row = db.execute(select(StudioPreset).where(StudioPreset.id == preset_id)).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy Preset.")
    return row


def get_preset_out(db: Session, preset_id: int) -> StudioPresetOut:
    return _serialize_preset(db, get_preset_or_404(db, preset_id))


def create_preset(db: Session, payload: StudioPresetCreate) -> StudioPresetOut:
    from app.modules.license.service import enforce_studio_feature_entitlements

    enforce_studio_feature_entitlements(
        db,
        subtitle_enabled=bool(payload.subtitle_enabled),
        enhance_mode=payload.enhance_mode or "none",
    )
    if payload.filter_id is not None:
        get_filter_or_404(db, payload.filter_id)
    if payload.outro_id is not None:
        get_outro_or_404(db, payload.outro_id)
    row = StudioPreset(
        name=payload.name.strip(),
        description=(payload.description or "").strip() or None,
        filter_id=payload.filter_id,
        filter_intensity=payload.filter_intensity,
        outro_id=payload.outro_id,
        zoom_percent=payload.zoom_percent,
        offset_x_percent=payload.offset_x_percent,
        offset_y_percent=payload.offset_y_percent,
        background_mode=payload.background_mode,
        speed=payload.speed,
        enhance_mode=payload.enhance_mode,
        enhance_strength=payload.enhance_strength,
        subtitle_enabled=payload.subtitle_enabled,
        subtitle_model=payload.subtitle_model,
        subtitle_config_json=payload.subtitle_config.model_dump_json(),
        overlays_json=json.dumps([o.model_dump() for o in payload.overlays], ensure_ascii=False),
        export_config_json=payload.export_config.model_dump_json(),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _serialize_preset(db, row)


def update_preset(db: Session, preset_id: int, payload: StudioPresetUpdate) -> StudioPresetOut:
    from app.modules.license.service import enforce_studio_feature_entitlements

    row = get_preset_or_404(db, preset_id)
    next_sub = row.subtitle_enabled if payload.subtitle_enabled is None else bool(payload.subtitle_enabled)
    next_enh = row.enhance_mode if payload.enhance_mode is None else payload.enhance_mode
    if (payload.subtitle_enabled is True and not row.subtitle_enabled) or (
        payload.enhance_mode is not None and payload.enhance_mode != row.enhance_mode
    ):
        enforce_studio_feature_entitlements(
            db,
            subtitle_enabled=next_sub,
            enhance_mode=next_enh or "none",
        )
    if payload.name is not None:
        row.name = payload.name.strip() or row.name
    if payload.description is not None:
        row.description = payload.description.strip() or None
    if payload.clear_filter:
        row.filter_id = None
    elif payload.filter_id is not None:
        get_filter_or_404(db, payload.filter_id)
        row.filter_id = payload.filter_id
    if payload.filter_intensity is not None:
        row.filter_intensity = payload.filter_intensity
    if payload.clear_outro:
        row.outro_id = None
    elif payload.outro_id is not None:
        get_outro_or_404(db, payload.outro_id)
        row.outro_id = payload.outro_id
    if payload.zoom_percent is not None:
        row.zoom_percent = payload.zoom_percent
    if payload.offset_x_percent is not None:
        row.offset_x_percent = payload.offset_x_percent
    if payload.offset_y_percent is not None:
        row.offset_y_percent = payload.offset_y_percent
    if payload.background_mode is not None:
        row.background_mode = payload.background_mode
    if payload.speed is not None:
        row.speed = payload.speed
    if payload.enhance_mode is not None:
        row.enhance_mode = payload.enhance_mode
    if payload.enhance_strength is not None:
        row.enhance_strength = payload.enhance_strength
    if payload.subtitle_enabled is not None:
        row.subtitle_enabled = payload.subtitle_enabled
    if payload.subtitle_model is not None:
        row.subtitle_model = payload.subtitle_model
    if payload.subtitle_config is not None:
        row.subtitle_config_json = payload.subtitle_config.model_dump_json()
    if payload.overlays is not None:
        row.overlays_json = json.dumps([o.model_dump() for o in payload.overlays], ensure_ascii=False)
    if payload.export_config is not None:
        row.export_config_json = payload.export_config.model_dump_json()
    db.commit()
    db.refresh(row)
    return _serialize_preset(db, row)


def duplicate_preset(db: Session, preset_id: int) -> StudioPresetOut:
    src = get_preset_or_404(db, preset_id)
    copy = StudioPreset(
        name=f"{src.name} (Copy)",
        description=src.description,
        filter_id=src.filter_id,
        filter_intensity=src.filter_intensity,
        outro_id=src.outro_id,
        zoom_percent=src.zoom_percent,
        offset_x_percent=float(getattr(src, "offset_x_percent", 0.0) or 0.0),
        offset_y_percent=src.offset_y_percent,
        background_mode=src.background_mode,
        speed=src.speed,
        enhance_mode=src.enhance_mode,
        enhance_strength=src.enhance_strength,
        subtitle_enabled=src.subtitle_enabled,
        subtitle_model=src.subtitle_model,
        subtitle_config_json=src.subtitle_config_json,
        overlays_json=src.overlays_json,
        export_config_json=getattr(src, "export_config_json", "{}") or "{}",
    )
    db.add(copy)
    db.commit()
    db.refresh(copy)
    return _serialize_preset(db, copy)


def delete_preset(db: Session, preset_id: int) -> None:
    row = get_preset_or_404(db, preset_id)
    old_preview = row.preview_video_path
    db.delete(row)
    db.commit()
    if old_preview:
        p = Path(old_preview)
        previews_root = get_settings().resolved_studio_outputs_dir / "preset_previews"
        try:
            if p.is_file() and p.resolve().is_relative_to(previews_root.resolve()):
                p.unlink(missing_ok=True)
        except Exception:
            pass


def _build_preset_preview_output_path(preset_id: int, preset_name: str) -> Path:
    cfg = get_settings()
    out_dir = cfg.resolved_studio_outputs_dir / "preset_previews"
    out_dir.mkdir(parents=True, exist_ok=True)
    return (out_dir / f"preset_{preset_id}_{slugify_filter(preset_name, 28)}_preview.mp4").resolve()


def _save_preset_preview_path(db: Session, preset_id: int, new_path: Path) -> None:
    row = db.execute(select(StudioPreset).where(StudioPreset.id == preset_id)).scalar_one_or_none()
    if row is None:
        return
    old_path = row.preview_video_path
    row.preview_video_path = str(new_path.resolve())
    db.commit()
    # Clean up stale differently-named preview file if preset was renamed
    if old_path and Path(old_path).resolve() != new_path.resolve():
        previews_root = get_settings().resolved_studio_outputs_dir / "preset_previews"
        try:
            op = Path(old_path)
            if op.is_file() and op.resolve().is_relative_to(previews_root.resolve()):
                op.unlink(missing_ok=True)
        except Exception:
            pass


def build_render_spec_from_preset(
    db: Session,
    preset: StudioPreset,
    *,
    max_duration_seconds: float | None = None,
    story_cover_path: Path | None = None,
) -> RenderPresetSpec:
    st = ensure_studio_settings(db)
    lut_path: Path | None = None
    if preset.filter_id is not None:
        flt = db.execute(
            select(StudioColorFilter).where(StudioColorFilter.id == preset.filter_id)
        ).scalar_one_or_none()
        if flt and Path(flt.lut_cube_path).is_file():
            lut_path = Path(flt.lut_cube_path)

    overlays = _parse_overlays(preset.overlays_json)
    icon_ids = {o.icon_id for o in overlays if o.kind == "icon" and o.icon_id is not None}
    icon_map: dict[int, Path] = {}
    if icon_ids:
        icons = db.execute(select(StudioIconAsset).where(StudioIconAsset.id.in_(icon_ids))).scalars().all()
        for ico in icons:
            if Path(ico.file_path).is_file():
                icon_map[ico.id] = Path(ico.file_path)

    outro_path: Path | None = None
    if preset.outro_id is not None:
        outro_row = db.execute(
            select(StudioOutroAsset).where(StudioOutroAsset.id == preset.outro_id)
        ).scalar_one_or_none()
        if outro_row and Path(outro_row.file_path).is_file():
            outro_path = Path(outro_row.file_path)

    return RenderPresetSpec(
        filter_cube_path=lut_path,
        filter_intensity=preset.filter_intensity,
        zoom_percent=preset.zoom_percent,
        offset_x_percent=float(getattr(preset, "offset_x_percent", 0.0) or 0.0),
        offset_y_percent=preset.offset_y_percent,
        background_mode=preset.background_mode,
        speed=preset.speed,
        enhance_mode=preset.enhance_mode,
        enhance_strength=preset.enhance_strength,
        subtitle_enabled=preset.subtitle_enabled,
        subtitle_model=preset.subtitle_model,
        subtitle_config=_parse_subtitle_cfg(preset.subtitle_config_json),
        overlays=overlays,
        export_config=_parse_export_cfg(getattr(preset, "export_config_json", "{}")),
        icon_paths_by_id=icon_map,
        story_cover_path=story_cover_path,
        outro_video_path=outro_path,
        realesrgan_bin_path=st.realesrgan_bin_path,
        use_nvenc=bool(st.use_nvenc),
        max_duration_seconds=max_duration_seconds,
    )


async def test_render_preset(
    db: Session,
    preset_id: int,
    payload: PresetTestRenderRequest,
    *,
    precomputed_words: list[WordTiming] | None = None,
) -> PresetTestRenderOut:
    preset = get_preset_or_404(db, preset_id)
    src_path = Path(payload.video_path.strip())
    if not src_path.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Không tìm thấy video mẫu tại '{src_path}'.",
        )

    cfg = get_settings()
    spec = build_render_spec_from_preset(
        db, preset, max_duration_seconds=payload.max_duration_seconds
    )

    out_path = _build_preset_preview_output_path(preset.id, preset.name)

    try:
        render_res = await asyncio.to_thread(
            render_video_with_preset,
            ffmpeg_path=cfg.ffmpeg_path,
            ffprobe_path=cfg.ffprobe_path,
            input_video=src_path,
            output_video=out_path,
            spec=spec,
            precomputed_words=precomputed_words,
        )
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    _save_preset_preview_path(db, preset.id, render_res.output_path)

    meta = probe_video_metadata(render_res.output_path, cfg.ffprobe_path)
    st_file = render_res.output_path.stat()
    encoded_p = quote(str(render_res.output_path), safe="")
    ver = f"{st_file.st_mtime_ns}_{st_file.st_size}"

    return PresetTestRenderOut(
        preset_id=preset.id,
        preset_name=preset.name,
        output_path=str(render_res.output_path),
        filename=render_res.output_path.name,
        duration_seconds=meta.duration_seconds,
        width=meta.width,
        height=meta.height,
        size_bytes=st_file.st_size,
        thumbnail_url=f"/api/v1/media/videos/thumbnail?path={encoded_p}&v={ver}",
        stream_url=f"/api/v1/media/videos/stream?path={encoded_p}&v={ver}",
        subtitle_segments_count=render_res.subtitle_segments_count,
        encoder_used=render_res.encoder_used,
        message=(
            f"Render thử Preset '{preset.name}' thành công ({render_res.encoder_used}, "
            f"{render_res.subtitle_segments_count} dòng phụ đề)."
        ),
    )


# --- Async Test-Render Progress Tracker ---

_test_render_jobs: dict[str, TestRenderJobOut] = {}
_test_render_tasks: set[asyncio.Task] = set()


def get_test_render_job(job_id: str) -> TestRenderJobOut:
    job = _test_render_jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy tiến trình render.")
    return job


async def _run_test_render_job(
    job_id: str,
    preset_id: int,
    payload: PresetTestRenderRequest,
    session_factory: sessionmaker | None = None,
) -> None:
    factory = session_factory or SessionLocal
    cfg = get_settings()

    def _on_progress(pct: float, msg: str) -> None:
        cur = _test_render_jobs.get(job_id)
        if cur is not None and cur.status == "running":
            cur.progress_percent = pct
            cur.progress_message = msg

    try:
        with factory() as db:
            preset = get_preset_or_404(db, preset_id)
            preset_name = preset.name
            src_path = Path(payload.video_path.strip())
            if not src_path.is_file():
                raise RuntimeError(f"Không tìm thấy video mẫu tại '{src_path}'.")
            spec = build_render_spec_from_preset(
                db, preset, max_duration_seconds=payload.max_duration_seconds
            )

        out_path = _build_preset_preview_output_path(preset_id, preset_name)

        render_res = await asyncio.to_thread(
            render_video_with_preset,
            ffmpeg_path=cfg.ffmpeg_path,
            ffprobe_path=cfg.ffprobe_path,
            input_video=src_path,
            output_video=out_path,
            spec=spec,
            on_progress=_on_progress,
        )

        with factory() as db_save:
            _save_preset_preview_path(db_save, preset_id, render_res.output_path)

        meta = probe_video_metadata(render_res.output_path, cfg.ffprobe_path)
        st_file = render_res.output_path.stat()
        encoded_p = quote(str(render_res.output_path), safe="")
        ver = f"{st_file.st_mtime_ns}_{st_file.st_size}"

        result_out = PresetTestRenderOut(
            preset_id=preset_id,
            preset_name=preset_name,
            output_path=str(render_res.output_path),
            filename=render_res.output_path.name,
            duration_seconds=meta.duration_seconds,
            width=meta.width,
            height=meta.height,
            size_bytes=st_file.st_size,
            thumbnail_url=f"/api/v1/media/videos/thumbnail?path={encoded_p}&v={ver}",
            stream_url=f"/api/v1/media/videos/stream?path={encoded_p}&v={ver}",
            subtitle_segments_count=render_res.subtitle_segments_count,
            encoder_used=render_res.encoder_used,
            message=(
                f"Render thử Preset '{preset_name}' thành công ({render_res.encoder_used}, "
                f"{render_res.subtitle_segments_count} dòng phụ đề)."
            ),
        )
        _test_render_jobs[job_id] = TestRenderJobOut(
            job_id=job_id,
            preset_id=preset_id,
            status="done",
            progress_percent=100.0,
            progress_message="Render hoàn tất!",
            result=result_out,
        )
    except Exception as exc:
        detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
        _test_render_jobs[job_id] = TestRenderJobOut(
            job_id=job_id,
            preset_id=preset_id,
            status="failed",
            progress_percent=_test_render_jobs.get(job_id, TestRenderJobOut(job_id=job_id, preset_id=preset_id, status="failed")).progress_percent,
            progress_message="Render thất bại.",
            error_message=str(detail),
            result=None,
        )


async def start_test_render_job(
    db: Session,
    preset_id: int,
    payload: PresetTestRenderRequest,
    *,
    inline: bool = False,
) -> TestRenderJobOut:
    get_preset_or_404(db, preset_id)
    src_path = Path(payload.video_path.strip())
    if not src_path.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Không tìm thấy video mẫu tại '{src_path}'.",
        )

    # Trim old completed entries so memory stays bounded
    if len(_test_render_jobs) > 40:
        for old_key in list(_test_render_jobs.keys())[:-20]:
            if _test_render_jobs[old_key].status != "running":
                _test_render_jobs.pop(old_key, None)

    job_id = uuid.uuid4().hex[:12]
    initial = TestRenderJobOut(
        job_id=job_id,
        preset_id=preset_id,
        status="running",
        progress_percent=1.0,
        progress_message="Đang khởi tạo tiến trình render...",
    )
    _test_render_jobs[job_id] = initial

    if inline:
        inline_factory = sessionmaker(bind=db.get_bind(), autoflush=False, autocommit=False)
        await _run_test_render_job(job_id, preset_id, payload, session_factory=inline_factory)
        return _test_render_jobs[job_id]

    task = asyncio.create_task(_run_test_render_job(job_id, preset_id, payload))
    _test_render_tasks.add(task)
    task.add_done_callback(_test_render_tasks.discard)
    return initial

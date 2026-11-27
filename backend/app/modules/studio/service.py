from pathlib import Path
import shutil
from fastapi import HTTPException, status
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.modules.media import service as media_service
from app.modules.studio.capcut_scanner import (
    download_cover_image,
    get_default_capcut_cache_dir,
    scan_capcut_cached_filters,
)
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
from app.modules.studio.models import StudioColorFilter, StudioSettings
from app.modules.studio.schemas import (
    CapcutScanResultOut,
    ColorFilterOut,
    StudioSettingsOut,
    StudioSettingsUpdate,
)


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
    cache_dir = Path(row.capcut_cache_dir) if row.capcut_cache_dir else get_default_capcut_cache_dir()
    return StudioSettingsOut(
        capcut_cache_dir=str(cache_dir),
        capcut_cache_exists=(cache_dir / "effect").is_dir() or cache_dir.is_dir(),
        updated_at=row.updated_at,
    )


def update_studio_settings(db: Session, payload: StudioSettingsUpdate) -> StudioSettingsOut:
    row = ensure_studio_settings(db)
    if payload.capcut_cache_dir is not None:
        cleaned = payload.capcut_cache_dir.strip()
        row.capcut_cache_dir = cleaned or str(get_default_capcut_cache_dir())
    db.commit()
    db.refresh(row)
    return get_studio_settings_out(db)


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


def list_color_filters(
    db: Session,
    *,
    source_type: str | None = None,
    search: str | None = None,
) -> list[ColorFilterOut]:
    ensure_builtin_filters(db)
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
            existing.category = item.category
            existing.is_vip_tag = item.is_vip_tag
            existing.lut_cube_path = str(cube_path)
            existing.lut_size = lut_size
            if cover_local:
                existing.cover_local_path = str(cover_local)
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

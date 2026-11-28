from datetime import datetime, timezone
from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class StudioSettings(Base):
    __tablename__ = "studio_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    capcut_cache_dir: Mapped[str | None] = mapped_column(Text, nullable=True)
    realesrgan_bin_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    whisper_model_default: Mapped[str] = mapped_column(String(32), default="small.en", nullable=False)
    use_nvenc: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class StudioColorFilter(Base):
    __tablename__ = "studio_color_filters"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    slug: Mapped[str] = mapped_column(String(180), unique=True, nullable=False, index=True)
    # "capcut_cache" | "custom" | "builtin"
    source_type: Mapped[str] = mapped_column(String(32), default="capcut_cache", nullable=False, index=True)
    capcut_effect_id: Mapped[str | None] = mapped_column(String(80), unique=True, nullable=True, index=True)
    category: Mapped[str | None] = mapped_column(String(100), nullable=True)
    is_vip_tag: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    lut_cube_path: Mapped[str] = mapped_column(Text, nullable=False)
    cover_local_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    lut_size: Mapped[int] = mapped_column(Integer, default=33, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class StudioIconAsset(Base):
    __tablename__ = "studio_icon_assets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    file_path: Mapped[str] = mapped_column(Text, nullable=False)
    width: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    height: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    has_removed_bg: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class StudioOutroAsset(Base):
    __tablename__ = "studio_outro_assets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    file_path: Mapped[str] = mapped_column(Text, nullable=False)
    duration_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class StudioPreset(Base):
    __tablename__ = "studio_presets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    filter_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("studio_color_filters.id", ondelete="SET NULL"), nullable=True, index=True
    )
    filter_intensity: Mapped[float] = mapped_column(Float, default=100.0, nullable=False)

    outro_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("studio_outro_assets.id", ondelete="SET NULL"), nullable=True, index=True
    )

    zoom_percent: Mapped[float] = mapped_column(Float, default=100.0, nullable=False)
    offset_y_percent: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    # "blur" | "black"
    background_mode: Mapped[str] = mapped_column(String(16), default="blur", nullable=False)
    speed: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)

    # "none" | "hd_fast" | "ai_realesrgan"
    enhance_mode: Mapped[str] = mapped_column(String(24), default="none", nullable=False)
    enhance_strength: Mapped[float] = mapped_column(Float, default=55.0, nullable=False)

    subtitle_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    subtitle_model: Mapped[str] = mapped_column(String(32), default="small.en", nullable=False)
    subtitle_config_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)

    overlays_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    preview_video_path: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

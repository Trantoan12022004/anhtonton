from datetime import datetime, timezone
from sqlalchemy import Boolean, DateTime, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class StudioSettings(Base):
    __tablename__ = "studio_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    capcut_cache_dir: Mapped[str | None] = mapped_column(Text, nullable=True)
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

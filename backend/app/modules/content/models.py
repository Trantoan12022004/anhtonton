from datetime import datetime, timezone
from sqlalchemy import DateTime, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class ContentItem(Base):
    """Warehouse item storing rendered/collected video paired with caption and chapter link."""

    __tablename__ = "content_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    video_path: Mapped[str] = mapped_column(Text, nullable=False)
    caption: Mapped[str] = mapped_column(Text, nullable=False, default="")
    first_chapter_url: Mapped[str] = mapped_column(Text, nullable=False, default="")

    source_reels_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_story_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    total_chapters: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cover_image_url: Mapped[str | None] = mapped_column(Text, nullable=True)

    preset_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    preset_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    batch_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)

    # option1_batch | option2_auto | manual
    origin_mode: Mapped[str] = mapped_column(
        String(32), nullable=False, default="manual", index=True
    )
    # ready | used | archived
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="ready", index=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False, index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

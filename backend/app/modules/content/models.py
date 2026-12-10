from datetime import datetime, timezone
from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class ContentProject(Base):
    """Logical folder/project grouping ContentItems and ContentSources."""

    __tablename__ = "content_projects"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False, index=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    color: Mapped[str] = mapped_column(String(24), nullable=False, default="#6366F1")
    # active | archived
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="active", index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False, index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class ContentSource(Base):
    """Parent content package (1 story/source -> 1 sample reference video + 0..N publishable videos)."""

    __tablename__ = "content_sources"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("content_projects.id", ondelete="SET NULL"), nullable=True, index=True
    )
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0, index=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    caption: Mapped[str] = mapped_column(Text, nullable=False, default="")
    first_chapter_url: Mapped[str] = mapped_column(Text, nullable=False, default="")

    source_reels_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_story_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    total_chapters: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cover_image_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Downloaded original Reels video stored strictly for side-by-side reference when attaching videos
    sample_video_path: Mapped[str | None] = mapped_column(Text, nullable=True)

    # option1_batch | option2_auto | type2_caption_only | manual
    origin_mode: Mapped[str] = mapped_column(
        String(32), nullable=False, default="type2_caption_only", index=True
    )
    # waiting_video | ready | used | archived
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="waiting_video", index=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False, index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class ContentItem(Base):
    """Warehouse item storing a publishable video paired with caption and chapter link.

    Enforces 1 Video = 1 Page: once published to a Page, `owner_page_id` locks this
    video permanently to that Page (only allowed to be reposted on the same Page).
    """

    __tablename__ = "content_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("content_projects.id", ondelete="SET NULL"), nullable=True, index=True
    )
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0, index=True)
    source_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("content_sources.id", ondelete="SET NULL"), nullable=True, index=True
    )
    owner_page_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("fb_pages.id", ondelete="SET NULL"), nullable=True, index=True
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    video_path: Mapped[str] = mapped_column(Text, nullable=False)
    original_video_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    caption: Mapped[str] = mapped_column(Text, nullable=False, default="")
    first_chapter_url: Mapped[str] = mapped_column(Text, nullable=False, default="")

    source_reels_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_story_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    total_chapters: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cover_image_url: Mapped[str | None] = mapped_column(Text, nullable=True)

    preset_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    preset_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    batch_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)

    # option1_batch | option2_auto | type2_caption_only | manual
    origin_mode: Mapped[str] = mapped_column(
        String(32), nullable=False, default="manual", index=True
    )
    # ready | used | archived
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="ready", index=True
    )
    posted_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False, index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

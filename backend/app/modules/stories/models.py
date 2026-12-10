from datetime import datetime, timezone
from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class StorySiteProfile(Base):
    __tablename__ = "story_site_profiles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    domain: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    parser_type: Mapped[str] = mapped_column(String(32), default="ai_recipe", nullable=False)
    recipe_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    learned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    stories: Mapped[list["ScrapedStory"]] = relationship(
        "ScrapedStory", back_populates="site_profile"
    )


class StoryCmsConfig(Base):
    __tablename__ = "story_cms_configs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    api_base_url: Mapped[str] = mapped_column(
        String(500), default="https://vmteasyaz.feji.io/api", nullable=False
    )
    website_domain: Mapped[str | None] = mapped_column(String(255), default="vmteasyaz.feji.io", nullable=True)
    encrypted_api_token: Mapped[str | None] = mapped_column(Text, nullable=True)
    masked_api_token: Mapped[str | None] = mapped_column(String(64), nullable=True)
    encrypted_upload_token: Mapped[str | None] = mapped_column(Text, nullable=True)
    masked_upload_token: Mapped[str | None] = mapped_column(String(64), nullable=True)

    default_author: Mapped[str | None] = mapped_column(String(120), nullable=True)
    default_category_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    default_tag_ids_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    story_output_dir: Mapped[str] = mapped_column(Text, nullable=False)

    ai_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    agy_model: Mapped[str | None] = mapped_column(String(100), nullable=True)
    auto_download_images: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    auto_translate_en: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    default_max_chapters: Mapped[int | None] = mapped_column(Integer, nullable=True)
    issue_sheet_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    issue_sheet_secret: Mapped[str | None] = mapped_column(Text, nullable=True)
    cms_provider: Mapped[str] = mapped_column(String(32), default="feji", nullable=False)
    feji_auth_mode: Mapped[str] = mapped_column(String(32), default="token", nullable=False)
    cms_login_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    encrypted_cms_password: Mapped[str | None] = mapped_column(Text, nullable=True)
    masked_cms_password: Mapped[str | None] = mapped_column(String(64), nullable=True)
    cms_target_site_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    cms_publish_status: Mapped[str] = mapped_column(String(32), default="published", nullable=False)
    cms_studio_chapter_mode: Mapped[str] = mapped_column(
        String(32), default="per_chapter_linked", nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class ScrapedStory(Base):
    __tablename__ = "scraped_stories"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    site_profile_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("story_site_profiles.id", ondelete="SET NULL"), nullable=True
    )
    source_url: Mapped[str] = mapped_column(Text, nullable=False)
    source_domain: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    parser_used: Mapped[str] = mapped_column(String(64), default="universal", nullable=False)
    detected_language: Mapped[str] = mapped_column(String(16), default="en", nullable=False)
    was_translated: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    title: Mapped[str] = mapped_column(String(500), default="Đang phân tích...", nullable=False)
    slug: Mapped[str] = mapped_column(String(255), default="", nullable=False, index=True)
    cover_image_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    cover_local_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    output_dir: Mapped[str | None] = mapped_column(Text, nullable=True)

    total_chapters: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="extracting", nullable=False, index=True)
    progress_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    ai_assisted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    cms_series_name: Mapped[str | None] = mapped_column(String(500), nullable=True)
    cms_series_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cms_series_slug: Mapped[str | None] = mapped_column(String(255), nullable=True)
    first_chapter_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    publication_json: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    site_profile: Mapped["StorySiteProfile | None"] = relationship(
        "StorySiteProfile", back_populates="stories"
    )
    chapters: Mapped[list["StoryChapter"]] = relationship(
        "StoryChapter",
        back_populates="story",
        cascade="all, delete-orphan",
        order_by="StoryChapter.chapter_number.asc()",
    )


class StoryChapter(Base):
    __tablename__ = "story_chapters"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    story_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("scraped_stories.id", ondelete="CASCADE"), nullable=False, index=True
    )
    chapter_number: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    source_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    content_elements_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    featured_image_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    content_hash: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    word_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    story: Mapped["ScrapedStory"] = relationship("ScrapedStory", back_populates="chapters")


class StorySiteIssue(Base):
    __tablename__ = "story_site_issues"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    domain: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    sample_url: Mapped[str] = mapped_column(Text, nullable=False)
    # "scrape_error" (auto-logged on scrape failure) | "missing_chapters" (user-reported)
    issue_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    # "manual" (cào tay) | "auto" (cào tự động / Auto Pipeline)
    source_mode: Mapped[str] = mapped_column(String(16), default="manual", nullable=False, index=True)

    story_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("scraped_stories.id", ondelete="SET NULL"), nullable=True, index=True
    )
    auto_item_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    story_title: Mapped[str | None] = mapped_column(String(500), nullable=True)
    parser_used: Mapped[str | None] = mapped_column(String(64), nullable=True)

    scraped_chapters: Mapped[int | None] = mapped_column(Integer, nullable=True)
    expected_chapters: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    user_note: Mapped[str | None] = mapped_column(Text, nullable=True)

    occurrence_count: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    is_fixed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    fixed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    fix_note: Mapped[str | None] = mapped_column(Text, nullable=True)

    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

from datetime import datetime, timezone
from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class AutoPostSettings(Base):
    __tablename__ = "auto_post_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    default_cooldown_hours: Mapped[float] = mapped_column(Float, default=5.0, nullable=False)
    default_top_views_limit: Mapped[int] = mapped_column(Integer, default=3, nullable=False)
    default_comment_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    default_comment_prefix: Mapped[str] = mapped_column(
        String(120), default="FULL STORY", nullable=False
    )
    # after_all | immediate
    default_comment_mode: Mapped[str] = mapped_column(
        String(24), default="after_all", nullable=False
    )
    default_is_ai_generated: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    default_strip_link_from_caption: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    delay_min_seconds: Mapped[int] = mapped_column(Integer, default=60, nullable=False)
    delay_max_seconds: Mapped[int] = mapped_column(Integer, default=120, nullable=False)
    comment_delay_min_seconds: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    comment_delay_max_seconds: Mapped[int] = mapped_column(Integer, default=60, nullable=False)
    max_posts_per_token_per_hour: Mapped[int] = mapped_column(Integer, default=8, nullable=False)
    # "round_robin" | "priority_failover" | "daily_single_token"
    token_distribution_mode: Mapped[str] = mapped_column(
        String(24), default="round_robin", nullable=False
    )
    # Number of distinct pages hitting Meta #368 consecutively on the same token before locking the token
    error_368_token_lock_threshold: Mapped[int] = mapped_column(Integer, default=2, nullable=False)
    auto_delete_suspended_pages: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    auto_set_avatar_on_first_post: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # "square_center" (720x720 center crop) | "original_frame" (raw 9:16 preview frame)
    avatar_crop_mode: Mapped[str] = mapped_column(String(32), default="square_center", nullable=False)
    avatar_delay_min_seconds: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    avatar_delay_max_seconds: Mapped[int] = mapped_column(Integer, default=60, nullable=False)
    proxy_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    encrypted_proxy_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    proxy_masked: Mapped[str | None] = mapped_column(String(255), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class AutoPostCampaign(Base):
    __tablename__ = "auto_post_campaigns"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    # normal | repost | top_views
    mode: Mapped[str] = mapped_column(String(32), default="normal", nullable=False, index=True)
    token_group_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("fb_token_groups.id", ondelete="SET NULL"), nullable=True, index=True
    )
    cooldown_hours: Mapped[float] = mapped_column(Float, default=5.0, nullable=False)
    comment_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    comment_prefix: Mapped[str] = mapped_column(String(120), default="FULL STORY", nullable=False)
    # after_all | immediate
    comment_mode: Mapped[str] = mapped_column(String(24), default="after_all", nullable=False)
    is_ai_generated: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    strip_link_from_caption: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # "daily_single_token" | "round_robin" | "priority_failover" (NULL -> fallback to AutoPostSettings)
    token_distribution_mode: Mapped[str | None] = mapped_column(String(24), nullable=True)
    delay_min_seconds: Mapped[int] = mapped_column(Integer, default=60, nullable=False)
    delay_max_seconds: Mapped[int] = mapped_column(Integer, default=120, nullable=False)

    scheduled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    # scheduled | queued | running | paused | completed | partial | failed | cancelled
    status: Mapped[str] = mapped_column(String(24), default="running", nullable=False, index=True)
    total_items: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    succeeded_items: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    failed_items: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    skipped_items: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False, index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    items: Mapped[list["AutoPostItem"]] = relationship(
        "AutoPostItem", back_populates="campaign", cascade="all, delete-orphan"
    )


class AutoPostItem(Base):
    __tablename__ = "auto_post_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    campaign_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("auto_post_campaigns.id", ondelete="CASCADE"), nullable=False, index=True
    )
    page_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("fb_pages.id", ondelete="CASCADE"), nullable=False, index=True
    )
    token_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("fb_tokens.id", ondelete="SET NULL"), nullable=True, index=True
    )
    content_item_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("content_items.id", ondelete="SET NULL"), nullable=True, index=True
    )
    source_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("content_sources.id", ondelete="SET NULL"), nullable=True, index=True
    )
    reel_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("fb_reels.id", ondelete="SET NULL"), nullable=True, index=True
    )

    video_path: Mapped[str] = mapped_column(Text, nullable=False)
    caption_used: Mapped[str] = mapped_column(Text, default="", nullable=False)
    first_chapter_url: Mapped[str] = mapped_column(Text, default="", nullable=False)
    comment_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_repost: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    # pending | uploading | published | failed | skipped
    status: Mapped[str] = mapped_column(String(24), default="pending", nullable=False, index=True)
    fb_reel_id: Mapped[str | None] = mapped_column(String(80), nullable=True, index=True)
    fb_post_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    permalink_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    comment_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    comment_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    avatar_updated: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    avatar_error: Mapped[str | None] = mapped_column(Text, nullable=True)

    # none | token_error | page_error | transient
    error_type: Mapped[str] = mapped_column(String(24), default="none", nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    campaign: Mapped["AutoPostCampaign"] = relationship("AutoPostCampaign", back_populates="items")

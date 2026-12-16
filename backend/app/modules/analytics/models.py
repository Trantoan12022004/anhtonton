from datetime import datetime, timezone
from sqlalchemy import BigInteger, Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class FbPageGroup(Base):
    __tablename__ = "fb_page_groups"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    description: Mapped[str | None] = mapped_column(String(500), nullable=True)
    color: Mapped[str] = mapped_column(String(32), default="#10b981", nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    page_states: Mapped[list["FbPageState"]] = relationship(
        "FbPageState", back_populates="page_group"
    )


class FbPageState(Base):
    __tablename__ = "fb_page_states"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    page_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("fb_pages.id", ondelete="CASCADE"), unique=True, nullable=False, index=True
    )
    page_group_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("fb_page_groups.id", ondelete="SET NULL"), nullable=True, index=True
    )

    # Page-level lock: "none" | "manual" | "post_cooldown"
    lock_type: Mapped[str] = mapped_column(String(32), default="none", nullable=False)
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    lock_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Cached aggregate KPIs for fast list rendering
    reels_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_reel_views: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    total_reel_engagements: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    views_delta_24h: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    viral_reels_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    page_group: Mapped["FbPageGroup | None"] = relationship(
        "FbPageGroup", back_populates="page_states"
    )


class FbPageSnapshot(Base):
    __tablename__ = "fb_page_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    page_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("fb_pages.id", ondelete="CASCADE"), nullable=False, index=True
    )
    captured_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False, index=True
    )
    followers_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    fan_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    reels_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_reel_views: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    total_reel_engagements: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)


class FbReel(Base):
    __tablename__ = "fb_reels"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    page_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("fb_pages.id", ondelete="CASCADE"), nullable=False, index=True
    )
    fb_reel_id: Mapped[str] = mapped_column(String(80), unique=True, nullable=False, index=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    permalink_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    thumbnail_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    length_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)

    views: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    plays: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    replays: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    reach: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    likes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    comments: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    shares: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    avg_watch_time_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    engagement_rate: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)

    views_delta_last: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    views_delta_24h: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    is_viral: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)

    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    snapshots: Mapped[list["FbReelSnapshot"]] = relationship(
        "FbReelSnapshot", back_populates="reel", cascade="all, delete-orphan"
    )


class FbReelSnapshot(Base):
    __tablename__ = "fb_reel_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    reel_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("fb_reels.id", ondelete="CASCADE"), nullable=False, index=True
    )
    captured_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False, index=True
    )
    views: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    plays: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    reach: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    likes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    comments: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    shares: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    avg_watch_time_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    reel: Mapped["FbReel"] = relationship("FbReel", back_populates="snapshots")


class AnalyticsSettings(Base):
    __tablename__ = "analytics_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    auto_sync_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    sync_interval_minutes: Mapped[int] = mapped_column(Integer, default=60, nullable=False)
    reels_limit_per_page: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    # "fast" (combined 1-call essential metrics) | "full" (all metrics + snapshots)
    default_sync_mode: Mapped[str] = mapped_column(String(16), default="fast", nullable=False)
    sync_per_token_concurrency: Mapped[int] = mapped_column(Integer, default=2, nullable=False)
    last_auto_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class AnalyticsSyncJob(Base):
    __tablename__ = "analytics_sync_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    trigger_type: Mapped[str] = mapped_column(String(20), default="manual", nullable=False)
    scope_label: Mapped[str] = mapped_column(String(200), default="Tất cả Fanpage", nullable=False)
    sync_mode: Mapped[str] = mapped_column(String(16), default="fast", nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="pending", nullable=False)
    total_pages: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    processed_pages: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    succeeded_pages: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    failed_pages: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    skipped_pages: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    current_page_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    error_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class FbPageRefreshJob(Base):
    __tablename__ = "fb_page_refresh_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # pending | running | completed | partial | failed | cancelled
    status: Mapped[str] = mapped_column(String(24), default="pending", nullable=False)
    # safe | ultra_safe
    pace_preset: Mapped[str] = mapped_column(String(24), default="safe", nullable=False)
    reset_avatar_flag: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    release_content_ownership: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    clear_cooldown_lock: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    remove_local_if_missing_on_fb: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    total_pages: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    processed_pages: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    succeeded_pages: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    failed_pages: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    skipped_pages: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    total_reels: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    deleted_reels: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    failed_reels: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    skipped_reels: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    current_page_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    current_token_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    results_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    error_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

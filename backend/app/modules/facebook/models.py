from datetime import datetime, timezone
from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class FbTokenGroup(Base):
    __tablename__ = "fb_token_groups"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    description: Mapped[str | None] = mapped_column(String(500), nullable=True)
    color: Mapped[str] = mapped_column(String(32), default="#6366f1", nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    tokens: Mapped[list["FbToken"]] = relationship("FbToken", back_populates="group")


class FbToken(Base):
    __tablename__ = "fb_tokens"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    group_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("fb_token_groups.id", ondelete="SET NULL"), nullable=True, index=True
    )
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    app_label: Mapped[str | None] = mapped_column(String(150), nullable=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    encrypted_token: Mapped[str] = mapped_column(Text, nullable=False)
    masked_token: Mapped[str] = mapped_column(String(64), nullable=False)

    fb_user_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    fb_user_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    granted_scopes_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)

    status: Mapped[str] = mapped_column(String(32), default="active", nullable=False)
    is_locked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    lock_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    lock_source: Mapped[str | None] = mapped_column(String(32), nullable=True)

    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Daily single-token Auto Post rotation tracking (GMT+7 calendar day YYYY-MM-DD)
    last_auto_post_date: Mapped[str | None] = mapped_column(String(10), nullable=True, index=True)
    last_auto_post_campaign_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_auto_post_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    post_check_status: Mapped[str] = mapped_column(String(32), default="untested", nullable=False)
    post_check_page_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    post_check_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    post_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    insights_check_status: Mapped[str] = mapped_column(String(32), default="untested", nullable=False)
    insights_check_page_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    insights_check_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    insights_sample_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    insights_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    group: Mapped["FbTokenGroup | None"] = relationship("FbTokenGroup", back_populates="tokens")
    page_links: Mapped[list["FbTokenPage"]] = relationship(
        "FbTokenPage", back_populates="token", cascade="all, delete-orphan"
    )


class FbPage(Base):
    __tablename__ = "fb_pages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    fb_page_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    category: Mapped[str | None] = mapped_column(String(255), nullable=True)
    avatar_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    avatar_auto_set_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    followers_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    fan_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    token_links: Mapped[list["FbTokenPage"]] = relationship(
        "FbTokenPage", back_populates="page", cascade="all, delete-orphan"
    )


class FbTokenPage(Base):
    __tablename__ = "fb_token_pages"
    __table_args__ = (UniqueConstraint("token_id", "page_id", name="uq_fb_token_page"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    token_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("fb_tokens.id", ondelete="CASCADE"), nullable=False, index=True
    )
    page_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("fb_pages.id", ondelete="CASCADE"), nullable=False, index=True
    )
    encrypted_page_access_token: Mapped[str] = mapped_column(Text, nullable=False)
    tasks_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    priority: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    token: Mapped["FbToken"] = relationship("FbToken", back_populates="page_links")
    page: Mapped["FbPage"] = relationship("FbPage", back_populates="token_links")


# --- Business Manager (BM Admin Center — Independent from Tab 1/2) ---


class FbBmConnection(Base):
    __tablename__ = "fb_bm_connections"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    business_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    business_name: Mapped[str] = mapped_column(String(255), nullable=False)

    admin_fb_user_id: Mapped[str] = mapped_column(String(64), nullable=False)
    admin_fb_user_name: Mapped[str] = mapped_column(String(255), nullable=False)
    admin_role: Mapped[str] = mapped_column(String(32), default="ADMIN", nullable=False)

    primary_app_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    primary_app_name: Mapped[str | None] = mapped_column(String(255), nullable=True)

    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    encrypted_token: Mapped[str] = mapped_column(Text, nullable=False)
    masked_token: Mapped[str] = mapped_column(String(64), nullable=False)
    granted_scopes_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)

    status: Mapped[str] = mapped_column(String(32), default="active", nullable=False)
    is_locked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    lock_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    apps: Mapped[list["FbBmApp"]] = relationship(
        "FbBmApp", back_populates="bm", cascade="all, delete-orphan"
    )
    system_users: Mapped[list["FbBmSystemUser"]] = relationship(
        "FbBmSystemUser", back_populates="bm", cascade="all, delete-orphan"
    )
    pages: Mapped[list["FbBmPage"]] = relationship(
        "FbBmPage", back_populates="bm", cascade="all, delete-orphan"
    )


class FbBmApp(Base):
    __tablename__ = "fb_bm_apps"
    __table_args__ = (UniqueConstraint("bm_id", "fb_app_id", name="uq_fb_bm_app"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    bm_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("fb_bm_connections.id", ondelete="CASCADE"), nullable=False, index=True
    )
    fb_app_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    ownership_type: Mapped[str] = mapped_column(String(32), default="owned", nullable=False)
    link: Mapped[str | None] = mapped_column(Text, nullable=True)
    icon_url: Mapped[str | None] = mapped_column(Text, nullable=True)

    encrypted_app_secret: Mapped[str | None] = mapped_column(Text, nullable=True)
    masked_app_secret: Mapped[str | None] = mapped_column(String(64), nullable=True)
    app_secret_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    assigned_users_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    bm: Mapped["FbBmConnection"] = relationship("FbBmConnection", back_populates="apps")


class FbBmSystemUser(Base):
    __tablename__ = "fb_bm_system_users"
    __table_args__ = (UniqueConstraint("bm_id", "fb_system_user_id", name="uq_fb_bm_system_user"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    bm_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("fb_bm_connections.id", ondelete="CASCADE"), nullable=False, index=True
    )
    fb_system_user_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(32), default="EMPLOYEE", nullable=False)
    meta_created_time: Mapped[str | None] = mapped_column(String(64), nullable=True)

    assigned_page_ids_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    assigned_app_ids_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    bm: Mapped["FbBmConnection"] = relationship("FbBmConnection", back_populates="system_users")


class FbBmPage(Base):
    __tablename__ = "fb_bm_pages"
    __table_args__ = (UniqueConstraint("bm_id", "fb_page_id", name="uq_fb_bm_page"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    bm_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("fb_bm_connections.id", ondelete="CASCADE"), nullable=False, index=True
    )
    fb_page_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    category: Mapped[str | None] = mapped_column(String(255), nullable=True)
    avatar_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    followers_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    fan_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    ownership_type: Mapped[str] = mapped_column(String(32), default="owned", nullable=False)

    # JSON list of {"user_id": "...", "tasks": [...]} discovered on BM
    assigned_users_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)

    # Local-only exclusion ("Loại" khỏi list BM sẵn sàng trong hệ thống, không gỡ trên BM thật)
    is_excluded: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    excluded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    excluded_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    bm: Mapped["FbBmConnection"] = relationship("FbBmConnection", back_populates="pages")


class FbTokenPageExclusion(Base):
    """Local exclusion list preventing re-sync of a Token from re-attaching a locally detached Page."""

    __tablename__ = "fb_token_page_exclusions"
    __table_args__ = (UniqueConstraint("token_id", "fb_page_id", name="uq_fb_token_page_exclusion"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    token_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("fb_tokens.id", ondelete="CASCADE"), nullable=False, index=True
    )
    fb_page_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    page_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    excluded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class FbPageDetachJob(Base):
    """Background job tracking safe sequential detachment of Pages from Tokens."""

    __tablename__ = "fb_page_detach_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # "meta_and_local" | "local_only"
    mode: Mapped[str] = mapped_column(String(24), default="meta_and_local", nullable=False)
    remove_from_bm: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # "safe" | "ultra_safe"
    pace_preset: Mapped[str] = mapped_column(String(24), default="safe", nullable=False)
    # "pending" | "running" | "completed" | "failed" | "cancelled"
    status: Mapped[str] = mapped_column(String(24), default="pending", nullable=False, index=True)
    total_items: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    processed_items: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    succeeded_items: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    failed_items: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    skipped_items: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    current_page_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    current_token_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    results_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    error_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class FbPageAssignJob(Base):
    """Background job tracking safe sequential assignment of Pages to System User Tokens."""

    __tablename__ = "fb_page_assign_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # "safe" | "ultra_safe"
    pace_preset: Mapped[str] = mapped_column(String(24), default="safe", nullable=False)
    tasks_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    # "pending" | "running" | "completed" | "failed" | "cancelled"
    status: Mapped[str] = mapped_column(String(24), default="pending", nullable=False, index=True)
    total_items: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    processed_items: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    succeeded_items: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    failed_items: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    skipped_items: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    current_page_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    current_token_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    results_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    error_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class FbTokenErrorLog(Base):
    """Persistent audit log of Token errors/locks and auto-purged suspended Pages."""

    __tablename__ = "fb_token_error_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # "page_suspended_purged" | "page_suspended_locked" | "page_access_lost" | "token_locked" | "page_error_368"
    event_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    # "autopost" | "analytics_sync" | "page_refresh" | "token_verify" | "manual"
    source: Mapped[str] = mapped_column(String(32), default="autopost", nullable=False, index=True)
    token_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("fb_tokens.id", ondelete="SET NULL"), nullable=True, index=True
    )
    token_name: Mapped[str | None] = mapped_column(String(150), nullable=True)
    fb_page_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    page_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    campaign_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    error_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_subcode: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_message: Mapped[str] = mapped_column(Text, default="", nullable=False)
    action_taken: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False, index=True
    )

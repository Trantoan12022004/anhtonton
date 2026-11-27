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
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    token: Mapped["FbToken"] = relationship("FbToken", back_populates="page_links")
    page: Mapped["FbPage"] = relationship("FbPage", back_populates="token_links")

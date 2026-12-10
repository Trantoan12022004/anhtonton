from datetime import datetime, timezone
from sqlalchemy import DateTime, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class LicenseState(Base):
    __tablename__ = "license_state"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    machine_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    device_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="unlicensed")

    plan_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    plan_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    plan_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tier: Mapped[str | None] = mapped_column(String(32), nullable=True)
    entitlements_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    sig_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    user_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    contact: Mapped[str | None] = mapped_column(String(255), nullable=True)
    user_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    admin_note: Mapped[str | None] = mapped_column(Text, nullable=True)

    requested_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    activated_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    expires_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    revoked_at: Mapped[str | None] = mapped_column(String(64), nullable=True)

    pending_renewal_plan: Mapped[str | None] = mapped_column(String(64), nullable=True)
    pending_renewal_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    pending_renewal_at: Mapped[str | None] = mapped_column(String(64), nullable=True)

    last_verified_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_server_time: Mapped[str | None] = mapped_column(String(64), nullable=True)
    server_signature: Mapped[str | None] = mapped_column(String(128), nullable=True)
    local_integrity_sig: Mapped[str | None] = mapped_column(String(128), nullable=True)

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=_utcnow,
        onupdate=_utcnow,
        nullable=False,
    )


class LicenseUsageDaily(Base):
    __tablename__ = "license_usage_daily"
    __table_args__ = (
        UniqueConstraint("date_vn", "machine_id", name="uq_license_usage_date_machine"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    date_vn: Mapped[str] = mapped_column(String(10), index=True, nullable=False)
    machine_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    auto_reels_links: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    auto_reels_jobs: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    stories_scraped: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    videos_rendered: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=_utcnow,
        onupdate=_utcnow,
        nullable=False,
    )

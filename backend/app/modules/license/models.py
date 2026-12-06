from datetime import datetime, timezone
from sqlalchemy import DateTime, Integer, String, Text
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

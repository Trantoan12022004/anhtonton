"""add license_state table

Revision ID: j0a1b2c3d4e5
Revises: i9a0b1c2d3e4
Create Date: 2026-12-06 15:30:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "j0a1b2c3d4e5"
down_revision: Union[str, Sequence[str], None] = "i9a0b1c2d3e4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "license_state" not in existing_tables:
        op.create_table(
            "license_state",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("machine_id", sa.String(64), nullable=False, server_default=""),
            sa.Column("device_name", sa.String(255), nullable=False, server_default=""),
            sa.Column("status", sa.String(32), nullable=False, server_default="unlicensed"),
            sa.Column("plan_code", sa.String(64), nullable=True),
            sa.Column("plan_name", sa.String(128), nullable=True),
            sa.Column("plan_days", sa.Integer(), nullable=True),
            sa.Column("user_name", sa.String(255), nullable=True),
            sa.Column("contact", sa.String(255), nullable=True),
            sa.Column("user_note", sa.Text(), nullable=True),
            sa.Column("admin_note", sa.Text(), nullable=True),
            sa.Column("requested_at", sa.String(64), nullable=True),
            sa.Column("activated_at", sa.String(64), nullable=True),
            sa.Column("expires_at", sa.String(64), nullable=True),
            sa.Column("revoked_at", sa.String(64), nullable=True),
            sa.Column("pending_renewal_plan", sa.String(64), nullable=True),
            sa.Column("pending_renewal_days", sa.Integer(), nullable=True),
            sa.Column("pending_renewal_at", sa.String(64), nullable=True),
            sa.Column("last_verified_at", sa.String(64), nullable=True),
            sa.Column("last_server_time", sa.String(64), nullable=True),
            sa.Column("server_signature", sa.String(128), nullable=True),
            sa.Column("local_integrity_sig", sa.String(128), nullable=True),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "license_state" in set(inspector.get_table_names()):
        op.drop_table("license_state")

"""add sync_state table for 1-folder Google Drive auto-sync

Revision ID: d4e5f6a7b8c9
Revises: c3d4e5f6a7b8
Create Date: 2026-12-04 14:10:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d4e5f6a7b8c9"
down_revision: Union[str, Sequence[str], None] = "c3d4e5f6a7b8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    existing_tables = set(inspector.get_table_names())

    if "sync_state" not in existing_tables:
        op.create_table(
            "sync_state",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("sync_dir", sa.Text(), nullable=True),
            sa.Column("device_name", sa.String(length=120), nullable=False),
            sa.Column("auto_sync_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("last_synced_revision", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_sync_direction", sa.String(length=16), nullable=True),
            sa.Column("last_error", sa.Text(), nullable=True),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id"),
        )


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    existing_tables = set(inspector.get_table_names())

    if "sync_state" in existing_tables:
        op.drop_table("sync_state")

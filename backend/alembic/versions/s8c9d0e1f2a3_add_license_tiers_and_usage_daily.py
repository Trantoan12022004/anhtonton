"""add license tiers and daily usage tracking

Revision ID: s8c9d0e1f2a3
Revises: r7b8c9d0e1f2
Create Date: 2026-12-10 14:40:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "s8c9d0e1f2a3"
down_revision: Union[str, Sequence[str], None] = "r7b8c9d0e1f2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _col_names(inspector: sa.Inspector, table: str) -> set[str]:
    if table not in set(inspector.get_table_names()):
        return set()
    return {c["name"] for c in inspector.get_columns(table)}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "license_state" in existing_tables:
        cols = _col_names(inspector, "license_state")
        if "tier" not in cols:
            op.add_column("license_state", sa.Column("tier", sa.String(length=32), nullable=True))
        if "entitlements_json" not in cols:
            op.add_column("license_state", sa.Column("entitlements_json", sa.Text(), nullable=True))
        if "sig_version" not in cols:
            op.add_column(
                "license_state",
                sa.Column("sig_version", sa.Integer(), nullable=False, server_default="1"),
            )

    if "license_usage_daily" not in existing_tables:
        op.create_table(
            "license_usage_daily",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("date_vn", sa.String(length=10), nullable=False),
            sa.Column("machine_id", sa.String(length=64), nullable=False),
            sa.Column("auto_reels_links", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("auto_reels_jobs", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("stories_scraped", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("videos_rendered", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("date_vn", "machine_id", name="uq_license_usage_date_machine"),
        )
        op.create_index(
            op.f("ix_license_usage_daily_date_vn"),
            "license_usage_daily",
            ["date_vn"],
            unique=False,
        )
        op.create_index(
            op.f("ix_license_usage_daily_machine_id"),
            "license_usage_daily",
            ["machine_id"],
            unique=False,
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "license_usage_daily" in existing_tables:
        op.drop_index(op.f("ix_license_usage_daily_machine_id"), table_name="license_usage_daily")
        op.drop_index(op.f("ix_license_usage_daily_date_vn"), table_name="license_usage_daily")
        op.drop_table("license_usage_daily")

    if "license_state" in existing_tables:
        cols = _col_names(inspector, "license_state")
        if "sig_version" in cols:
            op.drop_column("license_state", "sig_version")
        if "entitlements_json" in cols:
            op.drop_column("license_state", "entitlements_json")
        if "tier" in cols:
            op.drop_column("license_state", "tier")

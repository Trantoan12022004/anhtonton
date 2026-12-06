"""add fb_token_page_exclusions and fb_page_detach_jobs tables

Revision ID: l2c3d4e5f6a7
Revises: k1b2c3d4e5f6
Create Date: 2026-12-06 18:05:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "l2c3d4e5f6a7"
down_revision: Union[str, Sequence[str], None] = "k1b2c3d4e5f6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "fb_token_page_exclusions" not in existing_tables:
        op.create_table(
            "fb_token_page_exclusions",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("token_id", sa.Integer(), nullable=False),
            sa.Column("fb_page_id", sa.String(length=64), nullable=False),
            sa.Column("page_name", sa.String(length=255), nullable=True),
            sa.Column("reason", sa.Text(), nullable=True),
            sa.Column("excluded_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["token_id"], ["fb_tokens.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("token_id", "fb_page_id", name="uq_fb_token_page_exclusion"),
        )
        op.create_index(
            "ix_fb_token_page_exclusions_token_id",
            "fb_token_page_exclusions",
            ["token_id"],
            unique=False,
        )
        op.create_index(
            "ix_fb_token_page_exclusions_fb_page_id",
            "fb_token_page_exclusions",
            ["fb_page_id"],
            unique=False,
        )

    if "fb_page_detach_jobs" not in existing_tables:
        op.create_table(
            "fb_page_detach_jobs",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("mode", sa.String(length=24), nullable=False, server_default="meta_and_local"),
            sa.Column("pace_preset", sa.String(length=24), nullable=False, server_default="safe"),
            sa.Column("status", sa.String(length=24), nullable=False, server_default="pending"),
            sa.Column("total_items", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("processed_items", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("succeeded_items", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("failed_items", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("skipped_items", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("current_page_name", sa.String(length=255), nullable=True),
            sa.Column("current_token_name", sa.String(length=255), nullable=True),
            sa.Column("results_json", sa.Text(), nullable=False, server_default="[]"),
            sa.Column("error_summary", sa.Text(), nullable=True),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index(
            "ix_fb_page_detach_jobs_status",
            "fb_page_detach_jobs",
            ["status"],
            unique=False,
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "fb_page_detach_jobs" in existing_tables:
        op.drop_index("ix_fb_page_detach_jobs_status", table_name="fb_page_detach_jobs")
        op.drop_table("fb_page_detach_jobs")

    if "fb_token_page_exclusions" in existing_tables:
        op.drop_index("ix_fb_token_page_exclusions_fb_page_id", table_name="fb_token_page_exclusions")
        op.drop_index("ix_fb_token_page_exclusions_token_id", table_name="fb_token_page_exclusions")
        op.drop_table("fb_token_page_exclusions")

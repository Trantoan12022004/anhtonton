"""add remove_from_bm on fb_page_detach_jobs and create fb_page_assign_jobs

Revision ID: n4e5f6a7b8c9
Revises: m3d4e5f6a7b8
Create Date: 2026-12-07 17:52:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "n4e5f6a7b8c9"
down_revision: Union[str, Sequence[str], None] = "m3d4e5f6a7b8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _col_names(inspector: sa.Inspector, table: str) -> set[str]:
    if table not in inspector.get_table_names():
        return set()
    return {c["name"] for c in inspector.get_columns(table)}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    # 1. fb_page_detach_jobs.remove_from_bm
    detach_cols = _col_names(inspector, "fb_page_detach_jobs")
    if "fb_page_detach_jobs" in existing_tables and "remove_from_bm" not in detach_cols:
        op.add_column(
            "fb_page_detach_jobs",
            sa.Column(
                "remove_from_bm",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            ),
        )

    # 2. fb_page_assign_jobs
    if "fb_page_assign_jobs" not in existing_tables:
        op.create_table(
            "fb_page_assign_jobs",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("pace_preset", sa.String(length=24), nullable=False, server_default="safe"),
            sa.Column("tasks_json", sa.Text(), nullable=False, server_default="[]"),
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
        op.create_index("ix_fb_page_assign_jobs_status", "fb_page_assign_jobs", ["status"])


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "fb_page_assign_jobs" in existing_tables:
        op.drop_index("ix_fb_page_assign_jobs_status", table_name="fb_page_assign_jobs")
        op.drop_table("fb_page_assign_jobs")

    detach_cols = _col_names(inspector, "fb_page_detach_jobs")
    if "fb_page_detach_jobs" in existing_tables and "remove_from_bm" in detach_cols:
        with op.batch_alter_table("fb_page_detach_jobs") as batch_op:
            batch_op.drop_column("remove_from_bm")

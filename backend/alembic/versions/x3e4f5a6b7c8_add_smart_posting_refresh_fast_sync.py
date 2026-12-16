"""add smart posting, page refresh jobs, and fast analytics sync fields

Revision ID: x3e4f5a6b7c8
Revises: w2d3e4f5a6b7
Create Date: 2026-12-16 23:40:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "x3e4f5a6b7c8"
down_revision: Union[str, Sequence[str], None] = "w2d3e4f5a6b7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _col_names(inspector: sa.Inspector, table: str) -> set[str]:
    if table not in set(inspector.get_table_names()):
        return set()
    return {c["name"] for c in inspector.get_columns(table)}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    # 1. auto_post_settings: token distribution mode & #368 token lock threshold
    if "auto_post_settings" in tables:
        cols = _col_names(inspector, "auto_post_settings")
        if "token_distribution_mode" not in cols:
            op.add_column(
                "auto_post_settings",
                sa.Column(
                    "token_distribution_mode",
                    sa.String(length=24),
                    nullable=False,
                    server_default="round_robin",
                ),
            )
        if "error_368_token_lock_threshold" not in cols:
            op.add_column(
                "auto_post_settings",
                sa.Column(
                    "error_368_token_lock_threshold",
                    sa.Integer(),
                    nullable=False,
                    server_default="2",
                ),
            )

    # 2. analytics_settings: default_sync_mode & sync_per_token_concurrency
    if "analytics_settings" in tables:
        cols = _col_names(inspector, "analytics_settings")
        if "default_sync_mode" not in cols:
            op.add_column(
                "analytics_settings",
                sa.Column(
                    "default_sync_mode",
                    sa.String(length=16),
                    nullable=False,
                    server_default="fast",
                ),
            )
        if "sync_per_token_concurrency" not in cols:
            op.add_column(
                "analytics_settings",
                sa.Column(
                    "sync_per_token_concurrency",
                    sa.Integer(),
                    nullable=False,
                    server_default="2",
                ),
            )

    # 3. analytics_sync_jobs: sync_mode
    if "analytics_sync_jobs" in tables:
        cols = _col_names(inspector, "analytics_sync_jobs")
        if "sync_mode" not in cols:
            op.add_column(
                "analytics_sync_jobs",
                sa.Column(
                    "sync_mode",
                    sa.String(length=16),
                    nullable=False,
                    server_default="fast",
                ),
            )

    # 4. fb_page_refresh_jobs: background bulk page refresh (delete all Reels + reset state)
    if "fb_page_refresh_jobs" not in tables:
        op.create_table(
            "fb_page_refresh_jobs",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("status", sa.String(length=24), nullable=False, server_default="pending"),
            sa.Column("pace_preset", sa.String(length=24), nullable=False, server_default="safe"),
            sa.Column("reset_avatar_flag", sa.Boolean(), nullable=False, server_default=sa.text("0")),
            sa.Column(
                "release_content_ownership", sa.Boolean(), nullable=False, server_default=sa.text("0")
            ),
            sa.Column("clear_cooldown_lock", sa.Boolean(), nullable=False, server_default=sa.text("1")),
            sa.Column(
                "remove_local_if_missing_on_fb", sa.Boolean(), nullable=False, server_default=sa.text("1")
            ),
            sa.Column("total_pages", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("processed_pages", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("succeeded_pages", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("failed_pages", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("skipped_pages", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("total_reels", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("deleted_reels", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("failed_reels", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("skipped_reels", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("current_page_name", sa.String(length=255), nullable=True),
            sa.Column("current_token_name", sa.String(length=255), nullable=True),
            sa.Column("results_json", sa.Text(), nullable=False, server_default="[]"),
            sa.Column("error_summary", sa.Text(), nullable=True),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.text("CURRENT_TIMESTAMP"),
            ),
        )


def downgrade() -> None:
    pass

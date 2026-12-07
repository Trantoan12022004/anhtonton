"""add page avatar tracking, autopost avatar settings, and fb_page_rename_jobs

Revision ID: m3d4e5f6a7b8
Revises: l2c3d4e5f6a7
Create Date: 2026-12-07 15:18:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "m3d4e5f6a7b8"
down_revision: Union[str, Sequence[str], None] = "l2c3d4e5f6a7"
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

    # 1. fb_pages.avatar_auto_set_at
    fb_page_cols = _col_names(inspector, "fb_pages")
    if "fb_pages" in existing_tables and "avatar_auto_set_at" not in fb_page_cols:
        op.add_column(
            "fb_pages",
            sa.Column("avatar_auto_set_at", sa.DateTime(timezone=True), nullable=True),
        )

    # 2. auto_post_settings avatar fields
    ap_set_cols = _col_names(inspector, "auto_post_settings")
    if "auto_post_settings" in existing_tables:
        if "auto_set_avatar_on_first_post" not in ap_set_cols:
            op.add_column(
                "auto_post_settings",
                sa.Column(
                    "auto_set_avatar_on_first_post",
                    sa.Boolean(),
                    nullable=False,
                    server_default=sa.true(),
                ),
            )
        if "avatar_crop_mode" not in ap_set_cols:
            op.add_column(
                "auto_post_settings",
                sa.Column(
                    "avatar_crop_mode",
                    sa.String(length=32),
                    nullable=False,
                    server_default="square_center",
                ),
            )
        if "avatar_delay_min_seconds" not in ap_set_cols:
            op.add_column(
                "auto_post_settings",
                sa.Column(
                    "avatar_delay_min_seconds",
                    sa.Integer(),
                    nullable=False,
                    server_default="30",
                ),
            )
        if "avatar_delay_max_seconds" not in ap_set_cols:
            op.add_column(
                "auto_post_settings",
                sa.Column(
                    "avatar_delay_max_seconds",
                    sa.Integer(),
                    nullable=False,
                    server_default="60",
                ),
            )

    # 3. auto_post_items avatar tracking
    ap_item_cols = _col_names(inspector, "auto_post_items")
    if "auto_post_items" in existing_tables:
        if "avatar_updated" not in ap_item_cols:
            op.add_column(
                "auto_post_items",
                sa.Column(
                    "avatar_updated",
                    sa.Boolean(),
                    nullable=False,
                    server_default=sa.false(),
                ),
            )
        if "avatar_error" not in ap_item_cols:
            op.add_column(
                "auto_post_items",
                sa.Column("avatar_error", sa.Text(), nullable=True),
            )

    # 4. fb_page_rename_jobs table
    if "fb_page_rename_jobs" not in existing_tables:
        op.create_table(
            "fb_page_rename_jobs",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("status", sa.String(length=24), nullable=False, server_default="pending"),
            sa.Column("template_prefix", sa.String(length=200), nullable=True),
            sa.Column("start_number", sa.Integer(), nullable=True),
            sa.Column("step", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("delay_min_seconds", sa.Integer(), nullable=False, server_default="5"),
            sa.Column("delay_max_seconds", sa.Integer(), nullable=False, server_default="12"),
            sa.Column("total_pages", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("processed_pages", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("succeeded_pages", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("failed_pages", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("skipped_pages", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("current_page_name", sa.String(length=255), nullable=True),
            sa.Column("results_json", sa.Text(), nullable=False, server_default="[]"),
            sa.Column("error_summary", sa.Text(), nullable=True),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_fb_page_rename_jobs_status", "fb_page_rename_jobs", ["status"])


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "fb_page_rename_jobs" in existing_tables:
        op.drop_index("ix_fb_page_rename_jobs_status", table_name="fb_page_rename_jobs")
        op.drop_table("fb_page_rename_jobs")

    ap_item_cols = _col_names(inspector, "auto_post_items")
    if "avatar_error" in ap_item_cols:
        op.drop_column("auto_post_items", "avatar_error")
    if "avatar_updated" in ap_item_cols:
        op.drop_column("auto_post_items", "avatar_updated")

    ap_set_cols = _col_names(inspector, "auto_post_settings")
    for col in (
        "avatar_delay_max_seconds",
        "avatar_delay_min_seconds",
        "avatar_crop_mode",
        "auto_set_avatar_on_first_post",
    ):
        if col in ap_set_cols:
            op.drop_column("auto_post_settings", col)

    fb_page_cols = _col_names(inspector, "fb_pages")
    if "avatar_auto_set_at" in fb_page_cols:
        op.drop_column("fb_pages", "avatar_auto_set_at")

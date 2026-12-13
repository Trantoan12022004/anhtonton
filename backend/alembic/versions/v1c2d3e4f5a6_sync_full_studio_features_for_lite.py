"""sync full studio features for lite (proxy, auto-avatar, ai label, page detach/assign, preset export config)

Revision ID: v1c2d3e4f5a6
Revises: u0b1c2d3e4f5
Create Date: 2026-12-14 00:20:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "v1c2d3e4f5a6"
down_revision: Union[str, Sequence[str], None] = "u0b1c2d3e4f5"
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

    # 1. fb_token_page_exclusions
    if "fb_token_page_exclusions" not in tables:
        op.create_table(
            "fb_token_page_exclusions",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column(
                "token_id",
                sa.Integer(),
                sa.ForeignKey("fb_tokens.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("fb_page_id", sa.String(length=64), nullable=False),
            sa.Column("page_name", sa.String(length=255), nullable=True),
            sa.Column("reason", sa.Text(), nullable=True),
            sa.Column("excluded_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("token_id", "fb_page_id", name="uq_fb_token_page_exclusion"),
        )
        op.create_index("ix_fb_token_page_exclusions_token_id", "fb_token_page_exclusions", ["token_id"])
        op.create_index("ix_fb_token_page_exclusions_fb_page_id", "fb_token_page_exclusions", ["fb_page_id"])

    # 2. fb_page_detach_jobs
    if "fb_page_detach_jobs" not in tables:
        op.create_table(
            "fb_page_detach_jobs",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("mode", sa.String(length=24), nullable=False, server_default="meta_and_local"),
            sa.Column("remove_from_bm", sa.Boolean(), nullable=False, server_default=sa.text("0")),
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
        )
        op.create_index("ix_fb_page_detach_jobs_status", "fb_page_detach_jobs", ["status"])
    else:
        detach_cols = _col_names(inspector, "fb_page_detach_jobs")
        if "remove_from_bm" not in detach_cols:
            op.add_column(
                "fb_page_detach_jobs",
                sa.Column("remove_from_bm", sa.Boolean(), nullable=False, server_default=sa.text("0")),
            )

    # 3. fb_page_assign_jobs
    if "fb_page_assign_jobs" not in tables:
        op.create_table(
            "fb_page_assign_jobs",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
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
        )
        op.create_index("ix_fb_page_assign_jobs_status", "fb_page_assign_jobs", ["status"])

    # 4. fb_pages avatar tracking
    if "fb_pages" in tables:
        cols = _col_names(inspector, "fb_pages")
        if "avatar_auto_set_at" not in cols:
            op.add_column("fb_pages", sa.Column("avatar_auto_set_at", sa.DateTime(timezone=True), nullable=True))

    # 5. auto_post_settings (avatar, proxy, ai label)
    if "auto_post_settings" in tables:
        cols = _col_names(inspector, "auto_post_settings")
        if "auto_set_avatar_on_first_post" not in cols:
            op.add_column(
                "auto_post_settings",
                sa.Column("auto_set_avatar_on_first_post", sa.Boolean(), nullable=False, server_default=sa.text("1")),
            )
        if "avatar_crop_mode" not in cols:
            op.add_column(
                "auto_post_settings",
                sa.Column("avatar_crop_mode", sa.String(length=32), nullable=False, server_default="square_center"),
            )
        if "avatar_delay_min_seconds" not in cols:
            op.add_column(
                "auto_post_settings",
                sa.Column("avatar_delay_min_seconds", sa.Integer(), nullable=False, server_default="30"),
            )
        if "avatar_delay_max_seconds" not in cols:
            op.add_column(
                "auto_post_settings",
                sa.Column("avatar_delay_max_seconds", sa.Integer(), nullable=False, server_default="60"),
            )
        if "proxy_enabled" not in cols:
            op.add_column(
                "auto_post_settings",
                sa.Column("proxy_enabled", sa.Boolean(), nullable=False, server_default=sa.text("0")),
            )
        if "encrypted_proxy_url" not in cols:
            op.add_column("auto_post_settings", sa.Column("encrypted_proxy_url", sa.Text(), nullable=True))
        if "proxy_masked" not in cols:
            op.add_column("auto_post_settings", sa.Column("proxy_masked", sa.String(length=255), nullable=True))
        if "default_is_ai_generated" not in cols:
            op.add_column(
                "auto_post_settings",
                sa.Column("default_is_ai_generated", sa.Boolean(), nullable=False, server_default=sa.text("1")),
            )

    # 6. auto_post_campaigns (ai label)
    if "auto_post_campaigns" in tables:
        cols = _col_names(inspector, "auto_post_campaigns")
        if "is_ai_generated" not in cols:
            op.add_column(
                "auto_post_campaigns",
                sa.Column("is_ai_generated", sa.Boolean(), nullable=False, server_default=sa.text("0")),
            )

    # 7. auto_post_items (avatar tracking)
    if "auto_post_items" in tables:
        cols = _col_names(inspector, "auto_post_items")
        if "avatar_updated" not in cols:
            op.add_column(
                "auto_post_items",
                sa.Column("avatar_updated", sa.Boolean(), nullable=False, server_default=sa.text("0")),
            )
        if "avatar_error" not in cols:
            op.add_column("auto_post_items", sa.Column("avatar_error", sa.Text(), nullable=True))

    # 8. studio_presets (export_config_json)
    if "studio_presets" in tables:
        cols = _col_names(inspector, "studio_presets")
        if "export_config_json" not in cols:
            op.add_column(
                "studio_presets",
                sa.Column("export_config_json", sa.Text(), nullable=False, server_default="{}"),
            )


def downgrade() -> None:
    pass

"""add autopost settings campaigns and items tables

Revision ID: d4b8e291f6a3
Revises: c2a7f418d9b1
Create Date: 2026-11-29 18:26:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d4b8e291f6a3"
down_revision: Union[str, None] = "c2a7f418d9b1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "auto_post_settings" not in existing_tables:
        op.create_table(
            "auto_post_settings",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("default_cooldown_hours", sa.Float(), nullable=False, server_default="5.0"),
            sa.Column("default_top_views_limit", sa.Integer(), nullable=False, server_default="3"),
            sa.Column("default_comment_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column(
                "default_comment_prefix",
                sa.String(length=120),
                nullable=False,
                server_default="FULL STORY",
            ),
            sa.Column("delay_min_seconds", sa.Integer(), nullable=False, server_default="20"),
            sa.Column("delay_max_seconds", sa.Integer(), nullable=False, server_default="45"),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id"),
        )

    if "auto_post_campaigns" not in existing_tables:
        op.create_table(
            "auto_post_campaigns",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("name", sa.String(length=200), nullable=False),
            sa.Column("mode", sa.String(length=32), nullable=False, server_default="normal"),
            sa.Column("token_group_id", sa.Integer(), nullable=True),
            sa.Column("cooldown_hours", sa.Float(), nullable=False, server_default="5.0"),
            sa.Column("comment_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column(
                "comment_prefix",
                sa.String(length=120),
                nullable=False,
                server_default="FULL STORY",
            ),
            sa.Column("delay_min_seconds", sa.Integer(), nullable=False, server_default="20"),
            sa.Column("delay_max_seconds", sa.Integer(), nullable=False, server_default="45"),
            sa.Column("scheduled_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("status", sa.String(length=24), nullable=False, server_default="running"),
            sa.Column("total_items", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("succeeded_items", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("failed_items", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("skipped_items", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["token_group_id"], ["fb_token_groups.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_auto_post_campaigns_mode", "auto_post_campaigns", ["mode"])
        op.create_index("ix_auto_post_campaigns_status", "auto_post_campaigns", ["status"])
        op.create_index("ix_auto_post_campaigns_scheduled_at", "auto_post_campaigns", ["scheduled_at"])
        op.create_index("ix_auto_post_campaigns_created_at", "auto_post_campaigns", ["created_at"])

    if "auto_post_items" not in existing_tables:
        op.create_table(
            "auto_post_items",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("campaign_id", sa.Integer(), nullable=False),
            sa.Column("page_id", sa.Integer(), nullable=False),
            sa.Column("token_id", sa.Integer(), nullable=True),
            sa.Column("content_item_id", sa.Integer(), nullable=True),
            sa.Column("source_id", sa.Integer(), nullable=True),
            sa.Column("reel_id", sa.Integer(), nullable=True),
            sa.Column("video_path", sa.Text(), nullable=False),
            sa.Column("caption_used", sa.Text(), nullable=False, server_default=""),
            sa.Column("first_chapter_url", sa.Text(), nullable=False, server_default=""),
            sa.Column("comment_text", sa.Text(), nullable=True),
            sa.Column("is_repost", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("status", sa.String(length=24), nullable=False, server_default="pending"),
            sa.Column("fb_reel_id", sa.String(length=80), nullable=True),
            sa.Column("permalink_url", sa.Text(), nullable=True),
            sa.Column("comment_id", sa.String(length=80), nullable=True),
            sa.Column("comment_error", sa.Text(), nullable=True),
            sa.Column("error_type", sa.String(length=24), nullable=False, server_default="none"),
            sa.Column("error_message", sa.Text(), nullable=True),
            sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["campaign_id"], ["auto_post_campaigns.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["page_id"], ["fb_pages.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["token_id"], ["fb_tokens.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["content_item_id"], ["content_items.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["source_id"], ["content_sources.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["reel_id"], ["fb_reels.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_auto_post_items_campaign_id", "auto_post_items", ["campaign_id"])
        op.create_index("ix_auto_post_items_page_id", "auto_post_items", ["page_id"])
        op.create_index("ix_auto_post_items_content_item_id", "auto_post_items", ["content_item_id"])
        op.create_index("ix_auto_post_items_fb_reel_id", "auto_post_items", ["fb_reel_id"])
        op.create_index("ix_auto_post_items_status", "auto_post_items", ["status"])


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())
    if "auto_post_items" in existing_tables:
        op.drop_table("auto_post_items")
    if "auto_post_campaigns" in existing_tables:
        op.drop_table("auto_post_campaigns")
    if "auto_post_settings" in existing_tables:
        op.drop_table("auto_post_settings")

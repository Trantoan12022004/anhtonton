"""add token error logs table and auto_delete_suspended_pages setting

Revision ID: y4f5a6b7c8d9
Revises: x3e4f5a6b7c8
Create Date: 2026-12-20 14:20:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "y4f5a6b7c8d9"
down_revision: Union[str, Sequence[str], None] = "x3e4f5a6b7c8"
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

    if "auto_post_settings" in tables:
        cols = _col_names(inspector, "auto_post_settings")
        if "auto_delete_suspended_pages" not in cols:
            op.add_column(
                "auto_post_settings",
                sa.Column(
                    "auto_delete_suspended_pages",
                    sa.Boolean(),
                    nullable=False,
                    server_default=sa.text("1"),
                ),
            )

    if "fb_token_error_logs" not in tables:
        op.create_table(
            "fb_token_error_logs",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("event_type", sa.String(length=32), nullable=False),
            sa.Column("source", sa.String(length=32), nullable=False, server_default="autopost"),
            sa.Column(
                "token_id",
                sa.Integer(),
                sa.ForeignKey("fb_tokens.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column("token_name", sa.String(length=150), nullable=True),
            sa.Column("fb_page_id", sa.String(length=64), nullable=True),
            sa.Column("page_name", sa.String(length=255), nullable=True),
            sa.Column("campaign_id", sa.Integer(), nullable=True),
            sa.Column("error_code", sa.Integer(), nullable=True),
            sa.Column("error_subcode", sa.Integer(), nullable=True),
            sa.Column("error_message", sa.Text(), nullable=False, server_default=""),
            sa.Column("action_taken", sa.Text(), nullable=False, server_default=""),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_fb_token_error_logs_event_type", "fb_token_error_logs", ["event_type"])
        op.create_index("ix_fb_token_error_logs_source", "fb_token_error_logs", ["source"])
        op.create_index("ix_fb_token_error_logs_token_id", "fb_token_error_logs", ["token_id"])
        op.create_index("ix_fb_token_error_logs_fb_page_id", "fb_token_error_logs", ["fb_page_id"])
        op.create_index("ix_fb_token_error_logs_campaign_id", "fb_token_error_logs", ["campaign_id"])
        op.create_index("ix_fb_token_error_logs_created_at", "fb_token_error_logs", ["created_at"])


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    if "fb_token_error_logs" in tables:
        op.drop_table("fb_token_error_logs")
    if "auto_post_settings" in tables:
        cols = _col_names(inspector, "auto_post_settings")
        if "auto_delete_suspended_pages" in cols:
            op.drop_column("auto_post_settings", "auto_delete_suspended_pages")

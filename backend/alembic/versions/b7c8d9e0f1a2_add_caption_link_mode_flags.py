"""add caption link mode flags to studio_auto_jobs, auto_post_settings, and auto_post_campaigns

Revision ID: b7c8d9e0f1a2
Revises: a6b7c8d9e0f1
Create Date: 2026-12-28 10:15:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b7c8d9e0f1a2"
down_revision: Union[str, Sequence[str], None] = "a6b7c8d9e0f1"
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

    if "studio_auto_jobs" in tables:
        cols = _col_names(inspector, "studio_auto_jobs")
        if "append_link_to_caption" not in cols:
            op.add_column(
                "studio_auto_jobs",
                sa.Column(
                    "append_link_to_caption",
                    sa.Boolean(),
                    nullable=False,
                    server_default=sa.text("1"),
                ),
            )

    if "auto_post_settings" in tables:
        cols = _col_names(inspector, "auto_post_settings")
        if "default_strip_link_from_caption" not in cols:
            op.add_column(
                "auto_post_settings",
                sa.Column(
                    "default_strip_link_from_caption",
                    sa.Boolean(),
                    nullable=False,
                    server_default=sa.text("0"),
                ),
            )

    if "auto_post_campaigns" in tables:
        cols = _col_names(inspector, "auto_post_campaigns")
        if "strip_link_from_caption" not in cols:
            op.add_column(
                "auto_post_campaigns",
                sa.Column(
                    "strip_link_from_caption",
                    sa.Boolean(),
                    nullable=False,
                    server_default=sa.text("0"),
                ),
            )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    if "auto_post_campaigns" in tables and "strip_link_from_caption" in _col_names(
        inspector, "auto_post_campaigns"
    ):
        op.drop_column("auto_post_campaigns", "strip_link_from_caption")

    if "auto_post_settings" in tables and "default_strip_link_from_caption" in _col_names(
        inspector, "auto_post_settings"
    ):
        op.drop_column("auto_post_settings", "default_strip_link_from_caption")

    if "studio_auto_jobs" in tables and "append_link_to_caption" in _col_names(
        inspector, "studio_auto_jobs"
    ):
        op.drop_column("studio_auto_jobs", "append_link_to_caption")

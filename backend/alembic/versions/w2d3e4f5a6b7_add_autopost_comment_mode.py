"""add comment_mode to auto_post_settings and auto_post_campaigns

Revision ID: w2d3e4f5a6b7
Revises: v1c2d3e4f5a6
Create Date: 2026-12-15 11:10:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "w2d3e4f5a6b7"
down_revision: Union[str, Sequence[str], None] = "v1c2d3e4f5a6"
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
        if "default_comment_mode" not in cols:
            op.add_column(
                "auto_post_settings",
                sa.Column(
                    "default_comment_mode",
                    sa.String(length=24),
                    nullable=False,
                    server_default="after_all",
                ),
            )

    if "auto_post_campaigns" in tables:
        cols = _col_names(inspector, "auto_post_campaigns")
        if "comment_mode" not in cols:
            op.add_column(
                "auto_post_campaigns",
                sa.Column(
                    "comment_mode",
                    sa.String(length=24),
                    nullable=False,
                    server_default="after_all",
                ),
            )


def downgrade() -> None:
    pass

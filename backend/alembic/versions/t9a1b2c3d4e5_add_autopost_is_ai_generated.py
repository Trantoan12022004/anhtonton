"""add autopost is_ai_generated flag

Revision ID: t9a1b2c3d4e5
Revises: r7b8c9d0e1f2
Create Date: 2026-12-12 10:15:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "t9a1b2c3d4e5"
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
    tables = set(inspector.get_table_names())

    if "auto_post_settings" in tables:
        cols = _col_names(inspector, "auto_post_settings")
        if "default_is_ai_generated" not in cols:
            op.add_column(
                "auto_post_settings",
                sa.Column(
                    "default_is_ai_generated",
                    sa.Boolean(),
                    nullable=False,
                    server_default=sa.text("1"),
                ),
            )

    if "auto_post_campaigns" in tables:
        cols = _col_names(inspector, "auto_post_campaigns")
        if "is_ai_generated" not in cols:
            op.add_column(
                "auto_post_campaigns",
                sa.Column(
                    "is_ai_generated",
                    sa.Boolean(),
                    nullable=False,
                    server_default=sa.text("0"),
                ),
            )


def downgrade() -> None:
    pass

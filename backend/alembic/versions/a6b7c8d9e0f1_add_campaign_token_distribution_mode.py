"""add token_distribution_mode column on auto_post_campaigns

Revision ID: a6b7c8d9e0f1
Revises: z5a6b7c8d9e0
Create Date: 2026-12-22 11:05:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a6b7c8d9e0f1"
down_revision: Union[str, Sequence[str], None] = "z5a6b7c8d9e0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _col_names(inspector: sa.Inspector, table: str) -> set[str]:
    if table not in set(inspector.get_table_names()):
        return set()
    return {c["name"] for c in inspector.get_columns(table)}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "auto_post_campaigns" in set(inspector.get_table_names()):
        cols = _col_names(inspector, "auto_post_campaigns")
        if "token_distribution_mode" not in cols:
            op.add_column(
                "auto_post_campaigns",
                sa.Column("token_distribution_mode", sa.String(length=24), nullable=True),
            )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "auto_post_campaigns" in set(inspector.get_table_names()):
        cols = _col_names(inspector, "auto_post_campaigns")
        if "token_distribution_mode" in cols:
            op.drop_column("auto_post_campaigns", "token_distribution_mode")

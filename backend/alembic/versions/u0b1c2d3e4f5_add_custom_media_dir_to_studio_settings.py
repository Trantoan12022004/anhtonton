"""add custom_media_dir to studio_settings

Revision ID: u0b1c2d3e4f5
Revises: t9a1b2c3d4e5
Create Date: 2026-12-13 23:25:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "u0b1c2d3e4f5"
down_revision: Union[str, Sequence[str], None] = "t9a1b2c3d4e5"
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

    if "studio_settings" in tables:
        cols = _col_names(inspector, "studio_settings")
        if "custom_media_dir" not in cols:
            op.add_column(
                "studio_settings",
                sa.Column("custom_media_dir", sa.Text(), nullable=True),
            )


def downgrade() -> None:
    pass

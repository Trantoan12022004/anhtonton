"""add export_config_json column on studio_presets

Revision ID: q6a7b8c9d0e1
Revises: p5f6a7b8c9d0
Create Date: 2026-12-09 00:05:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "q6a7b8c9d0e1"
down_revision: Union[str, Sequence[str], None] = "p5f6a7b8c9d0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _col_names(inspector: sa.Inspector, table: str) -> set[str]:
    if table not in inspector.get_table_names():
        return set()
    return {c["name"] for c in inspector.get_columns(table)}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "studio_presets" not in set(inspector.get_table_names()):
        return

    cols = _col_names(inspector, "studio_presets")
    if "export_config_json" not in cols:
        op.add_column(
            "studio_presets",
            sa.Column("export_config_json", sa.Text(), nullable=False, server_default="{}"),
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "studio_presets" not in set(inspector.get_table_names()):
        return

    cols = _col_names(inspector, "studio_presets")
    if "export_config_json" in cols:
        with op.batch_alter_table("studio_presets") as batch_op:
            batch_op.drop_column("export_config_json")

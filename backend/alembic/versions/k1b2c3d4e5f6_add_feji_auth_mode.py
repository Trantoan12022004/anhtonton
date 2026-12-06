"""add feji_auth_mode to story_cms_configs

Revision ID: k1b2c3d4e5f6
Revises: i9a0b1c2d3e4
Create Date: 2026-12-06 17:15:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "k1b2c3d4e5f6"
down_revision: Union[str, Sequence[str], None] = "i9a0b1c2d3e4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "story_cms_configs" in existing_tables:
        cols = {c["name"] for c in inspector.get_columns("story_cms_configs")}
        if "feji_auth_mode" not in cols:
            op.add_column(
                "story_cms_configs",
                sa.Column("feji_auth_mode", sa.String(32), nullable=False, server_default="token"),
            )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "story_cms_configs" in existing_tables:
        cols = {c["name"] for c in inspector.get_columns("story_cms_configs")}
        if "feji_auth_mode" in cols:
            with op.batch_alter_table("story_cms_configs") as batch_op:
                batch_op.drop_column("feji_auth_mode")

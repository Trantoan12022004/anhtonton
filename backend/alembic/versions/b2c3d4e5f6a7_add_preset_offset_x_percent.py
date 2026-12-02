"""add offset_x_percent to studio_presets for CapCut-style 2D video drag

Revision ID: b2c3d4e5f6a7
Revises: a1b2c3d4e5f6
Create Date: 2026-12-02 23:16:00.000000
"""

from alembic import op
import sqlalchemy as sa

revision = "b2c3d4e5f6a7"
down_revision = "a1b2c3d4e5f6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    cols = {c["name"] for c in inspector.get_columns("studio_presets")}
    if "offset_x_percent" not in cols:
        op.add_column(
            "studio_presets",
            sa.Column("offset_x_percent", sa.Float(), nullable=False, server_default="0.0"),
        )


def downgrade() -> None:
    with op.batch_alter_table("studio_presets") as batch_op:
        batch_op.drop_column("offset_x_percent")

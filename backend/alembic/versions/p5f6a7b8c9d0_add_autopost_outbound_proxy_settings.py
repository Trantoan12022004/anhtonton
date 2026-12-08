"""add outbound proxy settings columns on auto_post_settings

Revision ID: p5f6a7b8c9d0
Revises: n4e5f6a7b8c9
Create Date: 2026-12-08 23:25:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "p5f6a7b8c9d0"
down_revision: Union[str, Sequence[str], None] = "n4e5f6a7b8c9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _col_names(inspector: sa.Inspector, table: str) -> set[str]:
    if table not in inspector.get_table_names():
        return set()
    return {c["name"] for c in inspector.get_columns(table)}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())
    if "auto_post_settings" not in existing_tables:
        return

    cols = _col_names(inspector, "auto_post_settings")
    if "proxy_enabled" not in cols:
        op.add_column(
            "auto_post_settings",
            sa.Column(
                "proxy_enabled",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            ),
        )
    if "encrypted_proxy_url" not in cols:
        op.add_column(
            "auto_post_settings",
            sa.Column("encrypted_proxy_url", sa.Text(), nullable=True),
        )
    if "proxy_masked" not in cols:
        op.add_column(
            "auto_post_settings",
            sa.Column("proxy_masked", sa.String(length=255), nullable=True),
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())
    if "auto_post_settings" not in existing_tables:
        return

    cols = _col_names(inspector, "auto_post_settings")
    to_drop = [c for c in ("proxy_masked", "encrypted_proxy_url", "proxy_enabled") if c in cols]
    if to_drop:
        with op.batch_alter_table("auto_post_settings") as batch_op:
            for col in to_drop:
                batch_op.drop_column(col)

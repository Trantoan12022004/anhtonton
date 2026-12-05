"""add max_concurrency to studio_auto_jobs

Revision ID: g7a8b9c0d1e2
Revises: f6a7b8c9d0e1
Create Date: 2026-12-05 15:32:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "g7a8b9c0d1e2"
down_revision: Union[str, Sequence[str], None] = "f6a7b8c9d0e1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "studio_auto_jobs" in existing_tables:
        cols = {c["name"] for c in inspector.get_columns("studio_auto_jobs")}
        if "max_concurrency" not in cols:
            op.add_column(
                "studio_auto_jobs",
                sa.Column(
                    "max_concurrency",
                    sa.Integer(),
                    nullable=False,
                    server_default="2",
                ),
            )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "studio_auto_jobs" in existing_tables:
        cols = {c["name"] for c in inspector.get_columns("studio_auto_jobs")}
        if "max_concurrency" in cols:
            with op.batch_alter_table("studio_auto_jobs") as batch_op:
                batch_op.drop_column("max_concurrency")

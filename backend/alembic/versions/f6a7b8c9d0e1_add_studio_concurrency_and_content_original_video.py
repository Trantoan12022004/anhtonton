"""add max_concurrent_video_jobs to studio_settings and original_video_path to content_items

Revision ID: f6a7b8c9d0e1
Revises: e5f6a7b8c9d0
Create Date: 2026-12-05 14:40:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "f6a7b8c9d0e1"
down_revision: Union[str, Sequence[str], None] = "e5f6a7b8c9d0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "studio_settings" in existing_tables:
        cols = {c["name"] for c in inspector.get_columns("studio_settings")}
        if "max_concurrent_video_jobs" not in cols:
            op.add_column(
                "studio_settings",
                sa.Column(
                    "max_concurrent_video_jobs",
                    sa.Integer(),
                    nullable=False,
                    server_default="2",
                ),
            )

    if "content_items" in existing_tables:
        cols = {c["name"] for c in inspector.get_columns("content_items")}
        if "original_video_path" not in cols:
            op.add_column(
                "content_items",
                sa.Column("original_video_path", sa.Text(), nullable=True),
            )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "content_items" in existing_tables:
        cols = {c["name"] for c in inspector.get_columns("content_items")}
        if "original_video_path" in cols:
            with op.batch_alter_table("content_items") as batch_op:
                batch_op.drop_column("original_video_path")

    if "studio_settings" in existing_tables:
        cols = {c["name"] for c in inspector.get_columns("studio_settings")}
        if "max_concurrent_video_jobs" in cols:
            with op.batch_alter_table("studio_settings") as batch_op:
                batch_op.drop_column("max_concurrent_video_jobs")

"""add priority to fb_token_pages and fb_post_id to auto_post_items

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
Create Date: 2026-12-04 23:35:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "e5f6a7b8c9d0"
down_revision: Union[str, Sequence[str], None] = "d4e5f6a7b8c9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "fb_token_pages" in existing_tables:
        cols = {c["name"] for c in inspector.get_columns("fb_token_pages")}
        if "priority" not in cols:
            op.add_column(
                "fb_token_pages",
                sa.Column("priority", sa.Integer(), nullable=False, server_default="1"),
            )
            # Backfill per-page priorities (1, 2, 3...) ordered by existing link id
            rows = bind.execute(
                sa.text("SELECT id, page_id FROM fb_token_pages ORDER BY page_id ASC, id ASC")
            ).fetchall()
            counters: dict[int, int] = {}
            for link_id, page_id in rows:
                prio = counters.get(page_id, 0) + 1
                counters[page_id] = prio
                bind.execute(
                    sa.text("UPDATE fb_token_pages SET priority = :prio WHERE id = :lid"),
                    {"prio": prio, "lid": link_id},
                )

    if "auto_post_items" in existing_tables:
        cols = {c["name"] for c in inspector.get_columns("auto_post_items")}
        if "fb_post_id" not in cols:
            op.add_column(
                "auto_post_items",
                sa.Column("fb_post_id", sa.String(length=120), nullable=True),
            )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "auto_post_items" in existing_tables:
        cols = {c["name"] for c in inspector.get_columns("auto_post_items")}
        if "fb_post_id" in cols:
            with op.batch_alter_table("auto_post_items") as batch_op:
                batch_op.drop_column("fb_post_id")

    if "fb_token_pages" in existing_tables:
        cols = {c["name"] for c in inspector.get_columns("fb_token_pages")}
        if "priority" in cols:
            with op.batch_alter_table("fb_token_pages") as batch_op:
                batch_op.drop_column("priority")

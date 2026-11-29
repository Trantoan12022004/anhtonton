"""add content_sources and content_items ownership columns

Revision ID: c2a7f418d9b1
Revises: 4f9e1a63c2d8
Create Date: 2026-11-29 18:10:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c2a7f418d9b1"
down_revision: Union[str, None] = "4f9e1a63c2d8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "content_sources" not in existing_tables:
        op.create_table(
            "content_sources",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("title", sa.String(length=255), nullable=False, server_default=""),
            sa.Column("caption", sa.Text(), nullable=False, server_default=""),
            sa.Column("first_chapter_url", sa.Text(), nullable=False, server_default=""),
            sa.Column("source_reels_url", sa.Text(), nullable=True),
            sa.Column("source_story_url", sa.Text(), nullable=True),
            sa.Column("total_chapters", sa.Integer(), nullable=True),
            sa.Column("cover_image_url", sa.Text(), nullable=True),
            sa.Column("sample_video_path", sa.Text(), nullable=True),
            sa.Column("origin_mode", sa.String(length=32), nullable=False, server_default="type2_caption_only"),
            sa.Column("status", sa.String(length=32), nullable=False, server_default="waiting_video"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_content_sources_origin_mode", "content_sources", ["origin_mode"])
        op.create_index("ix_content_sources_status", "content_sources", ["status"])
        op.create_index("ix_content_sources_created_at", "content_sources", ["created_at"])

    if "content_items" in existing_tables:
        cols = {c["name"] for c in inspector.get_columns("content_items")}
        if "source_id" not in cols:
            op.add_column("content_items", sa.Column("source_id", sa.Integer(), nullable=True))
            op.create_index("ix_content_items_source_id", "content_items", ["source_id"])
        if "owner_page_id" not in cols:
            op.add_column("content_items", sa.Column("owner_page_id", sa.Integer(), nullable=True))
            op.create_index("ix_content_items_owner_page_id", "content_items", ["owner_page_id"])
        if "posted_count" not in cols:
            op.add_column(
                "content_items",
                sa.Column("posted_count", sa.Integer(), nullable=False, server_default="0"),
            )
        if "last_posted_at" not in cols:
            op.add_column(
                "content_items",
                sa.Column("last_posted_at", sa.DateTime(timezone=True), nullable=True),
            )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "content_items" in existing_tables:
        cols = {c["name"] for c in inspector.get_columns("content_items")}
        with op.batch_alter_table("content_items") as batch_op:
            if "last_posted_at" in cols:
                batch_op.drop_column("last_posted_at")
            if "posted_count" in cols:
                batch_op.drop_column("posted_count")
            if "owner_page_id" in cols:
                batch_op.drop_column("owner_page_id")
            if "source_id" in cols:
                batch_op.drop_column("source_id")

    if "content_sources" in existing_tables:
        op.drop_table("content_sources")

"""add content_items warehouse table

Revision ID: 5e2a9d41c8b7
Revises: 9c4f2a7b1e30
Create Date: 2026-11-28 12:28:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '5e2a9d41c8b7'
down_revision: Union[str, Sequence[str], None] = '9c4f2a7b1e30'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    existing_tables = set(inspector.get_table_names())
    if 'content_items' not in existing_tables:
        op.create_table(
            'content_items',
            sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
            sa.Column('title', sa.String(length=255), nullable=False, server_default=''),
            sa.Column('video_path', sa.Text(), nullable=False),
            sa.Column('caption', sa.Text(), nullable=False, server_default=''),
            sa.Column('first_chapter_url', sa.Text(), nullable=False, server_default=''),
            sa.Column('source_reels_url', sa.Text(), nullable=True),
            sa.Column('source_story_url', sa.Text(), nullable=True),
            sa.Column('total_chapters', sa.Integer(), nullable=True),
            sa.Column('cover_image_url', sa.Text(), nullable=True),
            sa.Column('preset_id', sa.Integer(), nullable=True),
            sa.Column('preset_name', sa.String(length=200), nullable=True),
            sa.Column('batch_id', sa.String(length=64), nullable=True),
            sa.Column('origin_mode', sa.String(length=32), nullable=False, server_default='manual'),
            sa.Column('status', sa.String(length=32), nullable=False, server_default='ready'),
            sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index('ix_content_items_batch_id', 'content_items', ['batch_id'], unique=False)
        op.create_index('ix_content_items_origin_mode', 'content_items', ['origin_mode'], unique=False)
        op.create_index('ix_content_items_status', 'content_items', ['status'], unique=False)
        op.create_index('ix_content_items_created_at', 'content_items', ['created_at'], unique=False)


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    existing_tables = set(inspector.get_table_names())
    if 'content_items' in existing_tables:
        op.drop_table('content_items')

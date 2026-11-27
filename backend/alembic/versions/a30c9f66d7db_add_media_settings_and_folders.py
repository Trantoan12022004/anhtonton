"""add media settings and folders

Revision ID: a30c9f66d7db
Revises: 6f9cd3e0f776
Create Date: 2026-11-28 03:11:52.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a30c9f66d7db'
down_revision: Union[str, Sequence[str], None] = '6f9cd3e0f776'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if 'media_folders' not in existing_tables:
        op.create_table(
            'media_folders',
            sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
            sa.Column('slug', sa.String(length=80), nullable=True),
            sa.Column('name', sa.String(length=120), nullable=False),
            sa.Column('dir_path', sa.Text(), nullable=False),
            sa.Column('is_system', sa.Boolean(), nullable=False),
            sa.Column('sort_order', sa.Integer(), nullable=False),
            sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index(op.f('ix_media_folders_slug'), 'media_folders', ['slug'], unique=True)

    if 'media_settings' not in existing_tables:
        op.create_table(
            'media_settings',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('reels_download_dir', sa.Text(), nullable=False),
            sa.Column('default_naming_mode', sa.String(length=32), nullable=False),
            sa.Column('max_concurrent_downloads', sa.Integer(), nullable=False),
            sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint('id'),
        )


def downgrade() -> None:
    op.drop_table('media_settings')
    op.drop_index(op.f('ix_media_folders_slug'), table_name='media_folders')
    op.drop_table('media_folders')

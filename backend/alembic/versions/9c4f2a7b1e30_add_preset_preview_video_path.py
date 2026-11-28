"""add preset preview_video_path

Revision ID: 9c4f2a7b1e30
Revises: 1d3486c33e51
Create Date: 2026-11-28 12:16:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '9c4f2a7b1e30'
down_revision: Union[str, Sequence[str], None] = '1d3486c33e51'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    existing_tables = set(inspector.get_table_names())
    if 'studio_presets' in existing_tables:
        existing_cols = {c['name'] for c in inspector.get_columns('studio_presets')}
        if 'preview_video_path' not in existing_cols:
            op.add_column('studio_presets', sa.Column('preview_video_path', sa.Text(), nullable=True))


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    existing_tables = set(inspector.get_table_names())
    if 'studio_presets' in existing_tables:
        existing_cols = {c['name'] for c in inspector.get_columns('studio_presets')}
        if 'preview_video_path' in existing_cols:
            op.drop_column('studio_presets', 'preview_video_path')

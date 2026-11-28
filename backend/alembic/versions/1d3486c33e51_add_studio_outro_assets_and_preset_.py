"""add studio outro assets and preset outro_id

Revision ID: 1d3486c33e51
Revises: aa82ff7eb675
Create Date: 2026-11-28 12:12:19.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '1d3486c33e51'
down_revision: Union[str, Sequence[str], None] = 'aa82ff7eb675'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    existing_tables = set(inspector.get_table_names())

    if 'studio_outro_assets' not in existing_tables:
        op.create_table(
            'studio_outro_assets',
            sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
            sa.Column('name', sa.String(length=160), nullable=False),
            sa.Column('file_path', sa.Text(), nullable=False),
            sa.Column('duration_seconds', sa.Float(), nullable=True),
            sa.Column('width', sa.Integer(), nullable=True),
            sa.Column('height', sa.Integer(), nullable=True),
            sa.Column('size_bytes', sa.Integer(), nullable=False),
            sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint('id'),
        )

    if 'studio_presets' in existing_tables:
        existing_cols = {c['name'] for c in inspector.get_columns('studio_presets')}
        if 'outro_id' not in existing_cols:
            op.add_column('studio_presets', sa.Column('outro_id', sa.Integer(), nullable=True))
        existing_indexes = {idx['name'] for idx in inspector.get_indexes('studio_presets')}
        if op.f('ix_studio_presets_outro_id') not in existing_indexes:
            op.create_index(op.f('ix_studio_presets_outro_id'), 'studio_presets', ['outro_id'], unique=False)


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    existing_tables = set(inspector.get_table_names())

    if 'studio_presets' in existing_tables:
        existing_indexes = {idx['name'] for idx in inspector.get_indexes('studio_presets')}
        if op.f('ix_studio_presets_outro_id') in existing_indexes:
            op.drop_index(op.f('ix_studio_presets_outro_id'), table_name='studio_presets')
        existing_cols = {c['name'] for c in inspector.get_columns('studio_presets')}
        if 'outro_id' in existing_cols:
            op.drop_column('studio_presets', 'outro_id')

    if 'studio_outro_assets' in existing_tables:
        op.drop_table('studio_outro_assets')

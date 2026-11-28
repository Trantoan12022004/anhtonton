"""add media download jobs and items

Revision ID: 43739b5f7408
Revises: a30c9f66d7db
Create Date: 2026-11-28 03:21:06.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '43739b5f7408'
down_revision: Union[str, Sequence[str], None] = 'a30c9f66d7db'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if 'media_download_jobs' not in existing_tables:
        op.create_table(
            'media_download_jobs',
            sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
            sa.Column('status', sa.String(length=24), nullable=False),
            sa.Column('output_dir', sa.Text(), nullable=False),
            sa.Column('naming_mode', sa.String(length=32), nullable=False),
            sa.Column('total_items', sa.Integer(), nullable=False),
            sa.Column('completed_items', sa.Integer(), nullable=False),
            sa.Column('failed_items', sa.Integer(), nullable=False),
            sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index(op.f('ix_media_download_jobs_status'), 'media_download_jobs', ['status'], unique=False)

    if 'media_download_items' not in existing_tables:
        op.create_table(
            'media_download_items',
            sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
            sa.Column('job_id', sa.Integer(), nullable=False),
            sa.Column('index_number', sa.Integer(), nullable=False),
            sa.Column('source_url', sa.Text(), nullable=False),
            sa.Column('status', sa.String(length=24), nullable=False),
            sa.Column('progress_percent', sa.Float(), nullable=False),
            sa.Column('downloaded_bytes', sa.BigInteger(), nullable=False),
            sa.Column('total_bytes', sa.BigInteger(), nullable=False),
            sa.Column('saved_filename', sa.String(length=255), nullable=True),
            sa.Column('saved_path', sa.Text(), nullable=True),
            sa.Column('title', sa.Text(), nullable=True),
            sa.Column('error_message', sa.Text(), nullable=True),
            sa.Column('duration_seconds', sa.Float(), nullable=True),
            sa.Column('width', sa.Integer(), nullable=True),
            sa.Column('height', sa.Integer(), nullable=True),
            sa.Column('size_bytes', sa.BigInteger(), nullable=False),
            sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(['job_id'], ['media_download_jobs.id'], ondelete='CASCADE'),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index(op.f('ix_media_download_items_job_id'), 'media_download_items', ['job_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_media_download_items_job_id'), table_name='media_download_items')
    op.drop_table('media_download_items')
    op.drop_index(op.f('ix_media_download_jobs_status'), table_name='media_download_jobs')
    op.drop_table('media_download_jobs')

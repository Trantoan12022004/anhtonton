"""add studio batch jobs and items tables

Revision ID: 8b7c3e91f402
Revises: 5e2a9d41c8b7
Create Date: 2026-11-28 12:38:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '8b7c3e91f402'
down_revision: Union[str, Sequence[str], None] = '5e2a9d41c8b7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    existing_tables = set(inspector.get_table_names())

    if 'studio_batch_jobs' not in existing_tables:
        op.create_table(
            'studio_batch_jobs',
            sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
            sa.Column('batch_slug', sa.String(length=64), nullable=False),
            sa.Column('status', sa.String(length=24), nullable=False, server_default='queued'),
            sa.Column('total_items', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('completed_items', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('failed_items', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('output_dir', sa.Text(), nullable=False),
            sa.Column('max_concurrency', sa.Integer(), nullable=False, server_default='1'),
            sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint('id'),
            sa.UniqueConstraint('batch_slug'),
        )
        op.create_index('ix_studio_batch_jobs_batch_slug', 'studio_batch_jobs', ['batch_slug'], unique=True)
        op.create_index('ix_studio_batch_jobs_status', 'studio_batch_jobs', ['status'], unique=False)
        op.create_index('ix_studio_batch_jobs_created_at', 'studio_batch_jobs', ['created_at'], unique=False)

    if 'studio_batch_items' not in existing_tables:
        op.create_table(
            'studio_batch_items',
            sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
            sa.Column('job_id', sa.Integer(), nullable=False),
            sa.Column('source_video_path', sa.Text(), nullable=False),
            sa.Column('source_video_name', sa.String(length=255), nullable=False),
            sa.Column('preset_id', sa.Integer(), nullable=True),
            sa.Column('preset_name', sa.String(length=160), nullable=False),
            sa.Column('status', sa.String(length=24), nullable=False, server_default='pending'),
            sa.Column('progress_percent', sa.Float(), nullable=False, server_default='0'),
            sa.Column('progress_message', sa.String(length=255), nullable=False, server_default=''),
            sa.Column('output_video_path', sa.Text(), nullable=True),
            sa.Column('content_item_id', sa.Integer(), nullable=True),
            sa.Column('encoder_used', sa.String(length=32), nullable=True),
            sa.Column('error_message', sa.Text(), nullable=True),
            sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(['job_id'], ['studio_batch_jobs.id'], ondelete='CASCADE'),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index('ix_studio_batch_items_job_id', 'studio_batch_items', ['job_id'], unique=False)
        op.create_index('ix_studio_batch_items_status', 'studio_batch_items', ['status'], unique=False)


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    existing_tables = set(inspector.get_table_names())
    if 'studio_batch_items' in existing_tables:
        op.drop_table('studio_batch_items')
    if 'studio_batch_jobs' in existing_tables:
        op.drop_table('studio_batch_jobs')

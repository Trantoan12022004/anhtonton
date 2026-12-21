"""add daily single-token rotation tracking fields on fb_tokens (GMT+7)

Revision ID: z5a6b7c8d9e0
Revises: y4f5a6b7c8d9
Create Date: 2026-12-21 16:55:00.000000
"""

from datetime import datetime, timedelta, timezone
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "z5a6b7c8d9e0"
down_revision: Union[str, Sequence[str], None] = "y4f5a6b7c8d9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

GMT7_TZ = timezone(timedelta(hours=7))


def _col_names(inspector: sa.Inspector, table: str) -> set[str]:
    if table not in set(inspector.get_table_names()):
        return set()
    return {c["name"] for c in inspector.get_columns(table)}


def _index_names(inspector: sa.Inspector, table: str) -> set[str]:
    if table not in set(inspector.get_table_names()):
        return set()
    return {idx["name"] for idx in inspector.get_indexes(table) if idx.get("name")}


def _parse_utc_to_gmt7_date(val: object) -> tuple[str | None, datetime | None]:
    if val is None:
        return None, None
    dt: datetime | None = None
    if isinstance(val, datetime):
        dt = val
    elif isinstance(val, str):
        raw = val.strip()
        if not raw:
            return None, None
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            try:
                dt = datetime.strptime(raw[:19], "%Y-%m-%d %H:%M:%S")
            except ValueError:
                return None, None
    if dt is None:
        return None, None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    return dt.astimezone(GMT7_TZ).strftime("%Y-%m-%d"), dt


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    if "fb_tokens" in tables:
        cols = _col_names(inspector, "fb_tokens")
        if "last_auto_post_date" not in cols:
            op.add_column("fb_tokens", sa.Column("last_auto_post_date", sa.String(length=10), nullable=True))
        if "last_auto_post_campaign_id" not in cols:
            op.add_column("fb_tokens", sa.Column("last_auto_post_campaign_id", sa.Integer(), nullable=True))
        if "last_auto_post_at" not in cols:
            op.add_column(
                "fb_tokens",
                sa.Column("last_auto_post_at", sa.DateTime(timezone=True), nullable=True),
            )

        idxs = _index_names(inspector, "fb_tokens")
        if "ix_fb_tokens_last_auto_post_date" not in idxs:
            op.create_index(
                "ix_fb_tokens_last_auto_post_date",
                "fb_tokens",
                ["last_auto_post_date"],
                unique=False,
            )

        # Backfill last_auto_post_date (GMT+7) from historical published/deleted AutoPostItem records
        if "auto_post_items" in tables:
            rows = bind.execute(
                sa.text(
                    """
                    SELECT i.token_id, i.campaign_id, i.published_at
                    FROM auto_post_items i
                    WHERE i.token_id IS NOT NULL
                      AND i.status IN ('published', 'deleted')
                      AND i.published_at IS NOT NULL
                    ORDER BY i.published_at DESC, i.id DESC
                    """
                )
            ).fetchall()
            latest_by_token: dict[int, tuple[str, int | None, datetime]] = {}
            for tok_id, camp_id, pub_at in rows:
                tid = int(tok_id)
                if tid in latest_by_token:
                    continue
                g7_date, utc_dt = _parse_utc_to_gmt7_date(pub_at)
                if g7_date and utc_dt is not None:
                    latest_by_token[tid] = (g7_date, int(camp_id) if camp_id is not None else None, utc_dt)

            for tid, (g7_date, camp_id, utc_dt) in latest_by_token.items():
                bind.execute(
                    sa.text(
                        """
                        UPDATE fb_tokens
                        SET last_auto_post_date = :g7_date,
                            last_auto_post_campaign_id = :camp_id,
                            last_auto_post_at = :utc_dt
                        WHERE id = :tid
                          AND last_auto_post_date IS NULL
                        """
                    ),
                    {"g7_date": g7_date, "camp_id": camp_id, "utc_dt": utc_dt, "tid": tid},
                )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "fb_tokens" in set(inspector.get_table_names()):
        idxs = _index_names(inspector, "fb_tokens")
        if "ix_fb_tokens_last_auto_post_date" in idxs:
            op.drop_index("ix_fb_tokens_last_auto_post_date", table_name="fb_tokens")
        cols = _col_names(inspector, "fb_tokens")
        if "last_auto_post_at" in cols:
            op.drop_column("fb_tokens", "last_auto_post_at")
        if "last_auto_post_campaign_id" in cols:
            op.drop_column("fb_tokens", "last_auto_post_campaign_id")
        if "last_auto_post_date" in cols:
            op.drop_column("fb_tokens", "last_auto_post_date")

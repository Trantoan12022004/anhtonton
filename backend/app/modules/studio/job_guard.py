import threading
from typing import Any
from fastapi import HTTPException, status
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.modules.studio.models import StudioAutoJob, StudioBatchJob

# Process-wide lock preventing race conditions when two job-start requests arrive simultaneously.
STUDIO_JOB_START_LOCK = threading.Lock()


def get_active_studio_job(
    db: Session,
    *,
    exclude_auto_job_id: int | None = None,
    exclude_batch_job_id: int | None = None,
) -> dict[str, Any] | None:
    """Return metadata for the currently active Auto or Batch Studio job, if any.

    Always runs orphan recovery first so stale jobs from an interrupted app session never block new jobs.
    """
    from app.modules.studio import auto_pipeline, pipeline

    auto_pipeline.recover_orphaned_auto_jobs(db, force_all=False)
    pipeline.recover_orphaned_batch_jobs(db, force_all=False)

    auto_stmt = (
        select(StudioAutoJob)
        .where(StudioAutoJob.status.in_(("queued", "running", "pausing")))
        .order_by(desc(StudioAutoJob.id))
    )
    if exclude_auto_job_id is not None:
        auto_stmt = auto_stmt.where(StudioAutoJob.id != exclude_auto_job_id)
    active_auto = db.execute(auto_stmt).scalars().first()
    if active_auto is not None:
        return {
            "active": True,
            "job_type": "auto",
            "job_id": active_auto.id,
            "batch_slug": active_auto.batch_slug,
            "status": active_auto.status,
            "label": f"Auto Pipeline '{active_auto.batch_slug}'",
        }

    batch_stmt = (
        select(StudioBatchJob)
        .where(StudioBatchJob.status.in_(("queued", "running")))
        .order_by(desc(StudioBatchJob.id))
    )
    if exclude_batch_job_id is not None:
        batch_stmt = batch_stmt.where(StudioBatchJob.id != exclude_batch_job_id)
    active_batch = db.execute(batch_stmt).scalars().first()
    if active_batch is not None:
        return {
            "active": True,
            "job_type": "batch",
            "job_id": active_batch.id,
            "batch_slug": active_batch.batch_slug,
            "status": active_batch.status,
            "label": f"Render hàng loạt '{active_batch.batch_slug}'",
        }

    return None


def ensure_no_other_studio_job_running(
    db: Session,
    *,
    exclude_auto_job_id: int | None = None,
    exclude_batch_job_id: int | None = None,
) -> None:
    """Enforce strict single-active-job execution across Auto Pipeline and Batch Render jobs."""
    active = get_active_studio_job(
        db,
        exclude_auto_job_id=exclude_auto_job_id,
        exclude_batch_job_id=exclude_batch_job_id,
    )
    if active is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Đang có tiến trình {active['label']} đang chạy. "
                "Hệ thống chỉ cho phép chạy 1 job tại một thời điểm để tránh quá tải RAM và lỗi đăng CMS — "
                "vui lòng chờ hoàn tất, bấm Tạm dừng hoặc Hủy tiến trình đang chạy trước."
            ),
        )

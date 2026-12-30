import threading
from typing import Any
from fastapi import HTTPException, status
from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from app.modules.license.service import is_full_features_enabled
from app.modules.studio.models import StudioAutoJob, StudioBatchJob

# Process-wide lock preventing race conditions when two job-start requests arrive simultaneously.
STUDIO_JOB_START_LOCK = threading.Lock()

MAX_CONCURRENT_AUTO_JOBS_LITE = 1
MAX_CONCURRENT_AUTO_JOBS_FULL = 20


def get_max_concurrent_auto_jobs(db: Session) -> int:
    """Full edition allows up to 20 concurrent Auto Pipeline jobs; Lite edition stays at 1."""
    return MAX_CONCURRENT_AUTO_JOBS_FULL if is_full_features_enabled(db) else MAX_CONCURRENT_AUTO_JOBS_LITE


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


def get_active_studio_job_summary(
    db: Session,
    *,
    exclude_auto_job_id: int | None = None,
    exclude_batch_job_id: int | None = None,
) -> dict[str, Any]:
    """Return active Studio job info plus concurrent Auto Pipeline capacity (20 on Full, 1 on Lite)."""
    active = get_active_studio_job(
        db,
        exclude_auto_job_id=exclude_auto_job_id,
        exclude_batch_job_id=exclude_batch_job_id,
    )
    auto_cnt_stmt = select(func.count(StudioAutoJob.id)).where(
        StudioAutoJob.status.in_(("queued", "running", "pausing"))
    )
    if exclude_auto_job_id is not None:
        auto_cnt_stmt = auto_cnt_stmt.where(StudioAutoJob.id != exclude_auto_job_id)
    active_auto_count = int(db.execute(auto_cnt_stmt).scalar() or 0)

    max_auto = get_max_concurrent_auto_jobs(db)
    if max_auto > 1:
        can_start_auto = active_auto_count < max_auto
    else:
        can_start_auto = active is None

    if active is None:
        return {
            "active": False,
            "job_type": None,
            "job_id": None,
            "batch_slug": None,
            "status": None,
            "label": None,
            "active_auto_jobs_count": active_auto_count,
            "max_concurrent_auto_jobs": max_auto,
            "can_start_new_auto_job": can_start_auto,
        }

    return {
        **active,
        "active_auto_jobs_count": active_auto_count,
        "max_concurrent_auto_jobs": max_auto,
        "can_start_new_auto_job": can_start_auto,
    }


def ensure_can_start_auto_job(
    db: Session,
    *,
    exclude_auto_job_id: int | None = None,
) -> None:
    """Enforce Auto Pipeline concurrency cap: up to 20 simultaneous Auto jobs on Full, strictly 1 on Lite."""
    summary = get_active_studio_job_summary(db, exclude_auto_job_id=exclude_auto_job_id)
    max_auto = int(summary["max_concurrent_auto_jobs"])
    active_auto_count = int(summary["active_auto_jobs_count"])

    if max_auto <= 1:
        if summary["active"]:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Đang có tiến trình {summary['label']} đang chạy. "
                    "Bản Lite chỉ cho phép chạy 1 job tại một thời điểm để tránh quá tải RAM và lỗi đăng CMS — "
                    "vui lòng chờ hoàn tất, bấm Tạm dừng hoặc Hủy tiến trình đang chạy trước."
                ),
            )
        return

    if active_auto_count >= max_auto:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Đang có {active_auto_count}/{max_auto} tiến trình Auto Pipeline đang chạy song song. "
                f"Bản Full cho phép chạy tối đa {max_auto} phiên Auto cùng lúc — vui lòng chờ 1 phiên hoàn tất, tạm dừng hoặc hủy trước khi tạo thêm."
            ),
        )


def ensure_no_other_studio_job_running(
    db: Session,
    *,
    exclude_auto_job_id: int | None = None,
    exclude_batch_job_id: int | None = None,
) -> None:
    """Enforce strict single-active-job execution (used by Batch Render and Lite mode)."""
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

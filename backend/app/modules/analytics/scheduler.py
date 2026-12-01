from datetime import datetime
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger

from app.core.database import SessionLocal
from app.modules.analytics import service

JOB_ID = "analytics_auto_sync"


class AnalyticsSchedulerManager:
    def __init__(self) -> None:
        self._scheduler = AsyncIOScheduler()
        self._started = False

    def start(self) -> None:
        if self._started:
            return
        self._scheduler.start()
        self._started = True
        with SessionLocal() as db:
            settings = service.get_or_create_settings(db)
            self.apply_settings(settings.auto_sync_enabled, settings.sync_interval_minutes)

    def shutdown(self) -> None:
        if self._started:
            self._scheduler.shutdown(wait=False)
            self._started = False

    def apply_settings(self, enabled: bool, interval_minutes: int) -> None:
        if not self._started:
            return
        existing = self._scheduler.get_job(JOB_ID)
        if existing is not None:
            self._scheduler.remove_job(JOB_ID)
        if enabled:
            self._scheduler.add_job(
                service.trigger_auto_sync_tick,
                trigger=IntervalTrigger(minutes=max(60, interval_minutes)),
                id=JOB_ID,
                replace_existing=True,
                max_instances=1,
                coalesce=True,
            )

    def get_next_run_time(self) -> datetime | None:
        if not self._started:
            return None
        job = self._scheduler.get_job(JOB_ID)
        return job.next_run_time if job else None


analytics_scheduler = AnalyticsSchedulerManager()

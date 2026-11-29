from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger

from app.modules.autopost import service

JOB_ID = "autopost_scheduled_dispatch"


class AutoPostSchedulerManager:
    def __init__(self) -> None:
        self._scheduler = AsyncIOScheduler()
        self._started = False

    def start(self) -> None:
        if self._started:
            return
        self._scheduler.start()
        self._started = True
        self._scheduler.add_job(
            service.dispatch_due_scheduled_campaigns,
            trigger=IntervalTrigger(seconds=20),
            id=JOB_ID,
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )

    def shutdown(self) -> None:
        if self._started:
            self._scheduler.shutdown(wait=False)
            self._started = False


autopost_scheduler = AutoPostSchedulerManager()

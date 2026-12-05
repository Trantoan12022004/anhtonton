from collections.abc import Callable, Iterator
from contextlib import contextmanager
import threading

HEAVY_AI_LOCK = threading.Lock()


@contextmanager
def acquire_heavy_ai_slot(on_wait: Callable[[], None] | None = None) -> Iterator[None]:
    """Serialize heavy AI model stages (Real-ESRGAN upscale & Whisper transcription) to 1 slot.

    Other pipeline stages (download, story scrape, color grading, overlays, FFmpeg encoding)
    continue running at the full configured concurrency outside this lock.
    """
    acquired = HEAVY_AI_LOCK.acquire(blocking=False)
    if not acquired:
        if on_wait is not None:
            try:
                on_wait()
            except Exception:
                pass
        HEAVY_AI_LOCK.acquire()
    try:
        yield
    finally:
        HEAVY_AI_LOCK.release()

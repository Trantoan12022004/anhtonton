import os
from pathlib import Path
import sys
import pytest

BACKEND_DIR = str(Path(__file__).resolve().parents[1])
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

# Disable license lock middleware by default for legacy module unit tests;
# test_license.py explicitly enables enforcement to verify lock/unlock behavior.
os.environ.setdefault("LICENSE_ENFORCEMENT_ENABLED", "false")

from app.core.config import (  # noqa: E402
    get_settings,
    set_active_custom_media_dir,
    set_active_sync_media_dir,
)
from app.core.meta_rate_guard import reset_guard_state  # noqa: E402

set_active_custom_media_dir(None)
set_active_sync_media_dir(None)
get_settings.cache_clear()


@pytest.fixture(autouse=True)
def _reset_settings_cache_after_test():
    set_active_custom_media_dir(None)
    set_active_sync_media_dir(None)
    reset_guard_state()
    yield
    set_active_custom_media_dir(None)
    set_active_sync_media_dir(None)
    reset_guard_state()
    get_settings.cache_clear()

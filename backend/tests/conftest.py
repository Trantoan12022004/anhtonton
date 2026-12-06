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

from app.core.config import get_settings  # noqa: E402

get_settings.cache_clear()


@pytest.fixture(autouse=True)
def _reset_settings_cache_after_test():
    yield
    get_settings.cache_clear()

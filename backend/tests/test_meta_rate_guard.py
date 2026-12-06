import json
import sys
from pathlib import Path
import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.meta_rate_guard import (
    ensure_token_ready,
    inspect_response_usage,
    is_circuit_breaker_error,
    is_sync_abort_error,
    meta_rate_guard,
    parse_usage_headers,
    record_meta_error,
    reset_guard_state,
)
from app.modules.facebook.graph_client import MetaGraphError


def test_parse_business_use_case_and_app_usage_headers():
    buc = {
        "1234567890": [
            {
                "type": "pages",
                "call_count": 78,
                "total_cputime": 45,
                "total_time": 62,
                "estimated_time_to_regain_access": 5,
            }
        ]
    }
    app_usage = {"call_count": 30, "total_cputime": 20, "total_time": 25}
    snap = parse_usage_headers(
        {
            "X-Business-Use-Case-Usage": json.dumps(buc),
            "X-App-Usage": json.dumps(app_usage),
        }
    )
    assert snap.max_pct == 78.0
    assert snap.estimated_wait_seconds == 300
    assert snap.source_header == "X-Business-Use-Case-Usage"


def test_usage_over_70_triggers_cooldown_and_blocks_subsequent_calls():
    reset_guard_state()
    token = "EAAB_TEST_USAGE_TOKEN_001"
    # Below threshold -> no cooldown
    assert inspect_response_usage(token, {"X-App-Usage": json.dumps({"call_count": 70, "total_cputime": 10, "total_time": 10})}) is None
    ensure_token_ready(token)

    # Above 70% -> triggers cooldown
    state = inspect_response_usage(
        token,
        {"X-App-Usage": json.dumps({"call_count": 75, "total_cputime": 40, "total_time": 50})},
    )
    assert state is not None
    assert state.remaining_seconds() >= 100

    with pytest.raises(MetaGraphError) as exc_info:
        ensure_token_ready(token)
    assert exc_info.value.is_rate_limit is True
    assert exc_info.value.code == 613
    reset_guard_state()


def test_usage_over_70_with_raise_on_cooldown_raises_immediately():
    reset_guard_state()
    token = "EAAB_TEST_RAISE_USAGE_002"
    buc = {
        "biz_1": [
            {"type": "pages", "call_count": 88, "total_cputime": 15, "total_time": 20, "estimated_time_to_regain_access": 4}
        ]
    }
    with pytest.raises(MetaGraphError) as exc_info:
        inspect_response_usage(token, {"X-Business-Use-Case-Usage": json.dumps(buc)}, raise_on_cooldown=True)
    assert exc_info.value.is_rate_limit is True
    assert (exc_info.value.retry_after_seconds or 0) >= 240
    reset_guard_state()


def test_circuit_breaker_error_detection_and_trip():
    reset_guard_state()
    token = "EAAB_TEST_CB_TOKEN_003"
    err_368 = MetaGraphError(
        "Để bảo vệ cộng đồng khỏi spam, chúng tôi giới hạn tần suất bạn đăng bài.",
        code=368,
        error_type="OAuthException",
    )
    assert is_circuit_breaker_error(err_368) is True
    assert is_sync_abort_error(err_368) is True

    record_meta_error(token, err_368)
    assert meta_rate_guard.get_cooldown(token) is not None
    with pytest.raises(MetaGraphError):
        ensure_token_ready(token)

    err_190 = MetaGraphError("Error validating application. Application has been deleted.", code=190)
    assert is_circuit_breaker_error(err_190) is False
    assert is_sync_abort_error(err_190) is True

    # Meta BUC page rate limit code 80001 must also trip circuit breaker
    err_80001 = MetaGraphError("There have been too many calls to this Page account.", code=80001)
    assert is_circuit_breaker_error(err_80001) is True
    assert is_sync_abort_error(err_80001) is True

    # Write-threshold 50% cooldown triggers at 55% even though read threshold is 70%
    write_tok = "EAAB_WRITE_THRESHOLD_TOKEN"
    state_read = inspect_response_usage(
        write_tok,
        {"x-app-usage": '{"call_count": 55, "total_cputime": 10, "total_time": 10}'},
        raise_on_cooldown=False,
    )
    assert state_read is None
    with pytest.raises(MetaGraphError) as write_exc:
        inspect_response_usage(
            write_tok,
            {"x-app-usage": '{"call_count": 55, "total_cputime": 10, "total_time": 10}'},
            threshold_pct=50.0,
            raise_on_cooldown=True,
        )
    assert write_exc.value.is_rate_limit is True
    reset_guard_state()

"""Behavioural checks for the shared retry backoff helper."""

from unittest.mock import MagicMock, patch

import pytest
from googleapiclient.errors import HttpError

from gcp.retry import DEFAULT_MAX_BACKOFF, call_with_rate_limit_retry, compute_backoff


def _rate_limit_error():
    return HttpError(resp=MagicMock(status=429), content=b"rate limited")


def _forbidden_error():
    return HttpError(resp=MagicMock(status=403), content=b"forbidden")


def _service_unavailable_error():
    return HttpError(resp=MagicMock(status=503), content=b"service unavailable")


def test_backoff_jitter_stays_within_one_second_of_delay():
    """Jitter adds between 0 and 1 second and the next delay doubles."""
    for _ in range(500):
        sleep_time, next_delay = compute_backoff(2.0, DEFAULT_MAX_BACKOFF)
        assert 2.0 <= sleep_time <= 3.0
        assert next_delay == 4.0


def test_backoff_next_delay_is_capped_at_max_backoff():
    """Doubling stops at the configured maximum."""
    sleep_time, next_delay = compute_backoff(50.0, 60.0)
    assert 50.0 <= sleep_time <= 51.0
    assert next_delay == 60.0


def test_backoff_sleep_is_capped_at_max_backoff():
    """Jitter never pushes the sleep past the configured maximum."""
    for _ in range(100):
        sleep_time, next_delay = compute_backoff(60.0, 60.0)
        assert sleep_time == 60.0
        assert next_delay == 60.0


class TestCallWithRateLimitRetry:
    """Test the call_with_rate_limit_retry helper."""

    def test_non_rate_limit_error_re_raised_after_one_request_no_sleep(self):
        """Non-rate-limit HttpError (e.g. 403) is re-raised immediately with no sleep."""
        request = MagicMock()
        err = _forbidden_error()
        request().execute.side_effect = err

        with patch("time.sleep") as mock_sleep, pytest.raises(HttpError) as excinfo:
            call_with_rate_limit_retry(request, max_retries=3, max_backoff=1.0)

        assert excinfo.value is err

        assert request().execute.call_count == 1
        mock_sleep.assert_not_called()

    def test_rate_limit_429_retries_exactly_max_retries_times_then_raises(self):
        """Repeated 429 retries exactly max_retries times, sleeps between attempts, then re-raises."""
        request = MagicMock()
        errors = [_rate_limit_error(), _rate_limit_error(), _rate_limit_error()]
        request().execute.side_effect = errors

        with patch("time.sleep") as mock_sleep, pytest.raises(HttpError) as excinfo:
            call_with_rate_limit_retry(request, max_retries=3, max_backoff=1.0)

        assert excinfo.value is errors[-1]  # the final error escapes, not an earlier one

        assert request().execute.call_count == 3
        assert mock_sleep.call_count == 2  # sleep between attempts, not after last

    def test_rate_limit_503_retries_exactly_max_retries_times_then_raises(self):
        """Repeated 503 retries exactly max_retries times, sleeps between attempts, then re-raises."""
        request = MagicMock()
        errors = [_service_unavailable_error(), _service_unavailable_error(), _service_unavailable_error()]
        request().execute.side_effect = errors

        with patch("time.sleep") as mock_sleep, pytest.raises(HttpError) as excinfo:
            call_with_rate_limit_retry(request, max_retries=3, max_backoff=1.0)

        assert excinfo.value is errors[-1]  # the final error escapes, not an earlier one

        assert request().execute.call_count == 3
        assert mock_sleep.call_count == 2

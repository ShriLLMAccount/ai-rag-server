"""Repeat calls to the tide service when they fail for a short time."""

import time

# Only these answers are worth a second try. 429 was removed in 2.2.0:
# the tide service counts repeated calls and would block us for longer.
RETRYABLE_STATUS = frozenset({502, 503, 504})


class ServiceUnavailable(Exception):
    """Raised after the last attempt has failed."""


def delay_before(attempt: int, base: float = 0.5, factor: float = 2, cap: float = 8) -> float:
    """Seconds to wait before the given retry; the first retry is 1."""
    return min(base * factor ** (attempt - 1), cap)


def call_with_retry(call, max_attempts: int = 4, sleep=time.sleep):
    """Run ``call`` until it gives a usable answer.

    ``call`` returns a pair (status, body). Any status that is not in
    RETRYABLE_STATUS is returned at once, also when it is an error,
    because repeating a bad request does not make it better.
    ``max_attempts`` counts the first call as well, so the default of 4
    means one call and three retries.
    """
    for attempt in range(1, max_attempts + 1):
        status, body = call()
        if status not in RETRYABLE_STATUS:
            return status, body
        if attempt < max_attempts:
            sleep(delay_before(attempt))
    raise ServiceUnavailable(f"gave up after {max_attempts} attempts")

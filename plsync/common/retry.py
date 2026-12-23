"""Retry with exponential backoff and jitter, plus an httpx helper that
retries transient failures (network errors, 429, 5xx)."""

from __future__ import annotations

import logging
import random
import time
from collections.abc import Callable
from typing import TypeVar

import httpx

log = logging.getLogger(__name__)

T = TypeVar("T")

RETRYABLE_STATUS = {408, 425, 429, 500, 502, 503, 504}


class RetryableHTTPError(Exception):
    """An HTTP response that is worth retrying."""

    def __init__(self, response: httpx.Response) -> None:
        super().__init__(f"HTTP {response.status_code} from {response.request.url}")
        self.response = response


def backoff_delay(attempt: int, base: float, cap: float) -> float:
    """Delay before retry number `attempt` (1-based): full-jitter exponential."""
    exp = min(cap, base * (2 ** (attempt - 1)))
    return random.uniform(exp / 2, exp)


def retry_call(
    fn: Callable[[], T],
    *,
    attempts: int = 4,
    base_delay: float = 1.0,
    max_delay: float = 30.0,
    retry_on: tuple[type[BaseException], ...] = (httpx.TransportError, RetryableHTTPError),
    what: str = "operation",
    sleep: Callable[[float], None] = time.sleep,
) -> T:
    """Call `fn` until it succeeds or `attempts` are exhausted."""
    for attempt in range(1, attempts + 1):
        try:
            return fn()
        except retry_on as exc:
            if attempt == attempts:
                log.error("%s failed after %d attempts: %s", what, attempts, exc)
                raise
            delay = backoff_delay(attempt, base_delay, max_delay)
            log.warning(
                "%s failed (attempt %d/%d): %s; retrying in %.1fs",
                what, attempt, attempts, exc, delay,
            )
            sleep(delay)
    raise AssertionError("unreachable")  # pragma: no cover


def request_with_retry(
    client: httpx.Client,
    method: str,
    url: str,
    *,
    attempts: int = 4,
    **kwargs: object,
) -> httpx.Response:
    """Send a request, retrying transport errors and retryable status codes.
    Non-retryable error statuses are raised as httpx.HTTPStatusError."""

    def _do() -> httpx.Response:
        response = client.request(method, url, **kwargs)  # type: ignore[arg-type]
        if response.status_code in RETRYABLE_STATUS:
            raise RetryableHTTPError(response)
        response.raise_for_status()
        return response

    try:
        return retry_call(_do, attempts=attempts, what=f"{method} {url}")
    except RetryableHTTPError as exc:
        # Surface the final failure as a normal HTTPStatusError.
        raise httpx.HTTPStatusError(
            str(exc), request=exc.response.request, response=exc.response
        ) from exc

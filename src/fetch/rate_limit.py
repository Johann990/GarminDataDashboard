"""Rate limiting, backoff retries, and atomic disk write helpers for raw API ingestion."""

from __future__ import annotations

import contextlib
import json
import logging
import os
import random
import secrets
import time
from pathlib import Path
from typing import Any, Callable, TypeVar

from garminconnect import (
    GarminConnectConnectionError,
    GarminConnectNotFoundError,
    GarminConnectTooManyRequestsError,
)

logger = logging.getLogger(__name__)
T = TypeVar("T")


class RateLimiter:
    """Enforces a minimum delay with small random jitter between API requests."""

    def __init__(
        self,
        min_interval: float = 2.0,
        jitter: float = 0.4,
        clock: Callable[[], float] = time.monotonic,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> None:
        if min_interval < 0.0:
            raise ValueError("min_interval must be >= 0.0")
        if jitter < 0.0:
            raise ValueError("jitter must be >= 0.0")
        self.min_interval = float(min_interval)
        self.jitter = float(jitter)
        self._clock = clock
        self._sleeper = sleeper
        self._last_request_at: float | None = None

    def wait(self) -> float:
        """Sleep if needed to honor `min_interval` and return the slept duration."""
        slept = 0.0
        now = self._clock()
        if self._last_request_at is not None and self.min_interval > 0.0:
            elapsed = now - self._last_request_at
            remaining = self.min_interval - elapsed
            if remaining > 0.0:
                delay = remaining + (random.uniform(0.0, self.jitter) if self.jitter > 0.0 else 0.0)
                self._sleeper(delay)
                slept = delay
        self._last_request_at = self._clock()
        return slept


def call_with_backoff(
    fn: Callable[..., T],
    *args: Any,
    rate_limiter: RateLimiter | None = None,
    max_retries: int = 2,
    base_backoff: float = 5.0,
    sleeper: Callable[[float], None] = time.sleep,
    **kwargs: Any,
) -> T | None:
    """Invoke a Garmin API callable with pacing and transient-error exponential backoff.

    - `GarminConnectTooManyRequestsError` (427/429) fails fast so we never hammer Garmin.
    - `GarminConnectNotFoundError` (404) returns `None`.
    - `GarminConnectConnectionError` retries up to `max_retries` times.
    """
    for attempt in range(max_retries + 1):
        if rate_limiter is not None:
            rate_limiter.wait()
        try:
            return fn(*args, **kwargs)
        except GarminConnectTooManyRequestsError:
            logger.warning("Garmin API 觸發頻率限制 (427/429)，立即中止請求以保護帳號安全。")
            raise
        except GarminConnectNotFoundError:
            logger.debug("Garmin API 回傳 404 Not Found (%s)，視為無資料。", getattr(fn, "__name__", fn))
            return None
        except GarminConnectConnectionError as exc:
            if attempt >= max_retries:
                raise
            wait_seconds = base_backoff * (2**attempt)
            logger.warning(
                "Garmin API 連線暫時異常 (%s)，將於 %.1f 秒後重試（第 %d/%d 次）...",
                exc,
                wait_seconds,
                attempt + 1,
                max_retries,
            )
            sleeper(wait_seconds)
    return None  # pragma: no cover


def write_bytes_atomic(path: Path, data: bytes) -> None:
    """Atomically write bytes via a sibling temporary file and os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f".{path.name}.{secrets.token_hex(6)}.tmp")
    try:
        with open(tmp_path, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except Exception:
        with contextlib.suppress(OSError):
            tmp_path.unlink()
        raise


def write_json_atomic(path: Path, payload: Any) -> None:
    """Atomically serialize JSON payload in UTF-8 without escaping non-ASCII characters."""
    encoded = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    write_bytes_atomic(path, encoded)

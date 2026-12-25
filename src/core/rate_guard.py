"""Token estimator and Groq rate guard for CraftiPy."""

import asyncio
import math
import re
import time
from typing import Mapping

from src.exception import RateLimitExceededError


def estimate_tokens(text: str) -> int:
    """Conservative heuristic to estimate token count from text.

    Uses ceil(len(text) / 3.5) to avoid undercounting code/HTML,
    with a minimum of 1 token for non-empty input.
    """
    if not text:
        return 0
    return max(1, int(math.ceil(len(text) / 3.5)))


def parse_duration_seconds(val: str) -> float:
    """Parse a duration string into seconds.

    Handles formats like:
    - "450ms" -> 0.45
    - "12s" -> 12.0
    - "1m5.2s" -> 65.2
    - "1m12.5s" -> 72.5
    - "30" -> 30.0
    """
    val = val.strip()
    if not val:
        return 0.0

    # Plain number (seconds)
    try:
        return float(val)
    except ValueError:
        pass

    total = 0.0
    # Match <number><unit> pairs, e.g. "1m12.5s", "450ms"
    pattern = re.compile(r"(\d+(?:\.\d+)?)(ms|s|m)")
    for match in pattern.finditer(val):
        amount = float(match.group(1))
        unit = match.group(2)
        if unit == "ms":
            total += amount / 1000.0
        elif unit == "s":
            total += amount
        elif unit == "m":
            total += amount * 60.0

    if total > 0:
        return total

    raise ValueError(f"Cannot parse duration: {val!r}")


class RateGuard:
    """Thread/async-safe rate guard tracking Groq rate-limit state."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self.remaining_requests: int | None = None
        self.remaining_tokens: int | None = None
        self.reset_at: float = 0.0  # epoch seconds

    def update_from_headers(self, headers: Mapping[str, str]) -> None:
        """Update rate-limit state from Groq response headers."""
        self.remaining_requests = self._parse_int_header(
            headers, "x-ratelimit-remaining-requests"
        )
        self.remaining_tokens = self._parse_int_header(
            headers, "x-ratelimit-remaining-tokens"
        )
        reset_requests = self._parse_float_header(
            headers, "x-ratelimit-reset-requests"
        )
        reset_tokens = self._parse_float_header(
            headers, "x-ratelimit-reset-tokens"
        )
        # Use the earliest reset time among requests and tokens
        candidates = [t for t in (reset_requests, reset_tokens) if t is not None]
        self.reset_at = min(candidates) if candidates else 0.0

    @staticmethod
    def _parse_int_header(headers: Mapping[str, str], key: str) -> int | None:
        val = headers.get(key)
        if val is None:
            return None
        try:
            return int(val)
        except (ValueError, TypeError):
            return None

    @staticmethod
    def _parse_float_header(headers: Mapping[str, str], key: str) -> float | None:
        val = headers.get(key)
        if val is None:
            return None
        try:
            return float(val)
        except (ValueError, TypeError):
            return None

    async def preflight_check(self, estimated_input_tokens: int) -> None:
        """Check if we have enough tokens before making a request.

        If remaining_tokens is known and below the estimate, either
        sleep until reset (if under 10s) or raise RateLimitExceededError.
        """
        async with self._lock:
            if self.remaining_tokens is None:
                return  # Unknown state, proceed optimistically

            if self.remaining_tokens >= estimated_input_tokens:
                return  # Enough tokens

            reset_in = self.reset_at - time.time()
            if reset_in > 0 and reset_in < 10:
                await asyncio.sleep(reset_in)
                return

            raise RateLimitExceededError(
                message="Insufficient tokens remaining",
                retry_after=max(reset_in, 0.0),
                limit_type="tpm",
            )

    async def handle_429(self, retry_after_header: str | None) -> float:
        """Handle a 429 response from Groq.

        Parses the retry-after header, sleeps with jittered backoff,
        and returns the actual sleep duration.
        """
        retry_after = 0.0
        if retry_after_header:
            try:
                retry_after = parse_duration_seconds(retry_after_header)
            except ValueError:
                retry_after = 1.0

        # Jittered backoff: add up to 25% jitter
        jitter = retry_after * 0.25
        sleep_for = retry_after + jitter

        async with self._lock:
            await asyncio.sleep(sleep_for)
            # Reset state after waiting; we don't know new limits yet
            self.remaining_requests = None
            self.remaining_tokens = None
            self.reset_at = time.time() + sleep_for

        return sleep_for

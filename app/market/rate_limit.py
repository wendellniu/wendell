"""Async token-bucket rate limiter.

Adaptors share one limiter instance so REST calls stay within the configured
requests-per-second budget. The bucket refills continuously and burst capacity
allows short spikes without throttling.
"""
from __future__ import annotations

import asyncio
import time


class TokenBucket:
    def __init__(self, rate: float, capacity: int | None = None) -> None:
        if rate <= 0:
            raise ValueError("rate must be positive")
        self.rate = rate
        self.capacity = max(1, capacity or int(rate))
        self._tokens = float(self.capacity)
        self._updated = time.monotonic()
        self._lock = asyncio.Lock()

    async def acquire(self, tokens: float = 1.0) -> None:
        """Wait until ``tokens`` are available, then consume them."""
        async with self._lock:
            while True:
                now = time.monotonic()
                elapsed = now - self._updated
                self._tokens = min(self.capacity, self._tokens + elapsed * self.rate)
                self._updated = now
                if self._tokens >= tokens:
                    self._tokens -= tokens
                    return
                await asyncio.sleep((tokens - self._tokens) / self.rate)

    @property
    def available(self) -> float:
        now = time.monotonic()
        refill = min(self.capacity, self._tokens + (now - self._updated) * self.rate)
        return refill

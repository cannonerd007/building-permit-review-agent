"""Bounded-Memory Sliding-Window API Rate Limiter & Quota Guard (v6.0).

Protects public internet deployments (and free-tier `GEMINI_API_KEY` quotas) against
brute-force login attempts and automated upload floods without external Redis dependencies.
"""

from __future__ import annotations

from collections import OrderedDict, deque
import os
import threading
import time
from typing import Callable

from fastapi import HTTPException, Request


class SlidingWindowRateLimiter:
    """Thread-safe LRU-bounded sliding-window rate limiter."""

    def __init__(self, max_tracked_keys: int = 4096) -> None:
        self.max_tracked_keys = max_tracked_keys
        self._lock = threading.Lock()
        self._buckets: OrderedDict[str, deque[float]] = OrderedDict()

    def check(self, key: str, limit: int, window_seconds: float = 60.0) -> tuple[bool, int]:
        """Return `(allowed, retry_after_seconds)`."""
        now = time.monotonic()
        cutoff = now - window_seconds

        with self._lock:
            dq = self._buckets.get(key)
            if dq is None:
                if len(self._buckets) >= self.max_tracked_keys:
                    self._buckets.popitem(last=False)
                dq = deque()
                self._buckets[key] = dq
            else:
                self._buckets.move_to_end(key)

            while dq and dq[0] <= cutoff:
                dq.popleft()

            if len(dq) >= limit:
                retry_after = max(1, int(window_seconds - (now - dq[0])) + 1)
                return False, retry_after

            dq.append(now)
            return True, 0

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()


def build_rate_limit_dependency(
    limiter: SlidingWindowRateLimiter,
    bucket_name: str,
    default_per_minute: int,
    env_override_var: str = "PERMIT_RATE_LIMIT_PER_MIN",
) -> Callable[[Request], None]:
    def _dep(request: Request) -> None:
        raw_env = os.environ.get(env_override_var, "").strip()
        limit = int(raw_env) if raw_env.isdigit() and int(raw_env) > 0 else default_per_minute
        client_host = (request.client.host if request.client else None) or "local"
        key = f"{bucket_name}:{client_host}"
        allowed, retry_after = limiter.check(key=key, limit=limit, window_seconds=60.0)
        if not allowed:
            raise HTTPException(
                status_code=429,
                detail=f"Rate limit exceeded ({limit}/min for {bucket_name}). Retry in {retry_after}s.",
                headers={"Retry-After": str(retry_after)},
            )

    return _dep

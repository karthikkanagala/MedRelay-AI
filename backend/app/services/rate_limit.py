from __future__ import annotations

import time
from collections import deque
from threading import Lock
from typing import Deque, Dict, Tuple

from fastapi import HTTPException, Request, status

from backend.app.config import settings


class SlidingWindowRateLimiter:
    """Bounded in-memory per-IP sliding-window rate limiter for free-tier public demo protection."""

    def __init__(self, max_clients: int = 1000) -> None:
        self._max_clients = max_clients
        self._lock = Lock()
        self._buckets: Dict[Tuple[str, str], Deque[float]] = {}

    def check(self, client_ip: str, bucket: str, max_requests: int, window_seconds: int = 60) -> None:
        if not settings.effective_rate_limit_enabled:
            return
        now = time.monotonic()
        cutoff = now - window_seconds
        key = (bucket, client_ip)
        with self._lock:
            if key not in self._buckets and len(self._buckets) >= self._max_clients:
                # Evict oldest bucket to keep memory strictly bounded
                oldest_key = next(iter(self._buckets))
                del self._buckets[oldest_key]
            q = self._buckets.setdefault(key, deque())
            while q and q[0] <= cutoff:
                q.popleft()
            if len(q) >= max_requests:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail=f"Public demo rate limit reached for {bucket} ({max_requests} requests/{window_seconds}s). Please retry shortly.",
                    headers={"Retry-After": str(window_seconds)},
                )
            q.append(now)

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()


rate_limiter = SlidingWindowRateLimiter()


def get_client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "").strip()
    if forwarded:
        return forwarded.split(",")[0].strip()
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def limit_requests(bucket: str, max_requests: int, window_seconds: int = 60):
    def _dep(request: Request) -> None:
        rate_limiter.check(get_client_ip(request), bucket, max_requests, window_seconds)

    return _dep

from __future__ import annotations

import copy
import time
from threading import Lock
from typing import Any, Callable, Dict, Hashable, Tuple

_CACHE_LOCK = Lock()
_CACHE_EPOCH: int = 0
_RESPONSE_CACHE: Dict[Tuple[int, Hashable], Tuple[float, Any]] = {}
_MAX_CACHE_ENTRIES = 64


def get_cache_epoch() -> int:
    with _CACHE_LOCK:
        return _CACHE_EPOCH


def bump_cache_epoch() -> int:
    """Invalidate shared read-only analytics caches whenever database state changes."""
    global _CACHE_EPOCH
    with _CACHE_LOCK:
        _CACHE_EPOCH += 1
        _RESPONSE_CACHE.clear()
        return _CACHE_EPOCH


def cached_epoch_call(
    key: Hashable,
    loader: Callable[[], Any],
    *,
    ttl_seconds: float = 120.0,
) -> Any:
    """Thread-safe bounded cache bound to the current DB mutation epoch."""
    now = time.monotonic()
    with _CACHE_LOCK:
        cache_key = (_CACHE_EPOCH, key)
        hit = _RESPONSE_CACHE.get(cache_key)
        if hit is not None and (now - hit[0]) < ttl_seconds:
            return copy.deepcopy(hit[1])

    value = loader()

    with _CACHE_LOCK:
        cache_key = (_CACHE_EPOCH, key)
        while len(_RESPONSE_CACHE) >= _MAX_CACHE_ENTRIES:
            oldest = next(iter(_RESPONSE_CACHE))
            del _RESPONSE_CACHE[oldest]
        _RESPONSE_CACHE[cache_key] = (time.monotonic(), copy.deepcopy(value))
    return value

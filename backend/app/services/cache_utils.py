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
        start_epoch = _CACHE_EPOCH
        cache_key = (start_epoch, key)
        hit = _RESPONSE_CACHE.get(cache_key)
        if hit is not None and (now - hit[0]) < ttl_seconds:
            return copy.deepcopy(hit[1])

    value = loader()

    with _CACHE_LOCK:
        if start_epoch == _CACHE_EPOCH:
            cache_key = (start_epoch, key)
            while len(_RESPONSE_CACHE) >= _MAX_CACHE_ENTRIES:
                oldest = next(iter(_RESPONSE_CACHE))
                del _RESPONSE_CACHE[oldest]
            _RESPONSE_CACHE[cache_key] = (time.monotonic(), copy.deepcopy(value))
            return value
        retry_epoch = _CACHE_EPOCH

    # A database mutation bumped the epoch while `loader()` was executing.
    # Recompute once against the latest snapshot and only cache if the epoch stayed stable.
    fresh_value = loader()
    with _CACHE_LOCK:
        if retry_epoch == _CACHE_EPOCH:
            cache_key = (retry_epoch, key)
            while len(_RESPONSE_CACHE) >= _MAX_CACHE_ENTRIES:
                oldest = next(iter(_RESPONSE_CACHE))
                del _RESPONSE_CACHE[oldest]
            _RESPONSE_CACHE[cache_key] = (time.monotonic(), copy.deepcopy(fresh_value))
    return fresh_value

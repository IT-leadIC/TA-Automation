"""Fixed-window rate limiting (per IP for login, per email for reset requests).

Redis in deployed environments; an in-process limiter for tests and single-process dev.

If Redis is unreachable the limiter fails OPEN and logs a warning. Per-account lockout is
stored in PostgreSQL and still protects every account, and a Redis outage must not stop
all staff from signing in.
"""

from __future__ import annotations

import logging
import threading
import time
from functools import lru_cache
from typing import Protocol

from app.core.config import get_settings

log = logging.getLogger(__name__)

_MAX_MEMORY_KEYS = 50_000


class RateLimiter(Protocol):
    def hit(self, key: str, *, limit: int, window_seconds: int) -> bool:
        """Count one attempt; return False when the limit is exceeded."""
        ...


class MemoryRateLimiter:
    def __init__(self) -> None:
        self._counts: dict[str, tuple[int, int]] = {}
        self._lock = threading.Lock()

    def hit(self, key: str, *, limit: int, window_seconds: int) -> bool:
        window = int(time.time() // window_seconds)
        with self._lock:
            w, n = self._counts.get(key, (window, 0))
            n = n + 1 if w == window else 1
            self._counts[key] = (window, n)
            if len(self._counts) > _MAX_MEMORY_KEYS:  # bound memory: drop the oldest half
                for old in list(self._counts)[: _MAX_MEMORY_KEYS // 2]:
                    del self._counts[old]
        return n <= limit


class RedisRateLimiter:
    def __init__(self, url: str) -> None:
        import redis  # local import: tests and tools do not need a Redis connection

        self._r = redis.Redis.from_url(url, socket_timeout=0.5, socket_connect_timeout=0.5)

    def hit(self, key: str, *, limit: int, window_seconds: int) -> bool:
        window = int(time.time() // window_seconds)
        rkey = f"rl:{key}:{window}"
        try:
            pipe = self._r.pipeline()
            pipe.incr(rkey)
            pipe.expire(rkey, window_seconds)
            count, _ = pipe.execute()
        except Exception:
            log.warning("rate limiter unavailable (Redis); request allowed")
            return True
        return int(count) <= limit


@lru_cache
def get_rate_limiter() -> RateLimiter:
    url = get_settings().redis_url
    return RedisRateLimiter(url) if url else MemoryRateLimiter()

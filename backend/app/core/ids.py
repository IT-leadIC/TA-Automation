"""Time-ordered UUIDv7 identifiers (RFC 9562 section 5.7).

Python 3.14 adds ``uuid.uuid7``; the production image runs 3.13, so it is implemented here.
IDs sort by creation time (good B-tree locality) and are not guessable in URLs.
"""

from __future__ import annotations

import os
import threading
import time
import uuid

_lock = threading.Lock()
_last_ms = 0
_counter = 0


def uuid7() -> uuid.UUID:
    """Return a new UUIDv7, monotonic within this process."""
    global _last_ms, _counter
    with _lock:
        now_ms = time.time_ns() // 1_000_000
        if now_ms > _last_ms:
            _last_ms = now_ms
            _counter = int.from_bytes(os.urandom(2), "big") & 0x07FF  # random start, room to grow
        else:
            # Same millisecond (or clock went back): keep order by bumping the 12-bit counter.
            _counter += 1
            if _counter > 0x0FFF:
                _last_ms += 1
                _counter = 0
        ms, counter = _last_ms, _counter

    rand_b = int.from_bytes(os.urandom(8), "big") & ((1 << 62) - 1)
    value = (ms & ((1 << 48) - 1)) << 80
    value |= 0x7 << 76  # version 7
    value |= counter << 64  # rand_a used as a monotonic counter (RFC 9562 method 1)
    value |= 0b10 << 62  # RFC 4122 variant
    value |= rand_b
    return uuid.UUID(int=value)


def uuid7_timestamp_ms(value: uuid.UUID) -> int:
    """Unix milliseconds encoded in a UUIDv7."""
    return value.int >> 80

"""Time-ordered identifiers (UUIDv7, RFC 9562).

Python 3.13 has no ``uuid.uuid7``; this implementation uses a 48-bit millisecond timestamp
and a 12-bit sequence counter (``rand_a``) so ids generated in the same millisecond by this
process remain strictly increasing.
"""

from __future__ import annotations

import os
import threading
import time
import uuid

_lock = threading.Lock()
_last_ms = 0
_seq = 0


def new_id() -> str:
    global _last_ms, _seq
    with _lock:
        ms = time.time_ns() // 1_000_000
        if ms <= _last_ms:
            ms = _last_ms
            _seq += 1
            if _seq > 0xFFF:  # sequence exhausted: borrow the next millisecond
                ms += 1
                _seq = 0
        else:
            _seq = 0
        _last_ms = ms
        seq = _seq
    rand_b = int.from_bytes(os.urandom(8), "big") & ((1 << 62) - 1)
    value = (ms & ((1 << 48) - 1)) << 80
    value |= 0x7 << 76  # version 7
    value |= seq << 64
    value |= 0b10 << 62  # RFC 4122 variant
    value |= rand_b
    return str(uuid.UUID(int=value))


def new_trace_id() -> str:
    """Short id for correlating a user-visible error with a log entry."""
    return os.urandom(6).hex()

"""Thread-safe cancellation token.

Coroutines are cancelled through ``asyncio.Task.cancel()``; code running in worker threads
(``asyncio.to_thread``) cannot be interrupted that way and must poll this token at chunk
boundaries (docs/14 §4.3).
"""

from __future__ import annotations

import asyncio
import threading


class CancelToken:
    def __init__(self) -> None:
        self._event = threading.Event()

    def cancel(self) -> None:
        self._event.set()

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def raise_if_cancelled(self) -> None:
        if self._event.is_set():
            raise asyncio.CancelledError

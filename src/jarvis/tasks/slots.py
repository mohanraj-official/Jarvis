"""Priority-aware concurrency slots per resource class (docs/14 §3)."""

from __future__ import annotations

import asyncio
import heapq
import itertools
from dataclasses import dataclass, field


@dataclass(order=True)
class _Waiter:
    sort_key: tuple[int, int]
    future: asyncio.Future[None] = field(compare=False)


class PrioritySlots:
    """Like a semaphore, but waiters with higher priority are admitted first
    (FIFO within the same priority)."""

    def __init__(self, limit: int) -> None:
        if limit < 1:
            raise ValueError("limit must be >= 1")
        self.limit = limit
        self.active = 0
        self._heap: list[_Waiter] = []
        self._seq = itertools.count()

    @property
    def waiting(self) -> int:
        return sum(1 for w in self._heap if not w.future.done())

    async def acquire(self, priority: int) -> None:
        if self.active < self.limit and self.waiting == 0:
            self.active += 1
            return
        fut: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        heapq.heappush(self._heap, _Waiter((-priority, next(self._seq)), fut))
        try:
            await fut
        except asyncio.CancelledError:
            if fut.done() and not fut.cancelled():
                # Slot was granted at the same moment we were cancelled: give it back.
                self.release()
            raise

    def release(self) -> None:
        self.active -= 1
        while self._heap:
            waiter = heapq.heappop(self._heap)
            if not waiter.future.done():
                self.active += 1
                waiter.future.set_result(None)
                return

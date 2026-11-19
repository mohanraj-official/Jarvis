"""Per-task context handed to task functions (docs/14 §1)."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from jarvis.tasks.cancel import CancelToken

if TYPE_CHECKING:
    from jarvis.contracts.tasks import TaskSpec
    from jarvis.tasks.manager import TaskFn, TaskHandle, TaskManager


class TaskContext:
    def __init__(
        self,
        manager: TaskManager,
        task_id: str,
        loop: asyncio.AbstractEventLoop,
        *,
        progress_hz: float,
    ) -> None:
        self._manager = manager
        self.task_id = task_id
        self.cancel = CancelToken()
        self._loop = loop
        self._loop_thread = threading.get_ident()
        self._min_interval = 1.0 / progress_hz if progress_hz > 0 else 0.0
        self._last_emit = 0.0
        self._pending: tuple[float | None, str | None] | None = None
        self._flush_handle: asyncio.TimerHandle | None = None
        self.resume_gate = asyncio.Event()
        self.resume_gate.set()

    # -- progress -----------------------------------------------------------------------
    def progress(self, fraction: float | None = None, message: str | None = None) -> None:
        """Report progress. Thread-safe; throttled to ``progress_hz`` (latest value wins,
        and the final value of a burst is always delivered)."""
        if fraction is not None:
            fraction = min(max(float(fraction), 0.0), 1.0)
        if threading.get_ident() != self._loop_thread:
            self._loop.call_soon_threadsafe(self._progress_on_loop, fraction, message)
        else:
            self._progress_on_loop(fraction, message)

    def _progress_on_loop(self, fraction: float | None, message: str | None) -> None:
        now = self._loop.time()
        wait = self._last_emit + self._min_interval - now
        if wait <= 0 and self._flush_handle is None:
            self._emit(fraction, message)
            return
        self._pending = (fraction, message)
        if self._flush_handle is None:
            self._flush_handle = self._loop.call_later(max(wait, 0.0), self._flush)

    def _flush(self) -> None:
        self._flush_handle = None
        if self._pending is not None:
            fraction, message = self._pending
            self._pending = None
            self._emit(fraction, message)

    def _emit(self, fraction: float | None, message: str | None) -> None:
        self._last_emit = self._loop.time()
        self._manager._on_progress(self.task_id, fraction, message)

    def flush_progress(self) -> None:
        if self._flush_handle is not None:
            self._flush_handle.cancel()
            self._flush()

    # -- events, checkpoints, pause, children ------------------------------------------
    def event(self, type_: str, data: dict[str, Any] | None = None) -> None:
        self._manager._on_event(self.task_id, type_, data or {})

    async def checkpoint(self, state: dict[str, Any]) -> None:
        await self._manager._checkpoint(self.task_id, state)

    async def wait_if_paused(self) -> None:
        await self.resume_gate.wait()

    async def spawn_child(self, spec: TaskSpec, fn: TaskFn) -> TaskHandle:
        child = spec.model_copy(update={"parent_id": self.task_id})
        return await self._manager.submit(child, fn)

    async def run_in_thread(self, fn: Callable[..., Any], *args: Any) -> Any:
        """Run blocking ``fn`` in the shared I/O pool. ``fn`` should poll ``self.cancel``."""
        return await asyncio.to_thread(fn, *args)

    async def waiting_for_approval(self, awaitable: Awaitable[Any]) -> Any:
        """Mark the task ``waiting_approval`` while ``awaitable`` (an approval) is pending."""
        await self._manager._set_waiting_approval(self.task_id, True)
        try:
            return await awaitable
        finally:
            await self._manager._set_waiting_approval(self.task_id, False)

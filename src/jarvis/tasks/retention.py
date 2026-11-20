"""Task history retention (FR-TSK-007): finished tasks older than ``tasks.retention_days``
(default 90) are deleted with their events and step tasks, by a low-priority task that runs a
minute after start-up and then once a day."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Callable
from datetime import timedelta
from typing import Any

from jarvis.contracts.tasks import TERMINAL_STATES, TaskSpec
from jarvis.core.clock import to_iso, utc_now

log = logging.getLogger(__name__)
FIRST_RUN_S = 60.0
EVERY_S = 24 * 3600.0
SPEC = TaskSpec(kind="tasks.retention", title="Clean up old task history", resource_class="io",
                priority=5, notify="never", requested_by="system")  # fmt: skip


def cutoff_iso(days: int, now=None) -> str:
    return to_iso((now or utc_now()) - timedelta(days=days))


async def purge(repo, days: int, now=None) -> int:
    return await repo.purge_finished(cutoff_iso(days, now), set(TERMINAL_STATES))


class RetentionScheduler:
    def __init__(
        self,
        tasks,
        days: Callable[[], int],
        *,
        first_s: float = FIRST_RUN_S,
        every_s: float = EVERY_S,
    ) -> None:
        self.tasks = tasks
        self.days = days
        self.first_s = first_s
        self.every_s = every_s
        self._loop_task: asyncio.Task[None] | None = None

    def start(self) -> None:
        if self.tasks.repo is not None and self._loop_task is None:
            self._loop_task = asyncio.create_task(self._loop(), name="task-retention")

    async def stop(self) -> None:
        if self._loop_task is not None:
            self._loop_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._loop_task
            self._loop_task = None

    async def run_once(self) -> Any:
        async def run(ctx) -> dict[str, Any]:
            removed = await purge(self.tasks.repo, self.days())
            ctx.progress(1.0, f"Removed {removed} old task(s)")
            return {"removed": removed, "days": self.days()}

        return await self.tasks.submit(SPEC, run)

    async def _loop(self) -> None:
        await asyncio.sleep(self.first_s)
        while True:
            try:
                await self.run_once()
            except Exception:
                log.exception("task retention could not start")
            await asyncio.sleep(self.every_s)

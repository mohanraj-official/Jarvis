"""NFR-PERF-001: the GUI thread must stay responsive while the core does long work.

For 10 s the core concurrently: blocks an I/O worker thread, awaits a long sleep, and runs
a task publishing progress every 20 ms (events stream into the Tasks page). The GUI timer
watchdog must never see a gap above 100 ms.
"""

from __future__ import annotations

import asyncio
import time

import pytest

from jarvis.contracts.tasks import TaskSpec
from jarvis.tasks.context import TaskContext
from jarvis.ui.watchdog import StallWatchdog

pytestmark = [pytest.mark.ui, pytest.mark.slow]
DURATION_S = 10.0


def test_gui_stays_responsive_during_core_work(desktop, qtbot) -> None:
    services = desktop.services
    desktop.window.show()
    desktop.window.show_page("tasks")

    async def blocker(ctx: TaskContext) -> None:
        await asyncio.to_thread(time.sleep, DURATION_S)

    async def sleeper(ctx: TaskContext) -> None:
        await asyncio.sleep(DURATION_S)

    async def chatty(ctx: TaskContext) -> None:
        end = time.monotonic() + DURATION_S
        i = 0
        while time.monotonic() < end:
            i += 1
            ctx.progress((i % 100) / 100, f"step {i}")
            await asyncio.sleep(0.02)

    async def submit_all():
        for fn, title in (
            (blocker, "Blocking worker"),
            (sleeper, "Long await"),
            (chatty, "Chatty progress"),
        ):
            await services.tasks.submit(TaskSpec(kind="test.load", title=title), fn)

    watchdog = StallWatchdog(interval_ms=20, threshold_ms=100)
    watchdog.start()
    desktop.bridge.call(submit_all())
    qtbot.wait(int(DURATION_S * 1000) + 500)
    watchdog.stop()
    assert watchdog.ticks > (DURATION_S * 1000 / 20) * 0.8, "timer starved"
    assert watchdog.max_gap_ms < 100, f"GUI stalled for {watchdog.max_gap_ms:.0f} ms"
    page = desktop.window.pages["tasks"]
    assert len(page.history.rows) == 3


def test_bridge_call_after_shutdown_reports_cancelled_instead_of_raising(qtbot) -> None:
    """A debounce timer firing while the app closes must not raise inside a Qt slot."""
    import asyncio

    from jarvis.contracts.errors import ErrorCode
    from jarvis.core.events import EventBus
    from jarvis.core.runtime import CoreRuntime
    from jarvis.ui.bridge import CoreBridge

    rt = CoreRuntime(EventBus())
    bridge = CoreBridge(rt, EventBus())
    errors: list = []
    coro = asyncio.sleep(0)
    fut = bridge.call(
        coro, lambda _r: errors.append("done?!"), errors.append
    )  # runtime never started
    assert fut.cancelled() and coro.cr_frame is None  # closed, never awaited
    qtbot.waitUntil(lambda: bool(errors), timeout=1000)
    assert errors[0].code is ErrorCode.CANCELLED
    bridge.close()

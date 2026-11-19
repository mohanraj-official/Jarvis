"""TaskManager against a real SQLite database."""

from __future__ import annotations

import asyncio
import contextlib
import sys
import time

import psutil
import pytest

from jarvis.contracts.errors import ErrorCode, JarvisError
from jarvis.contracts.tasks import TaskSpec, TaskState
from jarvis.core.events import EventBus
from jarvis.core.procs import ProcessSupervisor
from jarvis.data.db import Database
from jarvis.data.repos.tasks import TaskRepository
from jarvis.tasks.context import TaskContext
from jarvis.tasks.manager import TaskManager

pytestmark = pytest.mark.integration
S = TaskState


def spec(title: str = "t", **kw) -> TaskSpec:
    return TaskSpec(kind="test", title=title, **kw)


async def test_success_is_persisted_with_events(manager: TaskManager, db: Database) -> None:
    async def fn(ctx: TaskContext) -> dict:
        ctx.progress(0.5, "half")
        ctx.event("note", {"a": 1})
        return {"answer": 42}

    snap = await (await manager.submit(spec("ok"), fn)).wait()
    assert snap.status is S.SUCCEEDED and snap.result == {"answer": 42} and snap.progress == 1.0
    await manager.flush()
    stored = await TaskRepository(db).get(snap.id)
    assert stored is not None and stored.status is S.SUCCEEDED and stored.result == {"answer": 42}
    events = await manager.events(snap.id)
    states = [(e["data"]["from"], e["data"]["to"]) for e in events if e["type"] == "state"]
    assert states == [("pending", "queued"), ("queued", "running"), ("running", "succeeded")]
    assert any(e["type"] == "note" for e in events)


async def test_expected_failure(manager: TaskManager) -> None:
    async def fn(ctx: TaskContext) -> None:
        raise JarvisError.of(ErrorCode.NOT_FOUND, "no such file", hint="check the path")

    handle = await manager.submit(spec(), fn)
    snap = await handle.wait()
    assert snap.status is S.FAILED
    assert snap.error is not None and snap.error.code is ErrorCode.NOT_FOUND
    with pytest.raises(JarvisError):
        await handle.result()


async def test_unexpected_exception_gets_trace_id(manager: TaskManager) -> None:
    async def fn(ctx: TaskContext) -> None:
        raise ZeroDivisionError

    snap = await (await manager.submit(spec(), fn)).wait()
    assert snap.status is S.FAILED
    assert snap.error.code is ErrorCode.INTERNAL and snap.error.trace_id


async def test_timeout(manager: TaskManager) -> None:
    async def fn(ctx: TaskContext) -> None:
        await asyncio.sleep(10)

    started = time.monotonic()
    snap = await (await manager.submit(spec(timeout_s=0.2), fn)).wait()
    assert snap.status is S.TIMED_OUT and snap.error.code is ErrorCode.TIMEOUT
    assert time.monotonic() - started < 2


async def test_cancel_running_coroutine_fast(manager: TaskManager) -> None:
    started_evt = asyncio.Event()

    async def fn(ctx: TaskContext) -> None:
        started_evt.set()
        await asyncio.sleep(60)

    handle = await manager.submit(spec(), fn)
    await started_evt.wait()
    t0 = time.monotonic()
    snap = await handle.cancel()
    assert snap.status is S.CANCELLED
    assert time.monotonic() - t0 < 1.0
    events = await manager.events(snap.id)
    assert ("running", "cancelling") in [
        (e["data"]["from"], e["data"]["to"]) for e in events if e["type"] == "state"
    ]


async def test_cancel_while_queued(bus: EventBus, db: Database) -> None:
    mgr = TaskManager(bus, TaskRepository(db), slots={"cpu_heavy": 1})
    await mgr.start()
    try:
        gate = asyncio.Event()

        async def blocker(ctx: TaskContext) -> None:
            await gate.wait()

        first = await mgr.submit(spec(resource_class="cpu_heavy"), blocker)
        second = await mgr.submit(spec(resource_class="cpu_heavy"), blocker)
        await asyncio.sleep(0.05)
        assert second.snapshot().status is S.QUEUED
        assert (await second.cancel()).status is S.CANCELLED
        gate.set()
        assert (await first.wait()).status is S.SUCCEEDED
    finally:
        await mgr.shutdown()


async def test_resource_slots_limit_concurrency(bus: EventBus, db: Database) -> None:
    mgr = TaskManager(bus, TaskRepository(db), slots={"llm": 1})
    await mgr.start()
    running = 0
    peak = 0

    async def fn(ctx: TaskContext) -> None:
        nonlocal running, peak
        running += 1
        peak = max(peak, running)
        await asyncio.sleep(0.05)
        running -= 1

    try:
        handles = [await mgr.submit(spec(resource_class="llm"), fn) for _ in range(4)]
        await asyncio.gather(*(h.wait() for h in handles))
        assert peak == 1
    finally:
        await mgr.shutdown()


async def test_parent_cancel_cascades_to_children(manager: TaskManager) -> None:
    child_handle: list = []
    ready = asyncio.Event()

    async def child(ctx: TaskContext) -> None:
        await asyncio.sleep(60)

    async def parent(ctx: TaskContext) -> None:
        child_handle.append(await ctx.spawn_child(spec("child"), child))
        ready.set()
        await asyncio.sleep(60)

    handle = await manager.submit(spec("parent"), parent)
    await ready.wait()
    await handle.cancel()
    child_snap = await asyncio.wait_for(child_handle[0].wait(), 2)
    assert child_snap.status is S.CANCELLED
    assert child_snap.parent_id == handle.id


async def test_task_ignoring_cancellation_is_forced(manager: TaskManager) -> None:
    started_evt = asyncio.Event()

    async def stubborn(ctx: TaskContext) -> None:
        started_evt.set()
        for _ in range(30):
            with contextlib.suppress(asyncio.CancelledError):
                await asyncio.sleep(0.1)

    handle = await manager.submit(spec(), stubborn)
    await started_evt.wait()
    t0 = time.monotonic()
    snap = await handle.cancel()
    assert snap.status is S.CANCELLED
    assert snap.error.details.get("forced") is True
    assert time.monotonic() - t0 < manager.cancel_grace_s + 0.5


async def test_cancel_kills_child_process_tree(manager: TaskManager) -> None:
    procs = ProcessSupervisor()
    pids: list[int] = []

    async def fn(ctx: TaskContext) -> None:
        await procs.run(
            [
                sys.executable,
                "-c",
                "import os,time; print(os.getpid(), flush=True); time.sleep(60)",
            ],
            timeout=120,
            on_line=lambda _s, line: pids.append(int(line)) if line.isdigit() else None,
        )

    handle = await manager.submit(spec(), fn)
    for _ in range(200):
        if pids:
            break
        await asyncio.sleep(0.05)
    assert pids, "child process did not start"
    t0 = time.monotonic()
    snap = await handle.cancel()
    assert snap.status is S.CANCELLED
    assert time.monotonic() - t0 < 3
    await asyncio.sleep(0.2)
    assert not psutil.pid_exists(pids[0])


async def test_pause_and_resume(manager: TaskManager) -> None:
    steps: list[int] = []

    async def fn(ctx: TaskContext) -> None:
        for i in range(6):
            await ctx.wait_if_paused()
            steps.append(i)
            await asyncio.sleep(0.03)

    handle = await manager.submit(spec(pausable=True), fn)
    await asyncio.sleep(0.05)
    assert (await manager.pause(handle.id)).status is S.PAUSED
    await asyncio.sleep(0.05)
    frozen = len(steps)
    await asyncio.sleep(0.15)
    assert len(steps) == frozen  # no progress while paused
    assert (await manager.resume(handle.id)).status is S.RUNNING
    assert (await handle.wait()).status is S.SUCCEEDED
    assert steps == list(range(6))


async def test_pause_rejected_for_non_pausable(manager: TaskManager) -> None:
    async def fn(ctx: TaskContext) -> None:
        await asyncio.sleep(0.2)

    handle = await manager.submit(spec(), fn)
    with pytest.raises(JarvisError) as err:
        await manager.pause(handle.id)
    assert err.value.code is ErrorCode.CONFLICT
    await handle.wait()


async def test_waiting_approval_state(manager: TaskManager) -> None:
    seen: list[str] = []

    async def fn(ctx: TaskContext) -> str:
        approval: asyncio.Future[str] = asyncio.get_running_loop().create_future()
        asyncio.get_running_loop().call_later(0.05, approval.set_result, "allow")
        seen.append(manager.get(ctx.task_id).status.value)
        decision = await ctx.waiting_for_approval(approval)
        seen.append(manager.get(ctx.task_id).status.value)
        return {"decision": decision}

    handle = await manager.submit(spec(), fn)
    await asyncio.sleep(0.02)
    mid = handle.snapshot().status
    snap = await handle.wait()
    assert mid is S.WAITING_APPROVAL
    assert seen == ["running", "running"]
    assert snap.result == {"decision": "allow"}


async def test_interrupted_tasks_marked_at_startup(bus: EventBus, db: Database) -> None:
    mgr = TaskManager(bus, TaskRepository(db))
    await mgr.start()
    gate = asyncio.Event()

    async def fn(ctx: TaskContext) -> None:
        await gate.wait()

    handle = await mgr.submit(spec("left running"), fn)
    await asyncio.sleep(0.05)
    await mgr.flush()
    # Simulate a crash: abandon this manager without shutdown.
    handle_id = handle.id
    mgr._accepting = False
    if mgr._writer:
        mgr._writer.cancel()

    fresh = TaskManager(bus, TaskRepository(db))
    interrupted = await fresh.start()
    try:
        assert handle_id in interrupted
        stored = await TaskRepository(db).get(handle_id)
        assert stored.status is S.INTERRUPTED and stored.finished_at is not None
    finally:
        gate.set()
        await fresh.shutdown()
        await mgr.shutdown()


async def test_submit_after_shutdown_rejected(bus: EventBus) -> None:
    mgr = TaskManager(bus)
    await mgr.start()
    await mgr.shutdown()

    async def fn(ctx: TaskContext) -> None:
        return None

    with pytest.raises(JarvisError) as err:
        await mgr.submit(spec(), fn)
    assert err.value.code is ErrorCode.UNAVAILABLE


async def test_shutdown_cancels_active_tasks(bus: EventBus, db: Database) -> None:
    mgr = TaskManager(bus, TaskRepository(db))
    await mgr.start()

    async def fn(ctx: TaskContext) -> None:
        await asyncio.sleep(60)

    handles = [await mgr.submit(spec(), fn) for _ in range(3)]
    await asyncio.sleep(0.05)
    t0 = time.monotonic()
    await mgr.shutdown(grace=2)
    assert time.monotonic() - t0 < 3
    for h in handles:
        assert (await TaskRepository(db).get(h.id)).status is S.CANCELLED


async def test_bus_events_published(manager: TaskManager) -> None:
    topics: list[str] = []
    manager.bus.subscribe("task.*", lambda e: topics.append(e.topic))

    async def fn(ctx: TaskContext) -> None:
        return None

    await (await manager.submit(spec(), fn)).wait()
    assert topics[0] == "task.created" and topics[-1] == "task.finished"

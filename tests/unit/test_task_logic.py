"""Pure task-manager logic: state machine, slots, throttling, cancel token."""

from __future__ import annotations

import asyncio
import itertools

import pytest

from jarvis.contracts.tasks import TERMINAL_STATES, TaskSpec, TaskState
from jarvis.tasks.cancel import CancelToken
from jarvis.tasks.context import TaskContext
from jarvis.tasks.manager import TRANSITIONS, TaskManager, can_transition
from jarvis.tasks.slots import PrioritySlots

pytestmark = pytest.mark.unit
S = TaskState

ALLOWED = {
    (S.PENDING, S.QUEUED), (S.PENDING, S.CANCELLED),
    (S.QUEUED, S.RUNNING), (S.QUEUED, S.CANCELLED),
    (S.RUNNING, S.SUCCEEDED), (S.RUNNING, S.FAILED), (S.RUNNING, S.TIMED_OUT),
    (S.RUNNING, S.CANCELLING), (S.RUNNING, S.CANCELLED), (S.RUNNING, S.WAITING_APPROVAL),
    (S.RUNNING, S.PAUSED),
    (S.WAITING_APPROVAL, S.RUNNING), (S.WAITING_APPROVAL, S.CANCELLING),
    (S.WAITING_APPROVAL, S.CANCELLED), (S.WAITING_APPROVAL, S.FAILED),
    (S.WAITING_APPROVAL, S.TIMED_OUT),
    (S.PAUSED, S.RUNNING), (S.PAUSED, S.CANCELLING), (S.PAUSED, S.CANCELLED),
    (S.CANCELLING, S.CANCELLED), (S.CANCELLING, S.SUCCEEDED), (S.CANCELLING, S.FAILED),
    (S.CANCELLING, S.TIMED_OUT),
    (S.INTERRUPTED, S.QUEUED),  # resume
    (S.FAILED, S.QUEUED), (S.TIMED_OUT, S.QUEUED),  # retry (Phase 15)
}  # fmt: skip


@pytest.mark.parametrize("src,dst", list(itertools.product(TaskState, TaskState)))
def test_transition_table_exhaustive(src: TaskState, dst: TaskState) -> None:
    assert can_transition(src, dst) == ((src, dst) in ALLOWED)


def test_terminal_states_have_no_exit_except_resume_or_retry() -> None:
    for state in TERMINAL_STATES:
        expected = {S.QUEUED} if state in (S.INTERRUPTED, S.FAILED, S.TIMED_OUT) else set()
        assert set(TRANSITIONS[state]) == expected


async def test_priority_slots_order() -> None:
    slots = PrioritySlots(1)
    await slots.acquire(50)  # occupy
    order: list[str] = []

    async def worker(name: str, prio: int) -> None:
        await slots.acquire(prio)
        order.append(name)
        slots.release()

    tasks = [
        asyncio.create_task(worker("low", 10)),
        asyncio.create_task(worker("high", 90)),
        asyncio.create_task(worker("mid-a", 50)),
        asyncio.create_task(worker("mid-b", 50)),
    ]
    await asyncio.sleep(0.01)
    slots.release()
    await asyncio.gather(*tasks)
    assert order == ["high", "mid-a", "mid-b", "low"]
    assert slots.active == 0


async def test_cancelled_waiter_does_not_leak_slot() -> None:
    slots = PrioritySlots(1)
    await slots.acquire(50)
    waiter = asyncio.create_task(slots.acquire(50))
    await asyncio.sleep(0.01)
    waiter.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiter
    slots.release()
    assert slots.active == 0
    await asyncio.wait_for(slots.acquire(1), 0.5)


def test_cancel_token() -> None:
    tok = CancelToken()
    tok.raise_if_cancelled()
    tok.cancel()
    assert tok.cancelled
    with pytest.raises(asyncio.CancelledError):
        tok.raise_if_cancelled()


async def test_progress_is_throttled_and_final_value_delivered(memory_manager: TaskManager) -> None:
    updates: list[float | None] = []
    memory_manager.bus.attach_loop(asyncio.get_running_loop())
    memory_manager.bus.subscribe(
        "task.updated",
        lambda e: (
            updates.append(e.payload["progress"]) if e.payload["status"] == "running" else None
        ),
    )

    async def fn(ctx: TaskContext) -> None:
        for i in range(1, 101):
            ctx.progress(i / 100)
        await asyncio.sleep(0.6)

    handle = await memory_manager.submit(TaskSpec(kind="t", title="burst"), fn)
    await handle.wait()
    await asyncio.sleep(0)
    progress_values = [u for u in updates if u is not None]
    assert 1 <= len(progress_values) <= 3  # 100 calls collapse to the first + trailing flush
    assert progress_values[-1] == 1.0


async def test_progress_from_worker_thread(memory_manager: TaskManager) -> None:
    async def fn(ctx: TaskContext) -> dict:
        def blocking() -> int:
            for i in range(5):
                ctx.progress(i / 4, "thread")
            return 5

        n = await ctx.run_in_thread(blocking)
        await asyncio.sleep(0.3)
        return {"n": n}

    handle = await memory_manager.submit(TaskSpec(kind="t", title="thread"), fn)
    snap = await handle.wait()
    assert snap.result == {"n": 5}
    assert snap.progress == 1.0

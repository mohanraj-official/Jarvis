"""Resource policy through the real TaskManager (prompt 15 §14) with mocked battery and memory:
heavy background tasks wait (with the reason shown), interactive work does not, the wait ends when
conditions change or a task finishes, and "start anyway" overrides it. Also: queued background
tasks are overtaken by interactive work (priority), and llm + cpu_heavy share memory."""

from __future__ import annotations

import asyncio

import pytest

from jarvis.contracts.tasks import TaskSpec, TaskState
from jarvis.core.events import EventBus
from jarvis.data.db import Database
from jarvis.data.repos.tasks import TaskRepository
from jarvis.tasks.manager import TaskManager
from jarvis.tasks.policy import PolicySettings, ResourcePolicy, Resources

pytestmark = pytest.mark.integration
S = TaskState


class World:
    """Mutable battery/memory the policy reads."""

    def __init__(self) -> None:
        self.r = Resources(80.0, True, 8.0, 16.0)

    def read(self) -> Resources:
        return self.r


@pytest.fixture
async def env(bus: EventBus, db: Database):
    world = World()
    tm = TaskManager(
        bus,
        TaskRepository(db),
        policy=ResourcePolicy(PolicySettings, read=world.read),
        recheck_s=0.2,
    )
    await tm.start()
    yield tm, world
    await tm.shutdown()


def job(log: list, name: str, hold: asyncio.Event | None = None):
    async def run(ctx):
        log.append(name)
        if hold is not None:
            await hold.wait()
        return {"name": name}

    return run


async def until(pred, timeout: float = 5.0) -> None:
    for _ in range(int(timeout / 0.02)):
        if pred():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("condition not reached")


async def test_low_battery_holds_background_llm_work_until_plugged_in(env) -> None:
    tm, world = env
    world.r = Resources(15.0, False, 8.0, 16.0)
    ran: list[str] = []
    bg = await tm.submit(TaskSpec(kind="test.summary", title="Background summary", resource_class="llm", priority=40),
                         job(ran, "bg"))  # fmt: skip
    await until(
        lambda: (tm.get(bg.id).progress_message or "").startswith("Waiting: battery at 15 %")
    )
    assert tm.get(bg.id).status is S.QUEUED and ran == []
    chat = await tm.submit(
        TaskSpec(kind="chat.turn", title="Answer", resource_class="llm", priority=80),
        job(ran, "chat"),
    )
    assert (await chat.wait()).status is S.SUCCEEDED and ran == [
        "chat"
    ]  # interactive is never held
    world.r = Resources(15.0, True, 8.0, 16.0)  # plugged in
    assert (await asyncio.wait_for(bg.wait(), 3)).status is S.SUCCEEDED
    assert ran == ["chat", "bg"] and tm.get(bg.id).progress_message is None
    types = [e["type"] for e in await tm.events(bg.id)]
    assert "waiting" in types


async def test_short_memory_and_start_anyway(env) -> None:
    tm, world = env
    world.r = Resources(None, None, 1.0, 16.0)
    ran: list[str] = []
    h = await tm.submit(TaskSpec(kind="test.heavy", title="Transcribe", resource_class="cpu_heavy", priority=50),
                        job(ran, "heavy"))  # fmt: skip
    await until(lambda: "1.0 GB of memory free" in (tm.get(h.id).progress_message or ""))
    await tm.start_anyway(h.id)
    assert (await asyncio.wait_for(h.wait(), 3)).status is S.SUCCEEDED and ran == ["heavy"]
    assert "override" in [e["type"] for e in await tm.events(h.id)]
    with pytest.raises(Exception, match="waiting task"):
        await tm.start_anyway(h.id)


async def test_llm_and_cpu_heavy_side_by_side_need_memory(env) -> None:
    tm, world = env
    world.r = Resources(None, None, 2.5, 16.0)
    ran: list[str] = []
    hold = asyncio.Event()
    model = await tm.submit(TaskSpec(kind="test.llm", title="Model work", resource_class="llm", priority=60),
                            job(ran, "llm", hold))  # fmt: skip
    await until(lambda: ran == ["llm"])
    heavy = await tm.submit(TaskSpec(kind="test.heavy", title="Background transcribe", resource_class="cpu_heavy",
                                     priority=40), job(ran, "heavy"))  # fmt: skip
    await until(lambda: "the AI model is running" in (tm.get(heavy.id).progress_message or ""))
    hold.set()  # the model work finishes: the transcription may start now (woken, no polling wait)
    await asyncio.wait_for(model.wait(), 3)
    assert (await asyncio.wait_for(heavy.wait(), 3)).status is S.SUCCEEDED
    assert ran == ["llm", "heavy"]


async def test_interactive_work_overtakes_queued_background_tasks(env) -> None:
    tm, _world = env
    ran: list[str] = []
    hold = asyncio.Event()
    first = await tm.submit(
        TaskSpec(kind="t.a", title="A", resource_class="llm", priority=40), job(ran, "a", hold)
    )
    await until(lambda: ran == ["a"])
    bg = [await tm.submit(TaskSpec(kind="t.b", title=f"B{i}", resource_class="llm", priority=30), job(ran, f"b{i}"))
          for i in range(2)]  # fmt: skip
    chat = await tm.submit(
        TaskSpec(kind="chat.turn", title="Chat", resource_class="llm", priority=80),
        job(ran, "chat"),
    )
    await asyncio.sleep(0.05)
    hold.set()
    for h in (first, chat, *bg):
        await asyncio.wait_for(h.wait(), 3)
    assert ran == ["a", "chat", "b0", "b1"]  # preempts the queue, never a running task


async def test_cancel_a_waiting_task(env) -> None:
    tm, world = env
    world.r = Resources(5.0, False, 8.0, 16.0)
    h = await tm.submit(
        TaskSpec(kind="t.x", title="Waits", resource_class="llm", priority=10), job([], "x")
    )
    await until(lambda: (tm.get(h.id).progress_message or "").startswith("Waiting"))
    snap = await tm.cancel(h.id)
    assert snap.status is S.CANCELLED

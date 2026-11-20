"""Emergency stop (FR-SEC-012, prompt 16 §8.3, §11–12): everything stops within 3 s, even while
the core loop is busy; nothing starts again until an explicit Resume."""

from __future__ import annotations

import asyncio
import sys
import threading
import time

import psutil
import pytest

from jarvis.contracts.approvals import ApprovalRequest
from jarvis.contracts.errors import JarvisError
from jarvis.contracts.tasks import TaskSpec, TaskState
from jarvis.contracts.tools import PermissionLevel, ToolCall
from jarvis.core.clock import utc_now
from jarvis.core.events import EventBus
from jarvis.core.procs import ProcessSupervisor
from jarvis.data.db import Database
from jarvis.data.repos.tasks import TaskRepository
from jarvis.security.emergency_stop import EmergencyStop
from jarvis.security.service import SecurityService
from jarvis.tasks.manager import TaskManager

pytestmark = pytest.mark.integration
S = TaskState
SLEEPER = [sys.executable, "-c", "import time; time.sleep(60)"]


class FakeBrowser:
    closed = False

    async def close(self):
        FakeBrowser.closed = True


class FakeVoice:
    off = False

    async def disable(self):
        FakeVoice.off = True


@pytest.fixture
async def env(paths, db: Database, bus: EventBus):
    bus.attach_loop(asyncio.get_running_loop())
    tasks = TaskManager(bus, TaskRepository(db), cancel_grace_s=1.0)
    await tasks.start()
    sec = SecurityService(db, bus, paths)
    await sec.start()
    procs = ProcessSupervisor()
    stop = EmergencyStop(
        tasks=tasks, procs=procs, security=sec, bus=bus, browser=FakeBrowser(), voice=FakeVoice()
    )
    tasks.gate = stop.reason
    yield tasks, sec, procs, stop
    await stop.release()
    await tasks.shutdown()
    await procs.shutdown()


async def test_stop_cancels_everything_within_3s_and_blocks_until_resume(env, bus) -> None:
    tasks, sec, procs, stop = env
    events = []
    bus.subscribe("security.emergency_stop", lambda ev: events.append(ev.payload))

    async def forever(ctx):
        await asyncio.sleep(120)

    async def subprocess_job(ctx):
        await procs.run(SLEEPER, timeout=120)

    jobs = [
        await tasks.submit(TaskSpec(kind="t.loop", title=f"Loop {i}"), forever) for i in range(3)
    ]
    proc_job = await tasks.submit(TaskSpec(kind="t.proc", title="Child process"), subprocess_job)
    for _ in range(100):
        if procs._live:
            break
        await asyncio.sleep(0.05)
    child = next(iter(procs._live))
    await sec.calls.start(call_id="c1", tool="fs.delete", agent_id="assistant", args={}, level=2, risks=[],
                          origin="trusted", task_id=None, conversation_id=None)  # fmt: skip
    req = ApprovalRequest(id="a1", call_id="c1", tool="fs.delete", title="Delete", level=PermissionLevel.NORMAL,
                          risks=[], allowed_decisions=["allow_once", "deny"], requested_at=utc_now(),
                          expires_at=sec.approvals.new_expiry())  # fmt: skip
    pending = asyncio.ensure_future(sec.approvals.request(req))
    await asyncio.sleep(0.05)
    sec.permissions._session["g1"] = sec.permissions.make_grant(
        type("Spec", (), {"name": "fs.move"})(), [], persistent=False
    )  # a session grant to revoke
    t0 = time.perf_counter()
    report = await stop.engage()
    elapsed = time.perf_counter() - t0
    print(f"\nEMERGENCY STOP: {report} in {elapsed:.2f} s")
    assert elapsed < 3.0
    for h in [*jobs, proc_job]:
        assert tasks.get(h.id).status is S.CANCELLED
    assert not psutil.pid_exists(child) or psutil.Process(child).status() == psutil.STATUS_ZOMBIE
    assert (await pending).decision == "deny"
    assert report["session_grants_revoked"] == 1 and FakeBrowser.closed and FakeVoice.off
    await asyncio.sleep(0.05)  # bus delivery is queued on the loop
    assert events and events[-1]["active"] is True
    with pytest.raises(JarvisError, match="Emergency stop is on"):
        await tasks.submit(TaskSpec(kind="t.new", title="New"), forever)
    await stop.release()
    h = await tasks.submit(
        TaskSpec(kind="t.ok", title="After resume"), lambda ctx: asyncio.sleep(0)
    )
    assert (await h.wait()).status is S.SUCCEEDED


async def test_stage_one_works_while_the_core_loop_is_busy(env) -> None:
    """The GUI thread kills child processes at once even if the core loop is stuck."""
    tasks, _sec, procs, stop = env
    h = await tasks.submit(
        TaskSpec(kind="t.proc", title="Child"), lambda ctx: procs.run(SLEEPER, timeout=120)
    )
    for _ in range(100):
        if procs._live:
            break
        await asyncio.sleep(0.05)
    child = next(iter(procs._live))
    loop = asyncio.get_running_loop()
    killed_at: dict = {}

    def gui_thread() -> None:
        time.sleep(0.2)  # the loop is now blocked
        t0 = time.perf_counter()
        stop.trigger_threadsafe(loop)
        killed_at["s"] = time.perf_counter() - t0
        killed_at["gone"] = not psutil.pid_exists(child)

    threading.Thread(target=gui_thread).start()
    time.sleep(1.5)  # noqa: ASYNC251 - deliberately block the core loop (a busy core)
    assert stop.active and killed_at["gone"] and killed_at["s"] < 1.5
    snap = await asyncio.wait_for(h.wait(), 3.0)  # stage 2 runs once the loop is free
    assert snap.status in (S.CANCELLED, S.FAILED)


async def test_executor_refuses_tools_while_stopped(env, paths, db) -> None:
    from jarvis.core.capabilities import CapabilityRegistry
    from jarvis.tools.builtin import builtin_tools
    from jarvis.tools.executor import ToolExecutor
    from jarvis.tools.limits import Limits
    from jarvis.tools.registry import ToolRegistry

    tasks, sec, _procs, stop = env
    reg = ToolRegistry(builtin_tools(Limits(), sec.guard.is_sensitive))
    ex = ToolExecutor(reg, sec.permissions, sec.guard, sec.approvals, sec.audit, sec.calls, sec.grant_repo,
                      tasks, EventBus(), CapabilityRegistry(), Limits())  # fmt: skip
    ex.stop = stop
    await stop.engage()
    r = await ex.execute(ToolCall(tool="sys.info", args={}))
    assert r.status == "denied" and "Emergency stop" in r.error.message
    await stop.release()
    assert (await ex.execute(ToolCall(tool="sys.info", args={}))).status == "ok"

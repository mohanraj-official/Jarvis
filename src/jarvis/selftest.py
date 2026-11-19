"""``python -m jarvis --headless --selftest``: end-to-end check of the Phase 1 foundation.

Every check exercises real components (database, task manager, child processes). The
result is printed as JSON; the process exits non-zero if any check fails.
"""

from __future__ import annotations

import asyncio
import contextlib
import sys
import time
from typing import Any

import psutil

from jarvis import __version__
from jarvis.contracts.tasks import TaskSpec, TaskState
from jarvis.data.migrate import current_version
from jarvis.services import Services
from jarvis.tasks.context import TaskContext


async def run_selftest(services: Services) -> dict[str, Any]:
    checks: dict[str, dict[str, Any]] = {}
    progress_events: list[float | None] = []
    unsubscribe = services.bus.subscribe(
        "task.updated",
        lambda ev: (
            progress_events.append(ev.payload.get("progress"))
            if ev.payload.get("kind") == "selftest.demo"
            else None
        ),
    )

    # 1. Database schema
    version = await asyncio.to_thread(current_version, services.paths.database_file)
    checks["database"] = {"ok": version >= 1, "schema_version": version}

    # 2. Demo task with progress (~1 s)
    async def demo(ctx: TaskContext) -> dict[str, Any]:
        for i in range(10):
            await asyncio.sleep(0.1)
            ctx.progress((i + 1) / 10, f"step {i + 1}/10")
        return {"steps": 10}

    handle = await services.tasks.submit(
        TaskSpec(kind="selftest.demo", title="Self-test demo task", requested_by="selftest"), demo
    )
    snap = await handle.wait()
    checks["demo_task"] = {
        "ok": snap.status is TaskState.SUCCEEDED and snap.result == {"steps": 10},
        "status": snap.status.value,
        "progress_updates": len([p for p in progress_events if p is not None]),
    }

    # 3. Cancel a task that runs a real child process (tree kill)
    child_pids: list[int] = []
    child_started = asyncio.Event()

    async def sleeper(ctx: TaskContext) -> None:
        def on_line(_stream: str, line: str) -> None:
            if line.isdigit():
                child_pids.append(int(line))
                child_started.set()

        await services.procs.run(
            [
                sys.executable,
                "-c",
                "import os, time; print(os.getpid(), flush=True); time.sleep(60)",
            ],
            timeout=120,
            on_line=on_line,
        )

    handle = await services.tasks.submit(
        TaskSpec(kind="selftest.sleeper", title="Self-test cancellable process"), sleeper
    )
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(child_started.wait(), 10)
    started = time.monotonic()
    snap = await handle.cancel()
    cancel_s = time.monotonic() - started
    await asyncio.sleep(0.2)
    alive = [pid for pid in child_pids if psutil.pid_exists(pid)]
    checks["cancel_subprocess"] = {
        "ok": snap.status is TaskState.CANCELLED
        and bool(child_pids)
        and not alive
        and cancel_s < 3,
        "status": snap.status.value,
        "cancel_seconds": round(cancel_s, 3),
        "child_seen": bool(child_pids),
        "child_alive_after_cancel": bool(alive),
        "job_object": services.procs.job_enabled,
    }

    # 4. Externals (informational: missing tools are not failures)
    externals = await services.externals.detect_all()
    checks["externals"] = {
        "ok": True,
        **{k: (v.version if v.found else "not found") for k, v in externals.items()},
    }

    await services.tasks.flush()
    unsubscribe()
    return {
        "jarvis": __version__,
        "python": sys.version.split()[0],
        "mode": services.paths.mode,
        "data_root": str(services.paths.root),
        "interrupted_from_previous_run": len(services.interrupted_tasks),
        "checks": checks,
        "ok": all(c["ok"] for c in checks.values()),
    }

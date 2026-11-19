"""Built-in diagnostic task: a real, user-runnable health check (used by the Tasks page).

Checks database integrity, external tools, and free disk space for the data folder."""

from __future__ import annotations

import asyncio
import shutil
from typing import TYPE_CHECKING, Any

from jarvis.contracts.tasks import TaskSpec
from jarvis.tasks.context import TaskContext

if TYPE_CHECKING:
    from jarvis.services import Services

SYSTEM_CHECK_SPEC = TaskSpec(kind="system.check", title="System check", priority=60)
LOW_DISK_BYTES = 2 * 1024**3


def system_check(services: Services):
    async def run(ctx: TaskContext) -> dict[str, Any]:
        result: dict[str, Any] = {}
        ctx.progress(0.0, "Checking database integrity")
        row = await services.db.fetchone("PRAGMA quick_check")
        result["database"] = row[0] if row else "unknown"
        ctx.event("database", {"quick_check": result["database"]})
        await ctx.wait_if_paused()

        ctx.progress(0.34, "Detecting external tools")
        externals = await services.externals.detect_all(refresh=True)
        result["externals"] = {k: (v.version if v.found else None) for k, v in externals.items()}
        ctx.event("externals", result["externals"])
        await ctx.wait_if_paused()

        ctx.progress(0.67, "Checking free disk space")
        usage = await asyncio.to_thread(shutil.disk_usage, services.paths.root)
        result["disk_free_gb"] = round(usage.free / 1024**3, 1)
        result["disk_ok"] = usage.free > LOW_DISK_BYTES
        ctx.event("disk", {"free_gb": result["disk_free_gb"]})
        ctx.progress(1.0, "Done")
        result["ok"] = result["database"] == "ok" and result["disk_ok"]
        return result

    return run

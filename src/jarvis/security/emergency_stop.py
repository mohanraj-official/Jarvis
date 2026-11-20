"""Emergency stop (FR-SEC-012, docs/12 §10, prompt 16 §8.3): one key (Ctrl+Alt+Shift+J) or the
tray stops everything JARVIS is doing, and nothing starts again until you press Resume.

Two stages, so it works even when the core loop is busy:
1. ``trigger_threadsafe()`` (GUI thread, immediate): sets the stop flag and kills every child
   process JARVIS started (FFmpeg, speech workers, Piper, command templates…), except a
   JARVIS-managed Ollama server, which only runs models;
2. ``engage()`` (core loop): denies pending approvals, cancels every task, closes the browser
   window, turns voice off (microphone closed), revokes session grants, and records it in the
   audit log.
While the flag is set the task manager and the tool executor refuse new work.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import threading
import time
from typing import Any

from jarvis.contracts.errors import ErrorCode, JarvisError
from jarvis.core.procs import kill_tree_sync

log = logging.getLogger(__name__)
HOTKEY = "Ctrl+Alt+Shift+J"
MESSAGE = "Emergency stop is on: JARVIS is not doing anything."
HINT = "Press Resume (banner or tray) when you want JARVIS to work again."


class EmergencyStop:
    def __init__(self, *, tasks, procs, security, bus=None, browser=None, voice=None) -> None:
        self.tasks = tasks
        self.procs = procs
        self.security = security
        self.bus = bus
        self.browser = browser
        self.voice = voice
        self._flag = threading.Event()
        self.since: float | None = None
        self.last_report: dict[str, Any] = {}

    # -- state --------------------------------------------------------------------------------
    @property
    def active(self) -> bool:
        return self._flag.is_set()

    def reason(self) -> str | None:
        """For gates (task manager, executor): why new work is refused, or None."""
        return MESSAGE if self._flag.is_set() else None

    def check(self) -> None:
        if self._flag.is_set():
            raise JarvisError.of(ErrorCode.POLICY_VIOLATION, MESSAGE, hint=HINT)

    # -- stage 1: any thread -------------------------------------------------------------------
    def kill_children_now(self) -> int:
        """Kill every child process JARVIS started (not a managed Ollama server). Synchronous and
        thread-safe: psutil + the Job Object do not need the core loop."""
        services = {m.pid for m in getattr(self.procs, "_services", {}).values()}
        killed = 0
        for pid in list(getattr(self.procs, "_live", set())):
            if pid in services:
                continue
            with contextlib.suppress(Exception):
                killed += bool(kill_tree_sync(pid, timeout=1.0))
        return killed

    def trigger_threadsafe(self, loop: asyncio.AbstractEventLoop | None = None) -> None:
        """From the GUI (hotkey, tray, button): immediate, even if the core is busy."""
        first = not self._flag.is_set()
        self._flag.set()
        if first:
            self.since = time.monotonic()
        killed = self.kill_children_now()
        log.warning("emergency stop: flag set, %d child process(es) killed", killed)
        if loop is not None and loop.is_running():
            loop.call_soon_threadsafe(
                lambda: asyncio.ensure_future(self.engage(killed_early=killed))
            )

    # -- stage 2: core loop ----------------------------------------------------------------------
    async def engage(self, *, reason: str = "user", killed_early: int = 0) -> dict[str, Any]:
        t0 = time.perf_counter()
        self._flag.set()
        self.since = self.since or time.monotonic()
        report: dict[str, Any] = {"processes": killed_early}
        report["approvals_denied"] = self.security.approvals.deny_all()
        active = [s for s in self.tasks.list(active_only=True)]
        report["tasks_cancelled"] = len(active)
        if active:
            await asyncio.gather(*(self._cancel(s.id) for s in active), return_exceptions=True)
        if self.browser is not None:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(asyncio.shield(self.browser.close()), 2.0)
            report["browser"] = "closed"
        if self.voice is not None:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(self.voice.disable(), 1.0)
            report["voice"] = "off"
        report["session_grants_revoked"] = await self.security.clear_session_grants()
        report["processes"] += self.kill_children_now()
        report["seconds"] = round(time.perf_counter() - t0, 3)
        self.last_report = report
        with contextlib.suppress(Exception):
            await self.security.audit.append(actor="user", action="emergency_stop", outcome="engaged",
                                             details={"reason": reason, **report})  # fmt: skip
        if self.bus is not None:
            self.bus.publish("security.emergency_stop", {"active": True, "report": report})
        return report

    async def _cancel(self, task_id: str) -> None:
        with contextlib.suppress(Exception):
            await self.tasks.cancel(task_id)

    async def release(self) -> None:
        """Resume: only by an explicit click."""
        if not self._flag.is_set():
            return
        self._flag.clear()
        self.since = None
        with contextlib.suppress(Exception):
            await self.security.audit.append(
                actor="user", action="emergency_stop", outcome="released"
            )
        if self.bus is not None:
            self.bus.publish("security.emergency_stop", {"active": False})

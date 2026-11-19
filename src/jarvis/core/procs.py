"""Supervised child processes (docs/14 §8).

Rules enforced here — every external process in JARVIS must be started through this module:
- argv lists only; never a shell.
- ``CREATE_NO_WINDOW`` and a configurable priority class (default below-normal).
- Each child is assigned to a Windows Job Object with ``KILL_ON_JOB_CLOSE`` so it dies
  with JARVIS even after a crash (NFR-REL-005). Grandchildren inherit the job.
- Timeouts and cancellation kill the whole process tree.

Known gap: a child is assigned to the job right after creation (asyncio cannot start it
suspended), so a grandchild spawned within those first microseconds would escape the job.
``kill_tree`` still terminates such descendants on cancel/timeout.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import shutil
import subprocess
import sys
import time
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import psutil

from jarvis.contracts.errors import ErrorCode, JarvisError

log = logging.getLogger(__name__)

Priority = Literal["idle", "below_normal", "normal"]
LineCallback = Callable[[str, str], None]  # (stream_name, line)

_IS_WINDOWS = sys.platform == "win32"
_PRIORITY_FLAGS: dict[str, int] = {
    "idle": 0x00000040,  # IDLE_PRIORITY_CLASS
    "below_normal": 0x00004000,  # BELOW_NORMAL_PRIORITY_CLASS
    "normal": 0x00000020,  # NORMAL_PRIORITY_CLASS
}
_CREATE_NO_WINDOW = 0x08000000


@dataclass
class ProcResult:
    argv: list[str]
    returncode: int
    stdout: str
    stderr: str
    duration_s: float
    stdout_truncated: bool = False
    stderr_truncated: bool = False

    @property
    def ok(self) -> bool:
        return self.returncode == 0


class _Job:
    """Windows Job Object that kills all assigned processes when JARVIS exits."""

    def __init__(self) -> None:
        self.handle = None
        if not _IS_WINDOWS:
            return
        try:
            import win32job

            job = win32job.CreateJobObject(None, "")
            info = win32job.QueryInformationJobObject(
                job, win32job.JobObjectExtendedLimitInformation
            )
            info["BasicLimitInformation"]["LimitFlags"] |= (
                win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            )
            win32job.SetInformationJobObject(job, win32job.JobObjectExtendedLimitInformation, info)
            self.handle = job
        except Exception:
            log.exception("could not create job object; child cleanup relies on kill_tree only")

    def assign(self, pid: int) -> bool:
        if self.handle is None:
            return False
        try:
            import win32api
            import win32con
            import win32job

            access = win32con.PROCESS_SET_QUOTA | win32con.PROCESS_TERMINATE
            h = win32api.OpenProcess(access, False, pid)
            try:
                win32job.AssignProcessToJobObject(self.handle, h)
            finally:
                win32api.CloseHandle(h)
            return True
        except Exception as exc:
            log.warning("could not assign pid %s to job object: %s", pid, exc)
            return False


def kill_tree_sync(pid: int, timeout: float = 3.0) -> list[int]:
    """Kill ``pid`` and all descendants. Returns the pids that were signalled."""
    try:
        parent = psutil.Process(pid)
    except psutil.NoSuchProcess:
        return []
    try:
        procs = [*parent.children(recursive=True), parent]
    except psutil.NoSuchProcess:
        procs = [parent]
    killed: list[int] = []
    for p in procs:
        with contextlib.suppress(psutil.NoSuchProcess, psutil.AccessDenied):
            p.kill()
            killed.append(p.pid)
    psutil.wait_procs(procs, timeout=timeout)
    return killed


def resolve_executable(name_or_path: str) -> str:
    candidate = Path(name_or_path)
    if candidate.is_absolute():
        if candidate.is_file():
            return str(candidate)
        raise JarvisError.of(
            ErrorCode.UNAVAILABLE, f"Program not found: {candidate.name}", path=str(candidate)
        )
    found = shutil.which(name_or_path)
    if not found:
        raise JarvisError.of(
            ErrorCode.UNAVAILABLE,
            f"Program not found on PATH: {name_or_path}",
            hint="Install it or set its path in Settings.",
        )
    return found


def _validate_argv(argv: Sequence[str]) -> list[str]:
    if isinstance(argv, str) or not argv:
        raise JarvisError.of(ErrorCode.VALIDATION, "argv must be a non-empty list of strings")
    if not all(isinstance(a, str) for a in argv):
        raise JarvisError.of(ErrorCode.VALIDATION, "argv items must be strings")
    if any("\x00" in a for a in argv):
        raise JarvisError.of(ErrorCode.VALIDATION, "argv contains NUL bytes")
    return [resolve_executable(argv[0]), *argv[1:]]


class _OutputBuffer:
    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.size = 0
        self.lines: deque[str] = deque()
        self.truncated = False

    def add(self, line: str) -> None:
        self.lines.append(line)
        self.size += len(line) + 1
        while self.size > self.limit and len(self.lines) > 1:
            self.size -= len(self.lines.popleft()) + 1
            self.truncated = True

    def text(self) -> str:
        return "\n".join(self.lines)


@dataclass
class ManagedProcess:
    name: str
    argv: list[str]
    process: asyncio.subprocess.Process
    started_at: float
    _readers: list[asyncio.Task[None]] = field(default_factory=list)

    @property
    def pid(self) -> int:
        return self.process.pid

    @property
    def running(self) -> bool:
        return self.process.returncode is None


class ProcessSupervisor:
    def __init__(self, *, default_priority: Priority = "below_normal") -> None:
        self.default_priority = default_priority
        self._job = _Job()
        self._services: dict[str, ManagedProcess] = {}
        self._live: set[int] = set()

    @property
    def job_enabled(self) -> bool:
        return self._job.handle is not None

    async def _spawn(
        self,
        argv: Sequence[str],
        *,
        cwd: Path | None,
        env_overrides: Mapping[str, str] | None,
        priority: Priority | None,
        stdin: int | None,
    ) -> asyncio.subprocess.Process:
        full = _validate_argv(argv)
        env = None
        if env_overrides:
            env = dict(os.environ)
            env.update(env_overrides)
        flags = 0
        if _IS_WINDOWS:
            flags = _CREATE_NO_WINDOW | _PRIORITY_FLAGS[priority or self.default_priority]
        try:
            proc = await asyncio.create_subprocess_exec(
                *full,
                stdin=stdin if stdin is not None else asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=str(cwd) if cwd else None,
                env=env,
                creationflags=flags,
            )
        except FileNotFoundError as exc:
            raise JarvisError.of(ErrorCode.UNAVAILABLE, f"Program not found: {full[0]}") from exc
        except OSError as exc:
            raise JarvisError.of(
                ErrorCode.EXTERNAL, f"Could not start {Path(full[0]).name}: {exc.strerror or exc}"
            ) from exc
        self._job.assign(proc.pid)
        self._live.add(proc.pid)
        log.debug("process started", extra={"pid": proc.pid, "exe": Path(full[0]).name})
        return proc

    @staticmethod
    async def _pump(
        stream: asyncio.StreamReader | None,
        name: str,
        buffer: _OutputBuffer | None,
        on_line: LineCallback | None,
    ) -> None:
        if stream is None:
            return
        while True:
            raw = await stream.readline()
            if not raw:
                return
            line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
            if buffer is not None:
                buffer.add(line)
            if on_line is not None:
                try:
                    on_line(name, line)
                except Exception:
                    log.exception("on_line callback failed")

    async def run(
        self,
        argv: Sequence[str],
        *,
        cwd: Path | None = None,
        timeout: float | None = 60.0,
        env_overrides: Mapping[str, str] | None = None,
        priority: Priority | None = None,
        on_line: LineCallback | None = None,
        max_output_bytes: int = 1_000_000,
    ) -> ProcResult:
        """Run a process to completion. Raises ``JarvisError(E_TIMEOUT)`` on timeout and
        propagates ``CancelledError``; in both cases the process tree is killed first."""
        started = time.monotonic()
        proc = await self._spawn(
            argv, cwd=cwd, env_overrides=env_overrides, priority=priority, stdin=None
        )
        out = _OutputBuffer(max_output_bytes)
        err = _OutputBuffer(max_output_bytes)
        readers = [
            asyncio.create_task(self._pump(proc.stdout, "stdout", out, on_line)),
            asyncio.create_task(self._pump(proc.stderr, "stderr", err, on_line)),
        ]
        try:
            async with asyncio.timeout(timeout):
                await asyncio.gather(*readers)
                returncode = await proc.wait()
        except TimeoutError:
            await self._terminate(proc, readers)
            raise JarvisError.of(
                ErrorCode.TIMEOUT,
                f"{Path(str(argv[0])).name} did not finish within {timeout:g} s",
                retryable=True,
            ) from None
        except asyncio.CancelledError:
            await asyncio.shield(self._terminate(proc, readers))
            raise
        finally:
            self._live.discard(proc.pid)
        return ProcResult(
            argv=[str(a) for a in argv],
            returncode=returncode,
            stdout=out.text(),
            stderr=err.text(),
            duration_s=time.monotonic() - started,
            stdout_truncated=out.truncated,
            stderr_truncated=err.truncated,
        )

    async def _terminate(
        self, proc: asyncio.subprocess.Process, readers: list[asyncio.Task[None]]
    ) -> None:
        if proc.returncode is None:
            await asyncio.to_thread(kill_tree_sync, proc.pid)
            with contextlib.suppress(Exception):
                await asyncio.wait_for(proc.wait(), 5.0)
        for r in readers:
            r.cancel()
        await asyncio.gather(*readers, return_exceptions=True)
        self._live.discard(proc.pid)

    async def start_service(
        self,
        name: str,
        argv: Sequence[str],
        *,
        cwd: Path | None = None,
        env_overrides: Mapping[str, str] | None = None,
        priority: Priority | None = None,
        on_line: LineCallback | None = None,
    ) -> ManagedProcess:
        """Start a long-lived child process (e.g. ``ollama serve``)."""
        if name in self._services and self._services[name].running:
            raise JarvisError.of(ErrorCode.CONFLICT, f"service {name!r} already running")
        proc = await self._spawn(
            argv, cwd=cwd, env_overrides=env_overrides, priority=priority, stdin=None
        )
        managed = ManagedProcess(name, [str(a) for a in argv], proc, time.monotonic())
        managed._readers = [
            asyncio.create_task(self._pump(proc.stdout, "stdout", None, on_line)),
            asyncio.create_task(self._pump(proc.stderr, "stderr", None, on_line)),
        ]
        self._services[name] = managed
        return managed

    async def start_pipe(
        self,
        argv: Sequence[str],
        *,
        cwd: Path | None = None,
        env_overrides: Mapping[str, str] | None = None,
        priority: Priority | None = None,
    ) -> asyncio.subprocess.Process:
        """A child that talks over stdin/stdout (voice workers, Piper). Same rules as every
        child (argv only, no window, Job Object); the caller reads stdout *and* stderr and
        must call :meth:`stop_pipe`."""
        return await self._spawn(
            argv,
            cwd=cwd,
            env_overrides=env_overrides,
            priority=priority,
            stdin=asyncio.subprocess.PIPE,
        )

    async def stop_pipe(self, proc: asyncio.subprocess.Process) -> None:
        if proc.stdin is not None and not proc.stdin.is_closing():
            with contextlib.suppress(Exception):
                proc.stdin.close()
        await self._terminate(proc, [])

    async def stop_service(self, name: str) -> None:
        managed = self._services.pop(name, None)
        if managed is not None:
            await self._terminate(managed.process, managed._readers)

    async def kill_tree(self, pid: int) -> list[int]:
        return await asyncio.to_thread(kill_tree_sync, pid)

    async def shutdown(self) -> None:
        for name in list(self._services):
            await self.stop_service(name)
        for pid in list(self._live):
            await self.kill_tree(pid)
        self._live.clear()


def run_sync_readonly(
    argv: Sequence[str], timeout: float = 10.0
) -> subprocess.CompletedProcess[str]:
    """Blocking helper for scripts (audit). Same no-shell, no-window rules."""
    full = _validate_argv(argv)
    flags = _CREATE_NO_WINDOW if _IS_WINDOWS else 0
    return subprocess.run(
        full, capture_output=True, text=True, timeout=timeout, creationflags=flags, check=False
    )

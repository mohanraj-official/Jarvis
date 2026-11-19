"""Core runtime: one asyncio event loop on a dedicated thread (FR-FND-006, ADR-002).

All services live on this loop. Other threads interact with it only through
:meth:`CoreRuntime.submit` / :meth:`CoreRuntime.call` (and the EventBus).
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import contextlib
import logging
import threading
from collections.abc import Awaitable, Callable, Coroutine
from typing import Any, TypeVar

from jarvis.core.events import EventBus

log = logging.getLogger(__name__)
T = TypeVar("T")
ShutdownHook = Callable[[], Awaitable[None]]


class RuntimeNotRunningError(RuntimeError):
    pass


class CoreRuntime:
    def __init__(
        self,
        bus: EventBus,
        *,
        io_workers: int = 4,
        name: str = "jarvis-core",
    ) -> None:
        self.bus = bus
        self._io_workers = io_workers
        self._name = name
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._ready = threading.Event()
        self._stopped = threading.Event()
        self._shutdown_hooks: list[tuple[str, ShutdownHook]] = []
        self._start_error: BaseException | None = None

    # -- properties ---------------------------------------------------------------------
    @property
    def loop(self) -> asyncio.AbstractEventLoop:
        if self._loop is None:
            raise RuntimeNotRunningError("core runtime is not running")
        return self._loop

    @property
    def running(self) -> bool:
        return self._loop is not None and self._loop.is_running()

    def in_core_thread(self) -> bool:
        return self._thread is not None and threading.current_thread() is self._thread

    # -- lifecycle ----------------------------------------------------------------------
    def start(self, timeout: float = 5.0) -> None:
        if self._thread is not None:
            raise RuntimeError("runtime already started")
        # Daemon so a failed stop() can never keep the process alive; stop() still performs
        # the orderly shutdown (hooks, task cancellation, executor drain) and joins.
        self._thread = threading.Thread(target=self._run, name=self._name, daemon=True)
        self._thread.start()
        if not self._ready.wait(timeout):
            raise RuntimeError("core runtime failed to start in time")
        if self._start_error is not None:
            raise RuntimeError("core runtime failed to start") from self._start_error
        log.info("core runtime started", extra={"io_workers": self._io_workers})

    def add_shutdown_hook(self, name: str, hook: ShutdownHook) -> None:
        """Hooks run in reverse registration order during :meth:`stop`."""
        self._shutdown_hooks.append((name, hook))

    def stop(self, timeout: float = 5.0) -> bool:
        """Run shutdown hooks, cancel remaining tasks, stop the loop and join the thread.

        Returns True when everything finished within ``timeout``.
        """
        if self._loop is None or self._thread is None:
            return True
        clean = True
        try:
            fut = asyncio.run_coroutine_threadsafe(self._shutdown(timeout), self._loop)
            fut.result(timeout + 1.0)
        except (concurrent.futures.TimeoutError, RuntimeError):
            clean = False
            log.warning("shutdown hooks did not finish in time")
        with contextlib.suppress(RuntimeError):
            self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(timeout)
        if self._thread.is_alive():
            clean = False
            log.error("core thread did not exit in time")
        return clean

    async def _shutdown(self, timeout: float) -> None:
        for name, hook in reversed(self._shutdown_hooks):
            try:
                await asyncio.wait_for(hook(), timeout)
            except Exception:
                log.exception("shutdown hook failed", extra={"hook": name})

    def _run(self) -> None:
        try:
            loop = asyncio.new_event_loop()  # ProactorEventLoop on Windows
            loop.set_default_executor(
                concurrent.futures.ThreadPoolExecutor(
                    max_workers=self._io_workers, thread_name_prefix="jarvis-io"
                )
            )
            loop.set_exception_handler(self._exception_handler)
            asyncio.set_event_loop(loop)
            self._loop = loop
            self.bus.attach_loop(loop, threading.get_ident())
        except BaseException as exc:  # pragma: no cover - defensive
            self._start_error = exc
            self._ready.set()
            return
        loop.call_soon(self._ready.set)
        try:
            loop.run_forever()
        finally:
            try:
                pending = [t for t in asyncio.all_tasks(loop) if not t.done()]
                for t in pending:
                    t.cancel()
                if pending:
                    loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
                loop.run_until_complete(loop.shutdown_asyncgens())
                loop.run_until_complete(loop.shutdown_default_executor(timeout=5.0))
            finally:
                self.bus.detach_loop()
                loop.close()
                self._loop = None
                self._stopped.set()
                log.info("core runtime stopped")

    def _exception_handler(self, loop: asyncio.AbstractEventLoop, context: dict[str, Any]) -> None:
        exc = context.get("exception")
        log.error(
            "unhandled error in core loop: %s",
            context.get("message", "unknown"),
            exc_info=exc if isinstance(exc, BaseException) else None,
        )
        self.bus.publish("app.state", {"state": "error", "detail": context.get("message", "")})

    # -- cross-thread API ---------------------------------------------------------------
    def submit(self, coro: Coroutine[Any, Any, T]) -> concurrent.futures.Future[T]:
        """Schedule ``coro`` on the core loop from any thread."""
        if self._loop is None:
            coro.close()
            raise RuntimeNotRunningError("core runtime is not running")
        return asyncio.run_coroutine_threadsafe(coro, self._loop)

    def call(self, coro: Coroutine[Any, Any, T], timeout: float | None = 30.0) -> T:
        """Blocking helper for non-UI threads (scripts, startup). Never use on the GUI thread
        for anything that can take time."""
        if self.in_core_thread():
            coro.close()
            raise RuntimeError("call() would deadlock when used on the core thread")
        return self.submit(coro).result(timeout)

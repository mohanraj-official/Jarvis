"""CoreBridge: the only channel between the Qt GUI thread and the core loop (ADR-002).

- UI → core: :meth:`CoreBridge.call` schedules a coroutine on the core loop and delivers its
  result or error back on the GUI thread via a queued signal.
- core → UI: every EventBus event is re-emitted as the ``event`` signal (queued to the GUI
  thread). Widgets filter by topic; no service ever touches a widget.
"""

from __future__ import annotations

import concurrent.futures
import logging
from collections.abc import Callable, Coroutine
from typing import Any

from PySide6.QtCore import QObject, QTimer, Signal, Slot

from jarvis.contracts.errors import ErrorCode, ErrorInfo, JarvisError, os_error_info
from jarvis.contracts.events import Event
from jarvis.core.events import EventBus
from jarvis.core.ids import new_trace_id
from jarvis.core.runtime import CoreRuntime, RuntimeNotRunningError

log = logging.getLogger(__name__)

OnDone = Callable[[Any], None]
OnError = Callable[[ErrorInfo], None]

BUSY_AFTER_MS = 10_000


def to_error_info(exc: BaseException) -> ErrorInfo:
    if isinstance(exc, JarvisError):
        return exc.info
    if isinstance(exc, concurrent.futures.CancelledError):
        return ErrorInfo(code=ErrorCode.CANCELLED, message="The operation was cancelled.")
    if isinstance(exc, OSError):  # disk full, access refused...: say so plainly
        return os_error_info(exc)
    trace_id = new_trace_id()
    log.error("core call failed", exc_info=exc, extra={"trace_id": trace_id})
    return ErrorInfo(
        code=ErrorCode.INTERNAL,
        message=f"Unexpected error ({type(exc).__name__}).",
        hint="Details are in the log file.",
        trace_id=trace_id,
    )


class CoreBridge(QObject):
    event = Signal(object)  # jarvis.contracts.events.Event
    busy_changed = Signal(bool)  # True while any call has been pending > 10 s
    _completed = Signal(object, object, object, object)  # on_done, on_error, result, error

    def __init__(self, runtime: CoreRuntime, bus: EventBus, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._runtime = runtime
        self._completed.connect(self._deliver)
        self._unsubscribe = bus.subscribe("*", self._forward)  # runs on the core thread
        self._slow: set[concurrent.futures.Future[Any]] = set()
        self._closed = False

    # core thread
    def _forward(self, event: Event) -> None:
        self.event.emit(event)

    def call(
        self,
        coro: Coroutine[Any, Any, Any],
        on_done: OnDone | None = None,
        on_error: OnError | None = None,
    ) -> concurrent.futures.Future[Any]:
        """Run ``coro`` on the core loop. Callbacks run on the GUI thread.

        After shutdown (a timer or late signal firing while the app closes) the call is not
        run: ``on_error`` gets a CANCELLED error, delivered like any other result, instead of
        an exception escaping into a Qt slot."""
        try:
            fut = self._runtime.submit(coro)
        except RuntimeNotRunningError:
            coro.close()
            fut = concurrent.futures.Future()
            fut.cancel()
            info = ErrorInfo(code=ErrorCode.CANCELLED, message="JARVIS is shutting down.")
            self._completed.emit(on_done, on_error, None, info)
            return fut

        def done(f: concurrent.futures.Future[Any]) -> None:  # core thread
            try:
                result, error = f.result(), None
            except BaseException as exc:  # delivered to the GUI as ErrorInfo
                result, error = None, to_error_info(exc)
            self._completed.emit(on_done, on_error, result, error)

        fut.add_done_callback(done)
        QTimer.singleShot(BUSY_AFTER_MS, lambda: self._check_slow(fut))
        return fut

    def _check_slow(self, fut: concurrent.futures.Future[Any]) -> None:
        if not fut.done():
            self._slow.add(fut)
            if len(self._slow) == 1:
                self.busy_changed.emit(True)

    @Slot(object, object, object, object)
    def _deliver(
        self, on_done: OnDone | None, on_error: OnError | None, result: Any, error: ErrorInfo | None
    ) -> None:
        if self._closed:  # shutting down: the widgets the callbacks touch may be gone
            log.debug("core call result dropped (bridge closed)")
            return
        if self._slow:
            self._slow = {f for f in self._slow if not f.done()}
            if not self._slow:
                self.busy_changed.emit(False)
        try:
            if error is None:
                if on_done is not None:
                    on_done(result)
            elif on_error is not None:
                on_error(error)
            elif error.code is ErrorCode.CANCELLED:
                log.debug("core call cancelled (shutdown)")
            else:
                log.warning("unhandled core call error: %s", error.message)
        except Exception:
            log.exception("bridge callback failed")

    def close(self) -> None:
        self._closed = True
        self._unsubscribe()

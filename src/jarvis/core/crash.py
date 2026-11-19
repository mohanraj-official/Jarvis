"""Crash handling for all threads (FR-FND-013).

Unhandled exceptions are logged with a ``trace_id`` that the user-facing message quotes,
so the log entry can be found. The asyncio loop has its own handler in ``runtime.py``.
"""

from __future__ import annotations

import logging
import sys
import threading
from collections.abc import Callable
from types import TracebackType

from jarvis.core.ids import new_trace_id

log = logging.getLogger("jarvis.crash")

CrashCallback = Callable[[str, BaseException], None]


def report_exception(exc: BaseException, *, where: str) -> str:
    trace_id = new_trace_id()
    log.critical(
        "unhandled exception in %s",
        where,
        exc_info=(type(exc), exc, exc.__traceback__),
        extra={"trace_id": trace_id},
    )
    return trace_id


def install_crash_handlers(on_crash: CrashCallback | None = None) -> None:
    previous_hook = sys.excepthook

    def excepthook(
        exc_type: type[BaseException], exc: BaseException, tb: TracebackType | None
    ) -> None:
        if issubclass(exc_type, KeyboardInterrupt):
            previous_hook(exc_type, exc, tb)
            return
        trace_id = report_exception(exc, where="main thread")
        if on_crash is not None:
            on_crash(trace_id, exc)

    def thread_hook(args: threading.ExceptHookArgs) -> None:
        if args.exc_value is None or isinstance(args.exc_value, SystemExit):
            return
        where = f"thread {args.thread.name if args.thread else '?'}"
        trace_id = report_exception(args.exc_value, where=where)
        if on_crash is not None:
            on_crash(trace_id, args.exc_value)

    sys.excepthook = excepthook
    threading.excepthook = thread_hook


def console_crash_message(trace_id: str, exc: BaseException) -> None:
    print(
        f"JARVIS hit an unexpected error ({type(exc).__name__}). "
        f"Details are in the log file under trace id {trace_id}.",
        file=sys.stderr,
    )

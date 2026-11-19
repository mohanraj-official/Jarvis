"""In-process publish/subscribe event bus (FR-FND-007).

Delivery model (ADR-002):
- When a loop is attached (the core runtime loop), every event is dispatched *on that loop*.
  ``publish`` is thread-safe; events from one publishing thread keep their order.
- Handlers may be sync or async. Async handlers run as tasks; exceptions are logged and
  never affect other subscribers or the publisher.
- Without an attached loop (early startup, simple tests) dispatch is synchronous and async
  handlers are not supported.
- Handlers run on the core thread. The UI bridge (Phase 2) re-emits events as Qt signals;
  no handler may touch widgets directly.
"""

from __future__ import annotations

import asyncio
import fnmatch
import inspect
import logging
import threading
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel

from jarvis.contracts.events import Event

log = logging.getLogger(__name__)

Handler = Callable[[Event], Awaitable[None] | None]
Unsubscribe = Callable[[], None]


@dataclass(eq=False)
class _Subscription:
    pattern: str
    handler: Handler
    active: bool = field(default=True)


class EventBus:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subs: list[_Subscription] = []
        self._loop: asyncio.AbstractEventLoop | None = None
        self._loop_thread: int | None = None
        self._pending: set[asyncio.Task[None]] = set()

    # -- loop binding -------------------------------------------------------------------
    def attach_loop(self, loop: asyncio.AbstractEventLoop, thread_id: int | None = None) -> None:
        self._loop = loop
        self._loop_thread = thread_id if thread_id is not None else threading.get_ident()

    def detach_loop(self) -> None:
        self._loop = None
        self._loop_thread = None

    # -- subscription -------------------------------------------------------------------
    def subscribe(self, pattern: str, handler: Handler) -> Unsubscribe:
        sub = _Subscription(pattern, handler)
        with self._lock:
            self._subs.append(sub)

        def unsubscribe() -> None:
            sub.active = False
            with self._lock:
                if sub in self._subs:
                    self._subs.remove(sub)

        return unsubscribe

    # -- publishing ---------------------------------------------------------------------
    def publish(self, topic: str, payload: BaseModel | dict[str, Any] | None = None) -> Event:
        if isinstance(payload, BaseModel):
            data = payload.model_dump(mode="json")
        else:
            data = dict(payload or {})
        event = Event(topic=topic, payload=data)
        loop = self._loop
        if loop is None or loop.is_closed():
            self._dispatch(event, None)
        elif threading.get_ident() == self._loop_thread:
            loop.call_soon(self._dispatch, event, loop)
        else:
            try:
                loop.call_soon_threadsafe(self._dispatch, event, loop)
            except RuntimeError:  # loop closed between check and call
                log.debug("event dropped after loop shutdown: %s", topic)
        return event

    def _dispatch(self, event: Event, loop: asyncio.AbstractEventLoop | None) -> None:
        with self._lock:
            subs = [s for s in self._subs if fnmatch.fnmatchcase(event.topic, s.pattern)]
        for sub in subs:
            if not sub.active:
                continue
            try:
                result = sub.handler(event)
            except Exception:
                log.exception("event handler failed", extra={"topic": event.topic})
                continue
            if inspect.isawaitable(result):
                if loop is None:
                    log.error(
                        "async handler used without an event loop", extra={"topic": event.topic}
                    )
                    if inspect.iscoroutine(result):
                        result.close()
                    continue
                task = loop.create_task(self._guard(result, event.topic))
                self._pending.add(task)
                task.add_done_callback(self._pending.discard)

    @staticmethod
    async def _guard(awaitable: Awaitable[None], topic: str) -> None:
        try:
            await awaitable
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("async event handler failed", extra={"topic": topic})

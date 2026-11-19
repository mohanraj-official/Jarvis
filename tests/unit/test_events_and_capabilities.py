from __future__ import annotations

import asyncio
import threading

import pytest

from jarvis.contracts.events import Event
from jarvis.core.capabilities import CapabilityRegistry, CapabilityStatus
from jarvis.core.events import EventBus

pytestmark = pytest.mark.unit


def test_sync_dispatch_and_glob() -> None:
    bus = EventBus()
    got: list[str] = []
    bus.subscribe("task.*", lambda e: got.append(e.topic))
    bus.subscribe("chat.token", lambda e: got.append("exact:" + e.topic))
    bus.publish("task.created")
    bus.publish("task.updated", {"x": 1})
    bus.publish("chat.token")
    bus.publish("model.status")
    assert got == ["task.created", "task.updated", "exact:chat.token"]


def test_unsubscribe() -> None:
    bus = EventBus()
    got: list[Event] = []
    unsub = bus.subscribe("*", got.append)
    bus.publish("a")
    unsub()
    unsub()  # idempotent
    bus.publish("b")
    assert [e.topic for e in got] == ["a"]


def test_handler_errors_are_isolated() -> None:
    bus = EventBus()
    got: list[str] = []

    def boom(_e: Event) -> None:
        raise RuntimeError("handler bug")

    bus.subscribe("x", boom)
    bus.subscribe("x", lambda e: got.append(e.topic))
    bus.publish("x")  # must not raise
    assert got == ["x"]


async def test_async_handlers_on_loop() -> None:
    bus = EventBus()
    bus.attach_loop(asyncio.get_running_loop())
    got: list[int] = []

    async def handler(e: Event) -> None:
        await asyncio.sleep(0)
        got.append(e.payload["n"])

    async def failing(_e: Event) -> None:
        raise RuntimeError("async bug")

    bus.subscribe("n", handler)
    bus.subscribe("n", failing)
    for i in range(3):
        bus.publish("n", {"n": i})
    for _ in range(10):
        await asyncio.sleep(0)
    assert got == [0, 1, 2]


async def test_cross_thread_publish_preserves_order_and_runs_on_loop() -> None:
    loop = asyncio.get_running_loop()
    bus = EventBus()
    bus.attach_loop(loop)
    loop_thread = threading.get_ident()
    got: list[int] = []
    threads: set[int] = set()
    done = asyncio.Event()

    def handler(e: Event) -> None:
        threads.add(threading.get_ident())
        got.append(e.payload["i"])
        if e.payload["i"] == 199:
            done.set()

    bus.subscribe("seq", handler)

    def producer() -> None:
        for i in range(200):
            bus.publish("seq", {"i": i})

    await asyncio.to_thread(producer)
    await asyncio.wait_for(done.wait(), 2)
    assert got == list(range(200))
    assert threads == {loop_thread}


def test_capabilities_defaults_are_honest() -> None:
    reg = CapabilityRegistry()
    assert reg.get("chat").status is CapabilityStatus.PLANNED
    assert not reg.get("chat").usable
    assert reg.get("video_generation").status is CapabilityStatus.UNAVAILABLE_HARDWARE


def test_capability_change_publishes_once() -> None:
    bus = EventBus()
    got: list[dict] = []
    bus.subscribe("capability.changed", lambda e: got.append(e.payload))
    reg = CapabilityRegistry(bus)
    reg.set("llm", CapabilityStatus.NOT_INSTALLED, "Ollama not installed")
    reg.set("llm", CapabilityStatus.NOT_INSTALLED, "Ollama not installed")
    reg.set("llm", CapabilityStatus.AVAILABLE, "ready")
    assert [g["status"] for g in got] == ["not_installed", "available"]
    assert reg.get("llm").phase == 3

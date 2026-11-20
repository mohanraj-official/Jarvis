"""End-to-end fixtures (prompt 17 §7): the whole application, driven like a user would.

``app`` builds every real core service (``build_services``: database, permission engine,
executor, audit, memory, media, browser service, agents...) and the real desktop UI on Qt's
offscreen platform, in a fresh temporary data folder with a seeded workspace. Only the model
is scripted (``FakeProvider``), so each scenario is deterministic; the live runs use the same
scenarios with the real model (``test_scenarios_live.py``).

Tests talk to the app through ``CoreBridge`` and the UI widgets, never private service state.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import json
from collections import namedtuple
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from jarvis.brain.providers.fake import FakeProvider, FakeRuntime
from jarvis.contracts.llm import ChatRequest
from jarvis.core.config import SettingsStore
from jarvis.core.events import EventBus
from jarvis.core.paths import AppPaths
from jarvis.core.runtime import CoreRuntime
from jarvis.services import build_services

MODEL = "qwen3:4b-instruct"
FAST = "qwen3:1.7b"


class App:
    """Handle on the running application for one scenario."""

    def __init__(self, desk, services, qtbot, home: Path) -> None:
        self.desk, self.services, self.qtbot, self.home = desk, services, qtbot, home
        self.bridge = desk.bridge
        self.script: Callable[[ChatRequest, int], Any] = lambda req, step: "OK."
        self.answers: list[str] = []  # scripted user's approval decisions, in order
        self.requests: list[dict] = []  # approval requests the user was shown
        self.decide: Callable[[dict], str] | None = None  # answers by looking at the request
        self.events: list[Any] = []

    def run(self, coro, timeout: float = 30) -> Any:
        """Run a core coroutine through the bridge and wait for its result."""
        return self.bridge.call(coro).result(timeout)

    def ask(self, text: str, cid: str | None = None, timeout_ms: int = 20_000):
        """Send ``text`` as the user and wait for the answer to finish."""
        chat = self.services.chat
        cid = cid or self.run(chat.create()).id
        self.run(chat.send(cid, text))
        self.qtbot.waitUntil(lambda: not chat.is_busy(cid), timeout=timeout_ms)
        return cid, self.run(chat.messages(cid))[-1]

    def audit(self, action: str | None = None) -> list[dict]:
        rows = self.run(self.services.security.audit.recent(500))
        return [r for r in rows if action is None or r["action"] == action]

    def tool_calls(self) -> list[tuple[str, str, str]]:
        """(tool, outcome, decision) for every audited tool call, oldest first."""
        out = []
        for r in reversed(self.audit("tool.call")):
            details = json.loads(r["details_json"])
            out.append((r["target"], r["outcome"], details.get("decision")))
        return out


@pytest.fixture
def app(qapp, qtbot, paths: AppPaths, tmp_path: Path, monkeypatch) -> Iterator[App]:
    from jarvis.ui.application import DesktopApp

    plenty = namedtuple("vm", "total available")(16 * 2**30, 12 * 2**30)
    monkeypatch.setattr("jarvis.brain.model_manager.psutil.virtual_memory", lambda: plenty)
    store = SettingsStore(paths.settings_file)
    settings = store.load()
    store.update({"models": {"profiles": {"balanced": MODEL, "fast": FAST}},
                  "security": {"locations_onboarded": True}})  # fmt: skip
    bus = EventBus()
    runtime = CoreRuntime(bus)
    runtime.start()
    services = runtime.call(build_services(paths, settings, bus, store, start_engine=False), 60)
    runtime.add_shutdown_hook("services", services.close)
    home = tmp_path / "userhome"
    (home / "Downloads").mkdir(parents=True)
    for name in ("report.pdf", "invoice.pdf", "photo.jpg", "screen.png"):
        (home / "Downloads" / name).write_text(name, encoding="utf-8")
    holder: dict[str, App] = {}

    def responder(req: ChatRequest):
        first = req.messages[0].content if req.messages else ""
        if "short titles" in first:
            return '{"title": "Scenario"}'
        steps = sum(1 for m in req.messages if m.role == "assistant" and m.tool_calls)
        return holder["app"].script(req, steps)

    fake = FakeProvider(models={MODEL: ["completion", "tools"], FAST: ["completion"]},
                        responder=responder)  # fmt: skip
    services.models.provider = fake
    services.models.runtime = FakeRuntime("running")
    services.chat.idle_delay_s = 60
    services.security.approvals.timeout_s = 5
    runtime.call(services.models.refresh(), 30)
    runtime.call(services.security.add_workspace(str(home), "read_write", "Home"), 30)
    desk = DesktopApp(qapp, runtime, services, store, register_hotkeys=False, show_tray=False,
                      first_run_dialogs=False)  # fmt: skip
    a = App(desk, services, qtbot, home)
    a.fake = fake
    holder["app"] = a

    def on_request(ev) -> None:  # runs on the core loop
        user = holder.get("app")
        if user is None:
            return
        user.requests.append(ev.payload)
        if user.decide is not None:  # a user who reads the preview before answering
            runtime.loop.call_soon(services.security.approvals.resolve, ev.payload["id"],
                                   user.decide(ev.payload))  # fmt: skip
        elif user.answers:
            runtime.loop.call_soon(services.security.approvals.resolve, ev.payload["id"],
                                   user.answers.pop(0))  # fmt: skip

    bus.subscribe("approval.requested", on_request)
    bus.subscribe("*", a.events.append)
    try:
        yield a
    finally:
        desk.teardown()
        from PySide6.QtCore import QCoreApplication, QEvent

        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        assert runtime.stop(timeout=15)
        import gc

        holder.clear()
        del desk, a
        gc.collect()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

"""UI test fixtures.

UI tests run on Qt's ``offscreen`` platform so no windows appear on the desktop. Tests that
need real Windows message handling (global hotkey) run in a subprocess instead.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from collections.abc import Iterator

import pytest

from jarvis.core.config import SettingsStore
from jarvis.core.events import EventBus
from jarvis.core.paths import AppPaths
from jarvis.core.runtime import CoreRuntime
from jarvis.services import build_services


@pytest.fixture
def desktop(qapp, paths: AppPaths) -> Iterator:
    from jarvis.ui.application import DesktopApp

    store = SettingsStore(paths.settings_file)
    settings = store.load()
    bus = EventBus()
    runtime = CoreRuntime(bus)
    runtime.start()
    # start_engine=False: UI tests must never start a real Ollama server.
    services = runtime.call(build_services(paths, settings, bus, store, start_engine=False))
    runtime.add_shutdown_hook("services", services.close)
    # Never talk to the real Ollama on this machine from UI tests.
    from jarvis.brain.providers.fake import FakeProvider, FakeRuntime

    services.models.provider = FakeProvider(models={})
    services.models.runtime = FakeRuntime("stopped")
    desk = DesktopApp(
        qapp,
        runtime,
        services,
        store,
        register_hotkeys=False,
        show_tray=False,
        first_run_dialogs=False,
    )
    try:
        yield desk
    finally:
        desk.teardown()
        from PySide6.QtCore import QCoreApplication, QEvent

        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        assert runtime.stop(timeout=10)
        # Free this test's Qt objects now, on the GUI thread. Left to the cyclic garbage
        # collector they were destroyed at random later moments, possibly from a worker thread
        # (intermittent access violations in Phase 10 runs under coverage).
        import gc

        del desk
        gc.collect()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

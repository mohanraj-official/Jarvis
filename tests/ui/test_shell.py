"""Main window, floating window, bridge and pages against the real core runtime."""

from __future__ import annotations

import asyncio
import threading

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from jarvis.contracts.errors import ErrorCode, JarvisError
from jarvis.contracts.tasks import TaskSpec
from jarvis.core.capabilities import CapabilityStatus
from jarvis.tasks.context import TaskContext

pytestmark = pytest.mark.ui


def test_window_shows_only_implemented_pages(desktop, qtbot) -> None:
    win = desktop.window
    assert list(win.pages) == [
        "assistant",
        "tasks",
        "automation",
        "memory",
        "projects",
        "code",
        "agents",
        "monitor",
        "voice",
        "models",
        "permissions",
        "activity",
        "settings",
    ]
    assert win.sidebar.page_ids() == list(win.pages)
    assert desktop.services.capabilities.get("desktop_ui").status is CapabilityStatus.AVAILABLE
    win.show()
    for pid in win.pages:
        win.show_page(pid)
        assert win.stack.currentWidget() is win.pages[pid]
        assert win.header.title.text() == win.specs[pid].title


@pytest.mark.filterwarnings("ignore:Function.*setActiveWindow:DeprecationWarning")
def test_keyboard_navigation_shortcuts(desktop, qtbot) -> None:
    win = desktop.window
    win.show()
    QApplication.setActiveWindow(win)  # offscreen platform does not auto-activate windows
    qtbot.waitUntil(lambda: QApplication.activeWindow() is win, timeout=2000)
    qtbot.keyClick(win, Qt.Key.Key_2, Qt.KeyboardModifier.ControlModifier)
    assert win.current_page == "tasks"
    qtbot.keyClick(win, Qt.Key.Key_3, Qt.KeyboardModifier.ControlModifier)
    assert win.current_page == "monitor"
    qtbot.keyClick(win, Qt.Key.Key_Comma, Qt.KeyboardModifier.ControlModifier)
    assert win.current_page == "settings"


def test_bridge_delivers_results_and_errors_on_gui_thread(desktop, qtbot) -> None:
    gui = threading.get_ident()
    got: dict = {}

    async def ok() -> int:
        return threading.get_ident()

    async def bad() -> None:
        raise JarvisError.of(ErrorCode.NOT_FOUND, "missing")

    async def crash() -> None:
        raise ZeroDivisionError

    desktop.bridge.call(ok(), lambda r: got.update(core=r, cb=threading.get_ident()))
    desktop.bridge.call(bad(), None, lambda e: got.update(err=e))
    desktop.bridge.call(crash(), None, lambda e: got.update(crash=e))
    qtbot.waitUntil(lambda: len(got) == 4, timeout=3000)
    assert got["cb"] == gui and got["core"] != gui
    assert got["err"].code is ErrorCode.NOT_FOUND
    assert got["crash"].code is ErrorCode.INTERNAL and got["crash"].trace_id


def test_bus_events_reach_widgets(desktop, qtbot) -> None:
    models_page = desktop.window.pages["models"]
    qtbot.waitUntil(lambda: models_page.state is not None, timeout=3000)  # initial refresh done
    desktop.services.capabilities.set("llm", CapabilityStatus.NOT_INSTALLED, "Ollama not installed")
    qtbot.waitUntil(lambda: "setup needed" in desktop.window.header.ai_pill.text(), timeout=2000)
    desktop.services.capabilities.set(
        "llm", CapabilityStatus.AVAILABLE, "qwen3:4b via Ollama 0.40.16"
    )
    qtbot.waitUntil(lambda: desktop.floating.ai_pill.text() == "AI ready · qwen3:4b", timeout=2000)
    assert desktop.window.header.ai_pill.text() == "AI ready · qwen3:4b"


def test_close_hides_to_tray_or_quits(desktop, qtbot) -> None:
    win = desktop.window
    quits: list[bool] = []
    desktop.signals.quit_requested.disconnect()
    desktop.signals.quit_requested.connect(lambda: quits.append(True))
    desktop.ctx.extras["tray_available"] = True
    win.show()
    win.close()
    assert not win.isVisible() and quits == []  # hidden, still running
    desktop.ctx.extras["tray_available"] = False
    win.show()
    win.close()
    assert quits == [True]  # no tray -> closing turns JARVIS off


def test_floating_window_toggle_and_escape(desktop, qtbot) -> None:
    fl = desktop.floating
    fl.present()
    assert fl.isVisible()
    assert not fl.composer.input.isEnabled()  # chat not available yet: honest disabled state
    assert "Open Models" in fl.composer.status.text()
    qtbot.keyClick(fl, Qt.Key.Key_Escape)
    assert not fl.isVisible()
    fl.present()
    qtbot.keyClick(fl.composer.input, Qt.Key.Key_Escape)  # Esc from a focused child
    assert not fl.isVisible()
    shown: list[bool] = []
    desktop.signals.show_main.connect(lambda: shown.append(True))
    fl.present()
    fl.open_main()
    assert shown == [True] and not fl.isVisible()


def test_theme_switch_via_settings(desktop, qtbot) -> None:
    page = desktop.window.pages["settings"]
    before = desktop.app.styleSheet()
    page.theme.set_value("light")
    qtbot.waitUntil(lambda: desktop.theme.palette.name == "light", timeout=3000)
    assert desktop.app.styleSheet() != before
    assert desktop.store.current.ui.theme == "light"
    page.theme.set_value("dark")
    qtbot.waitUntil(lambda: desktop.theme.palette.name == "dark", timeout=3000)


def test_invalid_hotkey_is_rejected_inline(desktop, qtbot) -> None:
    page = desktop.window.pages["settings"]
    page.hotkey.set_text("J")
    page._apply_hotkey()
    assert page.hotkey.input.property("error") == "true"
    assert "modifier" in page.hotkey.help.text()
    assert desktop.store.current.ui.hotkey_floating == "Ctrl+Alt+J"


def test_tasks_page_runs_real_check_and_lists_history(desktop, qtbot) -> None:
    page = desktop.window.pages["tasks"]
    desktop.window.show()
    desktop.window.show_page("tasks")
    page.run_check()
    qtbot.waitUntil(lambda: len(page.history.rows) == 1, timeout=10000)
    row = next(iter(page.history.rows.values()))
    qtbot.waitUntil(lambda: row.pill.text() == "Succeeded", timeout=5000)
    assert row.snap.result["database"] == "ok"
    page.show_detail(row.task_id)
    qtbot.waitUntil(lambda: "running → succeeded" in page.detail.events.text(), timeout=3000)


def test_tasks_page_cancel_button(desktop, qtbot) -> None:
    page = desktop.window.pages["tasks"]
    services = desktop.services

    async def forever(ctx: TaskContext) -> None:
        ctx.progress(0.25, "waiting")
        await asyncio.sleep(60)

    async def submit():
        return await services.tasks.submit(TaskSpec(kind="test.forever", title="Long job"), forever)

    desktop.bridge.call(submit())
    qtbot.waitUntil(lambda: len(page.active.rows) == 1, timeout=3000)
    row = next(iter(page.active.rows.values()))
    qtbot.waitUntil(lambda: row.message.text() == "waiting", timeout=3000)
    assert desktop.window.header.tasks_btn.text() == "1 task running"
    qtbot.mouseClick(row.cancel_btn, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: row.task_id in page.history.rows, timeout=4000)
    assert page.history.rows[row.task_id].pill.text() == "Cancelled"
    qtbot.waitUntil(
        lambda: desktop.window.header.tasks_btn.text() == "No active tasks", timeout=2000
    )


def test_failed_task_produces_toast(desktop, qtbot) -> None:
    desktop.window.show()
    services = desktop.services

    async def boom(ctx: TaskContext) -> None:
        raise JarvisError.of(ErrorCode.EXTERNAL, "tool exploded")

    async def submit():
        return await services.tasks.submit(TaskSpec(kind="test.boom", title="Doomed"), boom)

    desktop.bridge.call(submit())
    qtbot.waitUntil(lambda: desktop.window.toasts.visible_count >= 1, timeout=3000)


def test_system_monitor_samples_real_values(desktop, qtbot) -> None:
    page = desktop.window.pages["monitor"]
    desktop.window.show()
    desktop.window.show_page("monitor")
    qtbot.waitUntil(lambda: page.samples >= 1, timeout=5000)
    assert page.cpu.value.text().endswith("%")
    assert "available of" in page.ram.detail.text()
    assert "MB" in page.proc.value.text() or "GB" in page.proc.value.text()
    desktop.window.show_page("assistant")
    assert not page._timer.isActive()  # no polling while hidden


def test_interrupted_tasks_are_announced(qapp, paths, qtbot) -> None:
    """A task left running by a crash is reported on the next start (NFR-REL-002)."""
    import sqlite3

    from jarvis.core.config import SettingsStore
    from jarvis.core.events import EventBus
    from jarvis.core.runtime import CoreRuntime
    from jarvis.data import migrate
    from jarvis.services import build_services
    from jarvis.ui.application import DesktopApp

    migrate.migrate(paths.database_file, paths.backups)
    conn = sqlite3.connect(paths.database_file)
    conn.execute(
        "INSERT INTO tasks(id, kind, title, status, requested_by, created_at)"
        " VALUES ('x','k','Left running','running','user','2026-01-01T00:00:00.000Z')"
    )
    conn.commit()
    conn.close()
    store = SettingsStore(paths.settings_file)
    store.load()
    bus = EventBus()
    rt = CoreRuntime(bus)
    rt.start()
    services = rt.call(build_services(paths, store.current, bus, store, start_engine=False))
    rt.add_shutdown_hook("services", services.close)
    desk = DesktopApp(qapp, rt, services, store, register_hotkeys=False, show_tray=False)
    try:
        desk.window.show()
        assert services.interrupted_tasks == ["x"]
        qtbot.waitUntil(lambda: desk.window.toasts.visible_count >= 1, timeout=2000)
    finally:
        desk.teardown()
        rt.stop()

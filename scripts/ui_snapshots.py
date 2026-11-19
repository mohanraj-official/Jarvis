"""Render every page and the floating window to PNG for visual review (docs/13 §9).

Builds the real application on a temporary data folder, renders windows off-screen
(``WA_DontShowOnScreen``), and writes images for both themes.

Usage:  uv run python scripts/ui_snapshots.py [--out DIR] [--scale 1.25]
"""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
import time
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="tests/manual/screenshots")
    parser.add_argument("--scale", default="1.25")
    parser.add_argument(
        "--chat", action="store_true", help="assign installed models and send a real question first"
    )
    args = parser.parse_args()
    os.environ["QT_SCALE_FACTOR"] = args.scale
    home = Path(tempfile.mkdtemp(prefix="jarvis-snap-"))
    os.environ["JARVIS_HOME"] = str(home)

    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication

    from jarvis.core.config import SettingsStore
    from jarvis.core.events import EventBus
    from jarvis.core.paths import resolve_paths
    from jarvis.core.runtime import CoreRuntime
    from jarvis.services import build_services
    from jarvis.ui.application import DesktopApp

    paths = resolve_paths().ensure()
    store = SettingsStore(paths.settings_file)
    settings = store.load()
    if args.chat:
        store.update(
            {"models": {"profiles": {"balanced": "qwen3:4b-instruct", "fast": "qwen3:1.7b"}}}
        )
        settings = store.current
    app = QApplication(sys.argv)
    bus = EventBus()
    runtime = CoreRuntime(bus)
    runtime.start()
    services = runtime.call(build_services(paths, settings, bus, store, start_engine=False))
    runtime.add_shutdown_hook("services", services.close)
    desk = DesktopApp(app, runtime, services, store, register_hotkeys=False, show_tray=False)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    def pump(seconds: float) -> None:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            app.processEvents()
            time.sleep(0.01)

    win = desk.window
    win.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    win.resize(1200, 780)
    win.show()
    desk.floating.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    pump(1.0)
    if args.chat:
        runtime.call(services.models.refresh())
        pump(0.5)
        view = win.pages["assistant"].view
        view.send(
            "Give me a 3-step checklist to speed up a slow Windows laptop, then a one-line PowerShell command that lists the 5 processes using the most memory.",
            [],
        )
        end = time.monotonic() + 120
        while time.monotonic() < end:
            pump(0.5)
            msgs = [w.record for w in view.widgets.values()]
            if msgs and msgs[-1].role == "assistant" and msgs[-1].status != "streaming":
                break
        pump(16)  # let the idle-time auto-title finish

    written = []
    for theme in ("dark", "light"):
        desk.theme.apply(theme)
        for page_id in win.pages:
            win.show_page(page_id)
            if page_id == "tasks":
                win.pages["tasks"].run_check()
                pump(2.5)
            pump(2.5 if page_id == "monitor" else 0.6)
            path = out / f"{theme}-{page_id}.png"
            win.grab().save(str(path))
            written.append(path)
        desk.floating.show()
        pump(0.5)
        path = out / f"{theme}-floating.png"
        desk.floating.grab().save(str(path))
        desk.floating.hide()
        written.append(path)

    desk.teardown()
    runtime.stop()
    for p in written:
        print(p)
    return 0


if __name__ == "__main__":
    sys.exit(main())

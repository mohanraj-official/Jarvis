"""Desktop application bootstrap and shutdown (docs/08 §8).

Composition root for the GUI: creates QApplication, theme, core runtime + services, bridge,
hotkeys, tray, main window and floating window, and owns the shutdown sequence.
"""

from __future__ import annotations

import ctypes
import logging
import sys
import time

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QMessageBox

from jarvis import __version__
from jarvis.contracts.errors import JarvisError
from jarvis.contracts.events import Event
from jarvis.contracts.tasks import TaskSnapshot
from jarvis.core.capabilities import CapabilityStatus
from jarvis.core.config import Settings, SettingsStore
from jarvis.core.crash import install_crash_handlers
from jarvis.core.events import EventBus
from jarvis.core.logging import setup_logging, shutdown_logging
from jarvis.core.paths import AppPaths
from jarvis.core.runtime import CoreRuntime
from jarvis.core.single_instance import SingleInstance
from jarvis.security.emergency_stop import HOTKEY as STOP_HOTKEY
from jarvis.security.service import suggested_locations
from jarvis.services import Services, build_services
from jarvis.tasks.notifications import decide, interrupted_notice
from jarvis.ui.app_window import MainWindow
from jarvis.ui.approvals import ApprovalCoordinator
from jarvis.ui.bridge import CoreBridge
from jarvis.ui.components.feedback import Banner
from jarvis.ui.components.locations_dialog import LocationsDialog
from jarvis.ui.context import UiContext, UiSignals
from jarvis.ui.floating import FloatingAssistant
from jarvis.ui.hotkey import HotkeyManager
from jarvis.ui.page_registry import PageRegistry
from jarvis.ui.pages import register_default_pages
from jarvis.ui.power import PowerQoS
from jarvis.ui.theme.manager import ThemeManager
from jarvis.ui.tray import TrayController
from jarvis.ui.watchdog import StallWatchdog

log = logging.getLogger("jarvis.ui")
APP_USER_MODEL_ID = "JARVIS.Desktop"


class _CrossThread(QObject):
    """Signals emitted from non-GUI threads (pipe server, crash hooks); delivered queued."""

    focus = Signal()
    crashed = Signal(str, str)


class DesktopApp:
    """Builds the GUI on top of an already-started runtime. Tests construct this directly."""

    def __init__(
        self,
        app: QApplication,
        runtime: CoreRuntime,
        services: Services,
        store: SettingsStore,
        *,
        register_hotkeys: bool = True,
        show_tray: bool = True,
        first_run_dialogs: bool = True,
    ) -> None:
        self.app = app
        self.runtime = runtime
        self.services = services
        self.store = store
        self.started_at = time.perf_counter()
        settings = store.current
        self.theme = ThemeManager.instance() or ThemeManager(app, settings.ui.theme)
        self.signals = UiSignals()
        self.bridge = CoreBridge(runtime, services.bus)
        self.power = PowerQoS()
        self.hotkeys = HotkeyManager(app) if register_hotkeys else None
        self.ctx = UiContext(
            bridge=self.bridge,
            services=services,
            settings_store=store,
            paths=services.paths,
            theme=self.theme,
            hotkeys=self.hotkeys,
            signals=self.signals,
        )
        services.capabilities.set(
            "desktop_ui",
            CapabilityStatus.AVAILABLE,
            "Main window, tray, hotkey and floating assistant.",
        )
        self.tray = TrayController()
        self.ctx.extras["tray"] = self.tray
        self.ctx.extras["tray_available"] = show_tray and self.tray.available

        self.registry = PageRegistry()
        register_default_pages(self.registry)
        self.window = MainWindow(self.ctx, self.registry)
        self.window.restore_geometry_hex(settings.ui.window_geometry)
        self.floating = FloatingAssistant(self.ctx)
        self.approvals = ApprovalCoordinator(self.ctx, self.window, self._notify)
        from jarvis.ui.voice_ui import VoiceController

        self.voice_ui = VoiceController(self.ctx, self.window, self.floating, self.tray)
        from jarvis.ui.vision_ui import VisionController

        self.vision_ui = VisionController(self.ctx, self.window, self.floating)
        self.first_run_dialogs = first_run_dialogs
        self.watchdog = StallWatchdog(parent=self.window)
        if settings.ui.stall_watchdog:
            self.watchdog.start()

        self._unsub_settings = store.subscribe(self._settings_changed_any_thread)
        self._settings_relay = _SettingsRelay()
        self._settings_relay.changed.connect(self.signals.settings_changed)
        self.signals.settings_changed.connect(self._apply_settings)
        self.signals.show_main.connect(self.window.bring_to_front)
        self.signals.toggle_floating.connect(self.floating.toggle)
        self.signals.quit_requested.connect(self.quit)
        self.tray.open_main.connect(self.window.bring_to_front)
        self.tray.toggle_floating.connect(self.floating.toggle)
        self.tray.quit_requested.connect(self.quit)
        self.tray.about_requested.connect(self.show_about)
        self.ctx.extras["show_about"] = self.show_about
        self.tray.emergency_stop.connect(self.emergency_stop)
        self._stop_banner: Banner | None = None
        self.bridge.event.connect(self._on_event)
        self.ctx.extras["floating_hotkey_callback"] = self.floating.toggle

        if show_tray and not self.tray.show():
            log.warning("system tray not available")
            self.window.add_banner(
                Banner(
                    "The Windows system tray is not available, so closing this window "
                    "turns JARVIS off.",
                    "info",
                )
            )
        self.hotkey_result = None
        if self.hotkeys is not None:
            self.hotkey_result = self.hotkeys.register(
                "floating", settings.ui.hotkey_floating, self.floating.toggle
            )
            self.tray.set_hotkey_hint(self.hotkey_result.combo if self.hotkey_result.ok else None)
            self.stop_hotkey = self.hotkeys.register(
                "emergency_stop", STOP_HOTKEY, self.emergency_stop
            )
            if not self.stop_hotkey.ok:
                log.warning("emergency stop hotkey not available: %s", self.stop_hotkey.error)
        self._closing = False
        if store.load_warning:
            self.ctx.toast("Settings were reset", store.load_warning, "warning")
        stopped = [i for i in services.interrupted_tasks if i not in services.requeued_tasks]
        notice = interrupted_notice(len(stopped), len(services.resumable_tasks),
                                    do_not_disturb=settings.tasks.do_not_disturb)  # fmt: skip
        if notice is not None:
            self.ctx.toast(notice.title, notice.body, notice.tone)
        self.tray.message_clicked.connect(self.open_task)
        # NFR-PERF-001: a full (generation-2) garbage collection walks every tracked object; with
        # ~115 k long-lived start-up objects it took ~70 ms on the GUI thread (measured, Phase 12).
        # Freezing them after start-up moves them out of future collections.
        import gc

        gc.collect()
        gc.freeze()

    # -- lifecycle --------------------------------------------------------------------
    def show(self, minimized: bool = False) -> None:
        if not minimized or not self.ctx.extras["tray_available"]:
            self.window.show()
            QTimer.singleShot(400, self.maybe_onboard_locations)
        if self.hotkey_result is not None and not self.hotkey_result.ok:
            self.ctx.toast("Global shortcut unavailable", self.hotkey_result.error or "", "warning")
        log.info("UI ready", extra={"ms": round((time.perf_counter() - self.started_at) * 1000)})

    def show_about(self) -> None:
        from jarvis.ui.about_dialog import AboutDialog

        AboutDialog(self.ctx, self.window).exec()

    def quit(self) -> None:
        if self._closing:
            return
        self._closing = True
        self.app.quit()

    def teardown(self) -> None:
        """Release GUI-owned OS resources. The runtime is stopped by the caller."""
        self.voice_ui.teardown()
        self.vision_ui.teardown()
        if self.hotkeys is not None:
            self.hotkeys.unregister_all()
        self.watchdog.stop()
        self.power.release_all()
        try:
            self.store.update({"ui": {"window_geometry": self.window.save_geometry_hex()}})
        except Exception:
            log.exception("could not save window geometry")
        self._unsub_settings()
        self.bridge.close()
        self.tray.hide()
        self.floating.close()
        self.window.allow_close()
        self.window.close()
        # Delete, not just hide: a live widget tree keeps being restyled on every theme change
        # and keeps its event connections (seen in tests that create many app instances).
        self.floating.deleteLater()
        self.window.deleteLater()

    # -- settings -----------------------------------------------------------------------
    def _settings_changed_any_thread(self, settings: Settings, changed: set[str]) -> None:
        self._settings_relay.changed.emit(settings, changed)  # queued to GUI thread

    def _apply_settings(self, settings: Settings, changed: set[str]) -> None:
        if "ui.theme" in changed:
            self.theme.apply(settings.ui.theme)
            self.window.setWindowIcon(_icon(self.theme))
        if "ui.stall_watchdog" in changed:
            (self.watchdog.start if settings.ui.stall_watchdog else self.watchdog.stop)()
        if "ui.hotkey_floating" in changed:
            self.tray.set_hotkey_hint(settings.ui.hotkey_floating)

    # -- notifications ------------------------------------------------------------------
    def _on_event(self, ev: Event) -> None:
        # Full CPU speed only while an answer streams (ADR-025).
        if ev.topic == "chat.message.created" and ev.payload.get("status") == "streaming":
            self.power.hold(ev.payload["id"])
        elif ev.topic == "chat.message.completed":
            self.power.release(ev.payload.get("id", ""))
        elif ev.topic == "task.finished" and ev.payload.get("kind") == "chat.turn":
            self.power.release_all()  # safety net: never stay at full speed after a turn
        if ev.topic == "notify":
            self._notify(
                ev.payload.get("title", ""),
                ev.payload.get("body", ""),
                ev.payload.get("level", "info"),
            )
        elif ev.topic == "task.finished" and ev.payload.get("kind") == "system.check":
            ok = (ev.payload.get("result") or {}).get("ok")
            self._notify(
                "System check passed" if ok else "System check found problems",
                "See Tasks for details.",
                "success" if ok else "warning",
            )

        if ev.topic == "security.emergency_stop" and ev.payload.get("active"):
            self._show_stop_banner()  # also when triggered from elsewhere (tests, scripts)
        if ev.topic == "task.finished" and ev.payload.get("kind") != "system.check":
            try:
                notice = decide(TaskSnapshot.model_validate(ev.payload),
                                do_not_disturb=self.store.current.tasks.do_not_disturb)  # fmt: skip
            except Exception:
                log.exception("task notification failed")
                notice = None
            if notice is not None:
                self._notify(notice.title, notice.body, notice.tone, task_id=notice.task_id,
                             windows=notice.windows)  # fmt: skip

    def maybe_onboard_locations(self) -> None:
        """First run: ask which folders JARVIS may use (docs/12 §3). Shown once."""
        if not self.first_run_dialogs or self.store.current.security.locations_onboarded:
            return
        dlg = LocationsDialog(suggested_locations(self.services.paths.root), self.window)
        chosen = dlg.chosen() if dlg.exec() else []
        for s in chosen:
            self.bridge.call(
                self.services.security.add_workspace(s.path, s.access, s.label),
                None,
                lambda e: self.ctx.toast("Could not add a folder", e.message, "warning"),
            )
        self.ctx.update_settings({"security": {"locations_onboarded": True}})

    # -- emergency stop (Phase 16, FR-SEC-012) -------------------------------------------------
    def emergency_stop(self) -> None:
        """Hotkey / tray / button. Stage 1 runs here at once (works even if the core is busy)."""
        stop = getattr(self.services, "stop", None)
        if stop is None:
            return
        stop.trigger_threadsafe(self.runtime.loop)
        self._show_stop_banner()
        self.tray.set_state("idle", "Emergency stop is on")

    def _show_stop_banner(self) -> None:
        if self._stop_banner is not None:
            return
        self._stop_banner = Banner(
            "Emergency stop: JARVIS cancelled everything, closed its browser, turned voice off and "
            "revoked this session's permissions. Nothing runs until you resume.",
            "danger", action_text="Resume", on_action=self.resume_after_stop, dismissible=False,
        )  # fmt: skip
        self.window.add_banner(self._stop_banner)

    def resume_after_stop(self) -> None:
        stop = getattr(self.services, "stop", None)
        if stop is None:
            return

        def done(_r=None) -> None:
            if self._stop_banner is not None:
                self._stop_banner.hide()
                self._stop_banner.deleteLater()
                self._stop_banner = None
            self.ctx.toast("JARVIS resumed", "You can ask it to do things again.", "success")

        self.bridge.call(stop.release(), done)

    def open_task(self, task_id: str) -> None:
        """A notification was clicked: show the window on that task's details."""
        self.window.bring_to_front()
        self.window.show_page("tasks")
        if task_id:
            page = self.window.pages.get("tasks")
            if page is not None:
                page.show_detail(task_id)

    def _notify(
        self, title: str, body: str, tone: str, *, task_id: str = "", windows: bool = True
    ) -> None:
        if self.window.isVisible() and not self.window.isMinimized():
            self.ctx.toast(title, body, tone)
        elif windows:
            try:
                self.tray.notify(title, body, tone, task_id=task_id)
            except Exception:
                log.exception("Windows notification failed")


class _SettingsRelay(QObject):
    changed = Signal(object, object)


def _icon(theme: ThemeManager):
    from jarvis.ui.app_icon import app_icon

    return app_icon(theme.palette)


def _set_app_user_model_id() -> None:
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except Exception:
        log.debug("could not set AppUserModelID")


def _warm_up_qt() -> None:
    """Do Qt's one-time start-up work while the services are still being built.

    The first widget styled under the app stylesheet makes Qt parse the whole sheet (~0.5 s),
    and the first text drawn loads the Windows font list (~0.4 s); both used to happen inside
    the UI build after the services were ready (Phase 18 profile). Fonts load on a thread
    (allowed for QFontDatabase); the stylesheet must be parsed on the GUI thread."""
    import threading

    from PySide6.QtGui import QFontDatabase
    from PySide6.QtWidgets import QPushButton, QVBoxLayout, QWidget

    threading.Thread(target=QFontDatabase.families, name="font-warmup", daemon=True).start()
    probe = QWidget()
    lay = QVBoxLayout(probe)
    from jarvis.ui.components.basic import Label

    lay.addWidget(Label("JARVIS", "title"))
    lay.addWidget(Label("warm-up", "secondary"))
    lay.addWidget(QPushButton("warm-up"))
    probe.ensurePolished()
    for child in probe.findChildren(QWidget):
        child.ensurePolished()
    probe.deleteLater()


def run_gui(paths: AppPaths, instance_name: str | None, minimized: bool) -> int:
    """Entry point for the desktop app. Returns the process exit code."""
    instance = SingleInstance(instance_name)
    if not instance.acquire():
        delivered = instance.notify_primary()
        print(
            "JARVIS is already running" + (" - asked it to come forward." if delivered else "."),
            flush=True,
        )
        return 0

    store = SettingsStore(paths.settings_file)
    settings = store.load()
    setup_logging(paths.log_file, settings.logging.level, console=False)
    log.info("JARVIS %s starting (desktop)", __version__, extra={"mode": paths.mode})

    _set_app_user_model_id()
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("JARVIS")
    app.setApplicationDisplayName("JARVIS")
    app.setApplicationVersion(__version__)
    app.setQuitOnLastWindowClosed(False)
    theme = ThemeManager(app, settings.ui.theme)
    app.setWindowIcon(_icon(theme))

    relay = _CrossThread()
    install_crash_handlers(lambda trace_id, exc: relay.crashed.emit(trace_id, type(exc).__name__))

    bus = EventBus()
    runtime = CoreRuntime(bus, io_workers=settings.runtime.io_workers)
    desktop: DesktopApp | None = None
    exit_code = 0
    try:
        runtime.start()
        pending = runtime.submit(build_services(paths, settings, bus, store))
        _warm_up_qt()  # while the core thread builds services (Phase 18: ~0.5–0.9 s saved)
        try:
            services = pending.result(timeout=60)
        except JarvisError as exc:
            QMessageBox.critical(
                None, "JARVIS could not start", f"{exc.info.message}\n\n{exc.info.hint or ''}"
            )
            return 1
        runtime.add_shutdown_hook("services", services.close)
        desktop = DesktopApp(app, runtime, services, store)
        relay.focus.connect(desktop.window.bring_to_front)
        relay.crashed.connect(
            lambda trace_id, name: desktop.ctx.toast(
                "Something went wrong",
                f"{name}. Details are in the log (trace id {trace_id}).",
                "danger",
            )
        )
        instance.serve(relay.focus.emit)  # pipe thread -> queued signal -> GUI thread
        desktop.show(minimized=minimized)
        exit_code = app.exec()
    finally:
        if desktop is not None:
            desktop.teardown()
        clean = runtime.stop(timeout=settings.runtime.shutdown_timeout_s + 5)
        instance.release()
        log.info("JARVIS stopped", extra={"clean": clean})
        shutdown_logging()
    return exit_code

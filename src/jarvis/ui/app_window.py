"""Main window (FR-UI-001, docs/13 §4.1): sidebar, header, banners, page stack, toasts."""

from __future__ import annotations

import ctypes
import logging

from PySide6.QtCore import QByteArray
from PySide6.QtGui import QCloseEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import QHBoxLayout, QMainWindow, QStackedWidget, QVBoxLayout, QWidget

from jarvis.contracts.events import Event
from jarvis.core.capabilities import Capability, CapabilityStatus
from jarvis.ui.app_icon import app_icon
from jarvis.ui.components.feedback import Banner, ToastHost
from jarvis.ui.components.navigation import HeaderBar, SidebarNav
from jarvis.ui.context import UiContext
from jarvis.ui.page_registry import PageRegistry, PageSpec
from jarvis.ui.pages.common import PageBase
from jarvis.ui.shortcuts_dialog import ShortcutsDialog
from jarvis.ui.theme import tokens as t

log = logging.getLogger(__name__)


def ai_pill_status(cap: Capability) -> tuple[str, str]:
    """Header/floating pill text for the ``llm`` capability (always the real state)."""
    if cap.status is CapabilityStatus.AVAILABLE:
        model = cap.detail.split(" via ")[0] if " via " in cap.detail else ""
        return (f"AI ready · {model}" if model else "AI engine ready"), "success"
    if cap.status is CapabilityStatus.NOT_INSTALLED:
        return "AI engine: setup needed", "warning"
    if cap.status is CapabilityStatus.ERROR:
        return "AI engine stopped", "danger"
    return "AI engine: not set up", "neutral"


def process_is_elevated() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


class MainWindow(QMainWindow):
    def __init__(self, ctx: UiContext, registry: PageRegistry) -> None:
        super().__init__()
        self.ctx = ctx
        self.setWindowTitle("JARVIS")
        self.setWindowIcon(app_icon(ctx.theme.palette))
        self.resize(*t.MAIN_DEFAULT_SIZE)
        self.setMinimumSize(*t.MAIN_MIN_SIZE)
        self._allow_close = False
        self._tray_hint_shown = False

        root = QWidget()
        root.setObjectName("AppRoot")
        h = QHBoxLayout(root)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        self.sidebar = SidebarNav()
        h.addWidget(self.sidebar)
        right = QWidget()
        right.setObjectName("ContentArea")
        v = QVBoxLayout(right)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        self.header = HeaderBar()
        v.addWidget(self.header)
        self.banners = QVBoxLayout()
        self.banners.setContentsMargins(t.SPACE_6, t.SPACE_3, t.SPACE_6, 0)
        self.banners.setSpacing(t.SPACE_2)
        banner_holder = QWidget()
        banner_holder.setLayout(self.banners)
        v.addWidget(banner_holder)
        self.stack = QStackedWidget()
        v.addWidget(self.stack, 1)
        h.addWidget(right, 1)
        self.setCentralWidget(root)
        self.toasts = ToastHost(root)
        ctx.toasts = self.toasts

        self.pages: dict[str, QWidget] = {}
        self.specs: dict[str, PageSpec] = {}
        for spec in registry.visible(ctx.services.capabilities):
            page = spec.factory(ctx)
            self.pages[spec.id] = page
            self.specs[spec.id] = spec
            self.stack.addWidget(page)
            self.sidebar.add_page(spec.id, spec.title, spec.icon, spec.group, spec.shortcut)
            if spec.shortcut:
                QShortcut(
                    QKeySequence(spec.shortcut),
                    self,
                    activated=lambda pid=spec.id: self.show_page(pid),
                )
        QShortcut(QKeySequence("Ctrl+/"), self, activated=self.show_shortcuts)
        self.sidebar.page_selected.connect(self.show_page)
        self.sidebar.set_collapsed(ctx.settings.ui.sidebar_collapsed)
        self.sidebar.collapse_btn.clicked.connect(
            lambda: ctx.update_settings({"ui": {"sidebar_collapsed": self.sidebar.collapsed}})
        )
        self.sidebar.footer.setText("All data stays on this laptop")
        self.sidebar.footer.setToolTip(f"Data folder: {ctx.paths.data}")
        self.header.tasks_clicked.connect(lambda: self.show_page("tasks"))
        self.header.ai_pill.set_clickable(True)
        self.header.ai_pill.clicked.connect(lambda: self.show_page("models"))
        ctx.signals.navigate.connect(self.show_page)
        ctx.signals.toast.connect(
            lambda title, body, tone: self.toasts.show_toast(title, body, tone)
        )
        ctx.bridge.event.connect(self._on_event)
        ctx.bridge.busy_changed.connect(self._on_busy)
        self._busy_banner: Banner | None = None
        self._active_tasks: set[str] = set()

        llm = ctx.services.capabilities.get("llm")
        if llm is not None:
            self._set_ai_pill(llm)
        if process_is_elevated():
            self.add_banner(
                Banner(
                    "JARVIS is running as Administrator. This is not recommended: "
                    "run it as a normal "
                    "user. Elevated actions will ask for permission separately.",
                    "warning",
                )
            )
        self._current: str | None = None
        if self.pages:
            self.show_page(next(iter(self.pages)))

    # -- navigation -------------------------------------------------------------------
    def show_page(self, page_id: str) -> None:
        page = self.pages.get(page_id)
        if page is None:
            return
        if self._current and self._current != page_id:
            prev = self.pages[self._current]
            if isinstance(prev, PageBase):
                prev.on_hidden()
        self._current = page_id
        self.stack.setCurrentWidget(page)
        self.sidebar.set_current(page_id)
        self.header.set_title(self.specs[page_id].title)
        if isinstance(page, PageBase) and self.isVisible():
            page.on_shown()

    @property
    def current_page(self) -> str | None:
        return self._current

    def show_shortcuts(self) -> None:
        ShortcutsDialog(self.ctx.settings.ui.hotkey_floating, self).exec()

    def add_banner(self, banner: Banner) -> None:
        self.banners.addWidget(banner)

    # -- window state -----------------------------------------------------------------
    def bring_to_front(self) -> None:
        if self.isMinimized():
            self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()

    def showEvent(self, e) -> None:
        super().showEvent(e)
        page = self.pages.get(self._current or "")
        if isinstance(page, PageBase):
            page.on_shown()

    def hideEvent(self, e) -> None:
        super().hideEvent(e)
        page = self.pages.get(self._current or "")
        if isinstance(page, PageBase):
            page.on_hidden()

    def save_geometry_hex(self) -> str:
        return bytes(self.saveGeometry().toHex()).decode()

    def restore_geometry_hex(self, value: str) -> None:
        if value:
            self.restoreGeometry(QByteArray.fromHex(value.encode()))

    def allow_close(self) -> None:
        self._allow_close = True

    def closeEvent(self, e: QCloseEvent) -> None:
        tray_ok = bool(self.ctx.extras.get("tray_available"))
        if not self._allow_close and self.ctx.settings.general.close_to_tray and tray_ok:
            e.ignore()
            self.hide()
            if not self._tray_hint_shown:
                self._tray_hint_shown = True
                tray = self.ctx.extras.get("tray")
                if tray is not None:
                    tray.notify(
                        "JARVIS is still running",
                        "It's in the system tray. Use 'Turn off JARVIS' in the tray menu to exit.",
                    )
            return
        e.accept()
        if not self._allow_close:
            self.ctx.signals.quit_requested.emit()

    # -- events -----------------------------------------------------------------------
    def _set_ai_pill(self, cap: Capability) -> None:
        text, tone = ai_pill_status(cap)
        self.header.ai_pill.set_status(text, tone, cap.detail + " (click to open Models)")  # type: ignore[arg-type]

    def _on_event(self, ev: Event) -> None:
        if ev.topic == "capability.changed" and ev.payload.get("id") == "llm":
            self._set_ai_pill(Capability.model_validate(ev.payload))
        elif ev.topic.startswith("task."):
            tid, status = ev.payload.get("id"), ev.payload.get("status")
            if tid is None or status is None:
                return
            if status in ("cancelled", "succeeded", "failed", "timed_out", "interrupted"):
                self._active_tasks.discard(tid)
            else:
                self._active_tasks.add(tid)
            self.header.set_active_tasks(len(self._active_tasks))
            tray = self.ctx.extras.get("tray")
            if tray is not None:
                n = len(self._active_tasks)
                tray.set_state("working" if n else "idle", f"{n} task(s) running" if n else "")

    def _on_busy(self, busy: bool) -> None:
        if busy and self._busy_banner is None:
            self._busy_banner = Banner(
                "JARVIS's core is busy and responding slowly. The window stays usable; "
                "results will appear when ready.",
                "warning",
                dismissible=False,
            )
            self.add_banner(self._busy_banner)
        elif not busy and self._busy_banner is not None:
            self._busy_banner.hide()
            self._busy_banner.deleteLater()
            self._busy_banner = None

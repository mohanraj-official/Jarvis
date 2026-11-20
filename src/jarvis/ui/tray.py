"""System tray integration (FR-UI-004, docs/13 §8).

Menu items present in Phase 2 are the ones that work now. "Pause listening" (voice kill
switch) arrived with Phase 9 and is shown once speech recognition is installed; "Stop
everything" arrives with security hardening (Phase 16).
"""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QMenu, QSystemTrayIcon, QWidget

from jarvis.ui.app_icon import TrayState, app_icon
from jarvis.ui.theme.manager import ThemeManager

_TONE_ICON = {
    "info": QSystemTrayIcon.MessageIcon.Information,
    "success": QSystemTrayIcon.MessageIcon.Information,
    "warning": QSystemTrayIcon.MessageIcon.Warning,
    "danger": QSystemTrayIcon.MessageIcon.Critical,
}


class TrayController(QObject):
    open_main = Signal()
    toggle_floating = Signal()
    quit_requested = Signal()
    about_requested = Signal()
    voice_toggled = Signal()
    message_clicked = Signal(str)  # the task id of the last notification ("" if none)
    emergency_stop = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.available = QSystemTrayIcon.isSystemTrayAvailable()
        self._state: TrayState = "idle"
        self._detail = ""
        self.tray = QSystemTrayIcon(self)
        self.last_task_id = ""
        self.tray.messageClicked.connect(lambda: self.message_clicked.emit(self.last_task_id))
        self.menu = QMenu(parent)
        self.act_open = QAction("Open JARVIS", self.menu)
        self.act_open.triggered.connect(self.open_main)
        self.act_floating = QAction("Floating assistant", self.menu)
        self.act_floating.triggered.connect(self.toggle_floating)
        self.act_stop = QAction("Emergency stop\tCtrl+Alt+Shift+J", self.menu)
        self.act_stop.triggered.connect(self.emergency_stop)
        self.act_about = QAction("About JARVIS", self.menu)
        self.act_about.triggered.connect(self.about_requested)
        self.act_quit = QAction("Turn off JARVIS", self.menu)
        self.act_quit.triggered.connect(self.quit_requested)
        self.act_voice = QAction("Pause listening", self.menu)
        self.act_voice.triggered.connect(self.voice_toggled)
        self.act_voice.setVisible(False)
        self.menu.addAction(self.act_open)
        self.menu.addAction(self.act_floating)
        self.menu.addAction(self.act_voice)
        self.menu.addAction(self.act_stop)
        self.menu.addSeparator()
        self.menu.addAction(self.act_about)
        self.menu.addAction(self.act_quit)
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(self._activated)
        mgr = ThemeManager.instance()
        if mgr is not None:
            mgr.changed.connect(self._refresh)
        self._refresh()

    def show(self) -> bool:
        if not self.available:
            return False
        self.tray.show()
        return True

    def hide(self) -> None:
        self.tray.hide()

    def set_hotkey_hint(self, combo: str | None) -> None:
        self.act_floating.setText(f"Floating assistant\t{combo}" if combo else "Floating assistant")

    def set_voice(self, available: bool, on: bool, combo: str | None = None) -> None:
        text = "Pause listening" if on else "Turn voice on"
        self.act_voice.setText(f"{text}\t{combo}" if combo else text)
        self.act_voice.setVisible(available)

    def set_state(self, state: TrayState, detail: str = "") -> None:
        self._state, self._detail = state, detail
        self._refresh()

    @property
    def state(self) -> TrayState:
        return self._state

    def _refresh(self, _palette: object = None) -> None:
        self.tray.setIcon(app_icon(ThemeManager.current_palette(), self._state))
        tip = "JARVIS"
        if self._detail:
            tip += f" — {self._detail}"
        self.tray.setToolTip(tip)

    def notify(self, title: str, body: str, tone: str = "info", timeout_ms: int = 5000,
               task_id: str = "") -> None:  # fmt: skip
        self.last_task_id = task_id
        if self.available and self.tray.isVisible():
            self.tray.showMessage(title, body, _TONE_ICON.get(tone, _TONE_ICON["info"]), timeout_ms)

    def _activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.toggle_floating.emit()
        elif reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self.open_main.emit()

"""Objects shared by pages. Pages call services only inside coroutines passed to
``ctx.bridge.call(...)`` so all service code runs on the core loop (ADR-002)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QObject, Signal

from jarvis.core.config import Settings, SettingsStore
from jarvis.core.paths import AppPaths
from jarvis.ui.bridge import CoreBridge
from jarvis.ui.components.feedback import ToastHost
from jarvis.ui.hotkey import HotkeyManager
from jarvis.ui.theme.manager import ThemeManager

if TYPE_CHECKING:
    from jarvis.services import Services


class UiSignals(QObject):
    """App-wide UI signals (all on the GUI thread)."""

    navigate = Signal(str)  # page id
    show_main = Signal()
    toggle_floating = Signal()
    quit_requested = Signal()
    settings_changed = Signal(object, object)  # Settings, set[str]
    toast = Signal(str, str, str)  # title, body, tone
    conversation_selected = Signal(object)  # str | None — keeps main and floating chat in sync


@dataclass
class UiContext:
    bridge: CoreBridge
    services: Services
    settings_store: SettingsStore
    paths: AppPaths
    theme: ThemeManager
    hotkeys: HotkeyManager | None
    signals: UiSignals
    toasts: ToastHost | None = None
    extras: dict[str, Any] = field(default_factory=dict)

    @property
    def settings(self) -> Settings:
        return self.settings_store.current

    def toast(self, title: str, body: str = "", tone: str = "info") -> None:
        self.signals.toast.emit(title, body, tone)

    def update_settings(self, patch: dict[str, Any], on_done=None) -> None:
        """Persist a settings change off the GUI thread; effects are applied when
        ``signals.settings_changed`` fires."""
        import asyncio

        def done(new: Settings) -> None:
            if on_done:
                on_done(new)

        def failed(err) -> None:
            self.toast("Could not save settings", err.message, "danger")

        self.bridge.call(asyncio.to_thread(self.settings_store.update, patch), done, failed)

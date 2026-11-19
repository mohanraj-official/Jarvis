"""Runtime theme switching (FR-UI-003)."""

from __future__ import annotations

import logging

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication

from jarvis.ui.theme import tokens as t
from jarvis.ui.theme.qss import build_qss
from jarvis.ui.theme.tokens import DARK, Palette, palette

log = logging.getLogger(__name__)


class ThemeManager(QObject):
    """Owns the active palette. Widgets that paint themselves or use icons listen to
    :attr:`changed`; everything else is styled by the generated stylesheet."""

    changed = Signal(object)  # Palette
    _instance: ThemeManager | None = None

    def __init__(self, app: QApplication, name: str = "dark") -> None:
        super().__init__(app)
        self._app = app
        self._palette = palette(name)
        ThemeManager._instance = self
        font = QFont()
        font.setFamilies(t.FONT_FAMILY)
        font.setPointSize(t.FONT_BODY)
        app.setFont(font)
        self.apply(name)

    @classmethod
    def instance(cls) -> ThemeManager | None:
        return cls._instance

    @classmethod
    def current_palette(cls) -> Palette:
        return cls._instance._palette if cls._instance else DARK

    @property
    def palette(self) -> Palette:
        return self._palette

    def apply(self, name: str) -> None:
        try:
            self._palette = palette(name)
            self._app.setStyleSheet(build_qss(self._palette))
        except Exception:  # never leave the app unstyled
            log.exception("theme %s failed to apply; falling back to dark", name)
            self._palette = DARK
            self._app.setStyleSheet(build_qss(DARK))
        self.changed.emit(self._palette)

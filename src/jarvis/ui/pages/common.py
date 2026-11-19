"""Shared page scaffolding: scrollable, width-limited content column with a title."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QScrollArea, QVBoxLayout, QWidget

from jarvis.core.capabilities import CapabilityStatus
from jarvis.ui.components.basic import Label
from jarvis.ui.theme import tokens as t


class PageBase(QWidget):
    """Every page: optional title/subtitle and a centred column of max width."""

    title_text = ""

    def __init__(
        self, title: str = "", subtitle: str = "", *, max_width: int = t.CONTENT_MAX_WIDTH
    ):
        super().__init__()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        outer.addWidget(self.scroll)
        holder = QWidget()
        h = QHBoxLayout(holder)
        h.setContentsMargins(t.SPACE_8, t.SPACE_6, t.SPACE_8, t.SPACE_8)
        h.addStretch(0)
        self.column = QWidget()
        self.column.setMaximumWidth(max_width)
        h.addWidget(self.column, 1)
        h.addStretch(0)
        self.scroll.setWidget(holder)
        self.body = QVBoxLayout(self.column)
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(t.SPACE_4)
        self.body.setAlignment(Qt.AlignmentFlag.AlignTop)
        if title:
            self.body.addWidget(Label(title, "title"))
        if subtitle:
            self.body.addWidget(Label(subtitle, "secondary"))

    def on_shown(self) -> None:
        """Called when the page becomes visible (start polling here)."""

    def on_hidden(self) -> None:
        """Called when the page is hidden (stop polling here)."""


STATUS_TONE = {
    CapabilityStatus.AVAILABLE: ("Available", "success"),
    CapabilityStatus.EXPERIMENTAL: ("Experimental", "warning"),
    CapabilityStatus.NOT_INSTALLED: ("Not installed", "warning"),
    CapabilityStatus.UNAVAILABLE_HARDWARE: ("Not supported on this hardware", "neutral"),
    CapabilityStatus.PLANNED: ("Planned", "neutral"),
    CapabilityStatus.ERROR: ("Error", "danger"),
}


def human_bytes(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit in ("B", "KB") else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def human_duration(seconds: float) -> str:
    seconds = max(0, int(seconds))
    if seconds < 60:
        return f"{seconds}s"
    m, s = divmod(seconds, 60)
    if m < 60:
        return f"{m}m {s:02d}s"
    h, m = divmod(m, 60)
    return f"{h}h {m:02d}m"

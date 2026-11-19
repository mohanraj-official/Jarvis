"""Application and tray icons, drawn from tokens (no bitmap assets needed)."""

from __future__ import annotations

from typing import Literal

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap

from jarvis.ui import icons
from jarvis.ui.theme.tokens import Palette

TrayState = Literal["idle", "working", "attention", "error"]


def _glyph(p: Palette, size: int, badge: str | None) -> QPixmap:
    px = QPixmap(size, size)
    px.fill(Qt.GlobalColor.transparent)
    painter = QPainter(px)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(p.accent))
    r = size * 0.22
    painter.drawRoundedRect(QRectF(0, 0, size, size), r, r)
    inner = icons.pixmap("logo", p.accent_fg, int(size * 0.72), ratio=1.0)
    off = (size - inner.width()) / 2
    painter.drawPixmap(int(off), int(off), inner)
    if badge:
        d = size * 0.38
        painter.setBrush(QColor(badge))
        pen_color = QColor(p.bg_surface)
        painter.setPen(pen_color)
        painter.drawEllipse(QRectF(size - d - 0.5, size - d - 0.5, d, d))
    painter.end()
    return px


def app_icon(p: Palette, state: TrayState = "idle") -> QIcon:
    badge = {"idle": None, "working": p.info, "attention": p.warning, "error": p.danger}[state]
    ic = QIcon()
    for s in (16, 20, 24, 32, 48, 64, 256):
        ic.addPixmap(_glyph(p, s, badge))
    return ic

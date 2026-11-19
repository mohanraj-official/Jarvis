"""Screen capture in the desktop UI (prompt 10 §8–9): the visible capture indicator (screen
flash + header pill), the region selector, the image viewer with OCR boxes, and the composer's
Screenshot button (JARVIS hides itself while capturing; the image is attached to the message).
"""

from __future__ import annotations

import logging
from typing import Any

from PySide6.QtCore import QObject, QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QGuiApplication, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from jarvis.contracts.events import Event
from jarvis.ui.components.basic import Button, Label, Toggle
from jarvis.ui.components.feedback import StatusPill
from jarvis.ui.context import UiContext
from jarvis.ui.theme import tokens as t

log = logging.getLogger(__name__)
HIDE_MS = 350  # time for JARVIS's own windows to disappear before a capture


class CaptureFlash(QWidget):
    """A brief coloured border around the captured area: you always see that a capture
    happened (FR-VIS-005)."""

    def __init__(self) -> None:
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowTransparentForInput)  # fmt: skip
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)

    def flash(self, logical: QRect) -> None:
        self.setGeometry(logical)
        self.show()
        self.raise_()
        self._timer.start(450)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setPen(QPen(QColor(56, 139, 253), 8))
        p.drawRect(self.rect().adjusted(4, 4, -4, -4))


def physical_to_logical(rect: list[int]) -> QRect:
    """Screen (physical pixel) rectangle → Qt logical coordinates on the screen containing it."""
    x, y, r, b = rect
    for s in QGuiApplication.screens():
        dpr = s.devicePixelRatio()
        g = s.geometry()
        px, py = round(g.x() * dpr), round(g.y() * dpr)
        if px <= x < px + round(g.width() * dpr) and py <= y < py + round(g.height() * dpr):
            return QRect(round(x / dpr), round(y / dpr), round((r - x) / dpr), round((b - y) / dpr))
    return QRect(x, y, r - x, b - y)


class RegionSelector(QWidget):
    """Full-screen dimmed overlay on the screen under the cursor: drag to choose an area, Esc
    cancels. Emits the area in physical screen pixels (what the capture uses)."""

    chosen = Signal(object)  # (left, top, right, bottom) or None

    def __init__(self) -> None:
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool)  # fmt: skip
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self._origin: QPoint | None = None
        self._current: QPoint | None = None
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        self._screen = screen
        self.setGeometry(screen.geometry())
        self.setAccessibleName("Choose an area to capture. Press Escape to cancel.")

    def start(self) -> None:
        self.showFullScreen()
        self.activateWindow()
        self.setFocus()

    def keyPressEvent(self, e) -> None:
        if e.key() == Qt.Key.Key_Escape:
            self._finish(None)

    def mousePressEvent(self, e) -> None:
        self._origin = self._current = e.position().toPoint()
        self.update()

    def mouseMoveEvent(self, e) -> None:
        if self._origin is not None:
            self._current = e.position().toPoint()
            self.update()

    def mouseReleaseEvent(self, e) -> None:
        if self._origin is None:
            return
        r = QRect(self._origin, e.position().toPoint()).normalized()
        if r.width() < 8 or r.height() < 8:
            self._finish(None)
            return
        dpr = self._screen.devicePixelRatio()
        g = self._screen.geometry()
        self._finish((round((g.x() + r.left()) * dpr), round((g.y() + r.top()) * dpr),
                      round((g.x() + r.right() + 1) * dpr), round((g.y() + r.bottom() + 1) * dpr)))  # fmt: skip

    def _finish(self, rect) -> None:
        # No deleteLater(): the owner drops its reference (a queued delete of a widget that
        # Python still references was the suspect of a crash in a later Qt event loop).
        self.hide()
        self.chosen.emit(rect)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(0, 0, 0, 90))
        p.setPen(QColor(255, 255, 255))
        p.drawText(self.rect().adjusted(0, 24, 0, 0), Qt.AlignmentFlag.AlignHCenter,
                   "Drag to choose an area · Esc to cancel")  # fmt: skip
        if self._origin is not None and self._current is not None:
            r = QRect(self._origin, self._current).normalized()
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
            p.fillRect(r, Qt.GlobalColor.transparent)
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
            p.setPen(QPen(QColor(56, 139, 253), 2))
            p.drawRect(r)


class ImageViewer(QDialog):
    """A capture with its OCR text boxes (toggle), Copy text, Save as…, Ask JARVIS."""

    ask = Signal(str)  # image path

    def __init__(self, path: str, ocr: dict[str, Any] | None, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("Screen capture")
        self.resize(980, 720)
        self.path = path
        self.ocr = ocr or {"text": "", "lines": []}
        self._image = QImage(path)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(t.SPACE_4, t.SPACE_4, t.SPACE_4, t.SPACE_4)
        top = QHBoxLayout()
        self.info = Label(f"{self._image.width()}×{self._image.height()} · kept for 1 hour unless "
                          "you save it", "secondary")  # fmt: skip
        top.addWidget(self.info, 1)
        self.boxes = Toggle("Show recognised text")
        self.boxes.toggled.connect(self._render)
        top.addWidget(self.boxes)
        lay.addLayout(top)
        self.view = QLabel()
        self.view.setAlignment(Qt.AlignmentFlag.AlignCenter)
        scroll = QScrollArea()
        scroll.setWidget(self.view)
        scroll.setWidgetResizable(True)
        lay.addWidget(scroll, 1)
        row = QHBoxLayout()
        row.addWidget(Button("Copy text", "secondary", on_click=self.copy_text))
        row.addWidget(Button("Save as…", "secondary", on_click=self.save_as))
        row.addStretch(1)
        row.addWidget(Button("Ask JARVIS about it", "primary", on_click=self._ask))
        lay.addLayout(row)
        self._render()

    def _render(self, *_a) -> None:
        pix = QPixmap.fromImage(self._image)
        if self.boxes.isChecked():
            p = QPainter(pix)
            p.setPen(QPen(QColor(56, 139, 253), 2))
            for ln in self.ocr.get("lines", []):
                x, y, w, h = ln["bbox"]
                p.drawRect(x, y, w, h)
            p.end()
        self.view.setPixmap(pix)

    def copy_text(self) -> None:
        QGuiApplication.clipboard().setText(self.ocr.get("text", ""))

    def save_as(self) -> None:
        dest, _ = QFileDialog.getSaveFileName(
            self, "Save screenshot", "screenshot.png", "PNG (*.png)"
        )
        if dest:
            self._image.save(dest, "PNG")

    def _ask(self) -> None:
        self.ask.emit(self.path)
        self.accept()


class VisionController(QObject):
    def __init__(self, ctx: UiContext, window, floating) -> None:
        super().__init__()
        self.ctx = ctx
        self.window = window
        self.floating = floating
        self.vision = ctx.services.vision
        self.flash = CaptureFlash()
        self.pill = StatusPill("Screen captured", "info")
        self.pill.set_clickable(True)
        self.pill.clicked.connect(self.view_last)
        self.pill.hide()
        window.header.add_action(self.pill)
        self._pill_timer = QTimer(self)
        self._pill_timer.setSingleShot(True)
        self._pill_timer.timeout.connect(self.pill.hide)
        self.last: dict[str, Any] | None = None
        self._target_view = None
        for view in (window.pages["assistant"].view, floating.view):
            view.composer.shot_btn.show()
            view.composer.screenshot_requested.connect(
                lambda target, v=view: self.screenshot_for(v, target)
            )
        ctx.bridge.event.connect(self._on_event)

    # -- indicator ---------------------------------------------------------------------------
    def _on_event(self, ev: Event) -> None:
        if ev.topic != "screen.captured":
            return
        p = ev.payload if isinstance(ev.payload, dict) else {}
        self.last = p
        self.flash.flash(physical_to_logical(p.get("rect", [0, 0, 100, 100])))
        who = "JARVIS captured" if p.get("initiated_by") == "assistant" else "Captured"
        tip = f"{who} {p.get('source', 'the screen')}"
        if p.get("blurred"):
            tip += f"; blurred: {', '.join(p['blurred'])}"
        self.pill.set_status("Screen captured", "info", tip + ". Click to view.")
        self.pill.show()
        self._pill_timer.start(6000)

    def view_last(self) -> None:
        if not self.last:
            return
        cid = self.last["capture_id"]

        async def load() -> tuple[str, dict]:
            path = str(self.vision.path_of(cid))
            r = await self.vision.ocr(self.vision.load(cid))
            return path, r.to_dict()

        def show(res) -> None:
            path, ocr = res
            dlg = ImageViewer(path, ocr, self.window)
            dlg.ask.connect(lambda p: self._attach(self.window.pages["assistant"].view, p))
            dlg.exec()

        self.ctx.bridge.call(load(), show, self._fail)

    # -- composer screenshot -----------------------------------------------------------------------
    def screenshot_for(self, view, target: str) -> None:
        if target == "window":
            names = [w for w in self._window_titles() if "JARVIS" not in w]
            if not names:
                self.ctx.toast("No windows", "There is no other window to capture.")
                return
            title, ok = QInputDialog.getItem(
                self.window, "Capture a window", "Window:", names, 0, False
            )
            if not ok:
                return
            self._hide_then(lambda: self._capture(view, "window", window_title=title))
        elif target == "region":
            self._hide_then(lambda: self._select_region(view))
        else:
            self._hide_then(lambda: self._capture(view, "screen"))

    @staticmethod
    def _window_titles() -> list[str]:
        from jarvis.vision.capture import list_windows

        return [w.title for w in list_windows() if not w.minimized]

    def _hide_then(self, fn) -> None:
        self._shown = [w for w in (self.window, self.floating) if w.isVisible()]
        for w in self._shown:
            w.hide()
        QTimer.singleShot(HIDE_MS, fn)

    def _restore(self) -> None:
        for w in getattr(self, "_shown", []):
            w.show()
        self._shown = []

    def _select_region(self, view) -> None:
        sel = RegionSelector()
        self._selector = sel

        def chosen(rect) -> None:
            self._selector = None
            if rect is None:
                self._restore()
                return
            QTimer.singleShot(120, lambda: self._capture(view, "region", region=rect))

        sel.chosen.connect(chosen)
        sel.start()

    def _capture(self, view, target: str, **kw) -> None:
        def done(res) -> None:
            self._restore()
            cid, _shot = res
            self._attach(view, str(self.vision.path_of(cid)))

        def failed(err) -> None:
            self._restore()
            self._fail(err)

        self.ctx.bridge.call(self.vision.capture(target, initiated_by="user", **kw), done, failed)

    def _attach(self, view, path: str) -> None:
        from pathlib import Path

        view.composer.add_attachment(Path(path))
        view.focus_input()
        if not view.composer.input.toPlainText():
            view.composer.input.setPlaceholderText("Ask about the screenshot…")

    def _fail(self, err) -> None:
        self.ctx.toast("Screen capture", f"{err.message} {err.hint or ''}".strip(), "warning")

    def teardown(self) -> None:
        """Stop timers and delete the parentless flash on the GUI thread."""
        self._pill_timer.stop()
        self.flash._timer.stop()
        self.ctx.bridge.event.disconnect(self._on_event)
        self.flash.close()
        self.flash.deleteLater()

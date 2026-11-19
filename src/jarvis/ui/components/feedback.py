"""Feedback components: status pill, progress row, empty state, banner, toasts, spinner,
confirmation dialog."""

from __future__ import annotations

from collections.abc import Callable
from typing import Literal

from PySide6.QtCore import QEvent, QObject, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from jarvis.ui import icons
from jarvis.ui.components.basic import Button, IconButton, Label, _repolish
from jarvis.ui.theme import tokens as t
from jarvis.ui.theme.manager import ThemeManager

Tone = Literal["neutral", "success", "warning", "danger", "info", "live"]
_TONE_ICON = {"info": "info", "warning": "warning", "danger": "error", "success": "success"}


def _tone_color(tone: str) -> str:
    p = ThemeManager.current_palette()
    return {
        "success": p.success,
        "warning": p.warning,
        "danger": p.danger,
        "info": p.info,
        "live": p.listening,
    }.get(tone, p.text_secondary)


class StatusPill(QLabel):
    clicked = Signal()

    def __init__(self, text: str = "", tone: Tone = "neutral", parent: QWidget | None = None):
        super().__init__(text, parent)
        self.setObjectName("StatusPill")
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.set_status(text, tone)

    def set_status(self, text: str, tone: Tone = "neutral", tooltip: str = "") -> None:
        self.setText(text)
        self.setProperty("tone", tone)
        self.setToolTip(tooltip)
        self.setAccessibleName(f"{text}. {tooltip}".strip())
        _repolish(self)

    def set_clickable(self, clickable: bool = True) -> None:
        self._clickable = clickable
        self.setCursor(
            Qt.CursorShape.PointingHandCursor if clickable else Qt.CursorShape.ArrowCursor
        )

    def mouseReleaseEvent(self, e) -> None:
        if getattr(self, "_clickable", False) and e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mouseReleaseEvent(e)


class Spinner(QWidget):
    """Small indeterminate spinner (used inside buttons and rows only, docs/13 §6)."""

    def __init__(self, size: int = 16, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(size, size)
        self._angle = 0
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._tick)

    def start(self) -> None:
        self._timer.start()
        self.show()

    def stop(self) -> None:
        self._timer.stop()
        self.hide()

    def _tick(self) -> None:
        self._angle = (self._angle + 8) % 360
        self.update()

    def paintEvent(self, _e: QPaintEvent) -> None:
        p = ThemeManager.current_palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(QColor(p.accent), 2)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        r = QRectF(2, 2, self.width() - 4, self.height() - 4)
        painter.drawArc(r, -self._angle * 16, 270 * 16)
        painter.end()


class ProgressRow(QWidget):
    """Title, determinate/indeterminate bar, message and optional cancel action."""

    cancel_requested = Signal()

    def __init__(self, title: str, *, cancellable: bool = True, parent: QWidget | None = None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(t.SPACE_1)
        top = QHBoxLayout()
        self.title = Label(title)
        self.title.setWordWrap(False)
        self.percent = Label("", "muted")
        top.addWidget(self.title, 1)
        top.addWidget(self.percent)
        self.cancel_btn: IconButton | None = None
        if cancellable:
            self.cancel_btn = IconButton(
                "close", "Cancel", size=14, on_click=self.cancel_requested.emit
            )
            top.addWidget(self.cancel_btn)
        lay.addLayout(top)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        lay.addWidget(self.bar)
        self.message = Label("", "muted")
        lay.addWidget(self.message)
        self.set_progress(None)

    def set_progress(self, fraction: float | None, message: str | None = None) -> None:
        if fraction is None:
            self.bar.setRange(0, 0)  # indeterminate
            self.percent.setText("")
        else:
            self.bar.setRange(0, 1000)
            self.bar.setValue(int(fraction * 1000))
            self.percent.setText(f"{fraction:.0%}")
        self.message.setText(message or "")
        self.message.setVisible(bool(message))


class EmptyState(QWidget):
    def __init__(
        self,
        icon_name: str,
        title: str,
        body: str,
        *,
        action_text: str | None = None,
        on_action: Callable[[], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(t.SPACE_6, t.SPACE_10, t.SPACE_6, t.SPACE_10)
        lay.setSpacing(t.SPACE_3)
        lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._icon = QLabel()
        self._icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._icon_name = icon_name
        lay.addWidget(self._icon)
        self.title = Label(title, "heading")
        self.title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.title)
        self.body = Label(body, "secondary")
        self.body.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.body.setMinimumWidth(320)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(self.body, 4)
        row.addStretch(1)
        lay.addLayout(row)
        self.action: Button | None = None
        if action_text and on_action:
            self.action = Button(action_text, "primary", on_click=on_action)
            lay.addWidget(self.action, 0, Qt.AlignmentFlag.AlignHCenter)
        mgr = ThemeManager.instance()
        if mgr is not None:
            mgr.changed.connect(self._paint_icon)
        self._paint_icon()

    def _paint_icon(self, _palette: object = None) -> None:
        self._icon.setPixmap(
            icons.pixmap(self._icon_name, ThemeManager.current_palette().text_muted, 40)
        )


class Banner(QFrame):
    """Inline message with tone, optional action and dismiss button."""

    dismissed = Signal()

    def __init__(
        self,
        text: str,
        tone: Literal["info", "warning", "danger", "success"] = "info",
        *,
        action_text: str | None = None,
        on_action: Callable[[], None] | None = None,
        dismissible: bool = True,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("Banner")
        self.setProperty("tone", tone)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(t.SPACE_3, t.SPACE_2, t.SPACE_2, t.SPACE_2)
        lay.setSpacing(t.SPACE_2)
        self._tone = tone
        self._icon = QLabel()
        lay.addWidget(self._icon, 0, Qt.AlignmentFlag.AlignTop)
        self.text = Label(text)
        lay.addWidget(self.text, 1)
        if action_text and on_action:
            lay.addWidget(Button(action_text, "ghost", on_click=on_action))
        if dismissible:
            lay.addWidget(IconButton("close", "Dismiss", size=14, on_click=self._dismiss))
        mgr = ThemeManager.instance()
        if mgr is not None:
            mgr.changed.connect(self._paint_icon)
        self._paint_icon()

    def _paint_icon(self, _palette: object = None) -> None:
        self._icon.setPixmap(icons.pixmap(_TONE_ICON[self._tone], _tone_color(self._tone), 18))

    def _dismiss(self) -> None:
        self.hide()
        self.dismissed.emit()


class _Toast(QFrame):
    closed = Signal(object)

    def __init__(self, title: str, body: str, tone: str, timeout_ms: int, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("Toast")
        self.setProperty("tone", tone)
        self.setFixedWidth(340)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(t.SPACE_3, t.SPACE_3, t.SPACE_2, t.SPACE_3)
        lay.setSpacing(t.SPACE_2)
        ic = QLabel()
        ic.setPixmap(icons.pixmap(_TONE_ICON.get(tone, "info"), _tone_color(tone), 18))
        lay.addWidget(ic, 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(2)
        head = Label(title, "heading")
        head.setWordWrap(True)
        col.addWidget(head)
        if body:
            col.addWidget(Label(body, "secondary"))
        lay.addLayout(col, 1)
        lay.addWidget(
            IconButton("close", "Dismiss notification", size=14, on_click=self.close_toast),
            0,
            Qt.AlignmentFlag.AlignTop,
        )
        self.setAccessibleName(f"{title}. {body}")
        self.is_closed = False
        if timeout_ms > 0:
            QTimer.singleShot(timeout_ms, self.close_toast)

    def close_toast(self) -> None:
        if not self.is_closed:
            self.is_closed = True
            self.hide()
            self.closed.emit(self)
            self.deleteLater()


class ToastHost(QObject):
    """Stacks toasts in the bottom-right corner of ``host``. Errors persist until dismissed."""

    def __init__(self, host: QWidget) -> None:
        super().__init__(host)
        self._host = host
        self._toasts: list[_Toast] = []
        host.installEventFilter(self)

    def show_toast(
        self, title: str, body: str = "", tone: str = "info", timeout_ms: int | None = None
    ) -> QWidget:
        if timeout_ms is None:
            timeout_ms = 0 if tone == "danger" else 5000
        toast = _Toast(title, body, tone, timeout_ms, self._host)
        toast.closed.connect(self._remove)
        self._toasts.append(toast)
        toast.show()
        toast.raise_()
        self._layout()
        return toast

    @property
    def visible_count(self) -> int:
        return len(self._toasts)

    def _remove(self, toast: _Toast) -> None:
        if toast in self._toasts:
            self._toasts.remove(toast)
        self._layout()

    def _layout(self) -> None:
        y = self._host.height() - t.SPACE_4
        for toast in reversed(self._toasts):
            toast.adjustSize()
            y -= toast.height()
            toast.move(self._host.width() - toast.width() - t.SPACE_4, y)
            y -= t.SPACE_2

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if obj is self._host and event.type() == QEvent.Type.Resize:
            self._layout()
        return False


class ConfirmDialog(QDialog):
    """Modal confirmation. For destructive actions the safe button has default focus and
    ``Enter`` never maps to the destructive choice (docs/12 §4)."""

    def __init__(
        self,
        title: str,
        body: str,
        *,
        confirm_text: str = "Confirm",
        cancel_text: str = "Cancel",
        destructive: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setMinimumWidth(420)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(t.SPACE_6, t.SPACE_6, t.SPACE_6, t.SPACE_5)
        lay.setSpacing(t.SPACE_3)
        lay.addWidget(Label(title, "heading"))
        lay.addWidget(Label(body, "secondary"))
        row = QHBoxLayout()
        row.addStretch(1)
        self.cancel_btn = Button(cancel_text, "secondary", on_click=self.reject)
        self.confirm_btn = Button(
            confirm_text, "danger" if destructive else "primary", on_click=self.accept
        )
        row.addWidget(self.cancel_btn)
        row.addWidget(self.confirm_btn)
        lay.addSpacing(t.SPACE_2)
        lay.addLayout(row)
        if destructive:
            self.confirm_btn.setAutoDefault(False)
            self.confirm_btn.setDefault(False)
            self.cancel_btn.setDefault(True)
            self.cancel_btn.setFocus()
        else:
            self.confirm_btn.setDefault(True)

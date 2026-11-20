"""Basic controls: buttons, labels, inputs, toggle, select, card, divider, key hint."""

from __future__ import annotations

from collections.abc import Callable
from typing import Literal

from PySide6.QtCore import Property, QEasingCurve, QPropertyAnimation, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QKeyEvent, QPainter, QPaintEvent
from PySide6.QtWidgets import (
    QAbstractButton,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from jarvis.ui import icons
from jarvis.ui.theme import tokens as t
from jarvis.ui.theme.manager import ThemeManager

ButtonVariant = Literal["primary", "secondary", "ghost", "danger", "nav"]
LabelRole = Literal[
    "body",
    "display",
    "title",
    "heading",
    "secondary",
    "muted",
    "caption",
    "mono",
    "metric",
    "error",
]


def _repolish(w: QWidget) -> None:
    w.style().unpolish(w)
    w.style().polish(w)
    w.update()


class Label(QLabel):
    """Text the user can select and copy.

    Selection is switched on at the first press or right-click, not in the constructor: a
    selectable QLabel builds its own text-editing control, ~7 ms each, and start-up creates
    ~250 labels (1.8 s of a 3.9 s UI build, Phase 18 profile). The press that switches it on
    is passed on, so click-drag selection and the Copy menu work as before."""

    def __init__(self, text: str = "", role: LabelRole = "body", parent: QWidget | None = None):
        super().__init__(text, parent)
        self._lazy_select = True
        if role != "body":
            self.setProperty("role", role)
        if role in ("body", "secondary", "muted"):
            self.setWordWrap(True)

    def setTextInteractionFlags(self, flags: Qt.TextInteractionFlag) -> None:
        self._lazy_select = False  # set explicitly: the caller decides
        super().setTextInteractionFlags(flags)

    def _make_selectable(self) -> None:
        if self._lazy_select:
            self.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

    def mousePressEvent(self, e) -> None:
        self._make_selectable()
        super().mousePressEvent(e)

    def contextMenuEvent(self, e) -> None:
        self._make_selectable()
        super().contextMenuEvent(e)

    def set_role(self, role: LabelRole) -> None:
        self.setProperty("role", role)
        _repolish(self)


class _IconMixin:
    """Re-render a button's icon whenever the theme changes."""

    _icon_name: str | None
    _icon_size: int
    _icon_tone: Literal["primary", "secondary", "accent_fg", "danger"]

    def _init_icon(self: QAbstractButton, name: str | None, size: int, tone: str) -> None:  # type: ignore[misc]
        self._icon_name, self._icon_size, self._icon_tone = name, size, tone
        mgr = ThemeManager.instance()
        if mgr is not None:
            mgr.changed.connect(self._refresh_icon)
        self._refresh_icon()

    def _refresh_icon(self: QAbstractButton, _palette: object = None) -> None:  # type: ignore[misc]
        if not self._icon_name:
            return
        p = ThemeManager.current_palette()
        color = {
            "primary": p.text_primary,
            "secondary": p.text_secondary,
            "accent_fg": p.accent_fg,
            "danger": p.danger,
        }[self._icon_tone]
        if not self.isEnabled():
            color = p.text_disabled
        self.setIcon(icons.icon(self._icon_name, color, self._icon_size))
        self.setIconSize(QSize(self._icon_size, self._icon_size))

    def set_icon_name(self, name: str) -> None:
        self._icon_name = name
        self._refresh_icon()


class Button(_IconMixin, QPushButton):
    def __init__(
        self,
        text: str,
        variant: ButtonVariant = "secondary",
        *,
        icon_name: str | None = None,
        on_click: Callable[[], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(text, parent)
        self.setProperty("variant", variant)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        tone = (
            "accent_fg"
            if variant == "primary"
            else "danger"
            if variant == "danger"
            else "secondary"
        )
        self._init_icon(icon_name, 16, tone)
        if on_click is not None:
            self.clicked.connect(on_click)
        self._busy_text: str | None = None

    def changeEvent(self, e) -> None:
        super().changeEvent(e)
        if e.type() == e.Type.EnabledChange:
            self._refresh_icon()

    def set_busy(self, busy: bool, text: str = "Working…") -> None:
        """Loading state: disables the button and shows ``text`` until cleared."""
        if busy and self._busy_text is None:
            self._busy_text = self.text()
            self.setText(text)
            self.setEnabled(False)
        elif not busy and self._busy_text is not None:
            self.setText(self._busy_text)
            self._busy_text = None
            self.setEnabled(True)


class IconButton(_IconMixin, QPushButton):
    """Icon-only button. ``tooltip`` is mandatory (accessibility, docs/13 §5)."""

    def __init__(
        self,
        icon_name: str,
        tooltip: str,
        *,
        size: int = 18,
        checkable: bool = False,
        on_click: Callable[[], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        if not tooltip:
            raise ValueError("IconButton requires a tooltip")
        self.setProperty("variant", "icon")
        self.setToolTip(tooltip)
        self.setAccessibleName(tooltip)
        self.setCheckable(checkable)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(size + 14, size + 14)
        self._init_icon(icon_name, size, "secondary")
        if on_click is not None:
            self.clicked.connect(on_click)

    def changeEvent(self, e) -> None:
        super().changeEvent(e)
        if e.type() == e.Type.EnabledChange:
            self._refresh_icon()


class TextField(QWidget):
    """Single-line input with optional label, help text and inline error message."""

    textChanged = Signal(str)
    submitted = Signal(str)

    def __init__(
        self,
        label: str = "",
        *,
        placeholder: str = "",
        help_text: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(t.SPACE_1 + 2)
        self.label = Label(label, "caption") if label else None
        if self.label:
            lay.addWidget(self.label)
        self.input = QLineEdit()
        self.input.setPlaceholderText(placeholder)
        if label:
            self.input.setAccessibleName(label)
        lay.addWidget(self.input)
        self.help = Label(help_text, "muted")
        self.help.setVisible(bool(help_text))
        self._help_text = help_text
        lay.addWidget(self.help)
        self.input.textChanged.connect(self.textChanged)
        self.input.returnPressed.connect(lambda: self.submitted.emit(self.input.text()))

    def text(self) -> str:
        return self.input.text()

    def set_text(self, value: str) -> None:
        self.input.setText(value)

    def set_error(self, message: str | None) -> None:
        self.input.setProperty("error", "true" if message else "false")
        _repolish(self.input)
        if message:
            self.help.setText(message)
            self.help.set_role("error")
            self.help.setVisible(True)
        else:
            self.help.setText(self._help_text)
            self.help.set_role("muted")
            self.help.setVisible(bool(self._help_text))


class TextArea(QPlainTextEdit):
    """Multiline input. ``Enter`` submits, ``Shift+Enter`` inserts a newline (FR-CHT-002)."""

    submitted = Signal(str)

    def __init__(self, placeholder: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setPlaceholderText(placeholder)
        self.setTabChangesFocus(True)

    def keyPressEvent(self, e: QKeyEvent) -> None:
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            mods = e.modifiers()
            if mods & Qt.KeyboardModifier.ControlModifier:
                e.ignore()  # Ctrl+Enter belongs to the window (e.g. expand floating assistant)
                return
            if not mods & Qt.KeyboardModifier.ShiftModifier:
                self.submitted.emit(self.toPlainText())
                return
        if e.key() == Qt.Key.Key_Escape:
            e.ignore()  # let the window handle Esc
            return
        super().keyPressEvent(e)


class Toggle(QAbstractButton):
    """Animated on/off switch, keyboard accessible (Space toggles)."""

    def __init__(self, label: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(label or "toggle")
        self._pos = 0.0
        self._anim = QPropertyAnimation(self, b"knob", self)
        self._anim.setDuration(t.MOTION_FAST_MS)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.toggled.connect(self._animate)
        self.setFixedSize(40, 22)
        mgr = ThemeManager.instance()
        if mgr is not None:
            mgr.changed.connect(self._on_theme)

    def _on_theme(self, _palette: object = None) -> None:
        self.update()

    def _get_knob(self) -> float:
        return self._pos

    def _set_knob(self, v: float) -> None:
        self._pos = v
        self.update()

    knob = Property(float, _get_knob, _set_knob)

    def setChecked(self, checked: bool) -> None:
        super().setChecked(checked)
        self._anim.stop()
        self._pos = 1.0 if checked else 0.0
        self.update()

    def _animate(self, checked: bool) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._pos)
        self._anim.setEndValue(1.0 if checked else 0.0)
        self._anim.start()

    def paintEvent(self, _e: QPaintEvent) -> None:
        p = ThemeManager.current_palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(1, 1, self.width() - 2, self.height() - 2)
        on = QColor(p.accent)
        off = QColor(p.border_strong)
        track = QColor(
            int(off.red() + (on.red() - off.red()) * self._pos),
            int(off.green() + (on.green() - off.green()) * self._pos),
            int(off.blue() + (on.blue() - off.blue()) * self._pos),
        )
        if not self.isEnabled():
            track = QColor(p.bg_hover)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(track)
        painter.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        d = r.height() - 6
        x = r.left() + 3 + (r.width() - d - 6) * self._pos
        painter.setBrush(QColor(p.accent_fg))
        painter.drawEllipse(QRectF(x, r.top() + 3, d, d))
        if self.hasFocus():
            pen = painter.pen()
            pen.setColor(QColor(p.focus_ring))
            pen.setWidthF(1.5)
            pen.setStyle(Qt.PenStyle.SolidLine)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        painter.end()


def toggle_row(toggle: Toggle, text: str | None = None) -> QWidget:
    """A switch with its label visible beside it (the label text toggles it too).

    ``Toggle(label)`` only sets the accessible name; on its own the switch shows no text
    (Phase 17 UI review: the Tasks, Agents and memory-card switches had no visible label)."""
    row = QWidget()
    lay = QHBoxLayout(row)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(10)
    lay.addWidget(toggle)
    label = Label(text or toggle.accessibleName())
    label.setCursor(Qt.CursorShape.PointingHandCursor)
    label.mousePressEvent = lambda _e: toggle.isEnabled() and toggle.toggle()  # type: ignore[method-assign]
    lay.addWidget(label, 1)
    row.label = label  # type: ignore[attr-defined]
    return row

    def sizeHint(self) -> QSize:
        return QSize(40, 22)


class Select(QComboBox):
    def __init__(self, options: list[tuple[str, str]], parent: QWidget | None = None) -> None:
        """``options`` = list of (value, label)."""
        super().__init__(parent)
        for value, label in options:
            self.addItem(label, value)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def value(self) -> str:
        return self.currentData()

    def set_value(self, value: str) -> None:
        idx = self.findData(value)
        if idx >= 0:
            self.setCurrentIndex(idx)


class Card(QFrame):
    def __init__(
        self, parent: QWidget | None = None, *, padding: int = t.SPACE_4, interactive: bool = False
    ) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        if interactive:
            self.setProperty("interactive", "true")
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(padding, padding, padding, padding)
        self.body.setSpacing(t.SPACE_3)


class Divider(QFrame):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Divider")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)


class KeyHint(QWidget):
    """Renders a shortcut like ``Ctrl+Alt+J`` as key caps."""

    def __init__(self, combo: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(3)
        self._lay = lay
        self.set_combo(combo)

    def set_combo(self, combo: str) -> None:
        while self._lay.count():
            item = self._lay.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        for i, alternative in enumerate(a.strip() for a in combo.split(" / ")):
            if i:
                self._lay.addWidget(Label("/", "muted"))
            keys = [alternative] if alternative == "+" else [p for p in alternative.split("+") if p]
            for part in keys:
                cap = QLabel(part)
                cap.setObjectName("KeyCap")
                self._lay.addWidget(cap)
        self._lay.addStretch(0)

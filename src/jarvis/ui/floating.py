"""Floating assistant window (FR-UI-006, docs/13 §4.3): compact, frameless, keyboard-first.
Shown/hidden by the global hotkey; ``Esc`` hides; ``Ctrl+Enter`` opens the main window."""

from __future__ import annotations

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QCursor, QGuiApplication, QKeyEvent, QMouseEvent
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from jarvis.contracts.events import Event
from jarvis.core.capabilities import Capability
from jarvis.ui import icons
from jarvis.ui.components.basic import IconButton, Label
from jarvis.ui.components.chat_view import ConversationView
from jarvis.ui.components.feedback import StatusPill
from jarvis.ui.context import UiContext
from jarvis.ui.theme import tokens as t
from jarvis.ui.theme.manager import ThemeManager


class _DragHeader(QWidget):
    def __init__(self, window: QWidget) -> None:
        super().__init__()
        self._window = window
        self._offset: QPoint | None = None

    def mousePressEvent(self, e: QMouseEvent) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self._offset = e.globalPosition().toPoint() - self._window.frameGeometry().topLeft()

    def mouseMoveEvent(self, e: QMouseEvent) -> None:
        if self._offset is not None and e.buttons() & Qt.MouseButton.LeftButton:
            self._window.move(e.globalPosition().toPoint() - self._offset)

    def mouseReleaseEvent(self, _e: QMouseEvent) -> None:
        self._offset = None


class FloatingAssistant(QWidget):
    def __init__(self, ctx: UiContext) -> None:
        super().__init__(None)
        self.ctx = ctx
        self.setWindowTitle("JARVIS — Floating assistant")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self._pinned = ctx.settings.ui.floating_pinned
        self._apply_flags()
        self.resize(*t.FLOATING_DEFAULT_SIZE)
        self.setMinimumSize(*t.FLOATING_MIN_SIZE)
        self._positioned = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(8, 8, 8, 8)
        frame = QFrame()
        frame.setObjectName("FloatingFrame")
        outer.addWidget(frame)
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(t.SPACE_4, t.SPACE_3, t.SPACE_3, t.SPACE_4)
        lay.setSpacing(t.SPACE_3)

        header = _DragHeader(self)
        hl = QHBoxLayout(header)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(t.SPACE_2)
        self._logo = QLabel()
        hl.addWidget(self._logo)
        hl.addWidget(Label("JARVIS", "heading"), 1)
        self.pin_btn = IconButton(
            "pin", "Keep on top", size=15, checkable=True, on_click=self._toggle_pin
        )
        self.pin_btn.setChecked(self._pinned)
        hl.addWidget(self.pin_btn)
        hl.addWidget(
            IconButton("expand", "Open main window (Ctrl+Enter)", size=15, on_click=self.open_main)
        )
        hl.addWidget(IconButton("close", "Hide (Esc)", size=15, on_click=self.hide))
        lay.addWidget(header)

        top = QHBoxLayout()
        self.ai_pill = StatusPill("AI engine: not set up", "neutral")
        top.addWidget(self.ai_pill)
        top.addStretch(1)
        self.new_btn = IconButton("assistant", "New chat", size=15, on_click=self.new_chat)
        top.addWidget(self.new_btn)
        lay.addLayout(top)

        # The same conversation as the main window (kept in sync via conversation_selected).
        self.view = ConversationView(ctx, compact=True)
        self.composer = self.view.composer
        lay.addWidget(self.view, 1)
        self.view.conversation_changed.connect(ctx.signals.conversation_selected.emit)
        ctx.signals.conversation_selected.connect(self._follow)

        ctx.theme.changed.connect(self._paint)
        ctx.bridge.event.connect(self._on_event)
        self._paint()
        llm = ctx.services.capabilities.get("llm")
        if llm is not None:
            self._set_ai(llm)

    def _apply_flags(self) -> None:
        flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool
        if self._pinned:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        visible = self.isVisible()
        self.setWindowFlags(flags)
        if visible:
            self.show()

    def _toggle_pin(self) -> None:
        self._pinned = self.pin_btn.isChecked()
        self._apply_flags()
        self.ctx.update_settings({"ui": {"floating_pinned": self._pinned}})

    def _paint(self, _palette: object = None) -> None:
        self._logo.setPixmap(icons.pixmap("logo", ThemeManager.current_palette().accent, 20))

    def _set_ai(self, cap: Capability) -> None:
        from jarvis.ui.app_window import ai_pill_status

        text, tone = ai_pill_status(cap)
        self.ai_pill.set_status(text, tone, cap.detail)  # type: ignore[arg-type]

    def _on_event(self, ev: Event) -> None:
        if ev.topic == "capability.changed" and ev.payload.get("id") == "llm":
            self._set_ai(Capability.model_validate(ev.payload))

    def _follow(self, cid: str | None) -> None:
        if cid != self.view.conversation_id:
            self.view.set_conversation(cid)

    def new_chat(self) -> None:
        self.view.set_conversation(None)
        self.ctx.signals.conversation_selected.emit(None)
        self.view.focus_input()

    def _place(self) -> None:
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        area = screen.availableGeometry()
        self.move(area.right() - self.width() - t.SPACE_6, area.top() + t.SPACE_6)

    def toggle(self) -> None:
        if self.isVisible() and self.isActiveWindow():
            self.hide()
        else:
            self.present()

    def present(self) -> None:
        screen = QGuiApplication.screenAt(QCursor.pos())
        if not self._positioned or (screen is not None and screen != self.screen()):
            self._place()
            self._positioned = True
        self.show()
        self.raise_()
        self.activateWindow()
        self.view.focus_input()

    def keyPressEvent(self, e: QKeyEvent) -> None:
        """Esc hides; Ctrl+Enter opens the main window. Handled here (not QShortcut) so it
        works whichever child has focus."""
        if e.key() == Qt.Key.Key_Escape:
            self.hide()
            return
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and (
            e.modifiers() & Qt.KeyboardModifier.ControlModifier
        ):
            self.open_main()
            return
        super().keyPressEvent(e)

    def open_main(self) -> None:
        """Ctrl+Enter: continue the same conversation in the main window."""
        self.hide()
        self.ctx.signals.navigate.emit("assistant")
        self.ctx.signals.show_main.emit()

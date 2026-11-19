"""Message composer shared by the Assistant page and the floating window (FR-CHT-002/006).

- ``Enter`` sends, ``Shift+Enter`` new line, ``↑`` in an empty box recalls the last message.
- Send turns into **Stop** while an answer streams (``Ctrl+.`` also stops).
- Attach files (text, code, PDF, images) and screenshots — shown as removable chips.
- Model profile selector for the conversation (Fast / Balanced / Quality when assigned).
- When chat is unavailable the input is replaced by the real reason (no fake controls).
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QKeyEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import QFileDialog, QFrame, QHBoxLayout, QMenu, QVBoxLayout, QWidget

from jarvis.ui.components.basic import Button, IconButton, Label, Select, TextArea, _repolish
from jarvis.ui.theme import tokens as t

ATTACH_FILTER = (
    "Documents, code and images (*.txt *.md *.pdf *.csv *.json *.yaml *.yml *.toml *.log *.xml "
    "*.html *.py *.js *.ts *.java *.c *.cpp *.cs *.go *.rs *.sql *.ps1 *.sh *.ipynb *.png *.jpg "
    "*.jpeg *.bmp *.gif *.webp);;Images (*.png *.jpg *.jpeg *.bmp *.gif *.webp);;All files (*)"
)


class _Input(TextArea):
    recall = Signal()

    def keyPressEvent(self, e: QKeyEvent) -> None:
        if e.key() == Qt.Key.Key_Up and not self.toPlainText():
            self.recall.emit()
            return
        super().keyPressEvent(e)


class Composer(QFrame):
    submitted = Signal(str, list)  # text, list[Path]
    stop_requested = Signal()
    typing = Signal()  # debounced: user is composing (used to pre-warm the model)
    profile_changed = Signal(str)
    mic_clicked = Signal()
    screenshot_requested = Signal(str)  # "screen" | "region" | "window"

    def __init__(self, parent: QWidget | None = None, *, compact: bool = False) -> None:
        super().__init__(parent)
        self.setObjectName("Composer")
        self._attachments: list[Path] = []
        self._streaming = False
        self.last_sent = ""
        lay = QVBoxLayout(self)
        lay.setContentsMargins(t.SPACE_3, t.SPACE_2, t.SPACE_2, t.SPACE_2)
        lay.setSpacing(t.SPACE_1)

        self.chips = QHBoxLayout()
        self.chips.setSpacing(t.SPACE_1)
        self.chips_box = QWidget()
        self.chips_box.setLayout(self.chips)
        self.chips_box.hide()
        lay.addWidget(self.chips_box)

        row = QHBoxLayout()
        row.setSpacing(t.SPACE_2)
        self.input = _Input("Message JARVIS…")
        self.input.setAccessibleName("Message")
        self.input.setFrameShape(QFrame.Shape.NoFrame)
        self.input.setStyleSheet("background: transparent; border: none; padding: 4px 0px;")
        self.input.setFixedHeight(48 if compact else 56)
        self.input.submitted.connect(self._submit)
        self.input.recall.connect(self._recall)
        self.input.textChanged.connect(self._on_text_changed)
        row.addWidget(self.input, 1)
        # Shown instead of the input while chat is unavailable (readable, not a faint placeholder).
        self.status = Label("", "secondary")
        self.status.setVisible(False)
        row.addWidget(self.status, 1)
        self.mic_btn = IconButton(
            "mic",
            "Talk to JARVIS (or hold Ctrl+Alt+Space)",
            size=18,
            on_click=self.mic_clicked.emit,
        )
        self.mic_btn.setAccessibleName("Talk")
        self.mic_btn.hide()  # shown once speech recognition is installed
        row.addWidget(self.mic_btn, 0, Qt.AlignmentFlag.AlignBottom)
        self.send_btn = IconButton("send", "Send (Enter)", size=18, on_click=self._submit_click)
        self.stop_btn = IconButton(
            "stop", "Stop answering (Ctrl+.)", size=18, on_click=self.stop_requested.emit
        )
        self.stop_btn.hide()
        row.addWidget(self.send_btn, 0, Qt.AlignmentFlag.AlignBottom)
        row.addWidget(self.stop_btn, 0, Qt.AlignmentFlag.AlignBottom)
        lay.addLayout(row)

        tools = QHBoxLayout()
        tools.setSpacing(t.SPACE_2)
        self.attach_btn = Button("Attach", "ghost", icon_name="folder", on_click=self._pick_files)
        self.attach_btn.setToolTip("Attach text, code or PDF files (read only, max 5)")
        tools.addWidget(self.attach_btn)
        self.shot_btn = Button("Screenshot", "ghost", icon_name="expand")
        self.shot_btn.setToolTip("Attach a screenshot (JARVIS hides while capturing)")
        menu = QMenu(self.shot_btn)
        menu.addAction("Whole screen", lambda: self.screenshot_requested.emit("screen"))
        menu.addAction("Choose an area…", lambda: self.screenshot_requested.emit("region"))
        menu.addAction("A window…", lambda: self.screenshot_requested.emit("window"))
        self.shot_btn.setMenu(menu)
        self.shot_btn.hide()  # shown once screen capture is available
        tools.addWidget(self.shot_btn)
        self.profile = Select([("balanced", "Balanced")])
        self.profile.setAccessibleName("Model profile")
        self.profile.setToolTip("Which model answers in this conversation")
        self.profile.activated.connect(lambda _i: self.profile_changed.emit(self.profile.value()))
        tools.addWidget(self.profile)
        self.model_label = Label("", "muted")
        self.model_label.setWordWrap(False)
        self.model_label.setVisible(not compact)  # the floating window is too narrow for it
        tools.addWidget(self.model_label)
        tools.addStretch(1)
        self.tools_box = QWidget()
        self.tools_box.setLayout(tools)
        lay.addWidget(self.tools_box)

        self._typing_timer = QTimer(self)
        self._typing_timer.setSingleShot(True)
        self._typing_timer.setInterval(400)
        self._typing_timer.timeout.connect(self.typing.emit)
        QShortcut(QKeySequence("Ctrl+."), self, activated=self._stop_shortcut)

    # -- state ---------------------------------------------------------------------------
    def set_available(self, available: bool, reason: str = "") -> None:
        self.input.setEnabled(available)
        self.input.setVisible(available)
        self.send_btn.setEnabled(available)
        self.tools_box.setVisible(available)
        self.setProperty("disabled", "false" if available else "true")
        _repolish(self)
        self.setToolTip("" if available else reason)
        self.status.setText("" if available else reason)
        self.status.setVisible(not available)

    def set_mic(self, available: bool, active: bool = False, tip: str = "") -> None:
        self.mic_btn.setVisible(available)
        self.mic_btn.setProperty("active", "true" if active else "false")
        _repolish(self.mic_btn)
        if tip:
            self.mic_btn.setToolTip(tip)

    def set_streaming(self, streaming: bool) -> None:
        self._streaming = streaming
        self.send_btn.setVisible(not streaming)
        self.stop_btn.setVisible(streaming)
        self.attach_btn.setEnabled(not streaming)

    @property
    def streaming(self) -> bool:
        return self._streaming

    def set_profiles(self, available: dict[str, str], current: str) -> None:
        """``available`` = profile -> model tag for chat-capable profiles that are assigned."""
        self.profile.blockSignals(True)
        self.profile.clear()
        for p in ("fast", "balanced", "quality"):
            if available.get(p):
                self.profile.addItem(p.capitalize(), p)
        self.profile.set_value(current)
        self.profile.blockSignals(False)
        self.profile.setVisible(self.profile.count() > 1)
        self.model_label.setText(available.get(current, ""))

    # -- actions -------------------------------------------------------------------------
    def _on_text_changed(self) -> None:
        if self.input.toPlainText():
            self._typing_timer.start()

    def _recall(self) -> None:
        if self.last_sent:
            self.input.setPlainText(self.last_sent)
            cursor = self.input.textCursor()
            cursor.movePosition(cursor.MoveOperation.End)
            self.input.setTextCursor(cursor)

    def _stop_shortcut(self) -> None:
        if self._streaming:
            self.stop_requested.emit()

    def _pick_files(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(self, "Attach files", "", ATTACH_FILTER)
        for f in files:
            self.add_attachment(Path(f))

    def add_attachment(self, path: Path) -> None:
        if path in self._attachments or len(self._attachments) >= 5:
            return
        self._attachments.append(path)
        chip = Button(path.name, "secondary", icon_name="close")
        chip.setToolTip(f"{path}\nClick to remove")
        chip.clicked.connect(lambda _=False, p=path, c=chip: self._remove_attachment(p, c))
        self.chips.addWidget(chip)
        self.chips_box.show()

    def _remove_attachment(self, path: Path, chip: QWidget) -> None:
        if path in self._attachments:
            self._attachments.remove(path)
        chip.deleteLater()
        self.chips_box.setVisible(bool(self._attachments))

    def _clear_attachments(self) -> None:
        self._attachments.clear()
        while self.chips.count():
            item = self.chips.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self.chips_box.hide()

    def _submit_click(self) -> None:
        self._submit(self.input.toPlainText())

    def _submit(self, text: str) -> None:
        text = text.strip()
        if self._streaming or not self.input.isEnabled() or not (text or self._attachments):
            return
        self.last_sent = text
        files = list(self._attachments)
        self.submitted.emit(text, files)
        self.input.clear()
        self._clear_attachments()

    def focus_input(self) -> None:
        self.input.setFocus(Qt.FocusReason.ShortcutFocusReason)

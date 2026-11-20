"""Memory widgets (prompt 08 §9): the add/edit dialog and the card shown under a JARVIS answer
when something was remembered ("remember …") or suggested by JARVIS (Accept / Edit / Reject).
"""

from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import QDialog, QFrame, QHBoxLayout, QPlainTextEdit, QVBoxLayout, QWidget

from jarvis.contracts.memory import KIND_LABEL, MAX_CONTENT, MAX_TITLE, MemoryKind
from jarvis.ui.components.basic import Button, Label, Select, TextField, Toggle, toggle_row
from jarvis.ui.components.feedback import StatusPill
from jarvis.ui.theme import tokens as t

KIND_OPTIONS = [(k.value, KIND_LABEL[k]) for k in MemoryKind]
KIND_HELP = {
    "preference": 'How you like things ("I prefer pandas over polars").',
    "instruction": 'How JARVIS should behave ("Always answer briefly"). Used in every chat.',
    "fact": 'Something true about you or your world ("My laptop is a Lenovo 83UR").',
    "note": "Anything else worth keeping.",
    "project": "Something about one of your projects.",
}


class MemoryDialog(QDialog):
    """Add or edit one memory. ``values()`` returns the fields after ``exec()`` succeeds."""

    def __init__(
        self,
        title: str = "Add a memory",
        *,
        initial: dict[str, Any] | None = None,
        show_pin: bool = True,
        confirm_text: str = "Save",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        initial = initial or {}
        self.setWindowTitle(title)
        self.setModal(True)
        self.setMinimumWidth(480)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(t.SPACE_6, t.SPACE_6, t.SPACE_6, t.SPACE_5)
        lay.setSpacing(t.SPACE_3)
        lay.addWidget(Label(title, "heading"))
        lay.addWidget(Label("Kind", "caption"))
        self.kind = Select(KIND_OPTIONS)
        self.kind.set_value(str(initial.get("kind", "fact")))
        lay.addWidget(self.kind)
        self.kind_help = Label("", "muted")
        self.kind_help.setWordWrap(True)
        lay.addWidget(self.kind_help)
        self.kind.currentIndexChanged.connect(self._kind_changed)
        self._kind_changed()
        self.title_field = TextField("Title", placeholder="A few words")
        self.title_field.input.setMaxLength(MAX_TITLE)
        self.title_field.set_text(str(initial.get("title", "")))
        lay.addWidget(self.title_field)
        lay.addWidget(Label("What to remember", "caption"))
        self.content = QPlainTextEdit()
        self.content.setAccessibleName("What to remember")
        self.content.setPlainText(str(initial.get("content", "")))
        self.content.setMinimumHeight(110)
        lay.addWidget(self.content)
        self.error = Label("", "error")
        self.error.hide()
        lay.addWidget(self.error)
        self.pin = Toggle("Always use in chats (pinned)")
        self.pin.setChecked(bool(initial.get("pinned", False)))
        pin_row = toggle_row(self.pin)
        pin_row.setVisible(show_pin)
        lay.addWidget(pin_row)
        lay.addWidget(
            Label("Stored only on this laptop. You can change or delete it any time.", "muted")
        )
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(Button("Cancel", "secondary", on_click=self.reject))
        self.ok = Button(confirm_text, "primary", on_click=self._accept)
        row.addWidget(self.ok)
        lay.addLayout(row)

    def _kind_changed(self, *_a: object) -> None:
        self.kind_help.setText(KIND_HELP.get(self.kind.value(), ""))

    def _accept(self) -> None:
        title = self.title_field.text().strip()
        content = self.content.toPlainText().strip()
        if not content:
            return self._fail("Write what JARVIS should remember.")
        if len(content.encode("utf-8")) > MAX_CONTENT:
            return self._fail(f"That is longer than {MAX_CONTENT // 1024} KB; shorten it.")
        if not title:
            title = " ".join(content.split()[:8])[:MAX_TITLE]
            self.title_field.set_text(title)
        self.accept()

    def _fail(self, message: str) -> None:
        self.error.setText(message)
        self.error.show()

    def values(self) -> dict[str, Any]:
        return {
            "kind": self.kind.value(),
            "title": self.title_field.text().strip(),
            "content": self.content.toPlainText().strip(),
            "pinned": self.pin.isChecked(),
        }


class MemoryCard(QFrame):
    """Under a JARVIS answer: one remembered item or one suggestion. The owner (chat view)
    wires the buttons to the memory service; ``set_state`` reflects the outcome."""

    def __init__(
        self,
        item: dict[str, Any],
        *,
        suggestion: bool,
        on_action,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("ActionCard")
        self.item = item
        self.suggestion = suggestion
        self._on_action = on_action
        lay = QVBoxLayout(self)
        lay.setContentsMargins(t.SPACE_3, t.SPACE_2, t.SPACE_2, t.SPACE_2)
        lay.setSpacing(t.SPACE_1)
        top = QHBoxLayout()
        head = "Remember this?" if suggestion else "Remembered"
        self.head = Label(head, "caption")
        top.addWidget(self.head)
        top.addStretch(1)
        self.pill = StatusPill()
        self.pill.hide()
        top.addWidget(self.pill)
        lay.addLayout(top)
        self.text = Label("", "body")
        self.text.setWordWrap(True)
        lay.addWidget(self.text)
        row = QHBoxLayout()
        row.addStretch(1)
        self.buttons: dict[str, Button] = {}
        for key, text, variant in (
            ("accept", "Remember", "primary"),
            ("edit", "Edit…", "ghost"),
            ("reject", "No thanks", "ghost"),
            ("forget", "Forget", "ghost"),
        ):
            b = Button(text, variant, on_click=lambda _c=False, k=key: self._on_action(self, k))
            self.buttons[key] = b
            row.addWidget(b)
        lay.addLayout(row)
        self.refresh()
        self._show_buttons()

    def _show_buttons(self, *, done: bool = False) -> None:
        wanted = (
            set()
            if done
            else ({"accept", "edit", "reject"} if self.suggestion else {"edit", "forget"})
        )
        for key, b in self.buttons.items():
            b.setVisible(key in wanted)

    def refresh(self) -> None:
        kind = KIND_LABEL.get(MemoryKind(self.item.get("kind", "fact")), "Memory")
        self.text.setText(f"{kind}: {self.item.get('content', '')}")

    def set_state(self, state: str) -> None:
        """'accepted', 'rejected', 'forgotten', 'missing', or 'pending'/'saved' (no change)."""
        if state == "accepted":  # a suggestion became a memory: it can be edited or forgotten
            self.suggestion = False
            self.head.setText("Remembered")
            self.pill.set_status("Saved", "success")
            self.pill.show()
            self._show_buttons()
            return
        text = {
            "rejected": "Not remembered",
            "forgotten": "Forgotten",
            "missing": "No longer saved",
        }.get(state)
        if text:
            self.pill.set_status(text, "neutral")
            self.pill.show()
            self._show_buttons(done=True)

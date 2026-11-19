"""Keyboard shortcut reference (Ctrl+/, FR-UI-012)."""

from __future__ import annotations

from PySide6.QtWidgets import QDialog, QGridLayout, QHBoxLayout, QVBoxLayout, QWidget

from jarvis.ui.components.basic import Button, KeyHint, Label
from jarvis.ui.theme import tokens as t


class ShortcutsDialog(QDialog):
    def __init__(self, floating_combo: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Keyboard shortcuts")
        self.setMinimumWidth(440)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(t.SPACE_6, t.SPACE_6, t.SPACE_6, t.SPACE_5)
        lay.setSpacing(t.SPACE_3)
        lay.addWidget(Label("Keyboard shortcuts", "heading"))
        grid = QGridLayout()
        grid.setVerticalSpacing(t.SPACE_2)
        rows = [
            ("Floating assistant (anywhere in Windows)", floating_combo),
            ("Assistant", "Ctrl+1"),
            ("Tasks", "Ctrl+2"),
            ("System Monitor", "Ctrl+3"),
            ("Models", "Ctrl+4"),
            ("Settings", "Ctrl+,"),
            ("This list", "Ctrl+/"),
            ("Hide floating assistant", "Esc"),
            ("Next / previous control", "Tab / Shift+Tab"),
        ]
        for i, (label, combo) in enumerate(rows):
            grid.addWidget(Label(label, "secondary"), i, 0)
            grid.addWidget(KeyHint(combo), i, 1)
        grid.setColumnStretch(0, 1)
        lay.addLayout(grid)
        row = QHBoxLayout()
        row.addStretch(1)
        close = Button("Close", "primary", on_click=self.accept)
        close.setDefault(True)
        row.addWidget(close)
        lay.addLayout(row)

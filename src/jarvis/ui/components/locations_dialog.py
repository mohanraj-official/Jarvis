"""First-run "authorised locations" dialog (prompt 05 §8.5, docs/12 §3).

Suggests the personal folders (read only) and the JARVIS project folder (read and change);
only folders that exist are offered. Nothing is authorised until the user clicks Save; Skip
leaves everything unauthorised (JARVIS then asks before reading anywhere).
"""

from __future__ import annotations

from PySide6.QtWidgets import QCheckBox, QDialog, QHBoxLayout, QVBoxLayout, QWidget

from jarvis.security.service import SuggestedLocation
from jarvis.ui.components.basic import Button, Label
from jarvis.ui.theme import tokens as t

ACCESS_TEXT = {"read": "read only", "read_write": "read and change"}


class LocationsDialog(QDialog):
    def __init__(self, suggestions: list[SuggestedLocation], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Choose where JARVIS may look")
        self.setMinimumWidth(520)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(t.SPACE_6, t.SPACE_6, t.SPACE_6, t.SPACE_5)
        lay.setSpacing(t.SPACE_3)
        lay.addWidget(Label("Which folders may JARVIS use?", "heading"))
        lay.addWidget(
            Label(
                "JARVIS will read files only inside the folders you tick, and asks before reading "
                "anywhere else. Protected system folders, browser profiles and keys are always "
                "blocked. You can change this any time on the Permissions page.",
                "secondary",
            )
        )
        self.boxes: list[tuple[QCheckBox, SuggestedLocation]] = []
        for s in suggestions:
            if not s.exists:
                continue
            box = QCheckBox(f"{s.label}  ·  {ACCESS_TEXT[s.access]}  ·  {s.path}")
            box.setChecked(True)
            lay.addWidget(box)
            self.boxes.append((box, s))
        if not self.boxes:
            lay.addWidget(Label("No suggested folders were found on this computer.", "muted"))
        row = QHBoxLayout()
        row.addStretch(1)
        self.skip_btn = Button("Skip for now", "secondary", on_click=self.reject)
        self.save_btn = Button("Save", "primary", on_click=self.accept)
        row.addWidget(self.skip_btn)
        row.addWidget(self.save_btn)
        lay.addSpacing(t.SPACE_2)
        lay.addLayout(row)
        self.save_btn.setDefault(True)

    def chosen(self) -> list[SuggestedLocation]:
        return [s for box, s in self.boxes if box.isChecked()]

"""Approval dialog (docs/13 §4.4, docs/12 §4, FR-SEC-004).

Shows what JARVIS wants to do and why, with only the buttons the policy allows. **Deny** has the
default focus, so Enter never approves anything; closing the window or pressing Esc denies.
The countdown shows when the request will be denied automatically.
"""

from __future__ import annotations

from datetime import UTC, datetime

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QCloseEvent, QKeyEvent
from PySide6.QtWidgets import QDialog, QHBoxLayout, QListWidget, QVBoxLayout, QWidget

from jarvis.contracts.approvals import ApprovalRequest
from jarvis.ui.components.basic import Button, Label
from jarvis.ui.components.feedback import Banner, StatusPill
from jarvis.ui.theme import tokens as t

LEVEL_TEXT = {
    1: ("Read only", "info"),
    2: ("Changes things", "warning"),
    3: ("Administrator", "danger"),
}
RISK_TEXT = {
    "destructive": "Deletes or overwrites",
    "irreversible": "Cannot be undone",
    "network": "Uses the internet",
    "external_communication": "Sends something to others",
    "financial": "Money",
    "sensitive_data": "Personal data",
    "system_change": "Changes Windows",
}
BUTTONS = {
    "allow_once": ("Allow once", "primary"),
    "allow_session": ("Allow for this session", "secondary"),
    "allow_always": ("Always allow", "secondary"),
}


class ApprovalDialog(QDialog):
    decided = Signal(str, str)  # approval id, decision

    def __init__(self, req: ApprovalRequest, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.req = req
        self._sent = False
        self.setWindowTitle("JARVIS needs your approval")
        self.setMinimumWidth(520)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(t.SPACE_6, t.SPACE_5, t.SPACE_6, t.SPACE_5)
        lay.setSpacing(t.SPACE_3)

        lay.addWidget(Label(f"JARVIS wants to: {req.title}", "heading"))
        chips = QHBoxLayout()
        text, tone = LEVEL_TEXT.get(int(req.level), ("", "neutral"))
        self.level_pill = StatusPill(text, tone)
        chips.addWidget(self.level_pill)
        self.risk_pills = [
            StatusPill(
                RISK_TEXT.get(r, r),
                "danger"
                if r in ("destructive", "irreversible", "external_communication")
                else "warning",
            )
            for r in req.risks
        ]
        for pill in self.risk_pills:
            chips.addWidget(pill)
        chips.addStretch(1)
        lay.addLayout(chips)

        if req.untrusted_sources:
            src = ", ".join(req.untrusted_sources[:3])
            self.untrusted = Banner(
                f"This request came after reading content from {src}. Content from web pages or "
                "files can try to trick JARVIS, so check that this is what you want.",
                "warning",
                dismissible=False,
            )
            lay.addWidget(self.untrusted)
        if req.user_intent:
            lay.addWidget(self._pair("You asked", req.user_intent))
        if req.rationale:
            lay.addWidget(self._pair("JARVIS's reason", req.rationale))
        why = req.args_summary.get("why")
        if why:
            lay.addWidget(self._pair("Why JARVIS is asking", why))
        details = {k: v for k, v in req.args_summary.items() if k != "why"}
        if details:
            lay.addWidget(self._pair("Details", "\n".join(f"{k}: {v}" for k, v in details.items())))
        if req.preview is not None:
            lay.addWidget(Label(req.preview.summary, "secondary"))
            if req.preview.items:
                self.items = QListWidget()
                self.items.setMaximumHeight(180)
                for item in req.preview.items:
                    line = item.action + (f" · {item.source}" if item.source else "")
                    line += f" → {item.target}" if item.target else ""
                    line += f"  ⚠ {item.warning}" if item.warning else ""
                    self.items.addItem(line)
                lay.addWidget(self.items)
            if not req.preview.reversible:
                lay.addWidget(Banner("This cannot be undone.", "danger", dismissible=False))

        self.countdown = Label("", "muted")
        self.countdown.setWordWrap(False)
        row = QHBoxLayout()
        row.addWidget(self.countdown)
        row.addStretch(1)
        self.deny_btn = Button("Deny", "secondary", on_click=lambda *_: self._decide("deny"))
        row.addWidget(self.deny_btn)
        self.buttons: dict[str, Button] = {}
        for key in ("allow_always", "allow_session", "allow_once"):
            if key in req.allowed_decisions:
                label, variant = BUTTONS[key]
                btn = Button(label, variant, on_click=lambda *_, k=key: self._decide(k))
                btn.setAutoDefault(False)
                btn.setDefault(False)
                self.buttons[key] = btn
                row.addWidget(btn)
        lay.addSpacing(t.SPACE_2)
        lay.addLayout(row)
        self.deny_btn.setDefault(True)
        self.deny_btn.setFocus()

        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)
        self._timer.start()
        self._tick()

    @staticmethod
    def _pair(label: str, value: str) -> QWidget:
        box = QWidget()
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(2)
        v.addWidget(Label(label, "muted"))
        text = Label(value)
        text.setWordWrap(True)
        text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        v.addWidget(text)
        return box

    def _tick(self) -> None:
        left = int((self.req.expires_at - datetime.now(UTC)).total_seconds())
        if left <= 0:
            self.countdown.setText("Denied automatically (no answer).")
            self._timer.stop()
            return
        self.countdown.setText(f"Denied automatically in {left // 60}:{left % 60:02d}")

    def _decide(self, decision: str) -> None:
        if self._sent:
            return
        self._sent = True
        self._timer.stop()
        self.decided.emit(self.req.id, decision)
        self.done(1 if decision != "deny" else 0)

    def withdraw(self) -> None:
        """The request ended elsewhere (timeout, cancelled task): close without answering."""
        self._sent = True
        self._timer.stop()
        self.done(0)

    def keyPressEvent(self, e: QKeyEvent) -> None:
        if e.key() == Qt.Key.Key_Escape:
            self._decide("deny")
            return
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not self.deny_btn.hasFocus():
            focused = self.focusWidget()
            risky = {"destructive", "irreversible"} & set(self.req.risks)
            if focused in self.buttons.values() and not risky:
                focused.click()  # an explicit, focused choice by a keyboard user
            return  # Enter never approves a destructive action; use the mouse or Space

        super().keyPressEvent(e)

    def closeEvent(self, e: QCloseEvent) -> None:
        if not self._sent:
            self._decide("deny")
        super().closeEvent(e)

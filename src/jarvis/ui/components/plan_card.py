"""Plan card (prompt 14 §9, FR-ORC-003): the steps JARVIS proposes, which agent does each, and
live status while it runs. Nothing runs until Run is pressed; steps can be removed first (Edit).
After a failed step: Retry step / Skip step / Cancel. Every run can be traced."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtWidgets import QCheckBox, QFrame, QHBoxLayout, QVBoxLayout, QWidget

from jarvis.ui.components.basic import Button, Label
from jarvis.ui.components.feedback import StatusPill
from jarvis.ui.theme import tokens as t

STEP_MARK = {
    "pending": "○",
    "running": "◐",
    "done": "✓",
    "failed": "✗",
    "skipped": "↷",
    "cancelled": "–",
}
PLAN_STATUS = {
    "proposed": ("Waiting for you", "warning"),
    "running": ("Running", "info"),
    "needs_user": ("A step failed", "danger"),
    "done": ("Done", "success"),
    "cancelled": ("Cancelled", "neutral"),
    "failed": ("Failed", "danger"),
}


class PlanCard(QFrame):
    """``on_action(action, keep)``: action is run | cancel | retry | skip | trace."""

    def __init__(self, plan: dict[str, Any], state: dict[str, Any], on_action: Callable[[str, list[str] | None], None],
                 parent: QWidget | None = None) -> None:  # fmt: skip
        super().__init__(parent)
        self.setObjectName("ActionCard")
        self.on_action = on_action
        self.plan = plan
        self.state = state
        self.editing = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(t.SPACE_3, t.SPACE_2, t.SPACE_2, t.SPACE_2)
        lay.setSpacing(t.SPACE_1)
        top = QHBoxLayout()
        self.title = Label("Plan", "caption")
        top.addWidget(self.title, 1)
        self.pill = StatusPill()
        top.addWidget(self.pill)
        lay.addLayout(top)
        self.steps_box = QVBoxLayout()
        self.steps_box.setSpacing(2)
        lay.addLayout(self.steps_box)
        self.rows: dict[str, tuple[QCheckBox, Label, Label]] = {}
        for i, step in enumerate(plan.get("steps", []), 1):
            row = QHBoxLayout()
            check = QCheckBox()
            check.setChecked(True)
            check.setAccessibleName(f"Keep step {i}")
            check.toggled.connect(self._update_run_enabled)
            check.hide()
            mark = Label("○", "secondary")
            mark.setFixedWidth(18)
            text = Label(f"{i}. {step['description']}  ·  {step['agent_id']}", "body")
            text.setWordWrap(True)
            row.addWidget(check)
            row.addWidget(mark)
            row.addWidget(text, 1)
            self.steps_box.addLayout(row)
            detail = Label("", "muted")
            detail.setWordWrap(True)
            detail.hide()
            self.steps_box.addWidget(detail)
            self.rows[step["id"]] = (check, mark, detail)
            text.setToolTip(f"Check: {step.get('success_check', {}).get('kind', 'tool_ok')}")
        self.buttons = QHBoxLayout()
        lay.addLayout(self.buttons)
        self.btn: dict[str, Button] = {}
        for key, text, kind in (("run", "Run", "primary"), ("edit", "Edit steps", "secondary"),
                                ("retry", "Retry step", "primary"), ("skip", "Skip step", "secondary"),
                                ("cancel", "Cancel", "ghost"), ("trace", "View trace", "ghost")):  # fmt: skip
            b = Button(text, kind, on_click=lambda _c=False, k=key: self._click(k))
            self.btn[key] = b
            self.buttons.addWidget(b)
        self.buttons.addStretch(1)
        self.update_state(state)

    def keep(self) -> list[str]:
        return [sid for sid, (check, _m, _d) in self.rows.items() if check.isChecked()]

    def _update_run_enabled(self) -> None:
        self.btn["run"].setEnabled(bool(self.keep()))

    def _click(self, key: str) -> None:
        if key == "edit":
            self.editing = not self.editing
            for check, _m, _d in self.rows.values():
                check.setVisible(self.editing)
            self.btn["edit"].setText("Done editing" if self.editing else "Edit steps")
            return
        keep = self.keep() if key == "run" and len(self.keep()) != len(self.rows) else None
        for b in self.btn.values():
            b.setEnabled(False)  # one click; the next state update re-enables
        self.on_action(key, keep)

    def update_state(self, state: dict[str, Any], plan: dict[str, Any] | None = None) -> None:
        self.state = state or {}
        if plan is not None:
            kept = {s["id"] for s in plan.get("steps", [])}
            for sid, (check, mark, detail) in self.rows.items():
                if sid not in kept:  # removed before running
                    for w in (check, mark, detail):
                        w.hide()
        status = self.state.get("status", "proposed")
        text, tone = PLAN_STATUS.get(status, (status, "neutral"))
        self.pill.set_status(text, tone)  # type: ignore[arg-type]
        steps = self.state.get("steps") or {}
        for sid, (_check, mark, detail) in self.rows.items():
            st = steps.get(sid, {})
            s = st.get("status", "pending")
            mark.setText(STEP_MARK.get(s, "·"))
            info = st.get("error") if s == "failed" else st.get("detail")
            detail.setText(info or "")
            detail.setVisible(bool(info) and s in ("done", "failed"))
        visible = {
            "run": status == "proposed", "edit": status == "proposed", "retry": status == "needs_user",
            "skip": status == "needs_user", "cancel": status in ("proposed", "running", "needs_user"),
            "trace": bool(self.state.get("run_id")),
        }  # fmt: skip
        for key, b in self.btn.items():
            b.setVisible(visible[key])
            b.setEnabled(True)
        self.btn["cancel"].setText("Stop" if status == "running" else "Cancel")
        if status != "proposed" and self.editing:
            self._click("edit")
        self._update_run_enabled()

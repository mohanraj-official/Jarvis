"""Task detail drawer (prompt 15 §8.8, docs/13 §4.5): what a task is, how it went (timeline in
plain words), its step tasks, outputs, errors with hints, and the actions that fit its state:
cancel, pause/resume, retry, resume after a restart, start anyway (resource policy)."""

from __future__ import annotations

import json
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QFrame, QHBoxLayout, QScrollArea, QVBoxLayout, QWidget

from jarvis.contracts.tasks import ACTIVE_STATES, TaskSnapshot, TaskState
from jarvis.ui.components.basic import Button, IconButton, Label
from jarvis.ui.components.feedback import StatusPill
from jarvis.ui.theme import tokens as t

S = TaskState
STATE_TONE = {
    S.PENDING: ("Pending", "neutral"),
    S.QUEUED: ("Queued", "neutral"),
    S.RUNNING: ("Running", "info"),
    S.WAITING_APPROVAL: ("Needs approval", "warning"),
    S.PAUSED: ("Paused", "warning"),
    S.CANCELLING: ("Cancelling", "warning"),
    S.CANCELLED: ("Cancelled", "neutral"),
    S.SUCCEEDED: ("Succeeded", "success"),
    S.FAILED: ("Failed", "danger"),
    S.TIMED_OUT: ("Timed out", "danger"),
    S.INTERRUPTED: ("Interrupted", "warning"),
}
STATE_WORDS = {
    "pending": "created", "queued": "waiting", "running": "running", "waiting_approval": "waiting for your approval",
    "paused": "paused", "cancelling": "stopping", "cancelled": "cancelled", "succeeded": "finished",
    "failed": "failed", "timed_out": "timed out", "interrupted": "interrupted",
}  # fmt: skip


def event_line(e: dict[str, Any]) -> str:
    """One readable line per task event."""
    ts = str(e.get("ts", ""))[11:19]
    d = e.get("data") or {}
    kind = e.get("type", "")
    if kind == "state":
        text = f"{STATE_WORDS.get(d.get('to'), d.get('to'))}"
    elif kind == "waiting":
        text = d.get("reason", "waiting")
    elif kind == "override":
        text = "you started it despite the resource policy"
    elif kind in ("resume", "retry", "requeued"):
        verb = {
            "resume": "resumed",
            "retry": "retried",
            "requeued": "queued again after the restart",
        }[kind]
        text = f"{verb} (attempt {d.get('attempt')})" + (
            " from its saved progress" if d.get("checkpoint") else ""
        )
    elif kind == "interrupted":
        text = f"interrupted by JARVIS closing (it was {STATE_WORDS.get(d.get('previous_status'), d.get('previous_status'))})"
    elif kind == "not_requeued":
        text = f"not queued again: {d.get('reason', '')}"
    elif kind == "forced_cancel":
        text = "stopped forcibly (did not stop within 3 s)"
    elif kind in (
        "tool.call",
        "tool.result",
        "route",
        "plan",
        "step.started",
        "verify",
        "limit",
        "handoff",
        "step.finished",
        "run.finished",
        "retry_step",
    ):
        text = f"{kind}: " + ", ".join(
            f"{k}={v}"
            for k, v in d.items()
            if k in ("tool", "status", "agent", "step", "reason", "ok", "method")
        )
    else:
        text = f"{kind} {json.dumps(d, default=str)[:160]}"
    return f"{ts}  {text}"


def outcome_text(snap: TaskSnapshot) -> str:
    if snap.error is not None:
        hint = f"\nWhat to do: {snap.error.hint}" if snap.error.hint else ""
        return f"{snap.error.message}{hint}"
    r = snap.result or {}
    out = r.get("output", r) if isinstance(r, dict) else r
    files = out.get("outputs") if isinstance(out, dict) else None
    if files:
        return "Created:\n" + "\n".join(str(f) for f in files[:12])
    if r:
        return json.dumps(r, indent=2, default=str, ensure_ascii=False)[:3000]
    return ""


class TaskDetailDrawer(QFrame):
    closed = Signal()
    action = Signal(str, str)  # task id, action: cancel | pause | resume | retry | start_anyway

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("DetailDrawer")
        self.setFixedWidth(360)
        self.snap: TaskSnapshot | None = None
        self.can_resume = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(t.SPACE_4, t.SPACE_4, t.SPACE_4, t.SPACE_4)
        lay.setSpacing(t.SPACE_2)
        head = QHBoxLayout()
        self.title = Label("", "heading")
        self.title.setWordWrap(True)
        head.addWidget(self.title, 1)
        head.addWidget(IconButton("close", "Close details", size=14, on_click=self.closed.emit))
        lay.addLayout(head)
        self.pill = StatusPill()
        lay.addWidget(self.pill, 0, Qt.AlignmentFlag.AlignLeft)
        self.meta = Label("", "muted")
        self.meta.setWordWrap(True)
        lay.addWidget(self.meta)
        self.buttons = QHBoxLayout()
        self.btn: dict[str, Button] = {}
        for key, text, kind in (("cancel", "Cancel", "secondary"), ("pause", "Pause", "secondary"),
                                ("resume", "Resume", "primary"), ("retry", "Retry", "primary"),
                                ("start_anyway", "Start anyway", "secondary")):  # fmt: skip
            b = Button(text, kind, on_click=lambda _c=False, k=key: self._act(k))
            self.btn[key] = b
            self.buttons.addWidget(b)
        self.buttons.addStretch(1)
        lay.addLayout(self.buttons)
        self.outcome = Label("", "mono")
        self.outcome.setWordWrap(True)
        self.outcome.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self.outcome)
        self.children_label = Label("", "secondary")
        self.children_label.setWordWrap(True)
        lay.addWidget(self.children_label)
        row = QHBoxLayout()
        row.addWidget(Label("TIMELINE", "caption"))
        row.addStretch(1)
        row.addWidget(Button("Copy details", "ghost", on_click=self._copy))
        lay.addLayout(row)
        self.events = Label("Loading…", "mono")
        self.events.setWordWrap(True)
        self.events.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.events.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        holder = QWidget()
        hl = QVBoxLayout(holder)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.addWidget(self.events)
        hl.addStretch(1)
        scroll.setWidget(holder)
        lay.addWidget(scroll, 1)

    def _act(self, key: str) -> None:
        if self.snap is not None:
            self.action.emit(self.snap.id, key)

    def _copy(self) -> None:
        if self.snap is not None:
            QGuiApplication.clipboard().setText(
                f"{self.snap.title}\n{self.meta.text()}\n{self.outcome.text()}\n\n{self.events.text()}"
            )

    def show_snapshot(self, snap: TaskSnapshot, *, can_resume: bool = False) -> None:
        self.snap = snap
        self.can_resume = can_resume
        self.title.setText(snap.title)
        text, tone = STATE_TONE[snap.status]
        self.pill.set_status(text, tone)  # type: ignore[arg-type]
        created = snap.created_at.astimezone().strftime("%d %b %H:%M:%S")
        attempt = f" · attempt {snap.attempt}" if snap.attempt > 1 else ""
        self.meta.setText(f"{snap.kind} · {snap.resource_class} · requested by {snap.requested_by} · "
                          f"created {created}{attempt}")  # fmt: skip
        out = outcome_text(snap)
        if snap.progress_message and snap.status in ACTIVE_STATES:
            out = snap.progress_message + (f"\n{out}" if out else "")
        self.outcome.setText(out)
        self.outcome.setVisible(bool(out))
        st = snap.status
        visible = {
            "cancel": st in ACTIVE_STATES and st is not S.CANCELLING,
            "pause": snap.pausable and st is S.RUNNING,
            "resume": (snap.pausable and st is S.PAUSED) or (st is S.INTERRUPTED and can_resume),
            "retry": st in (S.FAILED, S.TIMED_OUT) and can_resume,
            "start_anyway": st is S.QUEUED and bool(snap.progress_message and snap.progress_message.startswith("Waiting")),
        }  # fmt: skip
        for key, b in self.btn.items():
            b.setVisible(visible[key])
        self.events.setText("Loading…")

    def show_events(self, events: list[dict[str, Any]]) -> None:
        self.events.setText("\n".join(event_line(e) for e in events) or "No events recorded.")

    def show_children(self, children: list[TaskSnapshot]) -> None:
        if not children:
            self.children_label.hide()
            return
        lines = [f"• {c.title} — {STATE_TONE[c.status][0]}" for c in children[:20]]
        self.children_label.setText("Steps:\n" + "\n".join(lines))
        self.children_label.show()

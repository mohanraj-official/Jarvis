"""Tasks page (FR-TSK-003 basic, docs/13 §4.5): live list of active and recent tasks with
cancel/pause/resume and a details drawer. The full task manager UI is completed in Phase 15."""

from __future__ import annotations

import json
from datetime import UTC, datetime

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QProgressBar,
    QScrollArea,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from jarvis.contracts.events import Event
from jarvis.contracts.tasks import ACTIVE_STATES, TaskSnapshot, TaskState
from jarvis.diagnostics import SYSTEM_CHECK_SPEC, system_check
from jarvis.ui.components.basic import Button, IconButton, Label
from jarvis.ui.components.feedback import EmptyState, StatusPill
from jarvis.ui.context import UiContext
from jarvis.ui.pages.common import PageBase, human_duration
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


class TaskRow(QFrame):
    cancel_clicked = Signal(str)
    pause_clicked = Signal(str)
    resume_clicked = Signal(str)
    selected = Signal(str)

    def __init__(self, snap: TaskSnapshot) -> None:
        super().__init__()
        self.setObjectName("Card")
        self.setProperty("interactive", "true")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(t.SPACE_4, t.SPACE_3, t.SPACE_3, t.SPACE_3)
        lay.setSpacing(t.SPACE_1)
        top = QHBoxLayout()
        top.setSpacing(t.SPACE_2)
        self.title = Label("")
        self.title.setWordWrap(False)
        self.title.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        top.addWidget(self.title, 1)
        self.pill = StatusPill()
        top.addWidget(self.pill)
        self.time = Label("", "muted")
        top.addWidget(self.time)
        self.pause_btn = IconButton(
            "pause", "Pause", size=14, on_click=lambda: self.pause_clicked.emit(self.task_id)
        )
        self.resume_btn = IconButton(
            "play", "Resume", size=14, on_click=lambda: self.resume_clicked.emit(self.task_id)
        )
        self.cancel_btn = IconButton(
            "close", "Cancel task", size=14, on_click=lambda: self.cancel_clicked.emit(self.task_id)
        )
        for b in (self.pause_btn, self.resume_btn, self.cancel_btn):
            top.addWidget(b)
        lay.addLayout(top)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        lay.addWidget(self.bar)
        self.message = Label("", "muted")
        lay.addWidget(self.message)
        self.task_id = snap.id
        self.snap = snap
        self.update_snapshot(snap)

    def mousePressEvent(self, e) -> None:
        self.selected.emit(self.task_id)
        super().mousePressEvent(e)

    def keyPressEvent(self, e) -> None:
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.selected.emit(self.task_id)
            return
        super().keyPressEvent(e)

    def update_snapshot(self, snap: TaskSnapshot) -> None:
        self.snap = snap
        self.title.setText(snap.title)
        text, tone = STATE_TONE[snap.status]
        self.pill.set_status(text, tone)  # type: ignore[arg-type]
        active = snap.status in ACTIVE_STATES
        self.cancel_btn.setVisible(active and snap.status is not S.CANCELLING)
        self.pause_btn.setVisible(snap.pausable and snap.status is S.RUNNING)
        self.resume_btn.setVisible(snap.pausable and snap.status is S.PAUSED)
        self.bar.setVisible(active)
        if active:
            if snap.progress is None:
                self.bar.setRange(0, 0)
            else:
                self.bar.setRange(0, 1000)
                self.bar.setValue(int(snap.progress * 1000))
        msg = snap.progress_message or ""
        if snap.error is not None and not active:
            msg = snap.error.message + (f" — {snap.error.hint}" if snap.error.hint else "")
        self.message.setText(msg)
        self.message.setVisible(bool(msg))
        self.refresh_time()

    def refresh_time(self) -> None:
        s = self.snap
        if s.started_at and s.finished_at:
            self.time.setText(human_duration((s.finished_at - s.started_at).total_seconds()))
        elif s.started_at:
            self.time.setText(human_duration((datetime.now(UTC) - s.started_at).total_seconds()))
        else:
            self.time.setText("")


class _TaskList(QScrollArea):
    def __init__(self, empty: QWidget) -> None:
        super().__init__()
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        holder = QWidget()
        self.lay = QVBoxLayout(holder)
        self.lay.setContentsMargins(0, t.SPACE_3, t.SPACE_2, 0)
        self.lay.setSpacing(t.SPACE_2)
        self.lay.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.empty = empty
        self.lay.addWidget(empty)
        self.setWidget(holder)
        self.rows: dict[str, TaskRow] = {}

    def upsert(self, row: TaskRow, *, top: bool = True) -> None:
        self.rows[row.task_id] = row
        self.lay.insertWidget(1 if top else self.lay.count(), row)
        self.empty.setVisible(False)

    def remove(self, task_id: str) -> TaskRow | None:
        row = self.rows.pop(task_id, None)
        if row is not None:
            self.lay.removeWidget(row)
        self.empty.setVisible(not self.rows)
        return row


class TaskDetail(QFrame):
    closed = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("DetailDrawer")
        self.setFixedWidth(340)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(t.SPACE_4, t.SPACE_4, t.SPACE_4, t.SPACE_4)
        lay.setSpacing(t.SPACE_3)
        head = QHBoxLayout()
        self.title = Label("", "heading")
        head.addWidget(self.title, 1)
        head.addWidget(IconButton("close", "Close details", size=14, on_click=self.closed.emit))
        lay.addLayout(head)
        self.meta = Label("", "muted")
        lay.addWidget(self.meta)
        self.outcome = Label("", "mono")
        self.outcome.setWordWrap(True)
        lay.addWidget(self.outcome)
        lay.addWidget(Label("TIMELINE", "caption"))
        self.events = Label("Loading…", "mono")
        self.events.setWordWrap(True)
        self.events.setAlignment(Qt.AlignmentFlag.AlignTop)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(self.events)
        lay.addWidget(scroll, 1)

    def show_snapshot(self, snap: TaskSnapshot) -> None:
        self.title.setText(snap.title)
        created = snap.created_at.astimezone().strftime("%d %b %H:%M:%S")
        self.meta.setText(f"{snap.kind} · requested by {snap.requested_by} · created {created}")
        if snap.error is not None:
            self.outcome.setText(f"{snap.error.code.value}: {snap.error.message}")
        elif snap.result is not None:
            self.outcome.setText(json.dumps(snap.result, indent=2, default=str)[:4000])
        else:
            self.outcome.setText("")
        self.events.setText("Loading…")

    def show_events(self, events: list[dict]) -> None:
        lines = []
        for e in events:
            ts = e["ts"][11:19]
            if e["type"] == "state":
                lines.append(f"{ts}  {e['data']['from']} → {e['data']['to']}")
            else:
                lines.append(f"{ts}  {e['type']} {json.dumps(e['data'], default=str)[:200]}")
        self.events.setText("\n".join(lines) or "No events recorded.")


class TasksPage(PageBase):
    def __init__(self, ctx: UiContext) -> None:
        super().__init__()
        self.ctx = ctx
        # This page manages its own layout (list + drawer) instead of the scrolling column.
        self.scroll.hide()
        root = QHBoxLayout()
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.layout().addLayout(root)

        main = QWidget()
        ml = QVBoxLayout(main)
        ml.setContentsMargins(t.SPACE_8, t.SPACE_6, t.SPACE_6, t.SPACE_4)
        ml.setSpacing(t.SPACE_3)
        head = QHBoxLayout()
        title_col = QVBoxLayout()
        title_col.addWidget(Label("Tasks", "title"))
        title_col.addWidget(
            Label("Background work runs here without blocking the app.", "secondary")
        )
        head.addLayout(title_col, 1)
        self.check_btn = Button(
            "Run system check", "secondary", icon_name="refresh", on_click=self.run_check
        )
        head.addWidget(self.check_btn, 0, Qt.AlignmentFlag.AlignTop)
        ml.addLayout(head)

        self.tabs = QTabWidget()
        self.active = _TaskList(
            EmptyState(
                "tasks",
                "Nothing running",
                "Long operations such as downloads, transcriptions "
                "and file batches will appear here with progress and a cancel button.",
            )
        )
        self.history = _TaskList(
            EmptyState("tasks", "No task history yet", "Finished tasks are kept for 90 days.")
        )
        self.tabs.addTab(self.active, "Active")
        self.tabs.addTab(self.history, "History")
        ml.addWidget(self.tabs, 1)
        root.addWidget(main, 1)

        self.detail = TaskDetail()
        self.detail.hide()
        self.detail.closed.connect(self.detail.hide)
        root.addWidget(self.detail)
        self._detail_id: str | None = None

        self._clock = QTimer(self)
        self._clock.setInterval(1000)
        self._clock.timeout.connect(self._tick)
        ctx.bridge.event.connect(self._on_event)
        self.reload()

    # -- data -------------------------------------------------------------------------
    def reload(self) -> None:
        tasks = self.ctx.services.tasks

        async def load() -> list[TaskSnapshot]:
            live = {s.id: s for s in tasks.list()}
            stored = await tasks.repo.list(limit=200) if tasks.repo else []
            merged = {s.id: s for s in stored}
            merged.update(live)
            return sorted(merged.values(), key=lambda s: s.created_at)

        self.ctx.bridge.call(
            load(),
            self._populate,
            lambda e: self.ctx.toast("Could not load tasks", e.message, "danger"),
        )

    def _populate(self, snaps: list[TaskSnapshot]) -> None:
        for snap in snaps:
            self._apply(snap)

    def _make_row(self, snap: TaskSnapshot) -> TaskRow:
        row = TaskRow(snap)
        row.cancel_clicked.connect(self.cancel)
        row.pause_clicked.connect(
            lambda tid: self.ctx.bridge.call(self.ctx.services.tasks.pause(tid))
        )
        row.resume_clicked.connect(
            lambda tid: self.ctx.bridge.call(self.ctx.services.tasks.resume(tid))
        )
        row.selected.connect(self.show_detail)
        return row

    def _apply(self, snap: TaskSnapshot) -> None:
        is_active = snap.status in ACTIVE_STATES
        target, other = (self.active, self.history) if is_active else (self.history, self.active)
        moved = other.remove(snap.id)
        row = target.rows.get(snap.id)
        if row is None:
            row = moved or self._make_row(snap)
            target.upsert(row)
        row.update_snapshot(snap)
        if self._detail_id == snap.id and self.detail.isVisible():
            self.detail.show_snapshot(snap)
            self._load_events(snap.id)
        self._update_tab_titles()

    def _update_tab_titles(self) -> None:
        n = len(self.active.rows)
        self.tabs.setTabText(0, f"Active ({n})" if n else "Active")

    def _on_event(self, ev: Event) -> None:
        if ev.topic in ("task.created", "task.updated", "task.finished"):
            self._apply(TaskSnapshot.model_validate(ev.payload))

    # -- actions ----------------------------------------------------------------------
    def cancel(self, task_id: str) -> None:
        self.ctx.bridge.call(
            self.ctx.services.tasks.cancel(task_id),
            None,
            lambda e: self.ctx.toast("Could not cancel task", e.message, "danger"),
        )

    def run_check(self) -> None:
        services = self.ctx.services
        self.check_btn.set_busy(True, "Starting…")

        def started(_handle) -> None:
            self.check_btn.set_busy(False)

        def failed(err) -> None:
            self.check_btn.set_busy(False)
            self.ctx.toast("Could not start the system check", err.message, "danger")

        async def submit():
            return await services.tasks.submit(SYSTEM_CHECK_SPEC, system_check(services))

        self.ctx.bridge.call(submit(), started, failed)

    def show_detail(self, task_id: str) -> None:
        row = self.active.rows.get(task_id) or self.history.rows.get(task_id)
        if row is None:
            return
        self._detail_id = task_id
        self.detail.show_snapshot(row.snap)
        self.detail.show()
        self._load_events(task_id)

    def _load_events(self, task_id: str) -> None:
        self.ctx.bridge.call(
            self.ctx.services.tasks.events(task_id),
            lambda events: self.detail.show_events(events) if self._detail_id == task_id else None,
        )

    def _tick(self) -> None:
        for row in self.active.rows.values():
            row.refresh_time()

    def on_shown(self) -> None:
        self._clock.start()

    def on_hidden(self) -> None:
        self._clock.stop()

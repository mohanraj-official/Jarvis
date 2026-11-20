"""Tasks page (FR-TSK-003, docs/13 §4.5, prompt 15 §8.8): Running / Queued / History tabs,
filters, bulk cancel, progress with time left (after 10 %), and a detail drawer with the
timeline, step tasks, outputs, errors with hints and the actions that fit (pause, resume, retry,
resume after a restart, start anyway)."""

from __future__ import annotations

from datetime import UTC, datetime

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QProgressBar,
    QScrollArea,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from jarvis.contracts.events import Event
from jarvis.contracts.tasks import ACTIVE_STATES, TERMINAL_STATES, TaskSnapshot, TaskState
from jarvis.diagnostics import SYSTEM_CHECK_SPEC, system_check
from jarvis.ui.components.basic import (
    Button,
    IconButton,
    Label,
    Select,
    TextField,
    Toggle,
    toggle_row,
)
from jarvis.ui.components.feedback import EmptyState, StatusPill
from jarvis.ui.components.task_detail_drawer import STATE_TONE, TaskDetailDrawer
from jarvis.ui.context import UiContext
from jarvis.ui.pages.common import PageBase, human_duration
from jarvis.ui.theme import tokens as t

S = TaskState
RUNNING = {S.RUNNING, S.WAITING_APPROVAL, S.PAUSED, S.CANCELLING}
QUEUED = {S.PENDING, S.QUEUED}
HISTORY_FILTERS = [("", "All results"), ("succeeded", "Succeeded"), ("failed", "Failed"), ("timed_out", "Timed out"),
                   ("cancelled", "Cancelled"), ("interrupted", "Interrupted")]  # fmt: skip

__all__ = ["STATE_TONE", "TaskRow", "TasksPage", "eta_text"]


HISTORY_ROWS = 300  # finished tasks kept on screen; the database keeps them all


def eta_text(snap: TaskSnapshot, now: datetime | None = None) -> str:
    """Elapsed time, and the time left once 10 % is done (docs/14 §6)."""
    if not snap.started_at:
        return ""
    end = snap.finished_at or now or datetime.now(UTC)
    elapsed = max(0.0, (end - snap.started_at).total_seconds())
    text = human_duration(elapsed)
    if snap.finished_at is None and snap.progress is not None and 0.1 <= snap.progress < 1.0:
        left = elapsed * (1 - snap.progress) / snap.progress
        text += f" · about {human_duration(left)} left"
    return text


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
        self.check = QCheckBox()
        self.check.setAccessibleName("Select task")
        top.addWidget(self.check)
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
        self.cancel_btn = IconButton("close", "Cancel task", size=14,
                                     on_click=lambda: self.cancel_clicked.emit(self.task_id))  # fmt: skip
        for b in (self.pause_btn, self.resume_btn, self.cancel_btn):
            top.addWidget(b)
        lay.addLayout(top)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        lay.addWidget(self.bar)
        self.message = Label("", "muted")
        self.message.setWordWrap(True)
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
        if snap.status is S.QUEUED and (snap.progress_message or "").startswith("Waiting"):
            text, tone = "Waiting", "warning"
        self.pill.set_status(text, tone)  # type: ignore[arg-type]
        active = snap.status in ACTIVE_STATES
        self.check.setVisible(active and snap.status is not S.CANCELLING)
        if self.check.isHidden():
            self.check.setChecked(False)
        self.cancel_btn.setVisible(active and snap.status is not S.CANCELLING)
        self.pause_btn.setVisible(snap.pausable and snap.status is S.RUNNING)
        self.resume_btn.setVisible(snap.pausable and snap.status is S.PAUSED)
        self.bar.setVisible(snap.status in RUNNING)
        if snap.status in RUNNING:
            if snap.progress is None:
                self.bar.setRange(0, 0)
            else:
                self.bar.setRange(0, 1000)
                self.bar.setValue(int(snap.progress * 1000))
        msg = snap.progress_message or ""
        if snap.error is not None and not active:
            msg = snap.error.message + (f" — {snap.error.hint}" if snap.error.hint else "")
        if snap.attempt > 1 and not msg:
            msg = f"Attempt {snap.attempt}"
        self.message.setText(msg)
        self.message.setVisible(bool(msg))
        self.refresh_time()

    def refresh_time(self) -> None:
        self.time.setText(eta_text(self.snap))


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
        row.show()
        self.empty.setVisible(False)

    def remove(self, task_id: str) -> TaskRow | None:
        row = self.rows.pop(task_id, None)
        if row is not None:
            self.lay.removeWidget(row)
        self.empty.setVisible(not self.rows)
        return row

    def apply_filter(self, status: str, text: str) -> None:
        text = text.strip().lower()
        shown = 0
        for row in self.rows.values():
            ok = (not status or row.snap.status.value == status) and (
                not text or text in row.snap.title.lower() or text in row.snap.kind.lower()
            )
            row.setVisible(ok)
            shown += ok
        self.empty.setVisible(shown == 0)


class TasksPage(PageBase):
    def __init__(self, ctx: UiContext) -> None:
        super().__init__()
        self.ctx = ctx
        self.scroll.hide()  # own layout: lists + drawer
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
        self.bulk_btn = Button("Cancel selected", "secondary", on_click=self.cancel_selected)
        self.bulk_btn.hide()
        head.addWidget(self.bulk_btn, 0, Qt.AlignmentFlag.AlignTop)
        self.check_btn = Button(
            "Run system check", "secondary", icon_name="refresh", on_click=self.run_check
        )
        head.addWidget(self.check_btn, 0, Qt.AlignmentFlag.AlignTop)
        ml.addLayout(head)
        self.dnd = Toggle("Do not disturb (no Windows notifications)")
        self.dnd.setChecked(ctx.settings.tasks.do_not_disturb)
        self.dnd.toggled.connect(
            lambda on: self.ctx.update_settings({"tasks": {"do_not_disturb": bool(on)}})
        )
        ml.addWidget(toggle_row(self.dnd))

        self.tabs = QTabWidget()
        self.running = _TaskList(EmptyState("tasks", "Nothing running", "Long operations such as downloads, "
                                            "transcriptions and file batches appear here with progress and a cancel button."))  # fmt: skip
        self.queued = _TaskList(EmptyState("tasks", "Nothing waiting", "Tasks wait here for a free slot, or "
                                           "while the battery is low or memory is short."))  # fmt: skip
        self.history = _TaskList(
            EmptyState("tasks", "No task history yet", "Finished tasks are kept for 90 days.")
        )
        hist = QWidget()
        hl = QVBoxLayout(hist)
        hl.setContentsMargins(0, t.SPACE_2, 0, 0)
        filters = QHBoxLayout()
        self.search = TextField(placeholder="Search tasks")
        self.search.input.setAccessibleName("Search tasks")
        self.search.input.textChanged.connect(self._filter)
        self.status_filter = Select(HISTORY_FILTERS)
        self.status_filter.setAccessibleName("Result filter")
        self.status_filter.currentIndexChanged.connect(self._filter)
        filters.addWidget(self.search, 1)
        filters.addWidget(self.status_filter)
        hl.addLayout(filters)
        hl.addWidget(self.history, 1)
        self.tabs.addTab(self.running, "Running")
        self.tabs.addTab(self.queued, "Queued")
        self.tabs.addTab(hist, "History")
        ml.addWidget(self.tabs, 1)
        root.addWidget(main, 1)

        self.detail = TaskDetailDrawer()
        self.detail.hide()
        self.detail.closed.connect(self.detail.hide)
        self.detail.action.connect(self.act)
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
            live = {s.id: s for s in tasks.list() if s.parent_id is None}
            stored = await tasks.history(limit=HISTORY_ROWS)
            merged = {s.id: s for s in stored}
            merged.update(live)
            return sorted(merged.values(), key=lambda s: s.created_at)

        self.ctx.bridge.call(load(), self._populate,
                             lambda e: self.ctx.toast("Could not load tasks", e.message, "danger"))  # fmt: skip

    def _populate(self, snaps: list[TaskSnapshot]) -> None:
        for snap in snaps:
            self._apply(snap)

    def _lists(self) -> tuple[_TaskList, _TaskList, _TaskList]:
        return self.running, self.queued, self.history

    def _target(self, snap: TaskSnapshot) -> _TaskList:
        if snap.status in RUNNING:
            return self.running
        if snap.status in QUEUED:
            return self.queued
        return self.history

    def _make_row(self, snap: TaskSnapshot) -> TaskRow:
        row = TaskRow(snap)
        row.cancel_clicked.connect(self.cancel)
        row.pause_clicked.connect(lambda tid: self.act(tid, "pause"))
        row.resume_clicked.connect(lambda tid: self.act(tid, "resume"))
        row.selected.connect(self.show_detail)
        row.check.toggled.connect(self._update_bulk)
        return row

    def row(self, task_id: str) -> TaskRow | None:
        for lst in self._lists():
            if task_id in lst.rows:
                return lst.rows[task_id]
        return None

    def _apply(self, snap: TaskSnapshot) -> None:
        if snap.parent_id is not None:  # steps show inside their run's details
            if self._detail_id == snap.parent_id and self.detail.isVisible():
                self._load_children(snap.parent_id)
            return
        target = self._target(snap)
        moved = None
        for lst in self._lists():
            if lst is not target and snap.id in lst.rows:
                moved = lst.remove(snap.id)
        row = target.rows.get(snap.id)
        if row is None:
            row = moved or self._make_row(snap)
            target.upsert(row)
        row.update_snapshot(snap)
        if target is self.history:
            self._trim_history()
            self._filter()
        if self._detail_id == snap.id and self.detail.isVisible():
            self.detail.show_snapshot(snap, can_resume=self._can_resume(snap))
            self._load_events(snap.id)
        self._update_tab_titles()
        self._update_bulk()

    def _trim_history(self) -> None:
        """Keep the newest HISTORY_ROWS finished tasks on screen. Every finished task used to
        add a row for good: ~185 KB each, ~360 MB an hour under a busy workload (Phase 17
        soak test). The database still keeps them all."""
        extra = len(self.history.rows) - HISTORY_ROWS
        if extra <= 0:
            return
        oldest = [k for k in self.history.rows if k != self._detail_id][:extra]
        for task_id in oldest:  # rows are kept in arrival order, oldest first
            row = self.history.remove(task_id)
            if row is not None:
                row.setParent(None)
                row.deleteLater()

    def _can_resume(self, snap: TaskSnapshot) -> bool:
        try:
            return self.ctx.services.tasks.can_resume(snap)
        except Exception:
            return False

    def _update_tab_titles(self) -> None:
        for i, (name, lst) in enumerate((("Running", self.running), ("Queued", self.queued))):
            n = len(lst.rows)
            self.tabs.setTabText(i, f"{name} ({n})" if n else name)

    def _filter(self) -> None:
        self.history.apply_filter(self.status_filter.currentData() or "", self.search.input.text())

    def _selected(self) -> list[str]:
        return [tid for lst in (self.running, self.queued) for tid, r in lst.rows.items()
                if r.check.isChecked() and not r.check.isHidden()]  # fmt: skip

    def _update_bulk(self) -> None:
        n = len(self._selected())
        self.bulk_btn.setText(f"Cancel selected ({n})")
        self.bulk_btn.setVisible(n > 0)

    def _on_event(self, ev: Event) -> None:
        if ev.topic in ("task.created", "task.updated", "task.finished"):
            self._apply(TaskSnapshot.model_validate(ev.payload))

    # -- actions ----------------------------------------------------------------------
    def cancel(self, task_id: str) -> None:
        self.ctx.bridge.call(self.ctx.services.tasks.cancel(task_id), None,
                             lambda e: self.ctx.toast("Could not cancel task", e.message, "danger"))  # fmt: skip

    def cancel_selected(self) -> None:
        for tid in self._selected():
            self.cancel(tid)
        self._update_bulk()

    def act(self, task_id: str, action: str) -> None:
        tasks = self.ctx.services.tasks
        snap = self.row(task_id).snap if self.row(task_id) else None
        if action == "cancel":
            self.cancel(task_id)
            return
        if action == "pause":
            coro = tasks.pause(task_id)
        elif action == "resume" and snap is not None and snap.status is S.PAUSED:
            coro = tasks.resume(task_id)
        elif action in ("resume", "retry"):
            coro = tasks.resume_task(task_id, reason="retry" if action == "retry" else "resume")
        elif action == "start_anyway":
            coro = tasks.start_anyway(task_id)
        else:
            return
        self.ctx.bridge.call(
            coro,
            None,
            lambda e: self.ctx.toast(
                "Task not changed", f"{e.message} {e.hint or ''}".strip(), "warning"
            ),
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
        row = self.row(task_id)
        if row is None:
            self._load_and_show(task_id)
            return
        self._detail_id = task_id
        self.detail.show_snapshot(row.snap, can_resume=self._can_resume(row.snap))
        self.detail.show()
        self._load_events(task_id)
        self._load_children(task_id)

    def _load_and_show(self, task_id: str) -> None:
        """A task not on screen (e.g. from a notification): fetch it, then show it."""
        tasks = self.ctx.services.tasks

        async def get():
            return tasks.get(task_id) or (await tasks.repo.get(task_id) if tasks.repo else None)

        def show(snap) -> None:
            if snap is not None:
                self._apply(snap)
                if self.row(task_id) is not None:
                    self.show_detail(task_id)

        self.ctx.bridge.call(get(), show)

    def _load_events(self, task_id: str) -> None:
        self.ctx.bridge.call(self.ctx.services.tasks.events(task_id),
                             lambda events: self.detail.show_events(events) if self._detail_id == task_id else None)  # fmt: skip

    def _load_children(self, task_id: str) -> None:
        self.ctx.bridge.call(self.ctx.services.tasks.children(task_id),
                             lambda kids: self.detail.show_children(kids) if self._detail_id == task_id else None)  # fmt: skip

    def _tick(self) -> None:
        for row in self.running.rows.values():
            row.refresh_time()

    def on_shown(self) -> None:
        self._clock.start()

    def on_hidden(self) -> None:
        self._clock.stop()


_ = TERMINAL_STATES  # re-exported for callers that filter history

"""Task manager core (FR-FND-008, FR-TSK-001 core part; docs/14).

Runs on the core asyncio loop. Responsibilities in Phase 1:
- validated state machine (``TRANSITIONS``), persisted to ``tasks``/``task_events``;
- priority-aware concurrency slots per resource class;
- progress (throttled), timeouts, cooperative + forced cancellation, parent→child cascade;
- pause/resume for tasks that declare ``pausable``;
- marking leftover tasks ``interrupted`` at startup.

Phase 15 adds:
- a resource policy gate before heavy background tasks start (battery, free memory, llm +
  cpu_heavy side by side), with event-driven wake-ups and a per-task "start anyway";
- resume of interrupted tasks and retry of failed ones (same id, ``attempt`` + 1) for kinds that
  register a *resumer* (a function that rebuilds the task from its record and checkpoint);
- re-queueing of tasks that were still waiting when JARVIS closed.
Elevated tasks are never resumed or retried automatically: they need a fresh request (and UAC).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from jarvis.contracts.errors import ErrorCode, ErrorInfo, JarvisError, os_error_info
from jarvis.contracts.tasks import TERMINAL_STATES, TaskSnapshot, TaskSpec, TaskState
from jarvis.core.clock import Clock
from jarvis.core.events import EventBus
from jarvis.core.ids import new_id, new_trace_id
from jarvis.data.repos.tasks import TaskRepository
from jarvis.tasks.context import TaskContext
from jarvis.tasks.policy import HEAVY, INTERACTIVE_PRIORITY, ResourcePolicy
from jarvis.tasks.slots import PrioritySlots

log = logging.getLogger(__name__)

TaskFn = Callable[[TaskContext], Awaitable[dict[str, Any] | None]]
# (stored record, checkpoint) → task function, or None if the task cannot be rebuilt
Resumer = Callable[[TaskSnapshot, dict[str, Any] | None], Awaitable[TaskFn | None]]

S = TaskState
TRANSITIONS: dict[TaskState, frozenset[TaskState]] = {
    S.PENDING: frozenset({S.QUEUED, S.CANCELLED}),
    S.QUEUED: frozenset({S.RUNNING, S.CANCELLED}),
    S.RUNNING: frozenset(
        {
            S.SUCCEEDED,
            S.FAILED,
            S.TIMED_OUT,
            S.CANCELLING,
            S.CANCELLED,
            S.WAITING_APPROVAL,
            S.PAUSED,
        }
    ),
    S.WAITING_APPROVAL: frozenset({S.RUNNING, S.CANCELLING, S.CANCELLED, S.FAILED, S.TIMED_OUT}),
    S.PAUSED: frozenset({S.RUNNING, S.CANCELLING, S.CANCELLED}),
    S.CANCELLING: frozenset({S.CANCELLED, S.SUCCEEDED, S.FAILED, S.TIMED_OUT}),
    S.CANCELLED: frozenset(),
    S.SUCCEEDED: frozenset(),
    S.FAILED: frozenset({S.QUEUED}),  # retry (Phase 15)
    S.TIMED_OUT: frozenset({S.QUEUED}),  # retry (Phase 15)
    S.INTERRUPTED: frozenset({S.QUEUED}),  # resume (Phase 15)
}

DEFAULT_SLOTS = {"io": 4, "cpu_heavy": 1, "llm": 1, "browser": 1, "elevated": 1}
_KEEP_FINISHED = 500


class InvalidTransitionError(RuntimeError):
    pass


def can_transition(src: TaskState, dst: TaskState) -> bool:
    return dst in TRANSITIONS[src]


@dataclass(eq=False)
class _Entry:
    spec: TaskSpec
    fn: TaskFn
    snap: TaskSnapshot
    ctx: TaskContext
    done: asyncio.Event = field(default_factory=asyncio.Event)
    aio_task: asyncio.Task[None] | None = None
    cancel_requested: bool = False
    forced: bool = False
    override: bool = False  # "start anyway" despite the resource policy
    children: set[str] = field(default_factory=set)


class TaskHandle:
    def __init__(self, manager: TaskManager, task_id: str) -> None:
        self._manager = manager
        self.id = task_id

    def snapshot(self) -> TaskSnapshot:
        snap = self._manager.get(self.id)
        assert snap is not None
        return snap

    async def wait(self) -> TaskSnapshot:
        return await self._manager.wait(self.id)

    async def result(self) -> dict[str, Any] | None:
        snap = await self.wait()
        if snap.status is TaskState.SUCCEEDED:
            return snap.result
        raise JarvisError(
            snap.error
            or ErrorInfo(code=ErrorCode.INTERNAL, message=f"task ended as {snap.status.value}")
        )

    async def cancel(self) -> TaskSnapshot:
        return await self._manager.cancel(self.id)


class TaskManager:
    def __init__(
        self,
        bus: EventBus,
        repo: TaskRepository | None = None,
        *,
        slots: dict[str, int] | None = None,
        progress_hz: float = 4.0,
        cancel_grace_s: float = 3.0,
        clock: Clock | None = None,
        policy: ResourcePolicy | None = None,
        recheck_s: float = 30.0,
    ) -> None:
        self.bus = bus
        self.repo = repo
        self.clock = clock or Clock()
        self.progress_hz = progress_hz
        self.cancel_grace_s = cancel_grace_s
        self._slots = {k: PrioritySlots(v) for k, v in {**DEFAULT_SLOTS, **(slots or {})}.items()}
        self._entries: OrderedDict[str, _Entry] = OrderedDict()
        self._queue: asyncio.Queue[tuple[str, Any]] | None = None
        self._writer: asyncio.Task[None] | None = None
        self._accepting = False
        self._background: set[asyncio.Task[Any]] = set()
        self.policy = policy
        self.recheck_s = recheck_s
        self._wake = asyncio.Event()
        self._resumers: dict[str, Resumer] = {}
        self.gate: Callable[[], str | None] | None = None  # emergency stop (Phase 16)

    # -- lifecycle ----------------------------------------------------------------------
    async def start(self) -> list[str]:
        """Start the persistence writer and mark leftover tasks as interrupted."""
        interrupted: list[str] = []
        if self.repo is not None:
            interrupted = await self.repo.mark_interrupted()
            if interrupted:
                log.warning("marked %d task(s) interrupted from a previous run", len(interrupted))
                self.bus.publish("task.interrupted", {"ids": interrupted})
            self._queue = asyncio.Queue()
            self._writer = asyncio.create_task(self._write_loop(), name="task-persistence")
        self._accepting = True
        return interrupted

    async def shutdown(self, grace: float = 5.0) -> None:
        self._accepting = False
        active = [e for e in self._entries.values() if e.snap.status not in TERMINAL_STATES]
        for entry in active:
            entry.cancel_requested = True
            entry.ctx.cancel.cancel()
            entry.ctx.resume_gate.set()
            if entry.aio_task is not None:
                entry.aio_task.cancel()
        if active:
            await asyncio.wait([asyncio.create_task(e.done.wait()) for e in active], timeout=grace)
        for entry in active:
            if entry.snap.status not in TERMINAL_STATES:
                self._finish(entry, S.CANCELLED, error=self._cancel_error(forced=True), forced=True)
        if self._queue is not None:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._queue.join(), 5.0)
        if self._writer is not None:
            self._writer.cancel()
            await asyncio.gather(self._writer, return_exceptions=True)
            self._writer = None

    # -- public API ---------------------------------------------------------------------
    async def submit(self, spec: TaskSpec, fn: TaskFn) -> TaskHandle:
        if not self._accepting:
            raise JarvisError.of(ErrorCode.UNAVAILABLE, "Task manager is not accepting tasks")
        self._check_gate()
        if spec.resource_class not in self._slots:
            raise JarvisError.of(
                ErrorCode.VALIDATION, f"unknown resource class {spec.resource_class}"
            )
        parent = self._entries.get(spec.parent_id) if spec.parent_id else None
        if spec.parent_id and parent is None:
            raise JarvisError.of(ErrorCode.NOT_FOUND, f"parent task {spec.parent_id} not found")
        loop = asyncio.get_running_loop()
        task_id = new_id()
        snap = TaskSnapshot(
            id=task_id,
            kind=spec.kind,
            title=spec.title,
            status=S.PENDING,
            resource_class=spec.resource_class,
            priority=spec.priority,
            requested_by=spec.requested_by,
            parent_id=spec.parent_id,
            input=spec.input,
            resumable=spec.resumable,
            pausable=spec.pausable,
            timeout_s=spec.timeout_s,
            notify=spec.notify,
            created_at=self.clock.now(),
        )
        entry = _Entry(
            spec, fn, snap, TaskContext(self, task_id, loop, progress_hz=self.progress_hz)
        )
        self._entries[task_id] = entry
        if parent is not None:
            parent.children.add(task_id)
        self._persist("insert", snap)
        self.bus.publish("task.created", snap)
        self._transition(entry, S.QUEUED)
        entry.aio_task = asyncio.create_task(self._run(entry), name=f"task:{spec.kind}:{task_id}")
        return TaskHandle(self, task_id)

    def get(self, task_id: str) -> TaskSnapshot | None:
        entry = self._entries.get(task_id)
        return entry.snap if entry else None

    def list(self, *, active_only: bool = False) -> list[TaskSnapshot]:
        snaps = [e.snap for e in self._entries.values()]
        return [s for s in snaps if s.status not in TERMINAL_STATES] if active_only else snaps

    async def wait(self, task_id: str) -> TaskSnapshot:
        entry = self._require(task_id)
        await entry.done.wait()
        return entry.snap

    async def cancel(self, task_id: str) -> TaskSnapshot:
        entry = self._require(task_id)
        if entry.snap.status in TERMINAL_STATES:
            return entry.snap
        entry.cancel_requested = True
        entry.ctx.cancel.cancel()
        entry.ctx.resume_gate.set()
        for child_id in list(entry.children):
            child = self._entries.get(child_id)
            if child is not None and child.snap.status not in TERMINAL_STATES:
                bg = asyncio.create_task(self.cancel(child_id))
                self._background.add(bg)
                bg.add_done_callback(self._background.discard)
        if entry.snap.status in (S.RUNNING, S.WAITING_APPROVAL, S.PAUSED):
            self._transition(entry, S.CANCELLING)
        if entry.aio_task is not None:
            entry.aio_task.cancel()
        try:
            await asyncio.wait_for(asyncio.shield(entry.done.wait()), self.cancel_grace_s)
        except TimeoutError:
            log.warning("task %s ignored cancellation; forcing state", task_id)
            self._finish(entry, S.CANCELLED, error=self._cancel_error(forced=True), forced=True)
        return entry.snap

    async def pause(self, task_id: str) -> TaskSnapshot:
        entry = self._require(task_id)
        if not entry.spec.pausable:
            raise JarvisError.of(ErrorCode.CONFLICT, "This task cannot be paused")
        if entry.snap.status is S.RUNNING:
            entry.ctx.resume_gate.clear()
            self._transition(entry, S.PAUSED)
        return entry.snap

    async def resume(self, task_id: str) -> TaskSnapshot:
        entry = self._require(task_id)
        if entry.snap.status is S.PAUSED:
            self._transition(entry, S.RUNNING)
            entry.ctx.resume_gate.set()
        return entry.snap

    def _check_gate(self) -> None:
        reason = self.gate() if self.gate is not None else None
        if reason:
            raise JarvisError.of(ErrorCode.POLICY_VIOLATION, reason,
                                 hint="Press Resume (banner or tray) when you want JARVIS to work again.")  # fmt: skip

    # -- resource policy (Phase 15) -------------------------------------------------------------
    def wake(self) -> None:
        """Re-check waiting tasks now (a task finished, settings changed, start anyway)."""
        old, self._wake = self._wake, asyncio.Event()
        old.set()

    def _running_classes(self) -> set[str]:
        busy = {S.RUNNING, S.WAITING_APPROVAL, S.PAUSED, S.CANCELLING}
        return {e.spec.resource_class for e in self._entries.values() if e.snap.status in busy}

    async def _admit(self, entry: _Entry) -> None:
        """Hold a heavy task in QUEUED while the policy says no; its reason is shown."""
        if (
            self.policy is None
            or entry.spec.resource_class not in HEAVY
            or entry.spec.priority >= INTERACTIVE_PRIORITY
        ):
            return  # fast path: no check, no await (keeps first-in-first-out within a priority)
        shown: str | None = None
        while not entry.override:
            # synchronous on purpose: psutil reads take well under 1 ms, and an await here would let
            # same-priority tasks reach their slot out of order (found by the fairness test)
            reason = self.policy.check(
                entry.spec.resource_class, entry.spec.priority, self._running_classes()
            )
            if reason is None:
                break
            if reason != shown:
                shown = reason
                entry.snap = entry.snap.model_copy(update={"progress_message": reason})
                self._persist("update", entry.snap)
                self._persist("event", (entry.snap.id, "waiting", {"reason": reason}))
                self.bus.publish("task.updated", entry.snap)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._wake.wait(), self.recheck_s)
        if shown is not None:
            entry.snap = entry.snap.model_copy(update={"progress_message": None})
            self.bus.publish("task.updated", entry.snap)

    async def start_anyway(self, task_id: str) -> TaskSnapshot:
        entry = self._require(task_id)
        if entry.snap.status is not S.QUEUED:
            raise JarvisError.of(ErrorCode.CONFLICT, "Only a waiting task can be started early.")
        entry.override = True
        self._persist("event", (task_id, "override", {"by": "user"}))
        self.wake()
        return entry.snap

    # -- resume / retry (Phase 15) ---------------------------------------------------------------
    def register_resumer(self, kind: str, resumer: Resumer) -> None:
        """``kind`` may end in ``*`` (prefix). The resumer rebuilds the task function from the
        stored record and checkpoint, or returns None when it cannot."""
        self._resumers[kind] = resumer

    def resumer_for(self, kind: str) -> Resumer | None:
        if kind in self._resumers:
            return self._resumers[kind]
        best = [k for k in self._resumers if k.endswith("*") and kind.startswith(k[:-1])]
        return self._resumers[max(best, key=len)] if best else None

    def can_resume(self, snap: TaskSnapshot) -> bool:
        return (snap.status in (S.INTERRUPTED, S.FAILED, S.TIMED_OUT) and snap.parent_id is None
                and snap.resource_class != "elevated" and self.resumer_for(snap.kind) is not None
                and (snap.status is not S.FAILED or (snap.error is not None and snap.error.retryable)))  # fmt: skip

    async def resume_task(self, task_id: str, *, reason: str = "resume") -> TaskHandle:
        """Run an interrupted task again (resume) or a failed/timed-out one (retry): same id,
        ``attempt`` + 1, from its checkpoint where the kind keeps one."""
        self._check_gate()
        snap = self.get(task_id) or (
            await self.repo.get(task_id) if self.repo is not None else None
        )
        if snap is None:
            raise JarvisError.of(ErrorCode.NOT_FOUND, "That task no longer exists.")
        if snap.resource_class == "elevated":
            raise JarvisError.of(ErrorCode.POLICY_VIOLATION,
                                 "Administrator tasks are never resumed automatically.",
                                 hint="Ask for it again; Windows will ask for permission again.")  # fmt: skip
        if snap.status not in (S.INTERRUPTED, S.FAILED, S.TIMED_OUT):
            raise JarvisError.of(
                ErrorCode.CONFLICT, f"A {snap.status.value} task cannot be resumed."
            )
        if snap.status is S.FAILED and not (snap.error and snap.error.retryable):
            raise JarvisError.of(ErrorCode.CONFLICT, "This failure is not temporary, so retrying would fail again.",
                                 hint="Fix the cause shown in the details, then start it again.")  # fmt: skip
        resumer = self.resumer_for(snap.kind)
        if resumer is None or snap.parent_id is not None:
            raise JarvisError.of(
                ErrorCode.CONFLICT, "This kind of task cannot be resumed; start it again."
            )
        checkpoint = None
        if self.repo is not None:
            try:
                checkpoint = await self.repo.get_checkpoint(task_id)
            except ValueError:
                await self._fail_record(
                    snap, "The task's saved progress is damaged, so it cannot be resumed."
                )
                raise JarvisError.of(ErrorCode.EXTERNAL, "The task's saved progress is damaged.",
                                     hint="Start the task again from the beginning.") from None  # fmt: skip
        fn = await resumer(snap, checkpoint)
        if fn is None:
            raise JarvisError.of(
                ErrorCode.CONFLICT, "This task cannot be resumed any more; start it again."
            )
        spec = TaskSpec(kind=snap.kind, title=snap.title, resource_class=snap.resource_class,
                        priority=snap.priority, timeout_s=snap.timeout_s, resumable=snap.resumable,
                        pausable=snap.pausable, requested_by=snap.requested_by, notify=snap.notify,
                        input=snap.input)  # fmt: skip
        loop = asyncio.get_running_loop()
        fresh = snap.model_copy(update={"attempt": snap.attempt + 1, "progress": None, "progress_message": None,
                                        "result": None, "error": None, "started_at": None,
                                        "finished_at": None})  # fmt: skip
        entry = _Entry(
            spec, fn, fresh, TaskContext(self, task_id, loop, progress_hz=self.progress_hz)
        )
        self._entries[task_id] = entry
        self._entries.move_to_end(task_id)
        self._persist(
            "event",
            (task_id, reason, {"attempt": fresh.attempt, "checkpoint": checkpoint is not None}),
        )
        self._transition(entry, S.QUEUED)
        entry.aio_task = asyncio.create_task(self._run(entry), name=f"task:{spec.kind}:{task_id}")
        return TaskHandle(self, task_id)

    async def retry(self, task_id: str) -> TaskHandle:
        return await self.resume_task(task_id, reason="retry")

    async def recover(self) -> list[str]:
        """After start-up: tasks that were still *waiting* when JARVIS closed are queued again
        (if their kind can be rebuilt). Running ones stay interrupted until you resume them."""
        if self.repo is None:
            return []
        requeued = []
        for task_id, previous in dict(self.repo.last_interrupted).items():
            if previous not in ("queued", "pending"):
                continue
            snap = await self.repo.get(task_id)
            if snap is None or snap.parent_id is not None or snap.resource_class == "elevated":
                continue
            if self.resumer_for(snap.kind) is None:
                await self.repo.add_event(
                    task_id, "not_requeued", {"reason": "this kind of task cannot be rebuilt"}
                )
                continue
            try:
                await self.resume_task(task_id, reason="requeued")
                requeued.append(task_id)
            except JarvisError as exc:
                log.warning("could not re-queue %s: %s", task_id, exc.info.message)
        self.repo.last_interrupted = {}
        return requeued

    async def _fail_record(self, snap: TaskSnapshot, message: str) -> None:
        if self.repo is None:
            return
        failed = snap.model_copy(update={"status": S.FAILED, "finished_at": self.clock.now(),
                                         "error": ErrorInfo(code=ErrorCode.EXTERNAL, message=message,
                                                            hint="Start the task again from the beginning.")})  # fmt: skip
        await self.repo.update(failed)
        self.bus.publish("task.updated", failed)

    async def history(self, statuses: set[TaskState] | None = None, *, kind: str | None = None,
                      text: str | None = None, limit: int = 200) -> list[TaskSnapshot]:  # fmt: skip
        """Top-level tasks for the Tasks page (live state wins over the stored copy)."""
        if self.repo is None:
            snaps = [e.snap for e in self._entries.values() if e.snap.parent_id is None]
            return [s for s in snaps if (not statuses or s.status in statuses)][::-1][:limit]
        if self._queue is not None:
            await self._queue.join()
        rows = await self.repo.query(
            statuses, kind_like=kind, text=text, top_level=True, limit=limit
        )
        return [self.get(s.id) or s for s in rows]

    async def events(self, task_id: str) -> list[dict[str, Any]]:
        if self.repo is None:
            return []
        if self._queue is not None:
            await self._queue.join()
        return await self.repo.events(task_id)

    async def children(self, task_id: str) -> list[TaskSnapshot]:
        """Child tasks (live ones first-hand, finished ones from the database)."""
        live = {e.snap.id: e.snap for e in self._entries.values() if e.snap.parent_id == task_id}
        if self.repo is not None:
            if self._queue is not None:
                await self._queue.join()
            for snap in await self.repo.children(task_id):
                live.setdefault(snap.id, snap)
        return sorted(live.values(), key=lambda s: s.created_at)

    async def recent(self, kinds: set[str], limit: int = 50) -> list[TaskSnapshot]:
        """Latest tasks of these kinds (live state wins over the database copy)."""
        if self.repo is None:
            snaps = [e.snap for e in self._entries.values() if e.snap.kind in kinds]
            return sorted(snaps, key=lambda s: s.created_at, reverse=True)[:limit]
        if self._queue is not None:
            await self._queue.join()
        rows = await self.repo.recent(kinds, limit)
        return [self.get(s.id) or s for s in rows]

    async def flush(self) -> None:
        """Wait until all pending persistence writes are done (tests, shutdown)."""
        if self._queue is not None:
            await self._queue.join()

    # -- internals: execution -----------------------------------------------------------
    async def _run(self, entry: _Entry) -> None:
        spec = entry.spec
        slots = self._slots[spec.resource_class]
        try:
            await self._admit(entry)
            await slots.acquire(spec.priority)
        except asyncio.CancelledError:
            self._finish(entry, S.CANCELLED, error=self._cancel_error())
            self._uncancel()
            return
        try:
            if entry.snap.status in TERMINAL_STATES:  # forced while waiting
                return
            self._transition(entry, S.RUNNING, started_at=self.clock.now())
            if spec.timeout_s is not None:
                async with asyncio.timeout(spec.timeout_s):
                    result = await entry.fn(entry.ctx)
            else:
                result = await entry.fn(entry.ctx)
            entry.ctx.flush_progress()
            if result is not None and not isinstance(result, dict):
                result = {"value": result}
            self._finish(entry, S.SUCCEEDED, result=result)
        except TimeoutError:
            self._finish(
                entry,
                S.TIMED_OUT,
                error=ErrorInfo(
                    code=ErrorCode.TIMEOUT,
                    message=f"Task did not finish within {spec.timeout_s:g} s",
                    retryable=True,
                ),
            )
        except asyncio.CancelledError:
            self._finish(entry, S.CANCELLED, error=self._cancel_error())
            if entry.cancel_requested:
                self._uncancel()
            else:
                raise
        except JarvisError as exc:
            state = S.TIMED_OUT if exc.code is ErrorCode.TIMEOUT else S.FAILED
            self._finish(entry, state, error=exc.info)
        except OSError as exc:  # Windows said no (disk full, access refused): not a JARVIS bug
            log.warning("task %s failed: %s", entry.snap.id, exc)
            self._finish(entry, S.FAILED, error=os_error_info(exc))
        except Exception as exc:
            trace_id = new_trace_id()
            log.exception("task %s crashed", entry.snap.id, extra={"trace_id": trace_id})
            self._finish(
                entry,
                S.FAILED,
                error=ErrorInfo(
                    code=ErrorCode.INTERNAL,
                    message=f"Unexpected error: {type(exc).__name__}",
                    trace_id=trace_id,
                ),
            )
        finally:
            slots.release()

    @staticmethod
    def _uncancel() -> None:
        task = asyncio.current_task()
        if task is not None:
            task.uncancel()

    @staticmethod
    def _cancel_error(*, forced: bool = False) -> ErrorInfo:
        return ErrorInfo(
            code=ErrorCode.CANCELLED,
            message="Task was cancelled",
            details={"forced": True} if forced else {},
        )

    # -- internals: state ---------------------------------------------------------------
    def _require(self, task_id: str) -> _Entry:
        entry = self._entries.get(task_id)
        if entry is None:
            raise JarvisError.of(ErrorCode.NOT_FOUND, f"task {task_id} not found")
        return entry

    def _transition(self, entry: _Entry, dst: TaskState, **fields: Any) -> None:
        src = entry.snap.status
        if not can_transition(src, dst):
            raise InvalidTransitionError(f"{src.value} -> {dst.value} not allowed")
        entry.snap = entry.snap.model_copy(update={"status": dst, **fields})
        self._persist("update", entry.snap)
        self._persist("event", (entry.snap.id, "state", {"from": src.value, "to": dst.value}))
        self.bus.publish("task.updated", entry.snap)

    def _finish(
        self, entry: _Entry, dst: TaskState, *, forced: bool = False, **fields: Any
    ) -> None:
        if entry.snap.status in TERMINAL_STATES:
            log.debug("late %s for already-finished task %s ignored", dst.value, entry.snap.id)
            return
        if dst is S.SUCCEEDED:
            fields.setdefault("progress", 1.0)
        entry.forced = forced
        self._transition(entry, dst, finished_at=self.clock.now(), **fields)
        if forced:
            self._persist("event", (entry.snap.id, "forced_cancel", {}))
        entry.done.set()
        self.bus.publish("task.finished", entry.snap)
        self._prune()
        self.wake()  # resources were freed: waiting tasks may start now

    def _prune(self) -> None:
        finished = [k for k, e in self._entries.items() if e.snap.status in TERMINAL_STATES]
        for key in finished[: max(0, len(finished) - _KEEP_FINISHED)]:
            del self._entries[key]

    def _on_progress(self, task_id: str, fraction: float | None, message: str | None) -> None:
        entry = self._entries.get(task_id)
        if entry is None or entry.snap.status in TERMINAL_STATES:
            return
        entry.snap = entry.snap.model_copy(
            update={"progress": fraction, "progress_message": message}
        )
        self._persist("update", entry.snap)
        self.bus.publish("task.updated", entry.snap)

    def _on_event(self, task_id: str, type_: str, data: dict[str, Any]) -> None:
        self._persist("event", (task_id, type_, data))
        self.bus.publish("task.event", {"task_id": task_id, "type": type_, "data": data})

    async def _checkpoint(self, task_id: str, state: dict[str, Any]) -> None:
        if self.repo is not None:
            await self.flush()
            await self.repo.set_checkpoint(task_id, state)

    async def _set_waiting_approval(self, task_id: str, waiting: bool) -> None:
        entry = self._require(task_id)
        if waiting and entry.snap.status is S.RUNNING:
            self._transition(entry, S.WAITING_APPROVAL)
        elif not waiting and entry.snap.status is S.WAITING_APPROVAL:
            self._transition(entry, S.RUNNING)

    # -- internals: persistence ---------------------------------------------------------
    def _persist(self, op: str, arg: Any) -> None:
        if self._queue is not None:
            self._queue.put_nowait((op, arg))

    async def _write_loop(self) -> None:
        assert self._queue is not None and self.repo is not None
        while True:
            op, arg = await self._queue.get()
            try:
                if op == "insert":
                    await self.repo.insert(arg)
                elif op == "update":
                    await self.repo.update(arg)
                elif op == "event":
                    await self.repo.add_event(*arg)
            except Exception:
                log.exception("task persistence failed", extra={"op": op})
            finally:
                self._queue.task_done()

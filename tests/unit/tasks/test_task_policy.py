"""Phase 15 unit tests (prompt 15 §13): resource policy gates, notification decisions,
retention cut-off, resumer lookup."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from jarvis.contracts.errors import ErrorCode, ErrorInfo
from jarvis.contracts.tasks import TaskSnapshot, TaskState
from jarvis.core.events import EventBus
from jarvis.tasks.manager import TaskManager
from jarvis.tasks.notifications import decide, interrupted_notice
from jarvis.tasks.policy import PolicySettings, ResourcePolicy, Resources
from jarvis.tasks.retention import cutoff_iso

pytestmark = pytest.mark.unit
S = TaskState
NOW = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)


def res(battery=None, plugged=None, free=8.0) -> Resources:
    return Resources(battery, plugged, free, 16.0)


def policy(r: Resources, **kw) -> ResourcePolicy:
    return ResourcePolicy(lambda: PolicySettings(**kw), read=lambda: r)


@pytest.mark.parametrize(("r", "cls", "prio", "running", "waits"), [
    (res(15, False), "llm", 50, set(), "battery at 15 %"),
    (res(15, True), "llm", 50, set(), None),  # plugged in: fine
    (res(25, False), "cpu_heavy", 20, set(), None),  # above the threshold
    (res(None, None), "llm", 50, set(), None),  # desktop without a battery
    (res(free=1.2), "cpu_heavy", 50, set(), "1.2 GB of memory free"),
    (res(free=1.2), "io", 50, set(), None),  # only heavy classes are gated
    (res(15, False, 0.5), "llm", 80, set(), None),  # interactive work is never held back
    (res(free=2.5), "cpu_heavy", 50, {"llm"}, "the AI model is running"),
    (res(free=2.5), "llm", 50, {"cpu_heavy"}, "another heavy task is running"),
    (res(free=4.0), "cpu_heavy", 50, {"llm"}, None),  # enough memory for both
])  # fmt: skip
def test_policy_gates(r, cls, prio, running, waits) -> None:
    reason = policy(r).check(cls, prio, running)
    assert (reason is None) if waits is None else (waits in (reason or "")), reason


def test_policy_can_be_switched_off_and_tuned() -> None:
    assert policy(res(5, False, 0.2), enabled=False).check("llm", 10) is None
    assert policy(res(15, False), battery_min_percent=10).check("llm", 10) is None
    assert "needs 4 GB" in (policy(res(free=3.0), ram_min_gb=4).check("cpu_heavy", 10) or "")
    p = policy(res(15, False))
    assert (
        "waiting" in p.status_text()
        and policy(res()).status_text() == "Heavy background tasks may start."
    )


def snap(status: S, notify: str = "on_failure", **kw) -> TaskSnapshot:
    return TaskSnapshot(id="t1", kind="x", title="Index Documents", status=status, resource_class="io", priority=50,
                        requested_by="user", notify=notify, created_at=NOW, started_at=NOW,
                        finished_at=NOW + timedelta(seconds=75), **kw)  # type: ignore[arg-type]  # fmt: skip


@pytest.mark.parametrize(("status", "notify", "expected"), [
    (S.FAILED, "on_failure", "Task failed: Index Documents"),
    (S.TIMED_OUT, "always", "Task timed out: Index Documents"),
    (S.FAILED, "never", None),
    (S.SUCCEEDED, "on_failure", None),
    (S.SUCCEEDED, "always", "Done: Index Documents"),
    (S.CANCELLED, "always", None),
    (S.INTERRUPTED, "always", None),
])  # fmt: skip
def test_notification_decision(status, notify, expected) -> None:
    err = ErrorInfo(code=ErrorCode.EXTERNAL, message="Disk full.", hint="Free some space.")
    n = decide(snap(status, notify, error=err if status in (S.FAILED, S.TIMED_OUT) else None))
    assert (n.title if n else None) == expected
    if n and status is S.FAILED:
        assert n.body == "Disk full. Free some space." and n.tone == "danger" and n.task_id == "t1"
    if n and status is S.SUCCEEDED:
        assert "1 min 15 s" in n.body


def test_children_and_do_not_disturb() -> None:
    assert decide(snap(S.FAILED, parent_id="p")) is None  # steps are never announced
    n = decide(snap(S.FAILED), do_not_disturb=True)
    assert n is not None and n.windows is False  # in-app only
    assert interrupted_notice(0, 0) is None
    i = interrupted_notice(3, 1)
    assert i and "3 task(s)" in i.title and "1 of them can be resumed" in i.body


def test_retention_cutoff() -> None:
    assert cutoff_iso(90, NOW).startswith("2026-08-22T12:00:00")


def test_resumer_lookup_prefers_exact_then_longest_prefix() -> None:
    tm = TaskManager(EventBus())

    async def a(s, c):
        return None

    async def b(s, c):
        return None

    async def c_(s, c):
        return None

    tm.register_resumer("tool.*", a)
    tm.register_resumer("tool.media.*", b)
    tm.register_resumer("tool.media.transcribe", c_)
    assert tm.resumer_for("tool.media.transcribe") is c_
    assert tm.resumer_for("tool.media.subtitles") is b
    assert tm.resumer_for("tool.fs.move") is a
    assert tm.resumer_for("model.download") is None
    ok = snap(S.INTERRUPTED).model_copy(update={"kind": "tool.media.subtitles"})
    assert tm.can_resume(ok)
    assert not tm.can_resume(
        ok.model_copy(update={"resource_class": "elevated"})
    )  # never automatic
    assert not tm.can_resume(ok.model_copy(update={"parent_id": "p"}))
    assert not tm.can_resume(ok.model_copy(update={"status": S.SUCCEEDED}))
    failed = ok.model_copy(
        update={"status": S.FAILED, "error": ErrorInfo(code=ErrorCode.EXTERNAL, message="x")}
    )
    assert not tm.can_resume(failed)  # not a temporary failure
    assert tm.can_resume(
        failed.model_copy(
            update={"error": ErrorInfo(code=ErrorCode.TIMEOUT, message="x", retryable=True)}
        )
    )

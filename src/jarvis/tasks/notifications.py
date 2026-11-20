"""Task notifications (FR-TSK-004): which finished task deserves a notification, and how.

- ``notify="never"`` and step tasks (children) are never announced;
- failures (failed, timed out) are announced for ``on_failure`` and ``always``;
- successes only for ``always`` (downloads, long batches you asked to hear about);
- cancellations are not announced (you did it);
- Do-Not-Disturb keeps Windows notifications quiet; the in-app toast still appears while the
  window is on screen, and the Tasks page always lists everything.
Windows Focus Assist is applied by Windows itself to the tray notifications.
"""

from __future__ import annotations

from dataclasses import dataclass

from jarvis.contracts.tasks import TaskSnapshot, TaskState

S = TaskState


@dataclass(frozen=True)
class Notice:
    task_id: str
    title: str
    body: str
    tone: str  # success | danger | warning | info
    windows: bool  # show as a Windows (tray) notification when the window is not in front


def _duration(snap: TaskSnapshot) -> str:
    if snap.started_at and snap.finished_at:
        s = int((snap.finished_at - snap.started_at).total_seconds())
        return f"{s // 60} min {s % 60} s" if s >= 60 else f"{s} s"
    return ""


def decide(snap: TaskSnapshot, *, do_not_disturb: bool = False) -> Notice | None:
    if snap.parent_id is not None or snap.notify == "never":
        return None
    if snap.status in (S.FAILED, S.TIMED_OUT):
        err = snap.error
        body = (err.message if err else "It stopped with an error.") + (
            f" {err.hint}" if err and err.hint else ""
        )
        title = f"Task {'timed out' if snap.status is S.TIMED_OUT else 'failed'}: {snap.title}"
        return Notice(snap.id, title, body.strip(), "danger", not do_not_disturb)
    if snap.status is S.SUCCEEDED and snap.notify == "always":
        took = _duration(snap)
        body = "Finished" + (f" in {took}" if took else "") + ". Click to see the details."
        return Notice(snap.id, f"Done: {snap.title}", body, "success", not do_not_disturb)
    return None


def interrupted_notice(
    count: int, resumable: int, *, do_not_disturb: bool = False
) -> Notice | None:
    """Shown once after start-up when tasks were cut off by the previous exit."""
    if count <= 0:
        return None
    body = (f"{resumable} of them can be resumed on the Tasks page." if resumable
            else "See the Tasks page for details.")  # fmt: skip
    return Notice(
        "",
        f"{count} task(s) were interrupted when JARVIS closed",
        body,
        "warning",
        not do_not_disturb,
    )

"""Run traces (FR-ORC-007, prompt 14 §8.8): every routing decision, plan, step, hand-off, tool
call, verification and limit is recorded as a task event, so a run can be replayed on the
Agents page and from the chat. Only short, user-displayable text is stored (no hidden
reasoning, arguments redacted by the executor's own records)."""

from __future__ import annotations

from typing import Any

from jarvis.core.redact import redact

EVENT_TYPES = ("route", "plan", "plan.edited", "step.started", "handoff", "tool.call", "tool.result",
               "retry", "verify", "step.finished", "limit", "run.finished", "provenance")  # fmt: skip


class Trace:
    """Writes events to the task (``ctx.event``) and keeps them in memory for the result."""

    def __init__(self, ctx: Any = None) -> None:
        self.ctx = ctx
        self.events: list[dict[str, Any]] = []

    def add(self, type_: str, **data: Any) -> None:
        assert type_ in EVENT_TYPES, type_
        data = redact(data)
        self.events.append({"type": type_, **data})
        if self.ctx is not None:
            self.ctx.event(type_, data)

    def child(self, ctx: Any) -> Trace:
        t = Trace(ctx)
        t.events = self.events  # one list for the whole run
        return t


def short(text: str | None, n: int = 300) -> str:
    text = (text or "").strip().replace("\n", " ")
    return text if len(text) <= n else text[: n - 1] + "…"


async def load_trace(tasks, run_id: str) -> list[dict[str, Any]]:
    """Events of a run and its child tasks, in time order, each with its task id and title."""
    out: list[dict[str, Any]] = []
    titles = {run_id: (tasks.get(run_id).title if tasks.get(run_id) else run_id)}
    titles.update({c.id: c.title for c in await tasks.children(run_id)})
    for tid, title in titles.items():
        for ev in await tasks.events(tid):
            if ev.get("type") in EVENT_TYPES:
                out.append({**ev, "task_id": tid, "task": title})
    out.sort(key=lambda e: str(e.get("ts", "")))
    return out

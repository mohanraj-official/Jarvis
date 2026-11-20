"""Trace viewer (prompt 14 §9, FR-ORC-006/007): what happened in an agent run, step by step,
with collapsible steps: routing, plan, hand-offs, tool calls and results, checks, limits."""

from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from jarvis.ui.components.basic import Button, Label
from jarvis.ui.theme import tokens as t


def describe(ev: dict[str, Any]) -> str:
    """One readable line per trace event."""
    d = ev.get("data") or {}
    kind = ev.get("type", "")
    if kind == "route":
        who = d.get("agent", "main")
        extra = " → plan" if d.get("plan") else ""
        return f"Routed to {who} (groups: {', '.join(d.get('groups') or []) or 'none'}){extra}"
    if kind == "plan":
        if d.get("problems"):
            return "No reliable plan: " + "; ".join(d["problems"])
        return f"Plan with {len(d.get('steps') or [])} steps: {d.get('goal', '')}"
    if kind == "plan.edited":
        return "You removed steps: " + ", ".join(d.get("removed") or [])
    if kind == "step.started":
        return f"Step {d.get('step')} started ({d.get('agent')}): {d.get('description', '')}"
    if kind == "handoff":
        u = " · includes untrusted content" if d.get("untrusted") else ""
        return f"Handed to {d.get('to')} with {d.get('context_items', 0)} context items{u}"
    if kind == "tool.call":
        return f"{d.get('agent')} calls {d.get('tool')}"
    if kind == "tool.result":
        err = f": {d['error']}" if d.get("error") else ""
        return f"{d.get('tool')} → {d.get('status')}{err}"
    if kind == "retry":
        return f"Retry {d.get('attempt')} of {d.get('tool') or d.get('step')}: {d.get('error', '')}"
    if kind == "verify":
        return f"Check ({d.get('method')}): {'passed' if d.get('ok') else 'failed'} — {d.get('detail', '')}"
    if kind == "step.finished":
        return f"Step {d.get('step')} {d.get('status')}"
    if kind == "limit":
        return f"Limit reached: {d.get('reason')}"
    if kind == "run.finished":
        return f"Run finished: {d.get('status')}"
    return kind


def build_tree(tree: QTreeWidget, events: list[dict[str, Any]]) -> None:
    """Top level = the run and each step (its task); children = that task's events."""
    tree.clear()
    parents: dict[str, QTreeWidgetItem] = {}
    for ev in events:
        tid = ev.get("task_id", "")
        if tid not in parents:
            parents[tid] = QTreeWidgetItem([ev.get("task", tid)])
            tree.addTopLevelItem(parents[tid])
        item = QTreeWidgetItem([describe(ev)])
        item.setToolTip(0, str(ev.get("ts", "")))
        parents[tid].addChild(item)
    for p in parents.values():
        p.setExpanded(True)


class TraceDialog(QDialog):
    def __init__(
        self, events: list[dict[str, Any]], title: str = "Run trace", parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(760, 560)
        lay = QVBoxLayout(self)
        lay.setSpacing(t.SPACE_2)
        lay.addWidget(
            Label(
                "Everything the agents decided and did in this run. Click a step to fold it.",
                "muted",
            )
        )
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setAccessibleName("Trace")
        self.tree.setWordWrap(True)
        build_tree(self.tree, events)
        if not events:
            self.tree.addTopLevelItem(QTreeWidgetItem(["No trace recorded for this run."]))
        lay.addWidget(self.tree, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(Button("Close", "primary", on_click=self.accept))
        lay.addLayout(row)

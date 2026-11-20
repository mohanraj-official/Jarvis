"""Agents page (FR-ORC-006, prompt 14 §8.9): every agent with its status (and why it is off),
the tools it may use, its model and limits, a switch, how requests are routed, and recent runs
with their traces."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from jarvis.contracts.events import Event
from jarvis.ui.components.basic import Button, Card, Label, Select, Toggle, toggle_row
from jarvis.ui.components.feedback import StatusPill
from jarvis.ui.context import UiContext
from jarvis.ui.pages.common import PageBase

LEVEL_TEXT = {1: "read only", 2: "can change things (asked)", 3: "can install (UAC)"}
RUN_STATUS = {"succeeded": "Done", "failed": "Failed", "cancelled": "Cancelled", "running": "Running",
              "queued": "Waiting", "pending": "Waiting", "timed_out": "Timed out", "interrupted": "Interrupted"}  # fmt: skip


class AgentsPage(PageBase):
    def __init__(self, ctx: UiContext) -> None:
        super().__init__("Agents", "Who does what. Each agent only gets the tools listed here, "
                         "and every action still goes through your permissions.")  # fmt: skip
        self.ctx = ctx
        self.orc = ctx.services.agents
        self._visible = False

        how = Card()
        hl = how.body  # Card has its own layout (Phase 17: a second one left every card empty)
        hl.addWidget(Label("How requests are handled", "heading"))
        row = QHBoxLayout()
        row.addWidget(Label("Routing", "secondary"))
        self.router = Select(
            [("keywords", "Keywords (instant)"), ("llm", "The model decides (slower)")]
        )
        self.router.setAccessibleName("Routing")
        self.router.currentIndexChanged.connect(self._router_changed)
        row.addWidget(self.router)
        row.addStretch(1)
        hl.addLayout(row)
        self.planner = Toggle("Plan requests that need several agents (shown before anything runs)")
        self.planner.toggled.connect(self._planner_changed)
        hl.addWidget(toggle_row(self.planner))
        self.body.addWidget(how)

        self.cards_box = QVBoxLayout()
        self.cards_box.setSpacing(8)
        self.body.addLayout(self.cards_box)
        self.cards: dict[str, tuple[StatusPill, Label, Toggle | None]] = {}
        for st in self.orc.registry.all_status():
            self._add_card(st)

        runs = Card()
        rl = runs.body
        top = QHBoxLayout()
        top.addWidget(Label("Recent plan runs", "heading"))
        top.addStretch(1)
        top.addWidget(Button("Refresh", "ghost", icon_name="refresh", on_click=self.refresh_runs))
        rl.addLayout(top)
        rl.addWidget(Label("Double-click a run to see its trace.", "muted"))
        self.runs = QTableWidget(0, 3)
        self.runs.setHorizontalHeaderLabels(["When", "Plan", "Result"])
        self.runs.verticalHeader().setVisible(False)
        self.runs.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.runs.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.runs.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.runs.setMinimumHeight(180)
        self.runs.setAccessibleName("Recent plan runs")
        self.runs.cellDoubleClicked.connect(self._open_trace)
        rl.addWidget(self.runs)
        self.body.addWidget(runs)
        self.run_ids: list[str] = []
        self._load_settings()
        ctx.bridge.event.connect(self._on_event)

    # -- agents -------------------------------------------------------------------------------------
    def _add_card(self, st) -> None:
        spec = st.spec
        card = Card()
        lay = card.body
        top = QHBoxLayout()
        top.addWidget(Label(spec.name, "heading"))
        pill = StatusPill()
        top.addWidget(pill)
        top.addStretch(1)
        switch = None
        if spec.id != "main":
            switch = Toggle("On")
            switch.setAccessibleName(f"{spec.name} on or off")
            switch.setChecked(spec.id not in self.orc.settings.disabled)
            switch.toggled.connect(lambda on, a=spec.id: self._switch(a, on))
            top.addWidget(switch)
        lay.addLayout(top)
        lay.addWidget(Label(spec.description, "secondary"))
        limits = (f"Model: {spec.model_profile} · {LEVEL_TEXT.get(int(spec.max_level), '')} · up to "
                  f"{spec.max_steps} steps, {spec.max_tool_calls} tool calls, {spec.wall_clock_s // 60} min")  # fmt: skip
        lay.addWidget(Label(limits, "muted"))
        tools = Label("", "muted")
        tools.setWordWrap(True)
        lay.addWidget(tools)
        self.cards_box.addWidget(card)
        self.cards[spec.id] = (pill, tools, switch)
        self._refresh_card(st)

    def _refresh_card(self, st) -> None:
        pill, tools, _switch = self.cards[st.spec.id]
        if st.enabled:
            pill.set_status("Available", "success")
        else:
            pill.set_status("Off", "neutral")
        pill.setToolTip(st.reason)
        names = st.tools
        shown = ", ".join(names[:12]) + (f" and {len(names) - 12} more" if len(names) > 12 else "")
        text = f"Tools ({len(names)}): {shown}" if names else "No tools available right now."
        if st.reason:
            text = f"{st.reason} {text}"
        tools.setText(text)
        tools.setToolTip("\n".join(names))

    def refresh_agents(self) -> None:
        for st in self.orc.registry.all_status():
            if st.spec.id in self.cards:
                self._refresh_card(st)

    def _switch(self, agent_id: str, on: bool) -> None:
        try:
            self.orc.set_enabled(agent_id, on)
        except Exception as exc:
            self.ctx.toast("Agents", str(exc), "warning")
        self.refresh_agents()

    # -- settings -------------------------------------------------------------------------------------
    def _load_settings(self) -> None:
        s = self.orc.settings
        self.router.blockSignals(True)
        self.router.setCurrentIndex(0 if s.router == "keywords" else 1)
        self.router.blockSignals(False)
        self.planner.blockSignals(True)
        self.planner.setChecked(s.planner)
        self.planner.blockSignals(False)

    def _router_changed(self) -> None:
        value = "keywords" if self.router.currentIndex() == 0 else "llm"
        self.orc.store.update({"agents": {"router": value}})

    def _planner_changed(self, on: bool) -> None:
        self.orc.store.update({"agents": {"planner": bool(on)}})

    # -- runs -------------------------------------------------------------------------------------------
    def refresh_runs(self) -> None:
        def show(snaps) -> None:
            self.runs.setRowCount(0)
            self.run_ids = []
            for s in snaps:
                r = self.runs.rowCount()
                self.runs.insertRow(r)
                self.runs.setItem(
                    r, 0, QTableWidgetItem(s.created_at.astimezone().strftime("%d %b %H:%M"))
                )
                self.runs.setItem(r, 1, QTableWidgetItem(s.title.removeprefix("Plan: ")))
                self.runs.setItem(
                    r, 2, QTableWidgetItem(RUN_STATUS.get(s.status.value, s.status.value))
                )
                self.run_ids.append(s.id)

        self.ctx.bridge.call(self.ctx.services.tasks.recent({"agent.run"}, 30), show)

    def _open_trace(self, row: int, _col: int) -> None:
        from jarvis.agents.trace import load_trace
        from jarvis.ui.components.trace_view import TraceDialog

        if 0 <= row < len(self.run_ids):
            rid = self.run_ids[row]
            self.ctx.bridge.call(load_trace(self.ctx.services.tasks, rid),
                                 lambda ev: TraceDialog(ev, "Plan trace", self).exec())  # fmt: skip

    def _on_event(self, ev: Event) -> None:
        if not self._visible:
            return
        if ev.topic == "capability.changed":
            self.refresh_agents()
        elif ev.topic.startswith("task.") and (ev.payload or {}).get("kind") == "agent.run":
            self.refresh_runs()

    def on_shown(self) -> None:
        self._visible = True
        self._load_settings()
        self.refresh_agents()
        self.refresh_runs()

    def on_hidden(self) -> None:
        self._visible = False

"""Phase 14 UI: the plan card (Run / Edit / Retry / Skip / Cancel / trace), live plan updates in
the chat, the trace viewer, and the Agents page with real services."""

from __future__ import annotations

import pytest

from jarvis.contracts.chat import MessageRecord
from jarvis.contracts.events import Event
from jarvis.core.clock import utc_now
from jarvis.ui.components.chat_view import MessageWidget
from jarvis.ui.components.plan_card import PlanCard
from jarvis.ui.components.trace_view import TraceDialog, describe

pytestmark = pytest.mark.ui

PLAN = {"goal": "Research and save", "requires_approval": True, "steps": [
    {"id": "s1", "description": "Search the web for PySide6 news", "agent_id": "research",
     "expected_tools": ["web.search"], "success_check": {"kind": "answer_nonempty", "value": ""}},
    {"id": "s2", "description": "Save the summary to notes.txt", "agent_id": "files",
     "expected_tools": ["fs.write_text"], "success_check": {"kind": "file_exists", "value": "C:/x/notes.txt"}},
]}  # fmt: skip


def visible(card: PlanCard) -> set[str]:
    return {k for k, b in card.btn.items() if b.isVisibleTo(card)}


def test_plan_card_states_and_edit(qtbot) -> None:
    clicks = []
    card = PlanCard(PLAN, {"status": "proposed"}, lambda a, k: clicks.append((a, k)))
    qtbot.addWidget(card)
    assert visible(card) == {"run", "edit", "cancel"} and card.pill.text() == "Waiting for you"
    card._click("edit")
    assert card.rows["s1"][0].isVisibleTo(card)
    card.rows["s1"][0].setChecked(False)
    card._click("run")
    assert clicks[-1] == ("run", ["s2"])  # only the kept step
    card.update_state({"status": "proposed"})
    card.rows["s2"][0].setChecked(False)
    assert not card.btn["run"].isEnabled()  # nothing left to run
    card.rows["s2"][0].setChecked(True)
    card.update_state({"status": "running", "run_id": "r1", "steps": {"s1": {"status": "done", "detail": "Found it."},
                                                                      "s2": {"status": "running"}}})  # fmt: skip
    assert visible(card) == {"cancel", "trace"} and card.btn["cancel"].text() == "Stop"
    assert card.rows["s1"][1].text() == "✓" and card.rows["s2"][1].text() == "◐"
    assert card.rows["s1"][2].text() == "Found it." and not card.rows["s1"][0].isVisibleTo(card)
    card.update_state({"status": "needs_user", "run_id": "r1", "failed_step": "s2",
                       "steps": {"s1": {"status": "done"}, "s2": {"status": "failed", "error": "You declined."}}})  # fmt: skip
    assert (
        visible(card) == {"retry", "skip", "cancel", "trace"}
        and card.pill.text() == "A step failed"
    )
    assert card.rows["s2"][2].text() == "You declined."
    card._click("skip")
    assert clicks[-1] == ("skip", None)
    card.update_state(
        {
            "status": "done",
            "run_id": "r1",
            "steps": {"s1": {"status": "done"}, "s2": {"status": "skipped"}},
        }
    )
    assert visible(card) == {"trace"} and card.rows["s2"][1].text() == "↷"


def test_trace_dialog_describes_events(qtbot) -> None:
    events = [
        {"task_id": "r", "task": "Plan: Research", "type": "plan.edited", "data": {"removed": ["s1"]}},
        {"task_id": "c", "task": "s2 · Files", "type": "step.started", "data": {"step": "s2", "agent": "files",
                                                                              "description": "Save"}},
        {"task_id": "c", "task": "s2 · Files", "type": "handoff", "data": {"to": "files", "context_items": 2,
                                                                         "untrusted": True}},
        {"task_id": "c", "task": "s2 · Files", "type": "tool.result", "data": {"tool": "fs.write_text",
                                                                             "status": "denied", "error": "You declined"}},
        {"task_id": "c", "task": "s2 · Files", "type": "verify", "data": {"ok": False, "method": "file_exists",
                                                                        "detail": "missing"}},
        {"task_id": "r", "task": "Plan: Research", "type": "limit", "data": {"reason": "8 steps"}},
    ]  # fmt: skip
    dlg = TraceDialog(events)
    qtbot.addWidget(dlg)
    assert dlg.tree.topLevelItemCount() == 2
    step = dlg.tree.topLevelItem(1)
    lines = [step.child(i).text(0) for i in range(step.childCount())]
    assert "Handed to files with 2 context items · includes untrusted content" in lines
    assert "fs.write_text → denied: You declined" in lines
    assert "Check (file_exists): failed — missing" in lines
    assert describe({"type": "route", "data": {"agent": "files", "groups": ["files"], "plan": False}}) == \
        "Routed to files (groups: files)"  # fmt: skip
    empty = TraceDialog([])
    qtbot.addWidget(empty)
    assert empty.tree.topLevelItem(0).text(0) == "No trace recorded for this run."


def test_message_widget_shows_plan_and_live_updates(desktop, qtbot) -> None:
    view = desktop.window.pages["assistant"].view
    view.conversation_id = "c1"
    record = MessageRecord(id="m1", conversation_id="c1", role="assistant", content="Here is my plan",
                           status="complete", created_at=utc_now(),
                           metadata={"plan": PLAN, "plan_state": {"status": "proposed"}})  # fmt: skip
    w: MessageWidget = view._add(record)
    assert w.plan_card is not None and w.plan_card.pill.text() == "Waiting for you"
    state = {"status": "running", "run_id": "r1", "steps": {"s1": {"status": "running"}}}
    view._on_event(Event(topic="agent.plan.updated", payload={"conversation_id": "c1", "message_id": "m1",
                                                              "plan": PLAN, "state": state}))  # fmt: skip
    assert w.plan_card.pill.text() == "Running" and view._plan_widget() is w
    # a tool card of the running plan lands on the plan's message
    view._on_event(Event(topic="tool.started", payload={"conversation_id": "c1", "call_id": "k1", "tool": "web.search",
                                                        "title": "Search the web"}))  # fmt: skip
    assert "k1" in w.action_cards
    view._on_event(Event(topic="agent.plan.updated", payload={"conversation_id": "c1", "message_id": "m1",
                                                              "plan": PLAN, "state": {**state, "status": "done"}}))  # fmt: skip
    assert view._plan_widget() is None and w.plan_card.pill.text() == "Done"


def test_agents_page_lists_agents_and_switches(desktop, qtbot) -> None:
    win = desktop.window
    page = win.pages["agents"]
    orc = desktop.services.agents
    assert set(page.cards) == set(orc.registry.specs)
    pill, tools, switch = page.cards["files"]
    assert pill.text() == "Available" and "fs.organize" in tools.toolTip()
    assert page.cards["main"][2] is None  # the main assistant cannot be switched off
    switch.setChecked(False)
    assert not orc.registry.enabled("files") and page.cards["files"][0].text() == "Off"
    assert "Turned off on the Agents page." in page.cards["files"][1].text()
    switch.setChecked(True)
    assert orc.registry.enabled("files")
    page.router.setCurrentIndex(1)
    assert orc.settings.router == "llm"
    page.router.setCurrentIndex(0)
    page.planner.setChecked(False)
    assert orc.settings.planner is False
    page.planner.setChecked(True)
    page.on_shown()
    qtbot.waitUntil(lambda: page.runs.rowCount() == 0, timeout=3000)

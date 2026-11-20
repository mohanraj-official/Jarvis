"""Tool use in the chat UI (prompt 06 §9): action cards, inline approval, undo, restore."""

from __future__ import annotations

import json
from collections import namedtuple
from pathlib import Path

import pytest
from PySide6.QtCore import Qt

from jarvis.brain.providers.fake import FakeProvider, FakeRuntime
from jarvis.contracts.llm import ChatRequest, ToolFunctionCall

pytestmark = pytest.mark.ui


def payload(content: str):
    """A tool result as the model sees it; untrusted results come wrapped (Phase 16)."""
    if content.startswith("<untrusted_content"):
        content = content.split("\n", 1)[1].rsplit("\n</untrusted_content>", 1)[0]
    return json.loads(content)


MODEL = "qwen3:4b-instruct"


@pytest.fixture
def tool_chat(desktop, qtbot, monkeypatch, tmp_path: Path):
    plenty = namedtuple("vm", "total available")(16 * 2**30, 12 * 2**30)
    monkeypatch.setattr("jarvis.brain.model_manager.psutil.virtual_memory", lambda: plenty)
    dl = tmp_path / "Downloads"
    dl.mkdir()
    for n in ("a.pdf", "b.jpg"):
        (dl / n).write_text(n, encoding="utf-8")
    kinds = {".pdf": "Documents", ".jpg": "Images"}

    def respond(req: ChatRequest):
        if "short titles" in req.messages[0].content:
            return '{"title": "Organise"}'
        step = sum(1 for m in req.messages if m.role == "assistant" and m.tool_calls)
        if step == 0:
            return [ToolFunctionCall(name="fs.list", arguments={"path": str(dl)})]
        if step == 1:
            listing = payload([m for m in req.messages if m.role == "tool"][-1].content)
            items = [{"source": str(dl / e["name"]), "target": str(dl / kinds[Path(e["name"]).suffix] / e["name"])}
                     for e in listing["entries"]]  # fmt: skip
            return [ToolFunctionCall(name="fs.move", arguments={"items": items})]
        return "Sorted 2 files."

    fake = FakeProvider(models={MODEL: ["completion", "tools"]}, responder=respond)
    mm = desktop.services.models
    mm.provider = fake
    mm.runtime = FakeRuntime("running")
    desktop.store.update({"models": {"profiles": {"balanced": MODEL}}})
    desktop.services.chat.idle_delay_s = 60
    desktop.bridge.call(mm.refresh()).result(5)
    desktop.bridge.call(
        desktop.services.security.add_workspace(str(tmp_path), "read_write", "Test")
    ).result(5)
    page = desktop.window.pages["assistant"]
    qtbot.waitUntil(lambda: page.composer.input.isEnabled(), timeout=3000)
    desktop.window.show()
    desktop.window.show_page("assistant")
    return desktop, page, dl


def test_cards_inline_approval_undo_and_restore(tool_chat, qtbot) -> None:
    desktop, page, dl = tool_chat
    page.view.send("Organise my Downloads folder by file type", [])
    qtbot.waitUntil(lambda: len(page.view.order) == 2, timeout=3000)
    answer = page.view.widgets[page.view.order[-1]]
    qtbot.waitUntil(lambda: any(c.approval_id for c in answer.action_cards.values()), timeout=5000)
    assert desktop.approvals.current is None  # shown inline, no separate window
    move = next(c for c in answer.action_cards.values() if c.approval_id)
    # Phase 16 (F-02): the move follows a folder listing, whose file names come from outside, so
    # only "allow once" is offered (no session/always grant derived from untrusted content)
    assert set(move.buttons) == {"allow_once", "deny"}
    assert "Move 2 item(s)" in move.approval_text.text()
    qtbot.mouseClick(move.buttons["allow_once"], Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: answer.record.status == "complete", timeout=5000)
    assert (dl / "Images" / "b.jpg").exists() and "Sorted 2 files." in answer.body.toPlainText()
    titles = [c.title.text() for c in answer.action_cards.values()]
    assert titles == ["List a folder", "Move files"]
    assert move.pill.text() == "Done" and move.undo_btn.isVisible()

    qtbot.mouseClick(move.undo_btn, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: desktop.approvals.current is not None, timeout=5000)  # undo: window
    dlg = desktop.approvals.current
    qtbot.mouseClick(dlg.buttons["allow_once"], Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: (dl / "a.pdf").exists() and (dl / "b.jpg").exists(), timeout=5000)

    cid = page.view.conversation_id
    page.view.set_conversation(None)
    page.open(cid)
    qtbot.waitUntil(lambda: len(page.view.order) == 2, timeout=3000)
    restored = page.view.widgets[page.view.order[-1]]
    assert [c.pill.text() for c in restored.action_cards.values()] == ["Done", "Done"]


def test_hidden_window_falls_back_to_the_dialog(tool_chat, qtbot) -> None:
    desktop, page, _dl = tool_chat
    page.view.send("Organise my Downloads folder by file type", [])
    qtbot.waitUntil(lambda: page.view.conversation_id is not None, timeout=3000)
    desktop.window.hide()
    qtbot.waitUntil(lambda: desktop.approvals.current is not None, timeout=6000)
    desktop.approvals.current._decide("deny")
    answer_id = page.view.order[-1]
    qtbot.waitUntil(lambda: page.view.widgets[answer_id].record.status == "complete", timeout=5000)

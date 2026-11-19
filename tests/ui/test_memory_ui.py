"""Phase 8 UI: Memory page (memories, suggestions, documents, search, delete-all), Projects page,
and the memory cards under a JARVIS answer."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import Qt

from jarvis.contracts.chat import MessageRecord
from jarvis.core.clock import utc_now
from jarvis.ui.components import feedback
from jarvis.ui.components.chat_view import MessageWidget
from jarvis.ui.components.memory_item import MemoryCard, MemoryDialog

pytestmark = pytest.mark.ui


def call(desktop, coro, timeout: float = 10):
    return desktop.bridge.call(coro).result(timeout)


def col0(table) -> list[str]:
    return [table.item(r, 0).text() for r in range(table.rowCount())]


def test_memory_page_lists_edits_and_accepts(desktop, qtbot, monkeypatch) -> None:
    mem = desktop.services.memory
    call(desktop, mem.add({"kind": "preference", "title": "Pandas",
                           "content": "I prefer pandas over polars"}, source="user"))  # fmt: skip
    s = call(desktop, mem.suggest({"kind": "fact", "title": "Laptop", "content": "Uses a Lenovo"}))
    win = desktop.window
    win.show()
    win.show_page("memory")
    page = win.pages["memory"]
    qtbot.waitUntil(lambda: page.memories.rowCount() == 1, timeout=5000)
    assert "Pandas: I prefer pandas over polars" in col0(page.memories)[0]
    assert not page.memories_empty.isVisible()
    qtbot.waitUntil(lambda: page.suggestions.rowCount() == 1, timeout=5000)
    qtbot.waitUntil(lambda: page.tabs.tabText(1) == "Suggestions (1)", timeout=5000)
    page.suggestions.selectRow(0)
    page.decide("accept")
    qtbot.waitUntil(lambda: page.memories.rowCount() == 2, timeout=5000)
    assert call(desktop, mem.get_suggestion(s.id)).status == "accepted"
    # filter and kind filter
    page.filter.set_text("lenovo")
    assert page.memories.rowCount() == 1
    page.filter.set_text("")
    # forget (confirmed)
    monkeypatch.setattr(feedback.ConfirmDialog, "exec", lambda self: 1)
    page.memories.selectRow(0)
    page.forget()
    qtbot.waitUntil(lambda: page.memories.rowCount() == 1, timeout=5000)


def test_memory_search_tab_and_delete_all(desktop, qtbot, monkeypatch) -> None:
    mem = desktop.services.memory
    call(desktop, mem.add({"kind": "fact", "title": "Bike", "content": "Rides a blue Hercules"},
                          source="user"))  # fmt: skip
    page = desktop.window.pages["memory"]
    desktop.window.show()
    desktop.window.show_page("memory")
    page.query.set_text("hercules")
    page.search()
    qtbot.waitUntil(lambda: page.results.count() == 1, timeout=5000)
    assert page.results.item(0).text().startswith("Memory · Bike")
    page.open_hit(page.results.item(0))
    assert page.tabs.currentIndex() == 0
    monkeypatch.setattr(feedback.ConfirmDialog, "exec", lambda self: 1)
    page.delete_all()
    qtbot.waitUntil(lambda: page.memories.rowCount() == 0, timeout=10_000)
    assert call(desktop, mem.list()) == []
    assert page.memories_empty.isVisible()


def test_documents_tab_indexes_an_authorised_folder(desktop, qtbot, tmp_path: Path) -> None:
    folder = tmp_path / "Notes"
    folder.mkdir()
    (folder / "a.md").write_text("The ferry leaves at nine.", encoding="utf-8")
    call(desktop, desktop.services.security.add_workspace(str(folder), "read"))
    page = desktop.window.pages["memory"]
    desktop.window.show()
    desktop.window.show_page("memory")
    page.tabs.setCurrentIndex(2)
    page.add_folder_path(str(folder))
    qtbot.waitUntil(lambda: page.folders.rowCount() == 1, timeout=5000)
    qtbot.waitUntil(
        lambda: (page.refresh() or True) and page.folders.item(0, 1).text() == "Up to date",
        timeout=10_000,
    )
    page.folders.selectRow(0)
    page.load_documents()
    qtbot.waitUntil(lambda: page.documents.rowCount() == 1, timeout=5000)
    assert page.documents.item(0, 1).text() == "Indexed"


def test_documents_tab_refuses_unauthorised_folder(desktop, qtbot, tmp_path: Path) -> None:
    toasts = []
    desktop.ctx.signals.toast.connect(lambda *a: toasts.append(a))
    page = desktop.window.pages["memory"]
    page.add_folder_path(str(tmp_path))
    qtbot.waitUntil(lambda: bool(toasts), timeout=5000)
    assert toasts[0][0] == "Folder not added" and "Permissions" in toasts[0][1]


def test_chat_memory_cards(desktop, qtbot, monkeypatch) -> None:
    mem = desktop.services.memory
    item = call(desktop, mem.add({"kind": "preference", "title": "Tea",
                                  "content": "Likes masala tea"}, source="user"))  # fmt: skip
    s = call(desktop, mem.suggest({"kind": "fact", "title": "City", "content": "Lives in Chennai"}))
    view = desktop.window.pages["assistant"].view
    record = MessageRecord(
        id="m1", conversation_id="c1", role="assistant", content="Noted.", status="complete",
        created_at=utc_now(),
        metadata={"memory": {
            "saved": [{"id": item.id, "kind": "preference", "title": "Tea",
                       "content": "Likes masala tea"}],
            "suggestions": [{"id": s.id, "kind": "fact", "title": "City",
                             "content": "Lives in Chennai"}],
        }},
    )  # fmt: skip
    w: MessageWidget = view._add(record)
    cards = w.memory_cards
    assert set(cards) == {item.id, s.id}
    saved, sug = cards[item.id], cards[s.id]
    assert saved.text.text() == "Preference: Likes masala tea"
    assert not sug.buttons["forget"].isVisibleTo(sug) and sug.buttons["accept"].isVisibleTo(sug)
    view._memory_action(sug, "accept")
    qtbot.waitUntil(lambda: not sug.suggestion, timeout=5000)
    assert sug.buttons["forget"].isVisibleTo(sug) and not sug.buttons["accept"].isVisibleTo(sug)
    assert len(call(desktop, mem.list())) == 2
    view._memory_action(saved, "forget")
    qtbot.waitUntil(lambda: saved.pill.text() == "Forgotten", timeout=5000)
    assert [m.title for m in call(desktop, mem.list())] == ["City"]
    # Edit through the dialog
    monkeypatch.setattr(MemoryDialog, "exec", lambda self: 1)
    monkeypatch.setattr(MemoryDialog, "values", lambda self: {"kind": "fact", "title": "City",
                                                              "content": "Lives in Madurai",
                                                              "pinned": False})  # fmt: skip
    view._memory_action(sug, "edit")
    qtbot.waitUntil(lambda: sug.text.text() == "Fact: Lives in Madurai", timeout=5000)
    # A re-opened conversation shows what already happened to each card.
    w2 = MessageWidget(record)
    view._check_memory_cards(list(w2.memory_cards.values()))
    qtbot.waitUntil(lambda: w2.memory_cards[item.id].pill.text() == "No longer saved", timeout=5000)
    assert w2.memory_cards[s.id].pill.text() == "Saved"


def test_memory_dialog_validation(qtbot) -> None:
    dlg = MemoryDialog()
    qtbot.addWidget(dlg)
    dlg._accept()
    assert dlg.error.text() == "Write what JARVIS should remember."
    dlg.content.setPlainText("Always answer briefly")
    dlg.kind.set_value("instruction")
    dlg._accept()
    assert dlg.values()["title"] == "Always answer briefly"
    assert "every chat" in dlg.kind_help.text()


def test_projects_page(desktop, qtbot, tmp_path: Path, monkeypatch) -> None:
    mem = desktop.services.memory
    folder = tmp_path / "Thesis"
    folder.mkdir()
    page = desktop.window.pages["projects"]
    desktop.window.show()
    desktop.window.show_page("projects")
    assert page.empty.isVisible()
    p = call(desktop, mem.create_project("Thesis", str(folder), "Fish behaviour"))
    monkeypatch.setattr(feedback.ConfirmDialog, "exec", lambda self: 1)
    page._offer_access(p)
    qtbot.waitUntil(
        lambda: any(w.path == str(folder)
                    for w in call(desktop, desktop.services.security.workspaces())),
        timeout=5000,
    )  # fmt: skip
    page.reload()
    qtbot.waitUntil(lambda: page.list.count() == 1, timeout=5000)
    page.list.setCurrentRow(0)
    assert page.title.text() == "Thesis" and "Fish behaviour" in page.notes.text()
    conv = call(desktop, desktop.services.chat.create("Chapter 1"))
    desktop.ctx.signals.conversation_selected.emit(conv.id)
    page.link_chat()
    qtbot.waitUntil(
        lambda: (
            page.chats.count() == 1 and page.chats.item(0).data(Qt.ItemDataRole.UserRole) == conv.id
        ),
        timeout=5000,
    )
    page.delete_project()
    qtbot.waitUntil(lambda: page.list.count() == 0, timeout=5000)
    assert call(desktop, desktop.services.chat.get(conv.id)).title == "Chapter 1"


def test_memory_card_standalone(qtbot) -> None:
    acts = []
    card = MemoryCard({"id": "x", "kind": "instruction", "content": "Be brief"}, suggestion=True,
                      on_action=lambda c, a: acts.append(a))  # fmt: skip
    qtbot.addWidget(card)
    card.buttons["reject"].click()
    assert acts == ["reject"]
    card.set_state("rejected")
    assert card.pill.text() == "Not remembered"
    assert not any(b.isVisibleTo(card) for b in card.buttons.values())

"""Tool router (ADR-027): small, relevant tool groups per request; none for plain chat."""

from __future__ import annotations

from pathlib import Path

import pytest

from jarvis.agents.router import route
from jarvis.tools.builtin import builtin_tools
from jarvis.tools.builtin.web import web_tools
from jarvis.tools.limits import Limits
from jarvis.tools.undo import UndoStore

pytestmark = pytest.mark.unit
AVAILABLE = {
    t.spec.name
    for t in builtin_tools(
        Limits(),
        undo=UndoStore(None),
        guard=object(),
        procs=object(),
        templates={},
        elevation=object(),
    )
}
AVAILABLE |= {t.spec.name for t in web_tools(None, Path("."), Path("."))}


@pytest.mark.parametrize(
    "text,must,must_not",
    [
        ("Organise the files in C:\\x into subfolders by file type.", {"fs.list", "fs.move"},
         {"fs.create_dir", "uia.type_text", "fs.delete_permanent"}),
        ("How much disk space and RAM am I using?", {"sys.info"}, {"fs.move"}),
        ("Open VS Code and Chrome", {"apps.launch"}, {"fs.delete"}),
        ("Create a folder called Tax 2026 in Documents", {"fs.create_dir"}, set()),
        ("Type hello into the Notepad window", {"uia.type_text"}, set()),
        ("Install 7-Zip", {"elevated.winget_install", "cmd.run_template"}, set()),
        ("Delete the temp files in project X", {"fs.search", "fs.delete"}, {"fs.delete_permanent"}),
        ("Permanently delete old.log", {"fs.delete_permanent"}, set()),
        ("Search the web for the latest PySide6 release notes", {"web.search", "web.read"}, {"fs.search", "fs.move"}),
        ("Find the PDF files in my Documents", {"fs.search"}, set()),
    ],
)  # fmt: skip
def test_requests_get_relevant_tools(text: str, must: set[str], must_not: set[str]) -> None:
    _groups, names = route(text, AVAILABLE)
    assert must <= set(names), names
    assert not (must_not & set(names)), names
    assert len(names) <= 16


@pytest.mark.parametrize(
    "text", ["What is a CPU?", "Tell me a joke", "Summarise the French revolution"]
)
def test_plain_chat_gets_no_tools(text: str) -> None:
    assert route(text, AVAILABLE) == ([], [])


def test_only_available_tools_are_offered() -> None:
    assert route("open notepad", {"apps.launch"}) == (["apps"], ["apps.launch"])

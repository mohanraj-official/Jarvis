"""Phase 11 UI: Code page (workspaces, overview, patches list, console) and the diff viewer
(per-file accept, colouring, apply / reject signals)."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import Qt

from jarvis.dev import patches as pt
from jarvis.ui.components.diff_view import DiffView

pytestmark = pytest.mark.ui
SRC = "def add(a, b):\n    return a - b\n"


def call(desktop, coro, timeout: float = 15):
    return desktop.bridge.call(coro).result(timeout)


def test_code_page_lists_workspaces_and_overview(desktop, qtbot, tmp_path: Path) -> None:
    proj = tmp_path / "calc"
    proj.mkdir()
    (proj / "calc.py").write_text(SRC, encoding="utf-8")
    dev = desktop.services.dev
    call(desktop, dev.register(str(proj), "calc"))
    win = desktop.window
    win.show()
    win.show_page("code")
    page = win.pages["code"]
    qtbot.waitUntil(lambda: page.list.count() == 1, timeout=5000)
    assert "calc" in page.list.item(0).text() and not page.empty.isVisible()
    qtbot.waitUntil(lambda: "Project calc" in page.overview.text(), timeout=5000)
    assert "Not a git repository" in page.git.text() or "branch" in page.git.text()
    prop = call(desktop, dev.propose("calc", edits=[{"path": "calc.py", "find": "a - b", "replace": "a + b"}],
                                     summary="Fix add"))  # fmt: skip
    qtbot.waitUntil(lambda: page.patches.count() == 1, timeout=5000)
    assert "[proposed] Fix add" in page.patches.item(0).text()
    page._apply(prop.id, ["calc.py"])
    qtbot.waitUntil(lambda: "a + b" in (proj / "calc.py").read_text(), timeout=5000)
    qtbot.waitUntil(lambda: "[applied]" in page.patches.item(0).text(), timeout=5000)
    desktop.services.bus.publish(
        "dev.run.output", {"run": "r", "lines": ["collected 2 items", "2 passed"]}
    )
    qtbot.waitUntil(lambda: "2 passed" in page.console.toPlainText(), timeout=3000)
    assert "Not connected" in page.gh_status.text() or "Connected" in page.gh_status.text()


def test_diff_view_per_file_accept(qtbot, tmp_path: Path) -> None:
    root = tmp_path / "p"
    root.mkdir()
    (root / "calc.py").write_text(SRC, encoding="utf-8")
    files = pt.build_changes_from_edits(root, [{"path": "calc.py", "find": "a - b", "replace": "a + b"},
                                               {"path": "README.md", "content": "# P\n"}])  # fmt: skip
    prop = pt.PatchProposal("abc", "ws", str(root), "Two files", files)
    dlg = DiffView(prop)
    qtbot.addWidget(dlg)
    assert dlg.files.count() == 2 and "-    return a - b" in dlg.diff.toPlainText()
    dlg.files.setCurrentRow(1)
    assert "+# P" in dlg.diff.toPlainText()
    dlg.files.item(1).setCheckState(Qt.CheckState.Unchecked)
    got = []
    dlg.apply_requested.connect(lambda pid, f: got.append((pid, f)))
    dlg._apply()
    assert got == [("abc", ["calc.py"])]
    rejected = []
    dlg2 = DiffView(prop)
    qtbot.addWidget(dlg2)
    dlg2.reject_requested.connect(rejected.append)
    dlg2._reject()
    assert rejected == ["abc"]
    prop.status = "applied"
    dlg3 = DiffView(prop)
    qtbot.addWidget(dlg3)
    assert not dlg3.apply_btn.isEnabled()

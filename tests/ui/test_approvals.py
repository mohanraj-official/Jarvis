"""Approval dialog, Permissions and Activity pages, Run-tool panel and first-run locations
dialog, against the real executor and security core (prompt 05 §14, docs/13 §4.4/§4.7)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from PySide6.QtCore import Qt

from jarvis.contracts.approvals import ApprovalRequest
from jarvis.contracts.tools import (
    ActionPreview,
    ExecutionContext,
    PreviewItem,
    ToolCall,
    TrustLevel,
)
from jarvis.security.service import SuggestedLocation
from jarvis.ui.components.approval_dialog import ApprovalDialog
from jarvis.ui.components.locations_dialog import LocationsDialog

pytestmark = pytest.mark.ui


def request(**kw) -> ApprovalRequest:
    now = datetime.now(UTC)
    base = dict(
        id="a1", call_id="c1", tool="fs.delete", title="Move a file to the Recycle Bin", level=2,
        risks=["destructive"], allowed_decisions=["allow_once", "allow_session", "deny"],
        requested_at=now, expires_at=now + timedelta(minutes=5),
        preview=ActionPreview(summary="Delete 1 file", items=[PreviewItem(action="delete", source="C:\\a.txt")]),
    )  # fmt: skip
    base.update(kw)
    return ApprovalRequest(**base)


def test_dialog_offers_only_allowed_buttons_and_deny_is_default(qtbot) -> None:
    dlg = ApprovalDialog(request())
    qtbot.addWidget(dlg)
    dlg.show()
    assert set(dlg.buttons) == {"allow_once", "allow_session"}  # no "Always" for destructive
    assert dlg.deny_btn.isDefault() and not any(b.isDefault() for b in dlg.buttons.values())
    assert dlg.items.count() == 1 and "C:\\a.txt" in dlg.items.item(0).text()
    assert "Denied automatically in 4:5" in dlg.countdown.text()
    got = []
    dlg.decided.connect(lambda i, d: got.append(d))
    dlg.buttons["allow_once"].setFocus()
    qtbot.keyClick(dlg, Qt.Key.Key_Return)  # Enter never approves a destructive action
    assert got == []
    qtbot.mouseClick(dlg.buttons["allow_once"], Qt.MouseButton.LeftButton)
    assert got == ["allow_once"]


def test_escape_and_close_mean_deny(qtbot) -> None:
    for action in ("escape", "close"):
        dlg = ApprovalDialog(request(id=action))
        qtbot.addWidget(dlg)
        got = []
        dlg.decided.connect(lambda i, d, got=got: got.append(d))
        dlg.show()
        if action == "escape":
            qtbot.keyClick(dlg, Qt.Key.Key_Escape)
        else:
            dlg.close()
        assert got == ["deny"]


def test_untrusted_source_banner_and_labelled_rationale(qtbot) -> None:
    dlg = ApprovalDialog(request(untrusted_sources=["https://evil.example"], rationale="Clean up",
                                 user_intent="tidy my downloads"))  # fmt: skip
    qtbot.addWidget(dlg)
    assert "evil.example" in dlg.untrusted.text.text()
    texts = [w.text() for w in dlg.findChildren(type(dlg.countdown))]
    assert "JARVIS's reason" in texts and "You asked" in texts


@pytest.fixture
def area(desktop, tmp_path: Path):
    docs = tmp_path / "Docs"
    docs.mkdir()
    (docs / "notes.txt").write_text("hello", encoding="utf-8")
    other = tmp_path / "Other"
    other.mkdir()
    (other / "x.txt").write_text("outside", encoding="utf-8")
    return docs, other


def test_outside_read_shows_dialog_and_allow_once_runs(desktop, qtbot, area) -> None:
    _docs, other = area
    desktop.window.show()
    call = ToolCall(tool="fs.read_text", args={"path": str(other / "x.txt")})
    fut = desktop.bridge.call(desktop.services.executor.execute(call, ExecutionContext()))
    qtbot.waitUntil(lambda: desktop.approvals.current is not None, timeout=5000)
    dlg = desktop.approvals.current
    assert set(dlg.buttons) == {"allow_once"}  # outside authorised folders: no grants offered
    assert "is not in an authorised location" in dlg.req.args_summary["why"]
    qtbot.mouseClick(dlg.buttons["allow_once"], Qt.MouseButton.LeftButton)
    qtbot.waitUntil(fut.done, timeout=5000)
    result = fut.result()
    assert (
        result.status == "ok"
        and result.output["text"] == "outside"
        and result.decision == "approved"
    )
    assert result.trust is TrustLevel.UNTRUSTED


def test_dialog_closes_when_the_call_is_cancelled(desktop, qtbot, area) -> None:
    _docs, other = area
    desktop.window.show()
    call = ToolCall(tool="fs.read_text", args={"path": str(other / "x.txt")})
    fut = desktop.bridge.call(desktop.services.executor.execute(call, ExecutionContext()))
    qtbot.waitUntil(lambda: desktop.approvals.current is not None, timeout=5000)
    desktop.runtime.loop.call_soon_threadsafe(
        lambda: [t.cancel() for t in _executor_tasks(desktop)]
    )
    qtbot.waitUntil(lambda: desktop.approvals.current is None, timeout=5000)
    qtbot.waitUntil(fut.done, timeout=5000)


def _executor_tasks(desktop):
    import asyncio

    return [t for t in asyncio.all_tasks(desktop.runtime.loop) if "execute" in repr(t.get_coro())]


def test_permissions_page_add_toggle_remove_location(desktop, qtbot, area) -> None:
    docs, _ = area
    page = desktop.window.pages["permissions"]
    desktop.window.show_page("permissions")
    page.add_path(str(docs), "read")
    qtbot.waitUntil(lambda: page.locations.rowCount() == 1, timeout=3000)
    assert page.locations.item(0, 2).text() == "Read only"
    page.locations.selectRow(0)
    page.toggle_access()
    qtbot.waitUntil(lambda: page.locations.item(0, 2).text() == "Read and change", timeout=3000)
    page.add_path("C:\\Windows", "read")  # protected: refused with a toast, not added
    qtbot.wait(300)
    assert page.locations.rowCount() == 1
    page.locations.selectRow(0)
    page.remove_folder()
    qtbot.waitUntil(lambda: page.locations.rowCount() == 0, timeout=3000)
    assert page.rules.rowCount() == len(desktop.services.security.loaded.policy.tools)
    assert desktop.services.security.loaded.checksum[:12] in page.checksum.text()


def test_activity_page_lists_calls_and_verifies_audit(desktop, qtbot, area) -> None:
    docs, _ = area
    sec = desktop.services.security
    desktop.bridge.call(sec.add_workspace(str(docs), "read")).result(5)
    call = ToolCall(tool="fs.list", args={"path": str(docs)})
    assert desktop.bridge.call(desktop.services.executor.execute(call)).result(10).status == "ok"
    page = desktop.window.pages["activity"]
    desktop.window.show()
    desktop.window.show_page("activity")
    qtbot.waitUntil(lambda: page.table.rowCount() >= 1, timeout=3000)
    assert page.table.item(0, 1).text() == "fs.list" and page.table.item(0, 2).text() == "Done"
    page.table.selectRow(0)
    qtbot.waitUntil(lambda: "Audit entries" in page.detail.toPlainText(), timeout=3000)
    assert "tool.call" in page.detail.toPlainText()
    page.verify()
    qtbot.waitUntil(lambda: page.verify_pill.text().startswith("Intact"), timeout=3000)
    page.status.set_value("denied")
    qtbot.waitUntil(lambda: page.table.rowCount() == 0 and page.empty.isVisible(), timeout=3000)


def test_run_tool_panel_runs_sys_info_through_executor(desktop, qtbot) -> None:
    page = desktop.window.pages["settings"]
    assert not page.run_tool.isVisibleTo(page)  # off by default
    page.dev_tools.setChecked(True)
    assert page.run_tool.isVisibleTo(page)
    panel = page.run_tool
    panel.tool.set_value("sys.info")
    assert panel.args.toPlainText().strip() == "{}"
    panel.run()
    qtbot.waitUntil(lambda: '"status": "ok"' in panel.output.toPlainText(), timeout=10_000)
    assert "memory_total_gb" in panel.output.toPlainText()
    panel.args.setPlainText("{not json")
    panel.run()
    assert panel.output.toPlainText().startswith("Invalid JSON")


def test_locations_dialog_offers_existing_folders_only(qtbot, tmp_path: Path) -> None:
    real = tmp_path / "Real"
    real.mkdir()
    dlg = LocationsDialog([
        SuggestedLocation("Real", str(real), "read", True),
        SuggestedLocation("Missing", str(tmp_path / "nope"), "read", False),
    ])  # fmt: skip
    qtbot.addWidget(dlg)
    assert len(dlg.boxes) == 1 and [s.label for s in dlg.chosen()] == ["Real"]
    dlg.boxes[0][0].setChecked(False)
    assert dlg.chosen() == []

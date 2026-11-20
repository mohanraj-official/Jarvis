"""Phase 16 UI: emergency stop (banner with Resume, tray item, everything blocked until Resume),
the audit "Verify integrity" result dialog, and the policy's last change on Permissions."""

from __future__ import annotations

import asyncio

import pytest

from jarvis.contracts.errors import JarvisError
from jarvis.contracts.tasks import TaskSpec

pytestmark = pytest.mark.ui


def test_emergency_stop_banner_and_resume(desktop, qtbot) -> None:
    services = desktop.services

    async def forever(ctx):
        await asyncio.sleep(60)

    h = desktop.bridge.call(
        services.tasks.submit(TaskSpec(kind="t.long", title="Long job"), forever)
    ).result(5)
    assert desktop.tray.act_stop.text().startswith("Emergency stop")
    desktop.emergency_stop()
    assert services.stop.active and desktop._stop_banner is not None
    qtbot.waitUntil(lambda: services.tasks.get(h.id).status.value == "cancelled", timeout=3000)
    with pytest.raises(JarvisError, match="Emergency stop is on"):
        desktop.bridge.call(services.tasks.submit(TaskSpec(kind="t.x", title="x"), forever)).result(
            5
        )
    desktop.resume_after_stop()
    qtbot.waitUntil(lambda: desktop._stop_banner is None and not services.stop.active, timeout=3000)
    ok = desktop.bridge.call(
        services.tasks.submit(TaskSpec(kind="t.ok", title="ok"), lambda c: asyncio.sleep(0))
    ).result(5)
    assert desktop.bridge.call(ok.wait()).result(5).status.value == "succeeded"


def test_verify_integrity_dialog(desktop, qtbot) -> None:
    page = desktop.window.pages["activity"]
    page.verify()
    qtbot.waitUntil(lambda: getattr(page, "result_dialog", None) is not None, timeout=5000)
    assert page.result_dialog.windowTitle() == "Audit log intact"
    assert "entries were checked" in page.result_dialog.text()
    page.result_dialog.close()


def test_permissions_page_shows_last_policy_change(desktop, qtbot) -> None:
    page = desktop.window.pages["permissions"]
    page.reload()
    qtbot.waitUntil(lambda: page.policy_change.text() != "Last change: checking…", timeout=5000)
    assert page.policy_change.text().startswith("Last change:")

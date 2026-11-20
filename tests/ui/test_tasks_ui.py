"""Phase 15 UI: Tasks page (Running / Queued / History, filters, bulk cancel, detail drawer with
Start anyway / Retry, time left), notifications (Do Not Disturb, click opens the task), and the
System Monitor's background-task panel. Real services; resources mocked for the policy."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from jarvis.contracts.errors import ErrorCode, JarvisError
from jarvis.contracts.tasks import TaskSnapshot, TaskSpec, TaskState
from jarvis.tasks.policy import Resources
from jarvis.ui.pages.tasks import eta_text

pytestmark = pytest.mark.ui
S = TaskState


def submit(desktop, spec: TaskSpec, fn):
    return desktop.bridge.call(desktop.services.tasks.submit(spec, fn)).result(5)


def test_eta_after_ten_percent() -> None:
    start = datetime(2026, 11, 20, 10, 0, tzinfo=UTC)
    snap = TaskSnapshot(id="t", kind="k", title="x", status=S.RUNNING, resource_class="io", priority=50,
                        requested_by="user", created_at=start, started_at=start, progress=0.05)  # fmt: skip
    now = start + timedelta(seconds=30)
    assert eta_text(snap, now) == "30s"  # under 10 %: no estimate yet
    snap = snap.model_copy(update={"progress": 0.25})
    assert eta_text(snap, now) == "30s · about 1m 30s left"


def test_tabs_start_anyway_and_bulk_cancel(desktop, qtbot) -> None:
    page = desktop.window.pages["tasks"]
    tasks = desktop.services.tasks
    tasks.policy.read = lambda: Resources(10.0, False, 8.0, 16.0)  # low battery, unplugged

    async def forever(ctx):
        ctx.progress(0.5, "half way")
        await asyncio.sleep(60)

    heavy = submit(desktop, TaskSpec(kind="test.heavy", title="Background heavy job", resource_class="cpu_heavy",
                                     priority=30), forever)  # fmt: skip
    a = submit(desktop, TaskSpec(kind="test.a", title="Job A"), forever)
    b = submit(desktop, TaskSpec(kind="test.b", title="Job B"), forever)
    qtbot.waitUntil(
        lambda: heavy.id in page.queued.rows and {a.id, b.id} <= set(page.running.rows),
        timeout=5000,
    )
    row = page.queued.rows[heavy.id]
    qtbot.waitUntil(lambda: row.pill.text() == "Waiting", timeout=3000)
    assert "battery at 10 %" in row.message.text() and page.tabs.tabText(1) == "Queued (1)"
    page.show_detail(heavy.id)
    assert page.detail.btn["start_anyway"].isVisibleTo(page.detail)
    page.detail.btn["start_anyway"].click()
    qtbot.waitUntil(lambda: heavy.id in page.running.rows, timeout=5000)
    # bulk cancel: select two running tasks
    page.running.rows[a.id].check.setChecked(True)
    page.running.rows[b.id].check.setChecked(True)
    assert page.bulk_btn.text() == "Cancel selected (2)" and page.bulk_btn.isVisibleTo(page)
    page.bulk_btn.click()
    qtbot.waitUntil(lambda: {a.id, b.id} <= set(page.history.rows), timeout=5000)
    assert page.history.rows[a.id].pill.text() == "Cancelled"
    desktop.bridge.call(tasks.cancel(heavy.id)).result(5)


def test_retry_filters_and_detail(desktop, qtbot) -> None:
    page = desktop.window.pages["tasks"]
    tasks = desktop.services.tasks
    tries = {"n": 0}

    async def flaky(ctx):
        tries["n"] += 1
        if tries["n"] == 1:
            raise JarvisError.of(ErrorCode.TIMEOUT, "The server was busy.", hint="Try again in a minute.",
                                 retryable=True)  # fmt: skip
        return {"outputs": ["C:/x/out.txt"]}

    async def resumer(snap, cp):
        return flaky

    tasks.register_resumer("test.flaky", resumer)
    h = submit(desktop, TaskSpec(kind="test.flaky", title="Flaky upload"), flaky)
    qtbot.waitUntil(lambda: h.id in page.history.rows and page.history.rows[h.id].pill.text() == "Timed out",
                    timeout=5000)  # fmt: skip
    page.show_detail(h.id)
    assert "Try again in a minute." in page.detail.outcome.text()
    assert page.detail.btn["retry"].isVisibleTo(page.detail)
    page.detail.btn["retry"].click()
    qtbot.waitUntil(lambda: page.history.rows.get(h.id) is not None
                    and page.history.rows[h.id].pill.text() == "Succeeded", timeout=5000)  # fmt: skip
    assert page.history.rows[h.id].snap.attempt == 2
    page.show_detail(h.id)
    qtbot.waitUntil(lambda: "retried (attempt 2)" in page.detail.events.text(), timeout=3000)
    assert "C:/x/out.txt" in page.detail.outcome.text()
    # filters
    page.status_filter.setCurrentIndex(2)  # "Failed": a succeeded retry is not listed
    assert page.history.rows[h.id].isHidden()
    page.status_filter.setCurrentIndex(0)
    page.search.input.setText("no such task")
    assert page.history.rows[h.id].isHidden()
    page.search.input.setText("FLAKY")
    assert not page.history.rows[h.id].isHidden()


def test_notifications_respect_notify_and_dnd_and_open_the_task(
    desktop, qtbot, monkeypatch
) -> None:
    win = desktop.window
    toasts, trays = [], []
    desktop.ctx.signals.toast.connect(lambda *a: toasts.append(a))
    monkeypatch.setattr(desktop.tray, "notify", lambda *a, **k: trays.append((a, k)))

    async def ok(ctx):
        return {"done": True}

    async def bad(ctx):
        raise JarvisError.of(ErrorCode.EXTERNAL, "Disk full.")

    win.show()
    submit(desktop, TaskSpec(kind="t.quiet", title="Quiet", notify="never"), bad)
    submit(desktop, TaskSpec(kind="t.loud", title="Loud download", notify="always"), ok)
    qtbot.waitUntil(lambda: any(t[0] == "Done: Loud download" for t in toasts), timeout=5000)
    assert not any("Quiet" in t[0] for t in toasts)
    # window hidden → Windows notification, except with Do Not Disturb
    win.hide()
    f = submit(desktop, TaskSpec(kind="t.fail", title="Failing job"), bad)
    qtbot.waitUntil(lambda: bool(trays), timeout=5000)
    assert trays[-1][0][0] == "Task failed: Failing job" and trays[-1][1]["task_id"] == f.id
    desktop.store.update({"tasks": {"do_not_disturb": True}})
    submit(desktop, TaskSpec(kind="t.fail2", title="Second failure"), bad)
    qtbot.wait(500)
    assert len(trays) == 1  # quiet
    desktop.store.update({"tasks": {"do_not_disturb": False}})
    # clicking the notification opens that task's details
    desktop.open_task(f.id)
    page = win.pages["tasks"]
    qtbot.waitUntil(lambda: page.detail.isVisible() and page._detail_id == f.id, timeout=5000)


def test_monitor_shows_background_task_policy(desktop, qtbot) -> None:
    page = desktop.window.pages["monitor"]
    page.refresh()
    qtbot.waitUntil(lambda: bool(page.policy_status.text()), timeout=8000)
    assert (
        "Heavy background tasks" in page.policy_status.text()
        or "policy is off" in page.policy_status.text()
    )
    assert "20 %" in page.policy_rules.text() and "1.5 GB" in page.policy_rules.text()


def test_history_list_stays_bounded(desktop, qtbot, monkeypatch) -> None:
    """Phase 17 soak test: every finished task added a row for good (~360 MB an hour under a
    busy workload). Only the newest HISTORY_ROWS stay on screen; the one open in the detail
    drawer is kept."""
    import jarvis.ui.pages.tasks as tasks_page

    monkeypatch.setattr(tasks_page, "HISTORY_ROWS", 5)
    page = desktop.window.pages["tasks"]

    async def quick(_ctx):
        return {}

    first = submit(desktop, TaskSpec(kind="test.quick", title="Quick 0"), quick)
    qtbot.waitUntil(lambda: first.id in page.history.rows, timeout=5000)
    page.show_detail(first.id)
    last = None
    for i in range(1, 12):
        last = submit(desktop, TaskSpec(kind="test.quick", title=f"Quick {i}"), quick)
    qtbot.waitUntil(lambda: last.id in page.history.rows, timeout=5000)
    assert len(page.history.rows) <= 6  # 5 newest + the one being looked at
    assert first.id in page.history.rows and last.id in page.history.rows

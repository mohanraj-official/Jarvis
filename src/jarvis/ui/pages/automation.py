"""Automation page (prompt 07 §9): the JARVIS browser session and recent web actions."""

from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import QHBoxLayout, QListWidget

from jarvis.contracts.events import Event
from jarvis.core.clock import from_iso
from jarvis.ui.components.basic import Button, Card, Label
from jarvis.ui.components.feedback import StatusPill
from jarvis.ui.context import UiContext
from jarvis.ui.pages.common import PageBase

STATUS_TEXT = {
    "ok": "Done",
    "denied": "Not done",
    "error": "Failed",
    "cancelled": "Cancelled",
    "timeout": "Timed out",
    "running": "Running",
}


class AutomationPage(PageBase):
    def __init__(self, ctx: UiContext) -> None:
        super().__init__(
            "Automation",
            "The JARVIS browser window: its own profile, separate from your Chrome and Edge.",
        )
        self.ctx = ctx
        self.browser = ctx.services.browser

        session = Card()
        top = QHBoxLayout()
        top.addWidget(Label("Browser", "heading"))
        top.addStretch(1)
        self.state = StatusPill("Closed", "neutral")
        top.addWidget(self.state)
        self.close_btn = Button("Close browser", "secondary", on_click=self.close_browser)
        top.addWidget(self.close_btn)
        session.body.addLayout(top)
        self.detail = Label("", "secondary")
        self.detail.setWordWrap(True)
        session.body.addWidget(self.detail)
        session.body.addWidget(Label("Sites visited this session", "muted"))
        self.domains = QListWidget()
        self.domains.setMaximumHeight(140)
        session.body.addWidget(self.domains)
        session.body.addWidget(Label("Blocked by the web policy", "muted"))
        self.blocked = QListWidget()
        self.blocked.setMaximumHeight(100)
        session.body.addWidget(self.blocked)
        session.body.addWidget(
            Label(
                "Banking, payment and account-security sites are read-only for JARVIS; it never "
                "fills passwords or payment details and never pays or orders. Rules: "
                "config/web_policy.toml.",
                "muted",
            )
        )
        self.body.addWidget(session)

        recent = Card()
        recent.body.addWidget(Label("Recent web actions", "heading"))
        self.actions = QListWidget()
        self.actions.setMinimumHeight(200)
        recent.body.addWidget(self.actions)
        self.empty = Label(
            "No web actions yet. Ask JARVIS to search the web or open a page.", "muted"
        )
        recent.body.addWidget(self.empty)
        self.body.addWidget(recent)

        ctx.bridge.event.connect(self._on_event)
        self._visible = False
        self.refresh()

    def refresh(self) -> None:
        st = self.browser.status()
        if st["running"]:
            self.state.set_status(f"Open · {st['channel']}", "success")
            self.detail.setText(st["url"] or "No page open")
        else:
            self.state.set_status("Closed", "neutral")
            self.detail.setText(
                "Opens when JARVIS needs it; closes after "
                f"{self.browser.settings.idle_close_min} idle minutes."
            )
        self.close_btn.setEnabled(st["running"])
        self.domains.clear()
        self.domains.addItems(st["domains_seen"])
        self.blocked.clear()
        self.blocked.addItems(st["blocked"])
        self.ctx.bridge.call(
            self.ctx.services.security.recent_calls(limit=200, query="web."), self._show_actions
        )

    def _show_actions(self, rows: list[dict[str, Any]]) -> None:
        rows = [r for r in rows if r["tool"].startswith("web.")][:50]
        self.actions.clear()
        for r in rows:
            when = from_iso(r["started_at"]).astimezone().strftime("%d %b %H:%M")
            self.actions.addItem(
                f"{when}  {r['tool']}  ·  {STATUS_TEXT.get(r['status'], r['status'])}"
            )
        self.empty.setVisible(not rows)

    def close_browser(self) -> None:
        self.ctx.bridge.call(self.browser.close(), lambda _r: self.refresh())

    def _on_event(self, ev: Event) -> None:
        if self._visible and ev.topic in ("browser.state", "web.domain", "tool.completed"):
            self.refresh()

    def on_shown(self) -> None:
        self._visible = True
        self.refresh()

    def on_hidden(self) -> None:
        self._visible = False

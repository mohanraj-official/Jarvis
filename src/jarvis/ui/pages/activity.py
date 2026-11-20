"""Activity page (FR-SEC-009, docs/13 §4.7): every tool call with its decision and outcome,
searchable and filterable, with the audit entries behind it and an integrity check of the
hash-chained audit log."""

from __future__ import annotations

import json
from typing import Any

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QPlainTextEdit,
    QTableWidget,
    QTableWidgetItem,
)

from jarvis.contracts.events import Event
from jarvis.core.clock import from_iso
from jarvis.ui.components.basic import Button, Card, Label, Select, TextField
from jarvis.ui.components.feedback import StatusPill
from jarvis.ui.context import UiContext
from jarvis.ui.pages.common import PageBase

STATUS = [
    ("", "Any result"),
    ("ok", "Done"),
    ("denied", "Denied"),
    ("error", "Failed"),
    ("cancelled", "Cancelled"),
    ("timeout", "Timed out"),
    ("running", "Running"),
]
LEVELS = [("", "Any level"), ("1", "Read only"), ("2", "Changes"), ("3", "Administrator")]
DECISION = {
    "auto_allowed": "Allowed by policy",
    "approved": "You approved",
    "denied_policy": "Blocked by policy",
    "rejected_user": "You declined",
    "timed_out_approval": "No answer (denied)",
    None: "—",
}
STATUS_TEXT = dict(STATUS)


class ActivityPage(PageBase):
    def __init__(self, ctx: UiContext) -> None:
        super().__init__("Activity", "Everything JARVIS did or tried to do, newest first.")
        self.ctx = ctx
        self.security = ctx.services.security
        self.rows: list[dict[str, Any]] = []

        filters = QHBoxLayout()
        self.search = TextField(placeholder="Search actions and details")
        self.search.input.setAccessibleName("Search activity")
        self.status = Select(STATUS)
        self.status.setAccessibleName("Result filter")
        self.level = Select(LEVELS)
        self.level.setAccessibleName("Level filter")
        filters.addWidget(self.search, 1)
        filters.addWidget(self.status)
        filters.addWidget(self.level)
        self.body.addLayout(filters)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["When", "Action", "Result", "Decision", "Time"])
        self.table.verticalHeader().setVisible(False)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for i in (0, 2, 3, 4):
            header.setSectionResizeMode(i, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setMinimumHeight(280)
        self.table.itemSelectionChanged.connect(self._show_detail)
        self.body.addWidget(self.table)
        self.empty = Label(
            "Nothing yet. Actions appear here as soon as JARVIS runs a tool.", "muted"
        )
        self.body.addWidget(self.empty)

        detail = Card()
        detail.body.addWidget(Label("Details", "heading"))
        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setMinimumHeight(160)
        self.detail.setPlaceholderText(
            "Select an action to see its arguments, result and audit entries."
        )
        detail.body.addWidget(self.detail)
        self.body.addWidget(detail)

        integrity = Card()
        top = QHBoxLayout()
        top.addWidget(Label("Audit log integrity", "heading"))
        top.addStretch(1)
        self.verify_pill = StatusPill("Not checked", "neutral")
        top.addWidget(self.verify_pill)
        self.verify_btn = Button(
            "Verify integrity", "secondary", icon_name="shield", on_click=self.verify
        )
        top.addWidget(self.verify_btn)
        integrity.body.addLayout(top)
        integrity.body.addWidget(
            Label(
                "Each entry is chained to the previous one with SHA-256, "
                "so any later edit is detected.",
                "secondary",
            )
        )
        self.body.addWidget(integrity)

        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(300)
        self._debounce.timeout.connect(self.reload)
        self.search.textChanged.connect(lambda _t: self._debounce.start())
        self.status.currentIndexChanged.connect(lambda _i: self.reload())
        self.level.currentIndexChanged.connect(lambda _i: self.reload())
        ctx.bridge.event.connect(self._on_event)
        self._visible = False

    def reload(self) -> None:
        self.ctx.bridge.call(
            self.security.recent_calls(
                limit=500,
                query=self.search.text().strip() or None,
                status=self.status.value() or None,
                level=int(self.level.value()) if self.level.value() else None,
            ),
            self._show,
        )

    def _show(self, rows: list[dict[str, Any]]) -> None:
        selected = self._selected_id()
        self.rows = rows
        self.table.setUpdatesEnabled(False)
        self.table.setRowCount(len(rows))
        for i, r in enumerate(rows):
            when = from_iso(r["started_at"]).astimezone().strftime("%d %b %H:%M:%S")
            cells = [
                when,
                r["tool"],
                STATUS_TEXT.get(r["status"], r["status"]),
                DECISION.get(r["decision"], r["decision"] or "—"),
                f"{r['duration_ms']} ms" if r["duration_ms"] is not None else "",
            ]
            for c, text in enumerate(cells):
                item = QTableWidgetItem(text)
                item.setData(Qt.ItemDataRole.UserRole, r["id"])
                self.table.setItem(i, c, item)
            if r["id"] == selected:
                self.table.selectRow(i)
        self.table.setUpdatesEnabled(True)
        self.empty.setVisible(not rows)

    def _selected_id(self) -> str | None:
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return None
        item = self.table.item(rows[0].row(), 0)
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _show_detail(self) -> None:
        call_id = self._selected_id()
        row = next((r for r in self.rows if r["id"] == call_id), None)
        if row is None:
            self.detail.clear()
            return

        def render(audit: list[dict[str, Any]]) -> None:
            lines = [
                f"Action: {row['tool']}   level {row['level']}   by {row['agent_id']}"
                f"   origin {row['origin']}",
                f"Result: {STATUS_TEXT.get(row['status'], row['status'])}   "
                f"{DECISION.get(row['decision'], row['decision'] or '—')}"
                + (f"   error {row['error_code']}" if row["error_code"] else ""),
                "",
                "Arguments (secrets removed):",
                json.dumps(json.loads(row["args_json"]), indent=2, ensure_ascii=False),
                "",
                "Result summary:",
                row["result_summary"] or "—",
                "",
                "Audit entries:",
            ]
            for a in reversed(audit):
                lines.append(
                    f"  #{a['seq']}  {a['ts'][:19]}  {a['actor']}  {a['action']}  → {a['outcome']}"
                )
            self.detail.setPlainText("\n".join(lines))

        self.ctx.bridge.call(self.security.call_audit(call_id), render)

    def verify(self) -> None:
        self.verify_btn.setEnabled(False)
        self.verify_pill.set_status("Checking…", "info")

        def done(result) -> None:
            self.verify_btn.setEnabled(True)
            self.show_result(result)
            if result.ok:
                self.verify_pill.set_status(f"Intact · {result.entries} entries", "success")
            else:
                self.verify_pill.set_status(
                    f"Broken at #{result.first_bad_seq}", "danger", result.reason
                )
                self.ctx.toast(
                    "Audit log was changed",
                    f"Entry {result.first_bad_seq}: {result.reason}",
                    "danger",
                )

        self.ctx.bridge.call(self.security.verify_audit(), done)

    def show_result(self, result) -> None:
        """The verification result in a dialog (prompt 16 §9), non-blocking."""
        from datetime import datetime

        from PySide6.QtWidgets import QMessageBox

        when = datetime.now().strftime("%d %b %Y %H:%M:%S")
        if result.ok:
            icon, title = QMessageBox.Icon.Information, "Audit log intact"
            text = (f"All {result.entries} entries were checked on {when}. Each entry's hash matches the "
                    "previous one, so nothing was changed, removed or inserted.")  # fmt: skip
        else:
            icon, title = QMessageBox.Icon.Critical, "Audit log was changed"
            text = (f"Checked on {when}: the chain breaks at entry #{result.first_bad_seq} "
                    f"({result.reason}). Entries from there on cannot be trusted. JARVIS never edits "
                    "its own audit log, so another program or person changed the database.")  # fmt: skip
        self.result_dialog = QMessageBox(icon, title, text, QMessageBox.StandardButton.Ok, self)
        self.result_dialog.setModal(False)
        self.result_dialog.open()

    def _on_event(self, ev: Event) -> None:
        if self._visible and ev.topic in ("tool.completed", "tool.started"):
            self._debounce.start()

    def on_shown(self) -> None:
        self._visible = True
        self.reload()

    def on_hidden(self) -> None:
        self._visible = False

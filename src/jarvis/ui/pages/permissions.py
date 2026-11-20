"""Permissions page (FR-SEC-008, docs/13 §4.7): authorised locations, granted permissions,
the policy (read-only, with checksum) and the sensitive locations that are always blocked."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QTableWidget,
    QTableWidgetItem,
)

from jarvis.contracts.events import Event
from jarvis.contracts.policy import Grant, Workspace
from jarvis.ui.components.basic import Button, Card, Label, Select
from jarvis.ui.components.feedback import Banner, ConfirmDialog
from jarvis.ui.context import UiContext
from jarvis.ui.pages.common import PageBase

ACCESS = [("read", "Read only"), ("read_write", "Read and change")]


def _table(headers: list[str]) -> QTableWidget:
    table = QTableWidget(0, len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.verticalHeader().setVisible(False)
    table.setShowGrid(False)
    table.setAlternatingRowColors(True)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
    for i in range(1, len(headers)):
        table.horizontalHeader().setSectionResizeMode(i, QHeaderView.ResizeMode.ResizeToContents)
    table.setMinimumHeight(150)
    return table


def _item(text: str, data: str | None = None) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    item.setToolTip(text)
    if data is not None:
        item.setData(Qt.ItemDataRole.UserRole, data)
    return item


class PermissionsPage(PageBase):
    def __init__(self, ctx: UiContext) -> None:
        super().__init__(
            "Permissions",
            "What JARVIS may touch. Every change here is recorded in the activity log.",
        )
        self.ctx = ctx
        self.security = ctx.services.security
        loaded = self.security.loaded
        if loaded.safe_mode:
            self.safe_banner = Banner(
                f"Safe mode: only read-only actions are possible. {loaded.error or ''} "
                f"Fix {loaded.path} and restart JARVIS.",
                "danger",
                dismissible=False,
            )
            self.body.addWidget(self.safe_banner)

        # -- locations ---------------------------------------------------------------------
        loc = Card()
        loc.body.addWidget(Label("Authorised locations", "heading"))
        loc.body.addWidget(
            Label(
                "JARVIS reads only inside these folders without asking. Changes (later phases) "
                "need “Read and change”. Protected system and private folders are never allowed.",
                "secondary",
            )
        )
        self.locations = _table(["Folder", "Name", "Access"])
        loc.body.addWidget(self.locations)
        row = QHBoxLayout()
        self.add_access = Select(ACCESS)
        self.add_access.setAccessibleName("Access for the new folder")
        self.add_btn = Button(
            "Add folder…", "primary", icon_name="folder", on_click=self.add_folder
        )
        self.toggle_btn = Button("Change access", "secondary", on_click=self.toggle_access)
        self.remove_btn = Button("Remove", "ghost", on_click=self.remove_folder)
        for w in (self.add_access, self.add_btn):
            row.addWidget(w)
        row.addStretch(1)
        row.addWidget(self.toggle_btn)
        row.addWidget(self.remove_btn)
        loc.body.addLayout(row)
        self.body.addWidget(loc)

        # -- grants --------------------------------------------------------------------------
        gr = Card()
        gr.body.addWidget(Label("Granted permissions", "heading"))
        gr.body.addWidget(
            Label(
                "Choices you made in approval windows. “This session” ends when JARVIS closes.",
                "secondary",
            )
        )
        self.grants = _table(["Action", "Where", "Lasts", "Since"])
        gr.body.addWidget(self.grants)
        grow = QHBoxLayout()
        grow.addStretch(1)
        self.clear_session_btn = Button(
            "End all session permissions", "secondary", on_click=self.clear_session
        )
        self.revoke_btn = Button("Revoke", "danger", on_click=self.revoke)
        grow.addWidget(self.clear_session_btn)
        grow.addWidget(self.revoke_btn)
        gr.body.addLayout(grow)
        self.body.addWidget(gr)

        # -- policy (read-only) ----------------------------------------------------------------
        pol = Card()
        pol.body.addWidget(Label("Policy", "heading"))
        self.checksum = Label(
            f"{loaded.path}\nSHA-256 {loaded.checksum or '—'}"
            + (" · SAFE MODE" if loaded.safe_mode else ""),
            "muted",
        )
        self.checksum.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        pol.body.addWidget(self.checksum)
        self.policy_change = Label("Last change: checking…", "muted")
        pol.body.addWidget(self.policy_change)
        pol.body.addWidget(
            Label(
                "Read-only here: the policy changes only by editing the file, and each change is "
                "logged at the next start.",
                "secondary",
            )
        )
        self.rules = _table(["Actions", "Default", "Session", "Always"])
        for pattern, rule in sorted(loaded.policy.tools.items()):
            r = self.rules.rowCount()
            self.rules.insertRow(r)
            self.rules.setItem(r, 0, _item(pattern))
            self.rules.setItem(
                r, 1, _item({"allow": "Allow", "ask": "Ask", "deny": "Block"}[rule.default])
            )
            self.rules.setItem(r, 2, _item("Yes" if rule.session_grant else "No"))
            self.rules.setItem(r, 3, _item("Yes" if rule.always_grant else "No"))
        pol.body.addWidget(self.rules)
        pol.body.addWidget(Label("Always blocked", "muted"))
        blocked = Label(
            ", ".join(loaded.policy.sensitive_paths + loaded.policy.sensitive_names), "secondary"
        )
        blocked.setWordWrap(True)
        pol.body.addWidget(blocked)
        self.body.addWidget(pol)

        planned = Card()
        planned.body.addWidget(Label("Apps and websites", "heading"))
        planned.body.addWidget(
            Label(
                "Lists of apps JARVIS may open and websites it may use arrive with the "
                "Windows agent "
                "(phase 6) and browser automation (phase 7). Nothing can use them yet.",
                "secondary",
            )
        )
        self.body.addWidget(planned)

        ctx.bridge.event.connect(self._on_event)
        self.reload()

    # -- data ------------------------------------------------------------------------------
    def reload(self) -> None:
        self.ctx.bridge.call(self.security.workspaces(), self._show_locations)
        self._show_grants(self.security.grants())
        self.ctx.bridge.call(self.security.last_policy_change(), self._show_policy_change)

    def _show_policy_change(self, entry) -> None:
        """When the policy file last changed (from the audit log, prompt 16 §9)."""
        if not entry:
            self.policy_change.setText("Last change: none since JARVIS was first started.")
            return
        import json

        when = str(entry.get("ts", ""))[:19].replace("T", " ")
        prev = (json.loads(entry.get("details_json") or "{}") or {}).get("previous_checksum", "")
        self.policy_change.setText(f"Last change: detected at start-up on {when} UTC"
                                   + (f" (before: {prev[:16]}…)" if prev else "") + ".")  # fmt: skip

    def _show_locations(self, items: list[Workspace]) -> None:
        self.locations.setRowCount(0)
        for ws in items:
            r = self.locations.rowCount()
            self.locations.insertRow(r)
            self.locations.setItem(r, 0, _item(ws.path, ws.id))
            self.locations.setItem(r, 1, _item(ws.label))
            self.locations.setItem(r, 2, _item(dict(ACCESS)[ws.access], ws.access))
        has = bool(items)
        self.toggle_btn.setEnabled(has)
        self.remove_btn.setEnabled(has)

    def _show_grants(self, grants: list[Grant]) -> None:
        self.grants.setRowCount(0)
        for g in grants:
            r = self.grants.rowCount()
            self.grants.insertRow(r)
            verb = "Block" if g.effect == "deny" else "Allow"
            self.grants.setItem(r, 0, _item(f"{verb} {g.tool_pattern}", g.id))
            self.grants.setItem(
                r,
                1,
                _item(g.scope.get("path_prefix") or g.scope.get("target") or "Anywhere allowed"),
            )
            self.grants.setItem(r, 2, _item("Always" if g.persistent else "This session"))
            self.grants.setItem(r, 3, _item(g.created_at.astimezone().strftime("%d %b %H:%M")))
        self.revoke_btn.setEnabled(bool(grants))
        self.clear_session_btn.setEnabled(any(not g.persistent for g in grants))

    def _on_event(self, ev: Event) -> None:
        if ev.topic == "security.changed":
            self.reload()

    def _selected(self, table: QTableWidget) -> str | None:
        rows = table.selectionModel().selectedRows()
        row = rows[0].row() if rows else (0 if table.rowCount() == 1 else -1)
        if row < 0:
            return None
        item = table.item(row, 0)
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _fail(self, title: str):
        return lambda e: self.ctx.toast(title, f"{e.message} {e.hint or ''}".strip(), "danger")

    # -- actions --------------------------------------------------------------------------
    def add_folder(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Choose a folder JARVIS may use")
        if path:
            self.add_path(path, self.add_access.value())

    def add_path(self, path: str, access: str) -> None:
        self.ctx.bridge.call(
            self.security.add_workspace(path, access),
            lambda _ws: self.reload(),
            self._fail("Could not add the folder"),
        )

    def toggle_access(self) -> None:
        ws_id = self._selected(self.locations)
        if ws_id is None:
            return
        row = next(
            r
            for r in range(self.locations.rowCount())
            if self.locations.item(r, 0).data(Qt.ItemDataRole.UserRole) == ws_id
        )
        current = self.locations.item(row, 2).data(Qt.ItemDataRole.UserRole)
        new = "read" if current == "read_write" else "read_write"
        self.ctx.bridge.call(
            self.security.set_workspace_access(ws_id, new),
            lambda _r: self.reload(),
            self._fail("Could not change access"),
        )

    def remove_folder(self) -> None:
        ws_id = self._selected(self.locations)
        if ws_id is None:
            return
        self.ctx.bridge.call(
            self.security.remove_workspace(ws_id),
            lambda _r: self.reload(),
            self._fail("Could not remove the folder"),
        )

    def revoke(self) -> None:
        grant_id = self._selected(self.grants)
        if grant_id is None:
            return
        self.ctx.bridge.call(self.security.revoke_grant(grant_id), lambda _r: self.reload())

    def clear_session(self) -> None:
        dlg = ConfirmDialog(
            "End all session permissions?",
            "JARVIS will ask again before the actions you allowed for this session.",
            confirm_text="End them",
            parent=self,
        )
        if dlg.exec():
            self.ctx.bridge.call(self.security.clear_session_grants(), lambda _n: self.reload())

    def on_shown(self) -> None:
        self.reload()

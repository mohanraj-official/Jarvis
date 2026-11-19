"""Projects page (prompt 08 §8.4, FR-MEM-005): name, root folder, notes and linked chats.

Linking a root folder offers to authorise it (read-only) through the same flow as the
Permissions page; JARVIS never gains access to a folder silently.
"""

from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)

from jarvis.contracts.errors import ErrorCode
from jarvis.contracts.events import Event
from jarvis.contracts.memory import Project
from jarvis.ui.components.basic import Button, Card, Label, TextField
from jarvis.ui.components.feedback import ConfirmDialog
from jarvis.ui.context import UiContext
from jarvis.ui.pages.common import PageBase
from jarvis.ui.theme import tokens as t


class ProjectDialog(QDialog):
    def __init__(self, title: str, project: Project | None = None, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setMinimumWidth(480)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(t.SPACE_6, t.SPACE_6, t.SPACE_6, t.SPACE_5)
        lay.setSpacing(t.SPACE_3)
        lay.addWidget(Label(title, "heading"))
        self.name = TextField("Name", placeholder="e.g. Final-year thesis")
        self.name.input.setMaxLength(80)
        lay.addWidget(self.name)
        lay.addWidget(Label("Folder (optional)", "caption"))
        row = QHBoxLayout()
        self.folder = TextField(placeholder="Where the project's files are")
        row.addWidget(self.folder, 1)
        row.addWidget(Button("Choose…", "secondary", on_click=self._choose))
        lay.addLayout(row)
        lay.addWidget(Label("Notes", "caption"))
        self.notes = QPlainTextEdit()
        self.notes.setAccessibleName("Notes")
        self.notes.setMinimumHeight(110)
        lay.addWidget(self.notes)
        self.error = Label("", "error")
        self.error.hide()
        lay.addWidget(self.error)
        if project:
            self.name.set_text(project.name)
            self.folder.set_text(project.root_path or "")
            self.notes.setPlainText(project.description or "")
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(Button("Cancel", "secondary", on_click=self.reject))
        buttons.addWidget(Button("Save", "primary", on_click=self._ok))
        lay.addLayout(buttons)

    def _choose(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Choose the project folder")
        if path:
            self.folder.set_text(os.path.normpath(path))

    def _ok(self) -> None:
        if not self.name.text().strip():
            self.error.setText("Give the project a name.")
            self.error.show()
            return
        self.accept()

    def values(self) -> dict[str, str | None]:
        return {
            "name": self.name.text().strip(),
            "root_path": self.folder.text().strip() or None,
            "description": self.notes.toPlainText().strip() or None,
        }


class ProjectsPage(PageBase):
    def __init__(self, ctx: UiContext) -> None:
        super().__init__(
            "Projects",
            "Group chats, a folder and notes for each thing you work on.",
        )
        self.ctx = ctx
        self.mem = ctx.services.memory
        self._projects: dict[str, Project] = {}
        self._current_chat: str | None = None
        self._visible = False

        top = Card()
        row = QHBoxLayout()
        row.addWidget(Label("Your projects", "heading"))
        row.addStretch(1)
        row.addWidget(Button("New project…", "primary", on_click=self.new_project))
        top.body.addLayout(row)
        self.list = QListWidget()
        self.list.setMinimumHeight(180)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list.itemSelectionChanged.connect(self._show_selected)
        top.body.addWidget(self.list)
        self.empty = Label(
            "No projects yet. A project keeps a folder, notes and related chats together.",
            "muted",
        )
        top.body.addWidget(self.empty)
        self.body.addWidget(top)

        self.detail = Card()
        head = QHBoxLayout()
        self.title = Label("", "heading")
        head.addWidget(self.title, 1)
        head.addWidget(Button("Edit…", "secondary", on_click=self.edit_project))
        head.addWidget(Button("Delete…", "danger", on_click=self.delete_project))
        self.detail.body.addLayout(head)
        self.folder = Label("", "secondary")
        self.folder.setWordWrap(True)
        self.detail.body.addWidget(self.folder)
        self.notes = Label("", "body")
        self.notes.setWordWrap(True)
        self.detail.body.addWidget(self.notes)
        self.detail.body.addWidget(Label("Chats in this project", "caption"))
        self.chats = QListWidget()
        self.chats.setMinimumHeight(140)
        self.chats.itemActivated.connect(self._open_chat)
        self.detail.body.addWidget(self.chats)
        chat_row = QHBoxLayout()
        chat_row.addStretch(1)
        self.link_btn = Button("Add the open chat", "secondary", on_click=self.link_chat)
        chat_row.addWidget(self.link_btn)
        chat_row.addWidget(Button("Remove chat", "ghost", on_click=self.unlink_chat))
        self.detail.body.addLayout(chat_row)
        self.detail.hide()
        self.body.addWidget(self.detail)

        ctx.signals.conversation_selected.connect(self._chat_changed)
        ctx.bridge.event.connect(self._on_event)
        self.reload()

    # -- data ------------------------------------------------------------------------------
    def reload(self) -> None:
        self.ctx.bridge.call(self.mem.list_projects(), self._show)

    def _show(self, projects: list[Project]) -> None:
        keep = self._selected()
        self._projects = {p.id: p for p in projects}
        self.list.clear()
        for p in projects:
            item = QListWidgetItem(p.name + (f"  ·  {p.root_path}" if p.root_path else ""))
            item.setData(Qt.ItemDataRole.UserRole, p.id)
            self.list.addItem(item)
            if p.id == keep:
                self.list.setCurrentItem(item)
        self.empty.setVisible(not projects)
        self.list.setVisible(bool(projects))
        if keep not in self._projects:
            self.detail.hide()

    def _selected(self) -> str | None:
        item = self.list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _show_selected(self) -> None:
        p = self._projects.get(self._selected() or "")
        if p is None:
            self.detail.hide()
            return
        self.detail.show()
        self.title.setText(p.name)
        self.folder.setText(f"Folder: {p.root_path}" if p.root_path else "No folder linked")
        self.notes.setText(p.description or "No notes.")
        self.ctx.bridge.call(self.mem.project_conversations(p.id), self._show_chats)

    def _show_chats(self, chats: list[tuple[str, str]]) -> None:
        self.chats.clear()
        for cid, title in chats:
            item = QListWidgetItem(title)
            item.setData(Qt.ItemDataRole.UserRole, cid)
            self.chats.addItem(item)
        if not chats:
            self.chats.addItem(
                "No chats yet: open a chat, come back and press “Add the open chat”."
            )

    # -- actions ---------------------------------------------------------------------------
    def _fail(self, title: str):
        return lambda e: self.ctx.toast(title, f"{e.message} {e.hint or ''}".strip(), "danger")

    def new_project(self) -> None:
        dlg = ProjectDialog("New project", parent=self)
        if dlg.exec():
            v = dlg.values()
            self.ctx.bridge.call(
                self.mem.create_project(v["name"], v["root_path"], v["description"]),
                self._created,
                self._fail("Project not created"),
            )

    def _created(self, p: Project) -> None:
        self.reload()
        if p.root_path:
            self._offer_access(p)

    def _offer_access(self, p: Project) -> None:
        """Offer to authorise the folder (read-only) via the Permissions flow."""
        dlg = ConfirmDialog(
            "Let JARVIS read this project's folder?",
            f"{p.root_path}\n\nJARVIS can then read and index files there (read-only). You "
            "can change or remove this on the Permissions page.",
            confirm_text="Allow reading",
            cancel_text="Not now",
            parent=self,
        )
        if not dlg.exec():
            return
        sec = self.ctx.services.security
        key = os.path.normcase(os.path.normpath(p.root_path or ""))  # pure string work

        async def authorise() -> str:
            try:
                ws = await sec.add_workspace(p.root_path or "", "read", p.name)
            except Exception as exc:
                code = getattr(getattr(exc, "info", None), "code", None)
                if code != ErrorCode.CONFLICT:
                    raise
                ws = next(w for w in await sec.workspaces() if os.path.normcase(w.path) == key)
            await self.mem.link_workspace(ws.id, p.id)
            return ws.path

        self.ctx.bridge.call(
            authorise(),
            lambda path: self.ctx.toast("Folder allowed", path, "success"),
            self._fail("Folder not allowed"),
        )

    def edit_project(self) -> None:
        p = self._projects.get(self._selected() or "")
        if p is None:
            return
        dlg = ProjectDialog("Edit project", p, parent=self)
        if dlg.exec():
            v = dlg.values()

            def done(new: Project) -> None:
                self.reload()
                if new.root_path and new.root_path != p.root_path:
                    self._offer_access(new)

            self.ctx.bridge.call(
                self.mem.update_project(p.id, name=v["name"] or "", root_path=v["root_path"],
                                        description=v["description"]),
                done,
                self._fail("Project not saved"),
            )  # fmt: skip

    def delete_project(self) -> None:
        p = self._projects.get(self._selected() or "")
        if p is None:
            return
        dlg = ConfirmDialog(
            f"Delete “{p.name}”?",
            "The project and its project memories are deleted. Its chats, folder and files "
            "stay; folder permissions stay on the Permissions page.",
            confirm_text="Delete project",
            destructive=True,
            parent=self,
        )
        if dlg.exec():
            self.ctx.bridge.call(self.mem.delete_project(p.id), lambda _r: self.reload())

    def link_chat(self) -> None:
        pid = self._selected()
        if not pid:
            return
        if not self._current_chat:
            self.ctx.toast("No chat open", "Open a chat on the Assistant page first.", "info")
            return
        self.ctx.bridge.call(
            self.mem.link_conversation(self._current_chat, pid), lambda _r: self._show_selected()
        )

    def unlink_chat(self) -> None:
        item = self.chats.currentItem()
        cid = item.data(Qt.ItemDataRole.UserRole) if item else None
        if cid:
            self.ctx.bridge.call(
                self.mem.link_conversation(cid, None), lambda _r: self._show_selected()
            )

    def _open_chat(self, item: QListWidgetItem) -> None:
        cid = item.data(Qt.ItemDataRole.UserRole)
        if cid:
            self.ctx.signals.conversation_selected.emit(cid)
            self.ctx.signals.navigate.emit("assistant")

    def _chat_changed(self, cid: str | None) -> None:
        self._current_chat = cid

    def _on_event(self, ev: Event) -> None:
        if (
            self._visible
            and ev.topic == "memory.changed"
            and ev.payload.get("what")
            in (
                "project",
                "all",
            )
        ):
            self.reload()

    def on_shown(self) -> None:
        self._visible = True
        self.reload()

    def on_hidden(self) -> None:
        self._visible = False

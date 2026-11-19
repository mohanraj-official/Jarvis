"""Memory page (prompt 08 §9, FR-MEM-001…007): what JARVIS remembers, its suggestions, the
document index and one search over memories, chats and documents. Everything is local and
can be exported or deleted."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QListWidget,
    QListWidgetItem,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from jarvis.contracts.events import Event
from jarvis.contracts.memory import (
    KIND_LABEL,
    IndexedFolder,
    MemoryItem,
    MemoryKind,
    MemoryStats,
    SearchHit,
    Suggestion,
)
from jarvis.ui.components.basic import Button, Card, Label, Select, TextField
from jarvis.ui.components.feedback import Banner, ConfirmDialog
from jarvis.ui.components.memory_item import MemoryDialog
from jarvis.ui.context import UiContext
from jarvis.ui.pages.common import PageBase, human_bytes

SOURCE_TEXT = {"user": "You", "assistant_accepted": "Suggested, accepted", "imported": "Imported"}
FOLDER_STATUS = {
    "idle": "Not indexed yet",
    "indexing": "Indexing…",
    "paused": "Paused",
    "done": "Up to date",
    "failed": "Failed",
}
HOW_IT_WORKS = (
    'JARVIS remembers only what you tell it to ("Remember that I prefer pandas over polars") '
    "or what you accept from its suggestions. Instructions and preferences are used in every "
    "chat; other memories when they match what you ask. Everything stays on this laptop."
)


def _table(headers: list[str], stretch: int = 0) -> QTableWidget:
    table = QTableWidget(0, len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.verticalHeader().setVisible(False)
    table.setShowGrid(False)
    table.setAlternatingRowColors(True)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    for i in range(len(headers)):
        mode = (
            QHeaderView.ResizeMode.Stretch
            if i == stretch
            else QHeaderView.ResizeMode.ResizeToContents
        )
        table.horizontalHeader().setSectionResizeMode(i, mode)
    table.setMinimumHeight(260)
    return table


def _cell(text: str, data: str | None = None) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    item.setToolTip(text)
    if data is not None:
        item.setData(Qt.ItemDataRole.UserRole, data)
    return item


def _selected(table: QTableWidget) -> str | None:
    rows = table.selectionModel().selectedRows()
    row = rows[0].row() if rows else (0 if table.rowCount() == 1 else -1)
    if row < 0:
        return None
    item = table.item(row, 0)
    return item.data(Qt.ItemDataRole.UserRole) if item else None


class MemoryPage(PageBase):
    def __init__(self, ctx: UiContext) -> None:
        super().__init__(
            "Memory",
            "What JARVIS remembers about you. Stored only on this laptop; change or delete "
            "anything.",
        )
        self.ctx = ctx
        self.mem = ctx.services.memory
        self._visible = False
        self._items: dict[str, MemoryItem] = {}
        self._suggestions: dict[str, Suggestion] = {}

        top = Card()
        row = QHBoxLayout()
        self.stats = Label("", "secondary")
        self.stats.setWordWrap(True)
        row.addWidget(self.stats, 1)
        row.addWidget(Button("Add memory", "primary", on_click=self.add_memory))
        row.addWidget(Button("Export…", "secondary", on_click=self.export))
        row.addWidget(Button("Delete everything…", "danger", on_click=self.delete_all))
        top.body.addLayout(row)
        self.size_banner = Banner("", "warning", dismissible=True)
        self.size_banner.hide()
        top.body.addWidget(self.size_banner)
        self.body.addWidget(top)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._memories_tab(), "Memories")
        self.tabs.addTab(self._suggestions_tab(), "Suggestions")
        self.tabs.addTab(self._documents_tab(), "Documents")
        self.tabs.addTab(self._search_tab(), "Search")
        self.body.addWidget(self.tabs)
        ctx.bridge.event.connect(self._on_event)
        self.refresh()

    # -- tabs ------------------------------------------------------------------------------
    def _memories_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setAlignment(Qt.AlignmentFlag.AlignTop)
        bar = QHBoxLayout()
        self.kind_filter = Select(
            [("", "All kinds")] + [(k.value, f"{KIND_LABEL[k]}s") for k in MemoryKind]
        )
        self.kind_filter.currentIndexChanged.connect(lambda *_a: self.load_memories())
        bar.addWidget(self.kind_filter)
        self.filter = TextField(placeholder="Filter by words")
        self.filter.textChanged.connect(lambda *_a: self._show_memories())
        bar.addWidget(self.filter, 1)
        lay.addLayout(bar)
        self.memories = _table(["Memory", "Kind", "Source", "Updated", "Pinned"])
        self.memories.doubleClicked.connect(lambda *_a: self.edit_memory())
        lay.addWidget(self.memories)
        self.memories_empty = Label(HOW_IT_WORKS, "muted")
        self.memories_empty.setWordWrap(True)
        lay.addWidget(self.memories_empty)
        actions = QHBoxLayout()
        actions.addStretch(1)
        actions.addWidget(Button("Edit…", "secondary", on_click=self.edit_memory))
        actions.addWidget(Button("Pin / unpin", "secondary", on_click=self.toggle_pin))
        actions.addWidget(Button("Forget", "danger", on_click=self.forget))
        lay.addLayout(actions)
        return w

    def _suggestions_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(
            Label(
                "Things JARVIS noticed in your chats and offered to remember. Nothing here is "
                "used until you accept it.",
                "muted",
            )
        )
        self.suggestions = _table(["Suggestion", "Kind", "Suggested"])
        lay.addWidget(self.suggestions)
        actions = QHBoxLayout()
        actions.addStretch(1)
        actions.addWidget(Button("Remember", "primary", on_click=lambda: self.decide("accept")))
        actions.addWidget(
            Button("Edit and remember…", "secondary", on_click=lambda: self.decide("edit"))
        )
        actions.addWidget(Button("Reject", "secondary", on_click=lambda: self.decide("reject")))
        lay.addLayout(actions)
        return w

    def _documents_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(
            Label(
                "Folders whose text JARVIS can search (txt, Markdown, code, PDF, Word). Only "
                "folders inside your authorised locations; secret files such as .env are "
                "skipped. Indexing runs in the background and can be paused.",
                "muted",
            )
        )
        self.folders = _table(["Folder", "Status", "Files", "Indexed", "Skipped", "Failed"])
        self.folders.setMinimumHeight(160)
        self.folders.itemSelectionChanged.connect(self.load_documents)
        lay.addWidget(self.folders)
        actions = QHBoxLayout()
        actions.addWidget(Button("Add folder…", "primary", on_click=self.add_folder))
        actions.addStretch(1)
        actions.addWidget(Button("Index / resume", "secondary", on_click=lambda: self.index()))
        actions.addWidget(Button("Pause", "secondary", on_click=self.pause_index))
        actions.addWidget(
            Button("Re-index all", "secondary", on_click=lambda: self.index(restart=True))
        )
        actions.addWidget(Button("Remove", "danger", on_click=self.remove_folder))
        lay.addLayout(actions)
        lay.addWidget(Label("Files in the selected folder", "caption"))
        self.documents = _table(["File", "Status", "Parts", "Note"])
        self.documents.setMinimumHeight(200)
        lay.addWidget(self.documents)
        return w

    def _search_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        bar = QHBoxLayout()
        self.query = TextField(placeholder="Search memories, chats and documents")
        self.query.submitted.connect(lambda *_a: self.search())
        bar.addWidget(self.query, 1)
        bar.addWidget(Button("Search", "primary", on_click=self.search))
        lay.addLayout(bar)
        self.results = QListWidget()
        self.results.setMinimumHeight(300)
        self.results.setWordWrap(True)
        self.results.itemActivated.connect(self.open_hit)
        lay.addWidget(self.results)
        self.results_note = Label("Double-click a result to open it.", "muted")
        lay.addWidget(self.results_note)
        return w

    # -- loading ---------------------------------------------------------------------------
    def refresh(self) -> None:
        self.ctx.bridge.call(self.mem.stats(), self._show_stats)
        self.load_memories()
        self.ctx.bridge.call(self.mem.suggestions(), self._show_suggestions)
        self.ctx.bridge.call(self.mem.docs.folders(), self._show_folders)

    def _show_stats(self, s: MemoryStats) -> None:
        self.stats.setText(
            f"{s.memories} memories · {s.pending_suggestions} suggestions waiting · "
            f"{s.documents} documents ({s.chunks} parts) · {s.projects} projects · "
            f"database {human_bytes(s.database_bytes)}"
        )
        limit = self.ctx.settings.memory.db_warning_gb * 2**30
        if s.database_bytes > limit:
            self.size_banner.text.setText(
                f"The JARVIS database is {human_bytes(s.database_bytes)}. Removing indexed "
                "folders you no longer need makes it smaller."
            )
            self.size_banner.show()
        else:
            self.size_banner.hide()
        self.tabs.setTabText(
            1, f"Suggestions ({s.pending_suggestions})" if s.pending_suggestions else "Suggestions"
        )

    def load_memories(self) -> None:
        kind = self.kind_filter.value()
        kinds = {MemoryKind(kind)} if kind else None
        self.ctx.bridge.call(self.mem.list(kinds), self._set_memories)

    def _set_memories(self, items: list[MemoryItem]) -> None:
        self._items = {m.id: m for m in items}
        self._show_memories()

    def _show_memories(self) -> None:
        words = self.filter.text().lower().split()
        items = [
            m
            for m in self._items.values()
            if all(w in f"{m.title} {m.content}".lower() for w in words)
        ]
        self.memories.setRowCount(len(items))
        for r, m in enumerate(items):
            text = (
                m.content
                if m.content.lower().startswith(m.title.lower())
                else f"{m.title}: {m.content}"
            )
            self.memories.setItem(r, 0, _cell(" ".join(text.split())[:200], m.id))
            self.memories.setItem(r, 1, _cell(KIND_LABEL[m.kind]))
            self.memories.setItem(r, 2, _cell(SOURCE_TEXT.get(m.source.value, m.source.value)))
            self.memories.setItem(r, 3, _cell(f"{m.updated_at.astimezone():%d %b %Y}"))
            self.memories.setItem(r, 4, _cell("Yes" if m.pinned else ""))
        self.memories_empty.setVisible(not self._items)
        self.memories.setVisible(bool(self._items))  # no big blank table when empty

    def _show_suggestions(self, items: list[Suggestion]) -> None:
        self._suggestions = {s.id: s for s in items}
        self.suggestions.setRowCount(len(items))
        for r, s in enumerate(items):
            self.suggestions.setItem(r, 0, _cell(s.content, s.id))
            self.suggestions.setItem(r, 1, _cell(KIND_LABEL[s.kind]))
            self.suggestions.setItem(r, 2, _cell(f"{s.created_at.astimezone():%d %b %H:%M}"))

    def _show_folders(self, folders: list[IndexedFolder]) -> None:
        keep = _selected(self.folders)
        self.folders.setRowCount(len(folders))
        for r, f in enumerate(folders):
            status = FOLDER_STATUS[f.status] + (f" ({f.error})" if f.error else "")
            self.folders.setItem(r, 0, _cell(f.path, f.id))
            self.folders.setItem(r, 1, _cell(status))
            self.folders.setItem(r, 2, _cell(f"{f.files_done:,} / {f.files_total:,}"))
            self.folders.setItem(r, 3, _cell(f"{f.files_indexed:,}"))
            self.folders.setItem(r, 4, _cell(f"{f.files_skipped:,}"))
            self.folders.setItem(r, 5, _cell(f"{f.files_failed:,}"))
            if f.id == keep:
                self.folders.selectRow(r)
        if keep:  # keep the file list current while a folder is being indexed
            self.load_documents()

    def load_documents(self) -> None:
        fid = _selected(self.folders)
        if fid:
            self.ctx.bridge.call(self.mem.docs.documents(fid), self._show_documents)

    def _show_documents(self, docs: list) -> None:
        self.documents.setRowCount(len(docs))
        status = {"indexed": "Indexed", "skipped": "Skipped", "failed": "Failed"}
        for r, d in enumerate(docs):
            self.documents.setItem(r, 0, _cell(d.path, d.path))
            self.documents.setItem(r, 1, _cell(status.get(d.status, d.status)))
            self.documents.setItem(r, 2, _cell(str(d.chunks)))
            self.documents.setItem(r, 3, _cell(d.error or ""))

    # -- memory actions -----------------------------------------------------------------------
    def _fail(self, title: str):
        return lambda e: self.ctx.toast(title, f"{e.message} {e.hint or ''}".strip(), "danger")

    def add_memory(self) -> None:
        dlg = MemoryDialog(parent=self)
        if dlg.exec():
            self.ctx.bridge.call(
                self.mem.add(dlg.values(), source="user"),
                lambda m: self.ctx.toast("Remembered", m.title, "success"),
                self._fail("Not saved"),
            )

    def edit_memory(self) -> None:
        mid = _selected(self.memories)
        item = self._items.get(mid or "")
        if item is None:
            return
        dlg = MemoryDialog("Edit memory", initial=item.model_dump(mode="json"), parent=self)
        if dlg.exec():
            self.ctx.bridge.call(
                self.mem.update(item.id, dlg.values()), None, self._fail("Not saved")
            )

    def toggle_pin(self) -> None:
        mid = _selected(self.memories)
        item = self._items.get(mid or "")
        if item is not None:
            self.ctx.bridge.call(self.mem.update(item.id, {"pinned": not item.pinned}))

    def forget(self) -> None:
        mid = _selected(self.memories)
        item = self._items.get(mid or "")
        if item is None:
            return
        dlg = ConfirmDialog(
            "Forget this memory?",
            f"“{item.title}” is deleted permanently. JARVIS will not use it again.",
            confirm_text="Forget",
            destructive=True,
            parent=self,
        )
        if dlg.exec():
            self.ctx.bridge.call(self.mem.delete(item.id), None, self._fail("Not deleted"))

    def decide(self, action: str) -> None:
        sid = _selected(self.suggestions)
        s = self._suggestions.get(sid or "")
        if s is None:
            return
        if action == "reject":
            self.ctx.bridge.call(self.mem.reject(s.id), None, self._fail("Not changed"))
            return
        edited = None
        if action == "edit":
            dlg = MemoryDialog("Edit and remember", initial=s.model_dump(mode="json"),
                               confirm_text="Remember", parent=self)  # fmt: skip
            if not dlg.exec():
                return
            edited = dlg.values()
        self.ctx.bridge.call(
            self.mem.accept(s.id, edited),
            lambda m: self.ctx.toast("Remembered", m.title, "success"),
            self._fail("Not saved"),
        )

    # -- documents ---------------------------------------------------------------------------
    def add_folder(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Choose a folder to index")
        if path:
            self.add_folder_path(path)

    def add_folder_path(self, path: str) -> None:
        def added(f: IndexedFolder) -> None:
            self.ctx.bridge.call(self.mem.indexer.index_folder(f.id), lambda _t: self.refresh(),
                                 self._fail("Indexing did not start"))  # fmt: skip

        self.ctx.bridge.call(
            self.mem.indexer.add_folder(path), added, self._fail("Folder not added")
        )

    def index(self, restart: bool = False) -> None:
        fid = _selected(self.folders)
        if fid:
            self.ctx.bridge.call(
                self.mem.indexer.index_folder(fid, restart=restart),
                lambda _t: self.refresh(),
                self._fail("Indexing did not start"),
            )

    def pause_index(self) -> None:
        fid = _selected(self.folders)
        if fid:
            self.ctx.bridge.call(self.mem.indexer.pause(fid), lambda _r: self.refresh())

    def remove_folder(self) -> None:
        fid = _selected(self.folders)
        if not fid:
            return
        dlg = ConfirmDialog(
            "Remove this folder from the index?",
            "Its indexed text is deleted from JARVIS. Your files are not touched.",
            confirm_text="Remove",
            destructive=True,
            parent=self,
        )
        if dlg.exec():
            self.ctx.bridge.call(self.mem.indexer.remove_folder(fid), lambda _r: self.refresh())

    # -- search ---------------------------------------------------------------------------------
    def search(self) -> None:
        q = self.query.text().strip()
        if q:
            self.ctx.bridge.call(self.mem.search(q, limit=40), self._show_results)

    def _show_results(self, hits: list[SearchHit]) -> None:
        self.results.clear()
        label = {"memory": "Memory", "message": "Chat", "document": "Document"}
        for h in hits:
            where = h.path if h.source == "document" else h.title
            text = f"{label[h.source]} · {where}\n{h.snippet.replace(chr(10), ' ')}"
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, h.model_dump(mode="json"))
            self.results.addItem(item)
        self.results_note.setText(
            "Double-click a result to open it." if hits else "Nothing found for those words."
        )

    def open_hit(self, item: QListWidgetItem) -> None:
        h: dict[str, Any] = item.data(Qt.ItemDataRole.UserRole)
        if h["source"] == "message" and h.get("conversation_id"):
            self.ctx.signals.conversation_selected.emit(h["conversation_id"])
            self.ctx.signals.navigate.emit("assistant")
        elif h["source"] == "document" and h.get("path"):
            # Show the containing folder; JARVIS never opens or runs the file itself.
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(h["path"]).parent)))
        elif h["source"] == "memory":
            self.tabs.setCurrentIndex(0)
            self.filter.set_text("")
            for r in range(self.memories.rowCount()):
                if self.memories.item(r, 0).data(Qt.ItemDataRole.UserRole) == h["id"]:
                    self.memories.selectRow(r)
                    break

    # -- export / delete-all ------------------------------------------------------------------
    def export(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Choose where to save the export")
        if path:
            self.ctx.bridge.call(
                self.mem.export(Path(path)),
                lambda files: self.ctx.toast(
                    "Exported", f"{files[0].name} and {files[1].name}", "success"
                ),
                self._fail("Export failed"),
            )

    def delete_all(self) -> None:
        def ask(s: MemoryStats) -> None:
            dlg = ConfirmDialog(
                "Delete everything JARVIS remembers?",
                f"{s.memories} memories, {s.pending_suggestions} suggestions, {s.projects} "
                f"projects and the index of {s.documents} documents are deleted permanently. "
                "Your files and your chats are not touched. This cannot be undone; export first "
                "if you want a copy.",
                confirm_text="Delete everything",
                destructive=True,
                parent=self,
            )
            if dlg.exec():
                self.ctx.bridge.call(
                    self.mem.delete_all(),
                    lambda c: self.ctx.toast(
                        "Memory deleted", f"{c['memories']} memories removed", "success"
                    ),
                    self._fail("Not deleted"),
                )

        self.ctx.bridge.call(self.mem.stats(), ask)

    # -- events ---------------------------------------------------------------------------------
    def _on_event(self, ev: Event) -> None:
        if not self._visible:
            return
        if ev.topic in ("memory.changed", "memory.index"):
            self.refresh()

    def on_shown(self) -> None:
        self._visible = True
        self.refresh()

    def on_hidden(self) -> None:
        self._visible = False

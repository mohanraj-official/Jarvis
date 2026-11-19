"""Home / Assistant page (docs/13 §4.2, FR-CHT-001…009): conversation list + chat view."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)

from jarvis.contracts.chat import ConversationSummary, PromptView
from jarvis.contracts.events import Event
from jarvis.ui.components.basic import Button, IconButton, KeyHint, Label, TextField
from jarvis.ui.components.chat_view import CHAT_UNAVAILABLE, ConversationView
from jarvis.ui.components.feedback import ConfirmDialog
from jarvis.ui.context import UiContext
from jarvis.ui.pages.common import PageBase
from jarvis.ui.theme import tokens as t

__all__ = ["CHAT_UNAVAILABLE", "AssistantPage"]


class ConversationList(QFrame):
    def __init__(self, page: AssistantPage) -> None:
        super().__init__()
        self.page = page
        self.ctx = page.ctx
        self.setObjectName("ConversationList")
        self.setFixedWidth(260)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(t.SPACE_3, t.SPACE_4, t.SPACE_3, t.SPACE_3)
        lay.setSpacing(t.SPACE_2)
        self.new_btn = Button("New chat", "primary", icon_name="assistant", on_click=page.new_chat)
        self.new_btn.setToolTip("Start a new conversation (Ctrl+N)")
        lay.addWidget(self.new_btn)
        self.search = TextField(placeholder="Search conversations")
        self.search.input.setAccessibleName("Search conversations")
        lay.addWidget(self.search)
        self.list = QListWidget()
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.list.setUniformItemSizes(True)
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._menu)
        self.list.itemClicked.connect(lambda item: page.open(item.data(Qt.ItemDataRole.UserRole)))
        self.list.itemActivated.connect(lambda item: page.open(item.data(Qt.ItemDataRole.UserRole)))
        lay.addWidget(self.list, 1)
        self.empty = Label("No conversations yet.", "muted")
        lay.addWidget(self.empty)
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(250)
        self._debounce.timeout.connect(self.reload)
        self.search.textChanged.connect(lambda _t: self._debounce.start())
        self.items: list[ConversationSummary] = []

    def reload(self) -> None:
        query = self.search.text().strip() or None
        self.ctx.bridge.call(self.ctx.services.chat.list(query), self._show)

    def _show(self, items: list[ConversationSummary]) -> None:
        self.items = items
        self.list.clear()
        for c in items:
            item = QListWidgetItem(c.title)
            item.setData(Qt.ItemDataRole.UserRole, c.id)
            when = c.updated_at.astimezone().strftime("%d %b %H:%M")
            item.setToolTip(f"{c.title}\n{when}" + (f"\n…{c.snippet}…" if c.snippet else ""))
            self.list.addItem(item)
            if c.id == self.page.view.conversation_id:
                item.setSelected(True)
        self.empty.setVisible(not items)
        self.empty.setText("No matches." if self.search.text().strip() else "No conversations yet.")

    def _menu(self, pos) -> None:
        item = self.list.itemAt(pos)
        if item is None:
            return
        cid = item.data(Qt.ItemDataRole.UserRole)
        menu = QMenu(self)
        menu.addAction("Rename…", lambda: self.page.rename(cid, item.text()))
        menu.addAction("Export as Markdown…", lambda: self.page.export(cid, item.text()))
        menu.addAction("Archive", lambda: self.page.archive(cid))
        menu.addSeparator()
        menu.addAction("Delete…", lambda: self.page.delete(cid, item.text()))
        menu.exec(self.list.mapToGlobal(pos))


class PromptDialog(QDialog):
    def __init__(self, view: PromptView | None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Prompt sent to the model")
        self.resize(720, 560)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(t.SPACE_5, t.SPACE_5, t.SPACE_5, t.SPACE_4)
        if view is None:
            lay.addWidget(
                Label(
                    "Nothing has been sent in this conversation during this session yet.",
                    "secondary",
                )
            )
        else:
            summary = (
                f"Model {view.model} · about {view.estimated_tokens} of {view.num_ctx} tokens · "
                f"{view.dropped_messages} older message(s) left out"
                + (" · earlier part summarised" if view.used_summary else "")
            )
            lay.addWidget(Label(summary, "secondary"))
            text = QPlainTextEdit()
            text.setReadOnly(True)
            text.setPlainText(
                "\n\n".join(f"── {m['role'].upper()} ──\n{m['content']}" for m in view.messages)
            )
            lay.addWidget(text, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(Button("Close", "primary", on_click=self.accept))
        lay.addLayout(row)


class AssistantPage(PageBase):
    def __init__(self, ctx: UiContext) -> None:
        super().__init__()
        self.ctx = ctx
        self.scroll.hide()  # this page lays out its own panes
        root = QHBoxLayout()
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.layout().addLayout(root)

        self.view = ConversationView(ctx)
        self.sidebar = ConversationList(self)
        root.addWidget(self.sidebar)

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(0)
        bar = QHBoxLayout()
        bar.setContentsMargins(t.SPACE_8, t.SPACE_3, t.SPACE_6, 0)
        self.title = Label("New conversation", "heading")
        bar.addWidget(self.title, 1)
        bar.addWidget(Label("Floating assistant:", "muted"))
        self.hotkey_hint = KeyHint(ctx.settings.ui.hotkey_floating)
        bar.addWidget(self.hotkey_hint)
        self.prompt_btn = IconButton(
            "info", "View the prompt sent to the model", size=16, on_click=self.show_prompt
        )
        bar.addWidget(self.prompt_btn)
        rl.addLayout(bar)
        rl.addWidget(self.view, 1)
        root.addWidget(right, 1)

        self.view.conversation_changed.connect(self._on_conversation_changed)
        ctx.signals.conversation_selected.connect(self._follow)
        ctx.bridge.event.connect(self._on_event)
        ctx.signals.settings_changed.connect(self._on_settings)
        QShortcut(QKeySequence("Ctrl+N"), self, activated=self.new_chat)
        self.sidebar.reload()

    @property
    def composer(self):
        return self.view.composer

    # -- conversation selection ------------------------------------------------------------
    def open(self, cid: str) -> None:
        self.view.set_conversation(cid)
        self._load_title(cid)
        self.ctx.signals.conversation_selected.emit(cid)

    def new_chat(self) -> None:
        self.view.set_conversation(None)
        self.title.setText("New conversation")
        self.sidebar.list.clearSelection()
        self.ctx.signals.conversation_selected.emit(None)
        self.view.focus_input()

    def _on_conversation_changed(self, cid: str | None) -> None:
        self.ctx.signals.conversation_selected.emit(cid)
        self.sidebar.reload()
        if cid:
            self._load_title(cid)
        else:
            self.title.setText("New conversation")

    def _follow(self, cid: str | None) -> None:
        """Another view (the floating window) switched conversation."""
        if cid != self.view.conversation_id:
            self.view.set_conversation(cid)
            if cid:
                self._load_title(cid)
            self.sidebar.reload()

    def _load_title(self, cid: str) -> None:
        self.ctx.bridge.call(
            self.ctx.services.chat.get(cid),
            lambda conv: (
                self.title.setText(conv.title) if self.view.conversation_id == cid else None
            ),
        )

    def _on_event(self, ev: Event) -> None:
        if ev.topic in ("chat.conversation.updated", "chat.conversation.deleted"):
            self.sidebar.reload()
            if (
                ev.topic == "chat.conversation.updated"
                and ev.payload.get("id") == self.view.conversation_id
            ):
                self.title.setText(ev.payload.get("title", ""))

    def _on_settings(self, settings, changed: set[str]) -> None:
        if "ui.hotkey_floating" in changed:
            self.hotkey_hint.set_combo(settings.ui.hotkey_floating)

    # -- conversation actions --------------------------------------------------------------------
    def rename(self, cid: str, current: str) -> None:
        title, ok = QInputDialog.getText(self, "Rename conversation", "Title:", text=current)
        if ok and title.strip():
            self.ctx.bridge.call(
                self.ctx.services.chat.rename(cid, title), None,
                lambda e: self.ctx.toast("Could not rename", e.message, "danger"),
            )  # fmt: skip

    def archive(self, cid: str) -> None:
        self.ctx.bridge.call(self.ctx.services.chat.archive(cid, True))
        if cid == self.view.conversation_id:
            self.new_chat()

    def delete(self, cid: str, title: str) -> None:
        dlg = ConfirmDialog(
            "Delete this conversation?",
            f"“{title}” and all its messages will be permanently deleted from this laptop.",
            confirm_text="Delete",
            destructive=True,
            parent=self,
        )
        if dlg.exec():
            self.ctx.bridge.call(
                self.ctx.services.chat.delete(cid), None,
                lambda e: self.ctx.toast("Could not delete", e.message, "danger"),
            )  # fmt: skip

    def export(self, cid: str, title: str) -> None:
        safe = "".join(c for c in title if c.isalnum() or c in " -_")[:60].strip() or "conversation"
        path, _ = QFileDialog.getSaveFileName(
            self, "Export conversation", f"{safe}.md", "Markdown (*.md)"
        )
        if path:
            self.ctx.bridge.call(
                self.ctx.services.chat.export_markdown(cid, Path(path)),
                lambda p: self.ctx.toast("Conversation exported", str(p), "success"),
                lambda e: self.ctx.toast("Export failed", e.message, "danger"),
            )

    def show_prompt(self) -> None:
        cid = self.view.conversation_id
        if cid is None:
            PromptDialog(None, self).exec()
            return
        self.ctx.bridge.call(
            self.ctx.services.chat.prompt_view(cid), lambda v: PromptDialog(v, self).exec()
        )

    def on_shown(self) -> None:
        self.view.focus_input()

"""Diff viewer (prompt 11 §9): the files of a proposed patch with per-file accept, the unified
diff with added/removed lines coloured, Apply selected / Reject."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont, QSyntaxHighlighter, QTextCharFormat
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from jarvis.dev.patches import PatchProposal
from jarvis.ui.components.basic import Button, Label
from jarvis.ui.theme import tokens as t


class DiffHighlighter(QSyntaxHighlighter):
    def __init__(self, doc) -> None:
        super().__init__(doc)
        self.add = QTextCharFormat()
        self.add.setForeground(QColor(46, 160, 67))
        self.rem = QTextCharFormat()
        self.rem.setForeground(QColor(218, 54, 51))
        self.hunk = QTextCharFormat()
        self.hunk.setForeground(QColor(56, 139, 253))

    def highlightBlock(self, text: str) -> None:
        if text.startswith(("+++", "---")):
            return
        if text.startswith("+"):
            self.setFormat(0, len(text), self.add)
        elif text.startswith("-"):
            self.setFormat(0, len(text), self.rem)
        elif text.startswith("@@"):
            self.setFormat(0, len(text), self.hunk)


class DiffView(QDialog):
    apply_requested = Signal(str, list)  # patch id, files
    reject_requested = Signal(str)

    def __init__(self, prop: PatchProposal, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.prop = prop
        self.setWindowTitle("Review code change")
        self.resize(1000, 680)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(t.SPACE_4, t.SPACE_4, t.SPACE_4, t.SPACE_4)
        lay.addWidget(Label(prop.summary, "heading"))
        added = sum(f.added for f in prop.files)
        removed = sum(f.removed for f in prop.files)
        lay.addWidget(Label(f"{len(prop.files)} file(s) · +{added} −{removed} · {prop.risk} · "
                            f"originals are backed up and the change can be reverted", "secondary"))  # fmt: skip
        split = QSplitter(Qt.Orientation.Horizontal)
        self.files = QListWidget()
        self.files.setMaximumWidth(320)
        for f in prop.files:
            kind = "new" if f.old_sha is None else "deleted" if f.new_content is None else "changed"
            item = QListWidgetItem(f"{f.path}  ({kind}, +{f.added} −{f.removed})")
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked)
            item.setData(Qt.ItemDataRole.UserRole, f.path)
            self.files.addItem(item)
        self.files.currentRowChanged.connect(self._show)
        split.addWidget(self.files)
        self.diff = QPlainTextEdit()
        self.diff.setReadOnly(True)
        self.diff.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        mono = QFont("Cascadia Mono")
        mono.setStyleHint(QFont.StyleHint.Monospace)
        self.diff.setFont(mono)
        self.diff.setAccessibleName("Diff")
        self._hl = DiffHighlighter(self.diff.document())
        split.addWidget(self.diff)
        split.setStretchFactor(1, 1)
        lay.addWidget(split, 1)
        row = QHBoxLayout()
        row.addWidget(Button("Reject", "secondary", on_click=self._reject))
        row.addStretch(1)
        row.addWidget(Button("Close", "ghost", on_click=self.reject))
        self.apply_btn = Button("Apply selected files", "primary", on_click=self._apply)
        row.addWidget(self.apply_btn)
        lay.addLayout(row)
        enabled = prop.status == "proposed"
        self.apply_btn.setEnabled(enabled)
        self.files.setCurrentRow(0)

    def _show(self, row: int) -> None:
        if 0 <= row < len(self.prop.files):
            self.diff.setPlainText(self.prop.files[row].diff or "(no textual change)")

    def selected(self) -> list[str]:
        out = []
        for i in range(self.files.count()):
            item = self.files.item(i)
            if item.checkState() == Qt.CheckState.Checked:
                out.append(item.data(Qt.ItemDataRole.UserRole))
        return out

    def _apply(self) -> None:
        files = self.selected()
        if files:
            self.apply_requested.emit(self.prop.id, files)
            self.accept()

    def _reject(self) -> None:
        self.reject_requested.emit(self.prop.id)
        self.reject()

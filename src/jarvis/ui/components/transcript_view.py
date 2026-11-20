"""Transcript viewer (prompt 13 §9): a transcript, subtitle file or summary with its timestamps.
Click a line to copy it; "Copy all" copies the whole text."""

from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)

from jarvis.ui.components.basic import Button, Label
from jarvis.ui.theme import tokens as t

TEXT_EXT = {".txt", ".srt", ".vtt", ".md"}
MAX_BYTES = 5_000_000
_CUE = re.compile(r"(\d{2}):(\d{2}):(\d{2})[,.]\d{3} --> ")


def transcript_rows(path: Path) -> list[str]:
    """Display lines: ``[mm:ss] text`` for transcripts and subtitles, plain lines otherwise."""
    if path.stat().st_size > MAX_BYTES:
        return [f"{path.name} is too large to show here; open it in an editor."]
    text = path.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
    if path.suffix.lower() not in (".srt", ".vtt"):
        return [ln for ln in text.split("\n") if ln.strip()]
    rows: list[str] = []
    for block in re.split(r"\n\s*\n", text):
        lines = [ln for ln in block.split("\n") if ln.strip()]
        for i, ln in enumerate(lines):
            m = _CUE.match(ln)
            if m:
                h, mi, s = (int(x) for x in m.groups())
                stamp = f"{h}:{mi:02d}:{s:02d}" if h else f"{mi:02d}:{s:02d}"
                caption = " ".join(lines[i + 1 :])
                if caption:
                    rows.append(f"[{stamp}] {caption}")
                break
    return rows


class TranscriptDialog(QDialog):
    def __init__(self, path: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.path = Path(path)
        self.setWindowTitle(self.path.name)
        self.resize(760, 620)
        lay = QVBoxLayout(self)
        lay.setSpacing(t.SPACE_2)
        lay.addWidget(Label("Click a line to copy it.", "muted"))
        self.list = QListWidget()
        self.list.setAccessibleName(f"Lines of {self.path.name}")
        self.list.setWordWrap(True)
        self.list.setAlternatingRowColors(True)
        try:
            rows = transcript_rows(self.path)
        except OSError as exc:
            rows = [f"Could not read {self.path.name}: {exc.strerror or exc}"]
        for row in rows:
            item = QListWidgetItem(row)
            item.setToolTip("Click to copy")
            self.list.addItem(item)
        self.list.itemClicked.connect(self._copy_item)
        lay.addWidget(self.list, 1)
        self.status = Label("", "muted")
        lay.addWidget(self.status)
        row = QHBoxLayout()
        row.addWidget(
            Button("Copy all", "secondary", icon_name="bookmark", on_click=self._copy_all)
        )
        row.addWidget(Button("Open file", "ghost", icon_name="external",
                             on_click=lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.path)))))  # fmt: skip
        row.addStretch(1)
        row.addWidget(Button("Close", "primary", on_click=self.accept))
        lay.addLayout(row)

    def _copy_item(self, item: QListWidgetItem) -> None:
        QGuiApplication.clipboard().setText(item.text())
        self.status.setText("Copied.")

    def _copy_all(self) -> None:
        QGuiApplication.clipboard().setText(
            "\n".join(self.list.item(i).text() for i in range(self.list.count()))
        )
        self.status.setText(f"Copied {self.list.count()} lines.")

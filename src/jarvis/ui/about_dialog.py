"""About JARVIS (FR-PKG-004): version, where your data lives, and every third-party licence."""

from __future__ import annotations

import platform
import sys

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QDialog, QHBoxLayout, QPlainTextEdit, QVBoxLayout, QWidget

from jarvis import __version__
from jarvis.ui.components.basic import Button, Label
from jarvis.ui.context import UiContext
from jarvis.ui.theme import tokens as t

LICENCE_FILE = "THIRD_PARTY_LICENSES.md"


class AboutDialog(QDialog):
    def __init__(self, ctx: UiContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.setWindowTitle("About JARVIS")
        self.setMinimumSize(640, 520)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(t.SPACE_5, t.SPACE_5, t.SPACE_5, t.SPACE_5)
        lay.setSpacing(t.SPACE_3)
        lay.addWidget(Label(f"JARVIS {__version__}", "title"))
        lay.addWidget(Label("Your personal assistant. Runs on this laptop; nothing is sent "
                            "anywhere unless you ask for a web page.", "secondary"))  # fmt: skip
        p = ctx.paths
        build = "installed" if getattr(sys, "frozen", False) else p.mode
        details = Label(
            f"Build: {build} · Python {sys.version.split()[0]} · Windows {platform.version()}\n"
            f"Your data: {p.data}\nModels: {p.models}\nLogs: {p.logs}",
            "muted",
        )
        details.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(details)
        lay.addWidget(Label("Third-party licences", "heading"))
        self.licences = QPlainTextEdit()
        self.licences.setReadOnly(True)
        self.licences.setAccessibleName("Third-party licences")
        self.licences.setPlainText(self._licences())
        lay.addWidget(self.licences, 1)
        row = QHBoxLayout()
        row.addWidget(Button("Open data folder", "secondary", icon_name="folder",
                             on_click=lambda: self._open(p.data)))  # fmt: skip
        row.addStretch(1)
        row.addWidget(Button("Close", "primary", on_click=self.accept))
        lay.addLayout(row)

    def _licences(self) -> str:
        for base in (self.ctx.paths.resources, self.ctx.paths.root):
            f = base / LICENCE_FILE
            if f.is_file():
                return f.read_text(encoding="utf-8")
        return f"{LICENCE_FILE} was not found next to the program."

    @staticmethod
    def _open(path) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

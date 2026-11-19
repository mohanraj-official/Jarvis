"""Read-only Markdown renderer (Qt's CommonMark support). Links are not followed
automatically: activation is reported through ``link_activated`` so the caller can route it
through the URL policy (from Phase 5 via ``sys.open_url``)."""

from __future__ import annotations

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QTextCursor, QTextDocument
from PySide6.QtWidgets import QFrame, QSizePolicy, QTextBrowser, QWidget

from jarvis.ui.theme.manager import ThemeManager


class MarkdownView(QTextBrowser):
    link_activated = Signal(QUrl)

    def __init__(
        self, markdown: str = "", parent: QWidget | None = None, *, auto_height: bool = False
    ) -> None:
        super().__init__(parent)
        self._auto_height = auto_height
        if auto_height:
            # Grow with the content inside an outer scroll area (chat messages).
            self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            self.setObjectName("ChatMarkdown")  # borderless, transparent (see qss)
            # Re-measure whenever the laid-out document size changes (after wrapping, images,
            # late layout) — measuring on contentsChanged alone clipped the last lines.
            self.document().documentLayout().documentSizeChanged.connect(
                lambda _s: self._fit_height()
            )
        self.setOpenLinks(False)
        self.setOpenExternalLinks(False)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.anchorClicked.connect(self.link_activated)
        self._markdown = ""
        mgr = ThemeManager.instance()
        if mgr is not None:
            mgr.changed.connect(self._on_theme)
        self.set_markdown(markdown)

    def _on_theme(self, _palette: object = None) -> None:
        self.set_markdown(self._markdown)

    def set_markdown(self, text: str) -> None:
        self._markdown = text
        p = ThemeManager.current_palette()
        self.document().setDefaultStyleSheet(
            f"a {{ color: {p.accent}; }}"
            f" code {{ background: {p.bg_hover}; }}"
            f" pre {{ background: {p.bg_input}; }}"
        )
        self.document().setMarkdown(text, QTextDocument.MarkdownFeature.MarkdownDialectGitHub)
        if self._auto_height:
            self._wrap_code_blocks()
            self._fit_height()

    def _wrap_code_blocks(self) -> None:
        """Markdown code blocks are 'non-breakable'; in a chat column they would force
        horizontal scrolling, so let long code lines wrap."""
        block = self.document().begin()
        cursor = QTextCursor(self.document())
        while block.isValid():
            fmt = block.blockFormat()
            if fmt.nonBreakableLines():
                fmt.setNonBreakableLines(False)
                cursor.setPosition(block.position())
                cursor.setBlockFormat(fmt)
            block = block.next()

    @property
    def markdown(self) -> str:
        return self._markdown

    def _fit_height(self) -> None:
        if not self._auto_height:
            return
        width = self.viewport().width()
        if width > 0 and self.document().textWidth() != width:
            self.document().setTextWidth(width)
        margins = self.contentsMargins()
        height = (
            int(self.document().size().height())
            + margins.top()
            + margins.bottom()
            + 2 * self.frameWidth()
            + 2
        )
        if height != self.height():
            self.setFixedHeight(max(height, 20))

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._fit_height()

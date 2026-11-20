"""Action card (prompt 06 §9, docs/13 §4.2): one tool call inside a JARVIS answer.

Shows the action, a live status, the error (if any), an **Undo** button for reversible file
changes, and, while JARVIS waits for permission and this chat is on screen, the approval
choices inline (the same choices as the approval window; Deny is the default and Enter never
approves a destructive action).
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QIcon, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from jarvis.contracts.approvals import ApprovalRequest
from jarvis.ui.components.approval_dialog import BUTTONS, RISK_TEXT
from jarvis.ui.components.basic import Button, Label
from jarvis.ui.components.feedback import StatusPill
from jarvis.ui.theme import tokens as t

STATUS = {
    "running": ("Working…", "info"),
    "approval": ("Needs your approval", "warning"),
    "ok": ("Done", "success"),
    "denied": ("Not done", "neutral"),
    "error": ("Failed", "danger"),
    "cancelled": ("Cancelled", "neutral"),
    "timeout": ("Timed out", "danger"),
}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tif", ".tiff"}
TEXT_EXT = {".txt", ".srt", ".vtt", ".md"}
DECISION_TEXT = {
    "rejected_user": "You declined.",
    "timed_out_approval": "No answer in time, so it was not done.",
    "denied_policy": "Blocked by your permission settings.",
}


class ActionCard(QFrame):
    decided = Signal(str, str)  # approval id, decision
    undo_requested = Signal(str)  # undo id

    def __init__(self, call_id: str, title: str, tool: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ActionCard")
        self.call_id = call_id
        self.approval_id: str | None = None
        self.undo_id: str | None = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(t.SPACE_3, t.SPACE_2, t.SPACE_2, t.SPACE_2)
        lay.setSpacing(t.SPACE_1)
        top = QHBoxLayout()
        self.title = Label(title)
        self.title.setToolTip(tool)
        top.addWidget(self.title, 1)
        self.pill = StatusPill(*STATUS["running"])
        top.addWidget(self.pill)
        lay.addLayout(top)
        self.detail = Label("", "muted")
        self.detail.setWordWrap(True)
        self.detail.hide()
        lay.addWidget(self.detail)
        self.approval_box = QWidget()
        ab = QVBoxLayout(self.approval_box)
        ab.setContentsMargins(0, 0, 0, 0)
        self.approval_text = Label("", "secondary")
        self.approval_text.setWordWrap(True)
        ab.addWidget(self.approval_text)
        self.approval_row = QHBoxLayout()
        ab.addLayout(self.approval_row)
        self.approval_box.hide()
        lay.addWidget(self.approval_box)
        row = QHBoxLayout()
        row.addStretch(1)
        self.undo_btn = Button("Undo", "ghost", icon_name="refresh", on_click=self._undo)
        self.undo_btn.hide()
        row.addWidget(self.undo_btn)
        lay.addLayout(row)
        self.buttons: dict[str, Button] = {}
        self._thumbs = None
        self._media: QVBoxLayout | None = None
        self._progress: QProgressBar | None = None
        self._progress_text: Label | None = None

    # -- status ---------------------------------------------------------------------------
    def set_status(
        self,
        status: str,
        decision: str | None = None,
        error: str | None = None,
        undo_id: str | None = None,
    ) -> None:
        text, tone = STATUS.get(status, (status, "neutral"))
        self.pill.set_status(text, tone)  # type: ignore[arg-type]
        message = DECISION_TEXT.get(decision or "") if status == "denied" else None
        message = message or (error if status != "ok" else None)
        self.detail.setText(message or "")
        self.detail.setVisible(bool(message))
        if status != "running":
            self.clear_approval()
        self.undo_id = undo_id if status == "ok" else None
        self.undo_btn.setVisible(self.undo_id is not None)

    # -- progress (Phase 13) ----------------------------------------------------------------------
    def set_progress(self, fraction: float | None, message: str | None) -> None:
        """Live progress of a long call (media): a bar and e.g. "1:20 of 4:00 · about 2:10 left"."""
        if self._progress is None:
            box = QHBoxLayout()
            self._progress = QProgressBar()
            self._progress.setRange(0, 1000)
            self._progress.setTextVisible(False)
            self._progress.setMaximumHeight(6)
            self._progress.setAccessibleName("Progress")
            self._progress_text = Label("", "muted")
            box.addWidget(self._progress, 1)
            box.addWidget(self._progress_text)
            self.layout().insertLayout(1, box)
        if fraction is None:
            self._progress.setRange(0, 0)  # busy
        else:
            self._progress.setRange(0, 1000)
            self._progress.setValue(int(max(0.0, min(1.0, fraction)) * 1000))
        self._progress_text.setText(message or "")

    def _hide_progress(self) -> None:
        if self._progress is not None:
            self._progress.hide()
            self._progress_text.hide()

    # -- media results (Phase 13) ---------------------------------------------------------------
    def _media_rows(self, outputs: list[str], meta: list[str]) -> None:
        files = [o for o in outputs if Path(o).suffix.lower() not in IMAGE_EXT]
        if not files or self._media is not None:
            return
        box = QVBoxLayout()
        box.setSpacing(2)
        for i, out in enumerate(files[:6]):
            p = Path(out)
            row = QHBoxLayout()
            line = meta[outputs.index(out)] if outputs.index(out) < len(meta) else p.name
            text = Label(line if p.name in line else f"{p.name} · {line}", "secondary")
            text.setWordWrap(True)
            text.setToolTip(out)
            row.addWidget(text, 1)
            if p.suffix.lower() in TEXT_EXT:
                row.addWidget(Button("View", "ghost", icon_name="log",
                                     on_click=lambda _c=False, o=out: self._view_text(o)))  # fmt: skip
            row.addWidget(Button("Open", "ghost", icon_name="play" if p.suffix.lower() not in TEXT_EXT else "external",
                                 on_click=lambda _c=False, o=out: QDesktopServices.openUrl(QUrl.fromLocalFile(o))))  # fmt: skip
            if i == 0:
                row.addWidget(Button("Open folder", "ghost", icon_name="folder",
                                     on_click=lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(files[0]).parent)))))  # fmt: skip
            box.addLayout(row)
        self._media = box
        self.layout().insertLayout(self.layout().count() - 1, box)

    def _view_text(self, path: str) -> None:
        from jarvis.ui.components.transcript_view import TranscriptDialog

        TranscriptDialog(path, self.window()).exec()

    # -- image results (Phase 12) ---------------------------------------------------------------
    def set_files(
        self, inputs: list[str], outputs: list[str], meta: list[str] | None = None
    ) -> None:
        """Thumbnails of created images (click one to compare it with its original); rows with
        details for audio, video and text results."""
        self._hide_progress()
        self._media_rows(outputs, meta or [])
        imgs = [o for o in outputs if Path(o).suffix.lower() in IMAGE_EXT and Path(o).is_file()]
        if not imgs or self._thumbs is not None:
            return
        row = QHBoxLayout()
        row.setSpacing(t.SPACE_1)
        for i, out in enumerate(imgs[:4]):
            src = inputs[i] if i < len(inputs) else None
            thumb = QPushButton()
            thumb.setFlat(True)
            pix = QPixmap(out)
            if pix.isNull():
                continue
            thumb.setIcon(QIcon(pix.scaled(72, 72, Qt.AspectRatioMode.KeepAspectRatio,
                                           Qt.TransformationMode.SmoothTransformation)))  # fmt: skip
            thumb.setIconSize(QSize(72, 72))
            thumb.setToolTip(f"{out}\nClick to compare with the original")
            thumb.setAccessibleName(f"Result {Path(out).name}")
            thumb.clicked.connect(lambda _c=False, s=src, o=out: self._compare(s, o))
            row.addWidget(thumb)
        more = len(outputs) - min(4, len(imgs))
        if more > 0:
            row.addWidget(Label(f"+{more} more", "muted"))
        row.addStretch(1)
        folder = Button("Open folder", "ghost", icon_name="folder",
                        on_click=lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(imgs[0]).parent))))  # fmt: skip
        row.addWidget(folder)
        self._thumbs = row
        self.layout().insertLayout(self.layout().count() - 1, row)

    def _compare(self, src: str | None, out: str) -> None:
        from jarvis.ui.components.compare_view import CompareDialog

        CompareDialog(src, out, self.window()).exec()

    # -- inline approval --------------------------------------------------------------------
    def show_approval(self, req: ApprovalRequest) -> None:
        self.approval_id = req.id
        self.pill.set_status(*STATUS["approval"])  # type: ignore[arg-type]
        parts = []
        if req.preview is not None:
            parts.append(req.preview.summary)
        risks = [RISK_TEXT.get(str(r), str(r)) for r in req.risks]
        if risks:
            parts.append("Risk: " + ", ".join(risks))
        if req.untrusted_sources:
            parts.append(
                "⚠ Requested after reading "
                + ", ".join(req.untrusted_sources[:2])
                + ": check this is what you want."
            )
        if req.preview is not None and req.preview.items:
            shown = [
                f"• {i.action}: {i.source or ''}{' → ' + i.target if i.target else ''}"
                for i in req.preview.items[:6]
            ]
            more = len(req.preview.items) - len(shown)
            parts.append("\n".join(shown) + (f"\n… and {more} more" if more > 0 else ""))
        self.approval_text.setText("\n".join(parts))
        while self.approval_row.count():
            item = self.approval_row.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self.buttons = {}
        self.approval_row.addStretch(1)
        deny = Button("Deny", "secondary", on_click=lambda *_: self._decide("deny"))
        self.approval_row.addWidget(deny)
        for key in ("allow_always", "allow_session", "allow_once"):
            if key in req.allowed_decisions:
                label, variant = BUTTONS[key]
                btn = Button(label, variant, on_click=lambda *_, k=key: self._decide(k))
                btn.setAutoDefault(False)
                self.buttons[key] = btn
                self.approval_row.addWidget(btn)
        self.buttons["deny"] = deny
        self.approval_box.show()

    def clear_approval(self) -> None:
        self.approval_id = None
        self.approval_box.hide()

    def _decide(self, decision: str) -> None:
        if self.approval_id is not None:
            approval_id = self.approval_id
            self.clear_approval()
            self.pill.set_status(*STATUS["running"])  # type: ignore[arg-type]
            self.decided.emit(approval_id, decision)

    def _undo(self) -> None:
        if self.undo_id:
            self.undo_btn.setEnabled(False)
            self.undo_requested.emit(self.undo_id)

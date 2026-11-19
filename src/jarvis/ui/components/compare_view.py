"""Before/after comparison (prompt 12 §9): the original and the result in one view with a
slider that moves the dividing line; transparent results are shown on a checkerboard."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPen
from PySide6.QtWidgets import QDialog, QHBoxLayout, QSlider, QVBoxLayout, QWidget

from jarvis.ui.components.basic import Button, Label
from jarvis.ui.theme import tokens as t


class _Split(QWidget):
    def __init__(self, before: QImage | None, after: QImage) -> None:
        super().__init__()
        self.before = before
        self.after = after
        self.pos = 0.5
        self.setMinimumSize(480, 360)

    def _target(self) -> QRect:
        img = self.after
        scale = min(self.width() / img.width(), self.height() / img.height(), 1.0)
        w, h = int(img.width() * scale), int(img.height() * scale)
        return QRect((self.width() - w) // 2, (self.height() - h) // 2, w, h)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        r = self._target()
        size = 12
        for y in range(r.top(), r.bottom(), size):  # checkerboard behind transparency
            for x in range(r.left(), r.right(), size):
                dark = ((x - r.left()) // size + (y - r.top()) // size) % 2
                p.fillRect(
                    QRect(x, y, size, size),
                    QColor(200, 200, 200) if dark else QColor(240, 240, 240),
                )
        split = r.left() + int(r.width() * self.pos)
        if self.before is not None:
            p.save()
            p.setClipRect(QRect(r.left(), r.top(), split - r.left(), r.height()))
            p.drawImage(r, self.before)
            p.restore()
        p.save()
        p.setClipRect(QRect(split, r.top(), r.right() - split + 1, r.height()))
        p.drawImage(r, self.after)
        p.restore()
        p.setPen(QPen(QColor(56, 139, 253), 2))
        p.drawLine(split, r.top(), split, r.bottom())


class CompareDialog(QDialog):
    def __init__(self, before: str | None, after: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Before and after")
        self.resize(900, 680)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(t.SPACE_4, t.SPACE_4, t.SPACE_4, t.SPACE_4)
        b = QImage(before) if before and Path(before).is_file() else None
        a = QImage(after)
        lay.addWidget(Label(f"Left: original {Path(before).name if before else '(not available)'} · "
                            f"right: result {Path(after).name}", "secondary"))  # fmt: skip
        self.view = _Split(b if b is not None and not b.isNull() else None, a)
        lay.addWidget(self.view, 1)
        row = QHBoxLayout()
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 100)
        self.slider.setValue(50)
        self.slider.setAccessibleName("Compare position")
        self.slider.valueChanged.connect(self._moved)
        row.addWidget(self.slider, 1)
        row.addWidget(Button("Close", "secondary", on_click=self.accept))
        lay.addLayout(row)

    def _moved(self, v: int) -> None:
        self.view.pos = v / 100
        self.view.update()

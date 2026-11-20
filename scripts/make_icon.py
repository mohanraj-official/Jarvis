"""Render the app icon (the same glyph the window and tray draw) to packaging/jarvis.ico.

Usage:  uv run python scripts/make_icon.py
"""

from __future__ import annotations

import io
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PIL import Image
from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtWidgets import QApplication

from jarvis.ui.app_icon import _glyph
from jarvis.ui.theme.tokens import DARK

OUT = Path(__file__).resolve().parents[1] / "packaging" / "jarvis.ico"


def main() -> int:
    app = QApplication.instance() or QApplication(sys.argv)  # kept alive while drawing
    pal = DARK  # the dark palette: the accent badge reads well on light and dark taskbars
    images = []
    for size in (16, 24, 32, 48, 64, 128, 256):
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        _glyph(pal, size, None).save(buf, "PNG")
        images.append(Image.open(io.BytesIO(bytes(buf.data()))).convert("RGBA"))
    big = images[-1]
    big.save(OUT, format="ICO", sizes=[im.size for im in images], append_images=images[:-1])
    print(OUT, OUT.stat().st_size, "bytes")
    app.quit()
    return 0


if __name__ == "__main__":
    sys.exit(main())

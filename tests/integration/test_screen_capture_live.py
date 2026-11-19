"""Phase 10 live desktop test: real windows (opened by a child process on the real screen) are
captured by title and read with OCR; a window on the exclusion list is refused when asked for by
title and blurred in a full-screen capture (FR-VIS-001/002/005)."""

from __future__ import annotations

import asyncio
import ctypes
import os
import subprocess
import sys
import time

import pytest

from jarvis.vision import capture as cap
from jarvis.vision import ocr

pytestmark = [pytest.mark.integration, pytest.mark.live_desktop]

WINDOWS = r"""
import sys
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication, QLabel
app = QApplication(sys.argv)
wins = []
for title, text, x in (("JARVIS OCR target", "Invoice total 4721 rupees", 60),
                       ("Windows Security test", "PIN 9931 secret", 760)):
    w = QLabel(text); w.setWindowTitle(title); w.setFont(QFont("Segoe UI", 28))
    w.setStyleSheet("background: white; color: black; padding: 30px;")
    w.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint); w.move(x, 120); w.show(); wins.append(w)
QTimer.singleShot(20000, app.quit)
app.exec()
"""


def _unlocked() -> bool:
    return bool(ctypes.windll.user32.OpenInputDesktop(0, False, 0x0100))


@pytest.fixture
def windows():
    if not _unlocked():
        pytest.skip("Windows session is locked")
    env = {k: v for k, v in os.environ.items() if k != "QT_QPA_PLATFORM"}
    proc = subprocess.Popen([sys.executable, "-c", WINDOWS], env=env,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))  # fmt: skip
    try:
        for _ in range(100):
            titles = {w.title for w in cap.list_windows()}
            if {"JARVIS OCR target", "Windows Security test"} <= titles:
                break
            time.sleep(0.1)
        else:
            pytest.skip("test windows did not appear")
        time.sleep(0.6)  # painted
        yield
    finally:
        proc.kill()
        proc.wait(10)


PROCS = ["keepass.exe"]
TITLES = ["Windows Security"]


@pytest.mark.skipif(not ocr.languages(), reason="no Windows OCR language installed")
def test_capture_window_ocr_and_exclusions(windows) -> None:
    shot = cap.capture("window", excluded_processes=PROCS, excluded_titles=TITLES,
                       window_title="JARVIS OCR target")  # fmt: skip
    text = asyncio.run(ocr.recognize(shot.image)).text
    assert "4721" in text and "Invoice" in text
    assert shot.source == "window: JARVIS OCR target"
    with pytest.raises(Exception) as err:
        cap.capture("window", excluded_processes=PROCS, excluded_titles=TITLES,
                    window_title="Windows Security test")  # fmt: skip
    assert "never captures" in str(err.value)
    full = cap.capture("screen", excluded_processes=PROCS, excluded_titles=TITLES)
    assert "Windows Security test" in full.blurred
    full_text = asyncio.run(ocr.recognize(full.image)).text
    assert "9931" not in full_text and "4721" in full_text

"""Phase 10 UI: capture indicator (flash + header pill), Screenshot button, region selector
coordinates and the image viewer with OCR boxes. Real-screen capture is tested in
tests/integration/test_screen_capture_live.py."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest

from jarvis.ui.vision_ui import ImageViewer, RegionSelector

pytestmark = pytest.mark.ui


def test_capture_event_shows_flash_and_pill(desktop, qtbot) -> None:
    ui = desktop.vision_ui
    desktop.window.show()
    desktop.services.bus.publish(
        "screen.captured",
        {"capture_id": "abc", "source": "screen", "rect": [0, 0, 800, 600], "blurred": ["Vault"],
         "initiated_by": "assistant"},
    )  # fmt: skip
    qtbot.waitUntil(lambda: ui.pill.isVisible(), timeout=3000)
    assert "JARVIS captured screen" in ui.pill.toolTip() and "Vault" in ui.pill.toolTip()
    assert ui.flash.isVisible()
    qtbot.waitUntil(lambda: not ui.flash.isVisible(), timeout=2000)


def test_screenshot_button_present_in_both_composers(desktop) -> None:
    for view in (desktop.window.pages["assistant"].view, desktop.floating.view):
        btn = view.composer.shot_btn
        assert not btn.isHidden()
        assert [a.text() for a in btn.menu().actions()] == [
            "Whole screen",
            "Choose an area…",
            "A window…",
        ]


def test_region_selector_reports_physical_pixels(qtbot) -> None:
    sel = RegionSelector()
    qtbot.addWidget(sel)
    got = []
    sel.chosen.connect(got.append)
    sel.start()
    dpr = sel._screen.devicePixelRatio()
    g = sel._screen.geometry()
    QTest.mousePress(sel, Qt.MouseButton.LeftButton, pos=QPoint(10, 20))
    QTest.mouseMove(sel, QPoint(110, 70))
    QTest.mouseRelease(sel, Qt.MouseButton.LeftButton, pos=QPoint(110, 70))
    assert got and got[0] == (round((g.x() + 10) * dpr), round((g.y() + 20) * dpr),
                              round((g.x() + 111) * dpr), round((g.y() + 71) * dpr))  # fmt: skip


def test_region_selector_escape_cancels(qtbot) -> None:
    sel = RegionSelector()
    qtbot.addWidget(sel)
    got = []
    sel.chosen.connect(got.append)
    sel.start()
    QTest.keyClick(sel, Qt.Key.Key_Escape)
    assert got == [None]


def test_image_viewer_boxes_copy_and_ask(qtbot, tmp_path) -> None:
    from PIL import Image
    from PySide6.QtGui import QGuiApplication

    p = tmp_path / "c.png"
    Image.new("RGB", (200, 100), "white").save(p)
    ocr = {"text": "Hello\nWorld", "lines": [{"text": "Hello", "bbox": [10, 10, 50, 20]}]}
    dlg = ImageViewer(str(p), ocr)
    qtbot.addWidget(dlg)
    plain = dlg.view.pixmap().toImage()
    dlg.boxes.setChecked(True)
    boxed = dlg.view.pixmap().toImage()
    assert boxed.pixelColor(10, 15) != plain.pixelColor(10, 15)  # box edge drawn
    dlg.copy_text()
    assert QGuiApplication.clipboard().text() == "Hello\nWorld"
    asked = []
    dlg.ask.connect(asked.append)
    dlg._ask()
    assert asked == [str(p)]

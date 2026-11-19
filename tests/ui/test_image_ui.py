"""Phase 12 UI: result thumbnails on action cards (click → before/after), the compare dialog, and
the Settings "Image tools" card."""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from jarvis.ui.components import compare_view
from jarvis.ui.components.action_card import ActionCard
from jarvis.ui.components.compare_view import CompareDialog

pytestmark = pytest.mark.ui


def make(path: Path, color: str, mode: str = "RGB") -> str:
    Image.new(mode, (120, 80), color).save(path)
    return str(path)


def test_action_card_shows_result_thumbnails(qtbot, tmp_path: Path, monkeypatch) -> None:
    srcs = [make(tmp_path / f"p{i}.jpg", "red") for i in range(6)]
    outs = [make(tmp_path / f"p{i}-jarvis.png", "blue", "RGBA") for i in range(6)]
    card = ActionCard("c1", "Remove image backgrounds", "image.remove_background")
    qtbot.addWidget(card)
    card.set_status("ok")
    card.set_files(srcs, outs)
    from PySide6.QtWidgets import QPushButton

    thumbs = [
        b
        for b in card.findChildren(QPushButton)
        if b.toolTip().endswith("Click to compare with the original")
    ]
    assert len(thumbs) == 4  # at most four, then "+2 more"
    opened = []
    monkeypatch.setattr(compare_view.CompareDialog, "exec", lambda self: opened.append(self) or 0)
    thumbs[0].click()
    assert opened and opened[0].view.before is not None
    card.set_files(srcs, outs)  # idempotent: not added twice
    assert len([b for b in card.findChildren(QPushButton) if b.toolTip().endswith("original")]) == 4


def test_card_ignores_non_image_outputs(qtbot, tmp_path: Path) -> None:
    card = ActionCard("c2", "x", "fs.write_text")
    qtbot.addWidget(card)
    txt = tmp_path / "a.txt"
    txt.write_text("x")
    card.set_files([], [str(txt)])
    assert card._thumbs is None


def test_compare_dialog_slider(qtbot, tmp_path: Path) -> None:
    dlg = CompareDialog(make(tmp_path / "a.jpg", "red"), make(tmp_path / "b.png", "blue"))
    qtbot.addWidget(dlg)
    dlg.slider.setValue(80)
    assert dlg.view.pos == pytest.approx(0.8)
    no_src = CompareDialog(None, str(tmp_path / "b.png"))
    qtbot.addWidget(no_src)
    assert no_src.view.before is None


def test_settings_image_card(desktop, qtbot) -> None:
    page = desktop.window.pages["settings"]
    assert "Background removal" in page.image_status.text()
    assert page.image_dl.isVisibleTo(page) is (
        not desktop.services.image_assets.installed("bg_removal")
    )
    qtbot.waitUntil(lambda: "ComfyUI" in page.comfy_status.text(), timeout=8000)

"""About dialog (FR-PKG-004): version, data locations and the third-party licences."""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QLabel, QPushButton

from jarvis import __version__

pytestmark = pytest.mark.ui


def test_about_shows_version_paths_and_licences(desktop) -> None:
    from jarvis.ui.about_dialog import AboutDialog

    dlg = AboutDialog(desktop.ctx, desktop.window)
    text = "\n".join(label.text() for label in dlg.findChildren(QLabel))
    assert f"JARVIS {__version__}" in text
    assert str(desktop.ctx.paths.data) in text and str(desktop.ctx.paths.models) in text
    licences = dlg.licences.toPlainText()
    assert "PySide6" in licences and "LGPL" in licences  # the generated file, not a placeholder
    dlg.close()


def test_about_is_reachable_from_the_tray_and_settings(desktop) -> None:
    assert desktop.tray.act_about.text() == "About JARVIS"
    assert desktop.tray.act_about in desktop.tray.menu.actions()
    page = desktop.window.pages["settings"]
    assert any("About JARVIS" in b.text() for b in page.findChildren(QPushButton))
    assert callable(desktop.ctx.extras["show_about"])

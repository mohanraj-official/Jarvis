"""Design-system rules: tokens, contrast, no stray colours, icons, components."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from jarvis.ui import icons
from jarvis.ui.theme.contrast import contrast_ratio
from jarvis.ui.theme.qss import build_qss
from jarvis.ui.theme.tokens import DARK, LIGHT, Palette

pytestmark = pytest.mark.ui
UI_SRC = Path(__file__).resolve().parents[2] / "src" / "jarvis" / "ui"

TEXT_PAIRS = [
    ("text_primary", "bg_app"), ("text_primary", "bg_surface"), ("text_primary", "bg_elevated"),
    ("text_primary", "bg_input"), ("text_primary", "accent_soft"), ("text_primary", "bg_hover"),
    ("text_secondary", "bg_app"), ("text_secondary", "bg_surface"), ("text_secondary", "bg_hover"),
    ("text_muted", "bg_app"), ("text_muted", "bg_surface"),
    ("accent_fg", "accent_fill"), ("accent_fg", "accent_hover"), ("accent_fg", "accent_pressed"),
    ("accent", "bg_app"), ("accent", "bg_surface"),
    ("success", "success_soft"), ("warning", "warning_soft"), ("danger", "danger_soft"),
    ("info", "info_soft"), ("danger", "bg_surface"),
]  # fmt: skip


@pytest.mark.parametrize("pal", [DARK, LIGHT], ids=["dark", "light"])
@pytest.mark.parametrize("fg,bg", TEXT_PAIRS)
def test_text_contrast_meets_wcag_aa(pal: Palette, fg: str, bg: str) -> None:
    ratio = contrast_ratio(getattr(pal, fg), getattr(pal, bg))
    assert ratio >= 4.5, f"{pal.name}: {fg} on {bg} = {ratio:.2f}"


def test_palettes_define_the_same_tokens() -> None:
    assert DARK.as_dict().keys() == LIGHT.as_dict().keys()
    for value in [*DARK.as_dict().values(), *LIGHT.as_dict().values()]:
        assert re.fullmatch(r"#[0-9A-F]{6}", value), value


@pytest.mark.parametrize("path", sorted(UI_SRC.rglob("*.py")), ids=lambda p: p.name)
def test_no_colour_literals_outside_theme(path: Path) -> None:
    if "theme" in path.parts:
        return
    text = path.read_text(encoding="utf-8")
    assert not re.search(r"#[0-9A-Fa-f]{6}\b|rgba?\(", text), f"colour literal in {path.name}"


@pytest.mark.parametrize("pal", [DARK, LIGHT], ids=["dark", "light"])
def test_qss_uses_only_palette_colours(pal: Palette) -> None:
    qss = build_qss(pal)
    used = set(re.findall(r"#[0-9A-Fa-f]{6}", qss))
    assert used <= set(pal.as_dict().values())


def test_every_icon_renders(qapp) -> None:
    for name in icons.ICON_NAMES:
        px = icons.pixmap(name, DARK.text_primary, 18, ratio=1.0)
        img = px.toImage()
        assert not px.isNull()
        assert any(img.pixelColor(x, y).alpha() > 0 for x in range(18) for y in range(18)), name


def test_icon_button_requires_tooltip(qapp) -> None:
    from jarvis.ui.components import IconButton

    with pytest.raises(ValueError):
        IconButton("close", "")


def test_toggle_and_text_field_behaviour(qapp, qtbot) -> None:
    from jarvis.ui.components import TextField, Toggle

    toggle = Toggle("x")
    qtbot.addWidget(toggle)
    seen: list[bool] = []
    toggle.toggled.connect(seen.append)
    toggle.click()
    assert toggle.isChecked() and seen == [True]

    field = TextField("Label", help_text="help")
    qtbot.addWidget(field)
    field.set_error("Broken")
    assert field.help.text() == "Broken" and field.input.property("error") == "true"
    field.set_error(None)
    assert field.help.text() == "help" and field.input.property("error") == "false"


def test_destructive_confirm_dialog_defaults_to_cancel(qapp, qtbot) -> None:
    from jarvis.ui.components import ConfirmDialog

    dlg = ConfirmDialog("Delete?", "Gone forever", confirm_text="Delete", destructive=True)
    qtbot.addWidget(dlg)
    assert dlg.cancel_btn.isDefault()
    assert not dlg.confirm_btn.isDefault() and not dlg.confirm_btn.autoDefault()


def test_toasts_stack_and_errors_persist(qapp, qtbot) -> None:
    from PySide6.QtWidgets import QWidget

    from jarvis.ui.components import ToastHost

    host = QWidget()
    host.resize(800, 600)
    qtbot.addWidget(host)
    toasts = ToastHost(host)
    toasts.show_toast("Info", "auto", "info", timeout_ms=100)
    err = toasts.show_toast("Error", "stays", "danger")
    assert toasts.visible_count == 2
    qtbot.waitUntil(lambda: toasts.visible_count == 1, timeout=2000)
    assert not err.is_closed  # errors stay until dismissed


def test_key_hint_alternatives(qapp, qtbot) -> None:
    from PySide6.QtWidgets import QLabel

    from jarvis.ui.components import KeyHint

    hint = KeyHint("Ctrl+1 / Ctrl+2")
    qtbot.addWidget(hint)
    caps = [w.text() for w in hint.findChildren(QLabel) if w.objectName() == "KeyCap"]
    assert caps == ["Ctrl", "1", "Ctrl", "2"]


def test_deleted_widgets_do_not_break_theme_switch(qapp, qtbot) -> None:
    """Regression: theme-changed handlers were lambdas, so deleted widgets (dismissed toasts,
    removed cards, closed windows) were still called on the next theme switch."""
    from PySide6.QtWidgets import QWidget

    from jarvis.ui.components import Banner, EmptyState, IconButton, Toggle
    from jarvis.ui.theme.manager import ThemeManager

    mgr = ThemeManager.instance() or ThemeManager(qapp, "dark")
    host = QWidget()
    widgets = [IconButton("close", "x", parent=host), Toggle(parent=host), Banner("hi", parent=host),
               EmptyState("tasks", "t", "b", parent=host)]  # fmt: skip
    assert widgets
    host.deleteLater()
    qtbot.wait(50)  # let deleteLater run
    mgr.apply("light")  # pytest-qt fails the test if any slot raises
    mgr.apply("dark")


THEME_LAMBDA = re.compile(r"(theme|mgr)\.changed\.connect\(\s*lambda", re.S)


@pytest.mark.parametrize("path", sorted(UI_SRC.rglob("*.py")), ids=lambda p: p.name)
def test_theme_signal_uses_bound_methods(path: Path) -> None:
    """The theme manager outlives widgets; only bound-method slots auto-disconnect."""
    assert not THEME_LAMBDA.search(path.read_text(encoding="utf-8")), path.name

"""Models page against the real ModelManager wired to a scripted provider (never the real
Ollama on this machine)."""

from __future__ import annotations

import pytest

from jarvis.brain.providers.fake import FakeProvider, FakeRuntime

pytestmark = pytest.mark.ui


@pytest.fixture
def models_ui(desktop, qtbot):
    fake = FakeProvider(models={"qwen3:4b": ["completion", "tools", "thinking"]}, token_delay=0.002)
    mm = desktop.services.models
    mm.provider = fake
    mm.runtime = FakeRuntime("stopped")
    desktop.window.show()
    desktop.window.show_page("models")
    page = desktop.window.pages["models"]
    page.refresh()
    qtbot.waitUntil(
        lambda: page.state is not None and page.state.health.status == "stopped", timeout=3000
    )
    return desktop, page, fake


def test_models_page_is_registered_with_shortcut(desktop) -> None:
    assert "models" in desktop.window.pages
    assert desktop.window.specs["models"].shortcut == "Ctrl+4"


def test_engine_stopped_then_started(models_ui, qtbot) -> None:
    desktop, page, _ = models_ui
    assert page.engine_pill.text() == "Stopped"
    assert page.start_btn.isVisible()
    assert "AI engine stopped" in desktop.window.header.ai_pill.text()
    page.start_engine()
    qtbot.waitUntil(lambda: page.engine_pill.text() == "Running", timeout=3000)
    assert not page.start_btn.isVisible()
    assert "already running" in page.engine_detail.text()


def test_catalog_cards_show_real_metadata(models_ui, qtbot) -> None:
    _desktop, page, _ = models_ui
    page.start_engine()
    qtbot.waitUntil(lambda: page.engine_pill.text() == "Running", timeout=3000)
    card = page.cards["qwen3:1.7b"]
    assert card.license_pill.text() == "Apache-2.0"
    assert card.fit_pill.text() == "Good fit"
    assert "1.3 GB download" in card.meta.text() and "RAM (estimate)" in card.meta.text()
    assert card.download_btn.isVisible() and card.download_btn.isEnabled()
    big = page.cards["qwen3:8b"]
    assert big.fit_pill.text() == "Slow on this laptop"
    installed = page.cards["qwen3:4b"]
    assert installed.status.text() == "Installed" and installed.delete_btn.isVisible()


def test_assign_profile_makes_ai_ready(models_ui, qtbot) -> None:
    desktop, page, _ = models_ui
    page.start_engine()
    qtbot.waitUntil(lambda: page.profile_selects["balanced"].isEnabled(), timeout=3000)
    sel = page.profile_selects["balanced"]
    sel.set_value("qwen3:4b")
    page.set_profile("balanced")
    qtbot.waitUntil(
        lambda: desktop.window.header.ai_pill.text() == "AI ready · qwen3:4b", timeout=3000
    )
    assert desktop.store.current.models.profiles.balanced == "qwen3:4b"
    assert desktop.floating.ai_pill.text() == "AI ready · qwen3:4b"
    vision = page.profile_selects["vision"]
    assert vision.count() == 1  # qwen3:4b has no vision capability -> only "none"


def test_download_shows_progress_and_installs(models_ui, qtbot) -> None:
    desktop, page, fake = models_ui
    page.start_engine()
    qtbot.waitUntil(lambda: page.engine_pill.text() == "Running", timeout=3000)
    page.download("qwen3:1.7b")
    card = page.cards["qwen3:1.7b"]
    qtbot.waitUntil(lambda: card.status.text() == "Installed", timeout=5000)
    assert "qwen3:1.7b" in fake.pulled
    assert desktop.store.current.models.profiles.fast == "qwen3:1.7b"
    assert not card.progress.isVisible()
    qtbot.waitUntil(lambda: desktop.window.toasts.visible_count >= 1, timeout=3000)


def test_header_pill_opens_models(models_ui, qtbot) -> None:
    desktop, _page, _ = models_ui
    desktop.window.show_page("assistant")
    desktop.window.header.ai_pill.clicked.emit()
    assert desktop.window.current_page == "models"

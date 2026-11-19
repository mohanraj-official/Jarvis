"""Chat UI (Assistant page, floating chat) against the real ConversationService wired to a
scripted provider. Includes the streaming responsiveness test (NFR-PERF-001)."""

from __future__ import annotations

from collections import namedtuple

import pytest
from PySide6.QtCore import Qt

from jarvis.brain.providers.fake import FakeProvider, FakeRuntime
from jarvis.contracts.llm import ChatRequest
from jarvis.ui.watchdog import StallWatchdog

pytestmark = pytest.mark.ui


def respond(req: ChatRequest) -> str:
    system = req.messages[0].content
    if "short titles for chat" in system:
        return '{"title": "Sourdough Basics"}'
    last = req.messages[-1].content
    if "essay" in last:
        return " ".join(f"word{i}" for i in range(1500))
    return "Here is **bold** text and code:\n\n```python\nprint('hi')\n```\n\nDone."


@pytest.fixture
def chat_ui(desktop, qtbot, monkeypatch):
    # Never depend on how much RAM this machine has free right now.
    plenty = namedtuple("vm", "total available")(16 * 2**30, 12 * 2**30)
    monkeypatch.setattr("jarvis.brain.model_manager.psutil.virtual_memory", lambda: plenty)
    fake = FakeProvider(models={"qwen3:4b-instruct": ["completion", "tools"], "qwen3:1.7b": ["completion"]},
                        token_delay=0.001, responder=respond)  # fmt: skip
    mm = desktop.services.models
    mm.provider = fake
    mm.runtime = FakeRuntime("running")
    desktop.store.update(
        {"models": {"profiles": {"balanced": "qwen3:4b-instruct", "fast": "qwen3:1.7b"}}}
    )
    desktop.services.chat.idle_delay_s = 0.05
    desktop.bridge.call(mm.refresh())
    page = desktop.window.pages["assistant"]
    qtbot.waitUntil(lambda: page.composer.input.isEnabled(), timeout=3000)
    desktop.window.show()
    desktop.window.show_page("assistant")
    return desktop, page, fake


def last_widget(view):
    return view.widgets[view.order[-1]]


def test_chat_enabled_when_engine_ready(chat_ui) -> None:
    _desktop, page, _ = chat_ui
    assert page.composer.input.isVisible() and not page.composer.status.isVisible()
    assert page.view.empty.isVisible() and page.view.empty_examples[0].isEnabled()
    assert page.composer.model_label.text() == "qwen3:4b-instruct"


def test_send_streams_and_renders_markdown(chat_ui, qtbot) -> None:
    _desktop, page, _ = chat_ui
    page.composer.input.setPlainText("How do I start a sourdough starter?")
    qtbot.keyClick(page.composer.input, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: len(page.view.order) == 2, timeout=3000)
    answer = last_widget(page.view)
    qtbot.waitUntil(lambda: answer.record.status == "complete", timeout=5000)
    assert "print('hi')" in answer.body.toPlainText()
    assert answer.copy_btn.isVisible() and answer.code_btns.count() == 1
    assert answer.regen_btn.isVisible()
    assert (
        answer.meta.text().startswith("qwen3:4b-instruct") and "cut off" not in answer.meta.text()
    )
    assert not page.composer.streaming and page.composer.input.toPlainText() == ""
    assert answer.body.height() >= answer.body.document().size().height()  # not clipped
    qtbot.waitUntil(lambda: page.sidebar.list.count() == 1, timeout=3000)
    qtbot.waitUntil(lambda: page.title.text() == "Sourdough Basics", timeout=4000)
    qtbot.waitUntil(lambda: page.sidebar.list.item(0).text() == "Sourdough Basics", timeout=3000)


def test_stop_button_cancels(chat_ui, qtbot) -> None:
    _desktop, page, _ = chat_ui
    page.view.send("write an essay", [])
    qtbot.waitUntil(lambda: page.composer.stop_btn.isVisible(), timeout=3000)
    answer = last_widget(page.view)
    qtbot.waitUntil(lambda: "word" in answer.body.toPlainText(), timeout=3000)
    qtbot.mouseClick(page.composer.stop_btn, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: answer.record.status == "cancelled", timeout=3000)
    assert answer.pill.text() == "Stopped" and page.composer.send_btn.isVisible()


def test_up_arrow_recalls_last_message(chat_ui, qtbot) -> None:
    _desktop, page, _ = chat_ui
    page.view.send("first message", [])
    page.composer.last_sent = "first message"
    qtbot.keyClick(page.composer.input, Qt.Key.Key_Up)
    assert page.composer.input.toPlainText() == "first message"


def test_floating_window_follows_the_same_conversation(chat_ui, qtbot) -> None:
    desktop, page, _ = chat_ui
    page.view.send("hello from main", [])
    qtbot.waitUntil(lambda: page.view.conversation_id is not None, timeout=3000)
    fl = desktop.floating
    qtbot.waitUntil(lambda: fl.view.conversation_id == page.view.conversation_id, timeout=3000)
    qtbot.waitUntil(lambda: len(fl.view.order) == 2, timeout=5000)
    qtbot.waitUntil(lambda: last_widget(fl.view).record.status == "complete", timeout=5000)
    qtbot.waitUntil(
        lambda: not page.composer.streaming and not fl.view.composer.streaming, timeout=3000
    )
    fl.view.send("and from floating", [])
    qtbot.waitUntil(lambda: len(page.view.order) == 4, timeout=5000)
    fl.new_chat()
    assert page.view.conversation_id is None


def test_error_answer_offers_models_page(chat_ui, qtbot) -> None:
    desktop, page, fake = chat_ui
    from jarvis.contracts.errors import ErrorCode, JarvisError

    def boom(_req):
        raise JarvisError.of(ErrorCode.UNAVAILABLE, "The local AI engine (Ollama) is not running.")

    fake.responder = boom
    page.view.send("hi", [])
    qtbot.waitUntil(
        lambda: len(page.view.order) == 2 and last_widget(page.view).record.status == "error",
        timeout=4000,
    )
    answer = last_widget(page.view)
    assert answer.pill.text() == "Failed" and answer.error_box.count() == 1
    answer.open_models.emit()
    assert desktop.window.current_page == "models"


@pytest.mark.slow
def test_gui_responsive_while_streaming_long_answer(chat_ui, qtbot) -> None:
    _desktop, page, _ = chat_ui
    watchdog = StallWatchdog(interval_ms=20, threshold_ms=100)
    watchdog.start()
    page.view.send("write an essay", [])
    qtbot.waitUntil(lambda: len(page.view.order) == 2, timeout=3000)
    answer = last_widget(page.view)
    qtbot.waitUntil(lambda: answer.record.status == "complete", timeout=30_000)
    watchdog.stop()
    assert "word1499" in answer.body.toPlainText()
    assert watchdog.max_gap_ms < 100, f"GUI stalled {watchdog.max_gap_ms:.0f} ms while streaming"


@pytest.mark.live_ollama
@pytest.mark.slow
@pytest.mark.timing
def test_live_gui_responsive_while_real_model_streams(desktop, qtbot) -> None:
    """NFR-PERF-001 with the real Balanced model: 1 000+ tokens streamed into the Assistant
    page while a 20 ms watchdog measures the longest GUI-thread stall."""
    from jarvis.brain.providers.ollama import OllamaProvider

    provider = OllamaProvider()
    health = desktop.bridge.call(provider.health()).result(10)
    names = (
        {m.name for m in desktop.bridge.call(provider.list_models()).result(10)}
        if health.status == "running"
        else set()
    )
    if "qwen3:4b-instruct" not in names:
        desktop.bridge.call(provider.aclose()).result(10)
        pytest.skip("Ollama is not running or qwen3:4b-instruct is not installed")
    mm = desktop.services.models
    mm.provider = provider
    mm.runtime = FakeRuntime("running")  # the external Ollama server is already running
    desktop.store.update({"models": {"profiles": {"balanced": "qwen3:4b-instruct", "fast": "qwen3:1.7b"}},
                          "chat": {"max_answer_tokens": 1100}})  # fmt: skip
    desktop.bridge.call(mm.refresh()).result(10)
    page = desktop.window.pages["assistant"]
    qtbot.waitUntil(lambda: page.composer.input.isEnabled(), timeout=5000)
    desktop.window.show()
    desktop.window.show_page("assistant")
    watchdog = StallWatchdog(interval_ms=20, threshold_ms=100)
    watchdog.start()
    page.view.send("Write a detailed 1500-word essay on the history of the printing press.", [])
    qtbot.waitUntil(lambda: len(page.view.order) == 2, timeout=5000)
    answer = last_widget(page.view)
    # ADR-025: full CPU speed is requested while the answer streams (the window is usually not
    # in front during this test, which is exactly when Windows would throttle JARVIS).
    qtbot.waitUntil(lambda: desktop.power.full_speed, timeout=5000)
    # 1 100 tokens at 6.5–10 tokens/s (varies with laptop heat: 6.5 after a long test run) —
    # this waits for the stream; the assertion that matters is the GUI gap below.
    qtbot.waitUntil(lambda: answer.record.status != "streaming", timeout=300_000)
    watchdog.stop()
    qtbot.waitUntil(lambda: not desktop.power.full_speed, timeout=5000)  # handed back
    if answer.record.status == "error" and "memory" in (
        answer.record.metadata.get("error") or {}
    ).get("message", ""):
        pytest.skip(answer.record.metadata["error"]["message"])
    assert answer.record.status == "complete", answer.record.metadata
    tokens = answer.record.completion_tokens or 0
    print(f"\nLIVE UI stream: {tokens} tokens, {answer.record.metadata.get('tokens_per_second')} tok/s, "
          f"max GUI gap {watchdog.max_gap_ms:.0f} ms, stalls {[round(g) for _, g in watchdog.stall_log]}")  # fmt: skip
    assert tokens >= 1000
    assert watchdog.max_gap_ms < 100, f"GUI stalled {watchdog.max_gap_ms:.0f} ms while streaming"
    desktop.bridge.call(provider.aclose()).result(10)

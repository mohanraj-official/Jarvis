"""Phase 9 UI: Voice page, header pill and overlay states, transcript → composer → auto-send
(and cancel), tray kill switch, and the GUI staying responsive while 30 s of speech is
transcribed (the worker is a separate process)."""

from __future__ import annotations

import wave
from pathlib import Path

import numpy as np
import pytest

from jarvis.core.paths import resolve_paths
from jarvis.voice.assets import VoiceAssets, load_manifest

pytestmark = pytest.mark.ui
REPO = Path(__file__).resolve().parents[2]


def publish(desktop, topic: str, payload: dict) -> None:
    desktop.services.bus.publish(topic, payload)


def test_voice_page_renders_and_explains(desktop, qtbot) -> None:
    win = desktop.window
    win.show()
    win.show_page("voice")
    page = win.pages["voice"]
    page.refresh()
    assert page.toggle_btn.text() == "Turn voice on"
    assert "Ctrl+Alt+Space" in page.how.text() and "Ctrl+Alt+M" in page.how.text()
    assert page.dl_btn.isVisible()  # test data folder: nothing downloaded
    assert page.language.value() == "en"
    assert "Approvals are never given by voice" in " ".join(
        w.text() for w in page.findChildren(type(page.how))
    )
    # header pill hidden until speech recognition is installed
    assert not desktop.voice_ui.pill.isVisible()


def test_overlay_and_pill_follow_state(desktop, qtbot) -> None:
    ui = desktop.voice_ui
    publish(desktop, "voice.state", {"state": "recording", "label": "Listening…"})
    qtbot.waitUntil(lambda: ui.overlay.isVisible(), timeout=3000)
    assert ui.overlay.state.text() == "Listening…" and ui.overlay.level.isVisible()
    publish(desktop, "voice.level", {"dbfs": -20})
    qtbot.waitUntil(lambda: ui.overlay.level.value() == 40, timeout=3000)
    publish(desktop, "voice.state", {"state": "speaking", "label": "Speaking…"})
    qtbot.waitUntil(lambda: ui.overlay.state.text() == "Speaking…", timeout=3000)
    publish(desktop, "voice.state", {"state": "idle", "label": "Ready"})
    qtbot.waitUntil(lambda: not ui.overlay.isVisible(), timeout=3000)
    assert ui.pill.text() == "Mic ready"


def test_transcript_goes_to_composer_and_is_sent(desktop, qtbot, monkeypatch) -> None:
    win = desktop.window
    win.show()
    win.show_page("assistant")
    view = win.pages["assistant"].view
    sent = []
    monkeypatch.setattr(
        view, "send", lambda text, files, on_started=None: sent.append((text, on_started))
    )
    awaited = []
    monkeypatch.setattr(
        desktop.services.voice, "awaiting_reply", lambda c, m: awaited.append((c, m))
    )
    publish(desktop, "voice.transcript",
            {"text": "What is the weather in Chennai", "auto_send": True, "delay_s": 0.2})  # fmt: skip
    qtbot.waitUntil(lambda: bool(sent), timeout=3000)
    assert sent[0][0] == "What is the weather in Chennai"
    assert view.composer.input.toPlainText() == ""

    class Turn:
        conversation_id, assistant_message_id = "c9", "m9"

    sent[0][1](Turn())
    assert awaited == [("c9", "m9")]


def test_transcript_can_be_edited_and_cancelled(desktop, qtbot, monkeypatch) -> None:
    ui = desktop.voice_ui
    desktop.window.show()
    desktop.window.show_page("assistant")
    view = desktop.window.pages["assistant"].view
    sent, dropped = [], []
    monkeypatch.setattr(view, "send", lambda text, files, on_started=None: sent.append(text))
    monkeypatch.setattr(desktop.services.voice, "transcript_dropped", lambda: dropped.append(1))
    publish(
        desktop, "voice.transcript", {"text": "Delete my files", "auto_send": True, "delay_s": 1.0}
    )
    qtbot.waitUntil(lambda: view.composer.input.toPlainText() == "Delete my files", timeout=3000)
    view.composer.input.setPlainText("Delete my temp files")  # edited before it is sent
    qtbot.waitUntil(lambda: bool(sent), timeout=3000)
    assert sent == ["Delete my temp files"]
    publish(desktop, "voice.transcript", {"text": "Never mind", "auto_send": True, "delay_s": 1.0})
    qtbot.waitUntil(lambda: ui._pending is not None, timeout=3000)
    ui.cancel_send()
    qtbot.wait(1300)
    assert sent == ["Delete my temp files"]
    qtbot.waitUntil(lambda: dropped == [1], timeout=3000)
    assert view.composer.input.toPlainText() == "Never mind"  # kept for the user


def test_tray_kill_switch_without_models_explains(desktop, qtbot) -> None:
    toasts = []
    desktop.ctx.signals.toast.connect(lambda *a: toasts.append(a))
    desktop.tray.voice_toggled.emit()  # voice is off → tries to turn it on
    qtbot.waitUntil(lambda: bool(toasts), timeout=5000)
    assert toasts[0][0] == "Voice" and "not downloaded" in toasts[0][1]
    assert desktop.services.voice.state.value == "off"


ASSETS = VoiceAssets(load_manifest(REPO / "config" / "voice_assets.toml"),
                     resolve_paths().models / "voice")  # fmt: skip


@pytest.mark.slow
@pytest.mark.timing
@pytest.mark.skipif(not ASSETS.installed("stt_en"), reason="speech model not downloaded")
def test_gui_responsive_while_transcribing_30s(desktop, qtbot) -> None:
    from jarvis.core.procs import ProcessSupervisor
    from jarvis.ui.watchdog import StallWatchdog
    from jarvis.voice.stt_client import STTClient

    with wave.open(str(REPO / "tests/fixtures/voice/open_vscode_david.wav")) as w:
        clip = np.frombuffer(w.readframes(w.getnframes()), np.int16)
    audio = np.concatenate([clip, np.zeros(8000, np.int16)] * 7)[: 16000 * 30]
    client = STTClient(ProcessSupervisor())
    desktop.window.show()
    dog = StallWatchdog(interval_ms=20, threshold_ms=100)
    dog.start()
    fut = desktop.bridge.call(
        client.transcribe(audio.tobytes(), ASSETS.root / "whisper" / "base.en", "en")
    )
    qtbot.waitUntil(fut.done, timeout=180_000)
    dog.stop()
    desktop.bridge.call(client.stop()).result(10)
    t = fut.result()
    print(
        f"\n30 s of speech transcribed in {t.elapsed_s:.1f} s; max GUI gap {dog.max_gap_ms:.0f} ms"
    )
    assert "visual studio" in t.text.lower()
    assert dog.max_gap_ms < 100

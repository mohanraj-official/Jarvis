"""Voice in the desktop UI (prompt 09 §9–10): push-to-talk and kill-switch hotkeys, the tray
item, the header microphone pill, the floating voice overlay, and sending transcripts.

Transcripts go through the normal chat: the text appears in the composer (editable) and is
sent after a short delay, exactly like typed text. Approvals are never answered by voice.
"""

from __future__ import annotations

import ctypes
import logging
from typing import Any

from PySide6.QtCore import QObject, Qt, QTimer
from PySide6.QtWidgets import QApplication, QHBoxLayout, QProgressBar, QVBoxLayout, QWidget

from jarvis.contracts.events import Event
from jarvis.ui.components.basic import Button, Label
from jarvis.ui.components.feedback import StatusPill
from jarvis.ui.context import UiContext
from jarvis.ui.hotkey import parse_combo
from jarvis.ui.theme import tokens as t

log = logging.getLogger(__name__)

PILL = {
    "off": ("Mic off", "neutral"),
    "idle": ("Mic ready", "neutral"),
    "recording": ("Listening…", "info"),
    "transcribing": ("Transcribing…", "info"),
    "thinking": ("Thinking…", "info"),
    "speaking": ("Speaking…", "info"),
}
ACTIVE = {"recording", "transcribing", "thinking", "speaking"}


def key_down(vk: int) -> bool:
    try:
        return bool(ctypes.windll.user32.GetAsyncKeyState(vk) & 0x8000)
    except (AttributeError, OSError):
        return False


class VoiceOverlay(QWidget):
    """Small always-on-top bar: live state, level, transcript countdown, Stop."""

    def __init__(self, on_stop, on_cancel_send) -> None:
        super().__init__(
            None,
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setObjectName("VoiceOverlay")
        self.setAccessibleName("JARVIS voice status")
        frame = QWidget(self)
        frame.setObjectName("Card")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(frame)
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(t.SPACE_4, t.SPACE_3, t.SPACE_3, t.SPACE_3)
        row = QHBoxLayout()
        self.state = Label("", "heading")
        row.addWidget(self.state, 1)
        self.cancel_btn = Button("Don't send", "ghost", on_click=on_cancel_send)
        self.cancel_btn.hide()
        row.addWidget(self.cancel_btn)
        self.stop_btn = Button("Stop", "secondary", icon_name="stop", on_click=on_stop)
        row.addWidget(self.stop_btn)
        lay.addLayout(row)
        self.detail = Label("", "secondary")
        self.detail.setWordWrap(True)
        self.detail.hide()
        lay.addWidget(self.detail)
        self.level = QProgressBar()
        self.level.setRange(0, 60)
        self.level.setTextVisible(False)
        self.level.setFixedHeight(6)
        lay.addWidget(self.level)
        self.setFixedWidth(420)

    def place(self) -> None:
        screen = QApplication.primaryScreen()
        if screen is None:
            return
        g = screen.availableGeometry()
        self.adjustSize()
        self.move(g.center().x() - self.width() // 2, g.bottom() - self.height() - 24)

    def set_level(self, dbfs: float) -> None:
        self.level.setValue(int(max(0.0, min(60.0, dbfs + 60))))


class VoiceController(QObject):
    def __init__(self, ctx: UiContext, window, floating, tray) -> None:
        super().__init__()
        self.ctx = ctx
        self.window = window
        self.floating = floating
        self.tray = tray
        self.voice = ctx.services.voice
        self.state = "off"
        self.pill = StatusPill("Mic off", "neutral")
        self.pill.set_clickable(True)
        self.pill.clicked.connect(lambda: self.window.show_page("voice"))
        window.header.add_action(self.pill)
        self.overlay = VoiceOverlay(self.stop, self.cancel_send)
        self._send_timer = QTimer(self)
        self._send_timer.setSingleShot(True)
        self._send_timer.timeout.connect(self._send_now)
        self._pending: tuple[Any, str] | None = None  # (view, text)
        self._ptt_timer = QTimer(self)
        self._ptt_timer.setInterval(20)  # 50 Hz release polling, only while talking (ADR-013)
        self._ptt_timer.timeout.connect(self._poll_ptt)
        self._ptt_vk = 0
        self.ptt_combo: str | None = None
        self.mute_combo: str | None = None
        for view in self._views():
            view.composer.mic_clicked.connect(self.toggle)
        tray.voice_toggled.connect(self.kill_switch)
        ctx.bridge.event.connect(self._on_event)
        self.register_hotkeys()
        self.refresh()

    # -- hotkeys -----------------------------------------------------------------------------
    def register_hotkeys(self) -> None:
        hk = self.ctx.hotkeys
        if hk is None:
            return
        s = self.ctx.settings.voice
        for name in ("voice_ptt", "voice_mute"):
            hk.unregister(name)
        r = hk.register("voice_ptt", s.push_to_talk_hotkey, self._ptt_pressed)
        self.ptt_combo = r.combo if r.ok else None
        if r.ok:
            self._ptt_vk = parse_combo(s.push_to_talk_hotkey).vk
        r2 = hk.register("voice_mute", s.mute_hotkey, self.kill_switch)
        self.mute_combo = r2.combo if r2.ok else None

    def _ptt_pressed(self) -> None:
        if not self._installed():
            self.ctx.toast("Voice is not set up", "Download the speech model on the Voice page.")
            return
        self.ctx.bridge.call(self.voice.push_to_talk(True), None, self._fail)
        self._ptt_timer.start()

    def _poll_ptt(self) -> None:
        if not key_down(self._ptt_vk):
            self._ptt_timer.stop()
            self.ctx.bridge.call(self.voice.push_to_talk(False))

    # -- actions -----------------------------------------------------------------------------
    def toggle(self) -> None:
        if not self._installed():
            self.window.show_page("voice")
            self.window.bring_to_front()
            return
        self.ctx.bridge.call(self.voice.toggle_listen(), None, self._fail)

    def stop(self) -> None:
        self.cancel_send()
        self.ctx.bridge.call(self.voice.cancel())

    def kill_switch(self) -> None:
        if self.state == "off":
            self.ctx.bridge.call(self.voice.enable(), None, self._fail)
        else:
            self.cancel_send()
            self.ctx.bridge.call(self.voice.disable())

    def _fail(self, err) -> None:
        self.ctx.toast("Voice", f"{err.message} {err.hint or ''}".strip(), "warning")

    def _installed(self) -> bool:
        a = self.voice.assets
        return a.installed("stt_en") or a.installed("stt_multi")

    # -- transcripts --------------------------------------------------------------------------
    def _views(self):
        return [self.window.pages["assistant"].view, self.floating.view]

    def _target_view(self):
        """The chat the user is looking at; otherwise the floating assistant (voice-first)."""
        main = self.window
        page = main.pages["assistant"]
        if main.isVisible() and not main.isMinimized() and main.current_page == "assistant":
            return page.view
        if not self.floating.isVisible():
            self.floating.toggle()
        return self.floating.view

    def _on_transcript(self, p: dict[str, Any]) -> None:
        text = p.get("text", "").strip()
        if not text:
            return
        view = self._target_view()
        view.composer.input.setPlainText(text)
        self._pending = (view, text)
        if p.get("auto_send", True):
            delay = float(p.get("delay_s", 1.5))
            self.overlay.detail.setText(f"“{text}”\nSending in {delay:g} s…")
            self.overlay.detail.show()
            self.overlay.cancel_btn.show()
            self._send_timer.start(int(delay * 1000))
        else:
            view.voice_turn = self._turn_started
            view.focus_input()
            self.overlay.detail.setText(f"“{text}”\nPress Enter to send.")
            self.overlay.detail.show()

    def _send_now(self) -> None:
        if self._pending is None:
            return
        view, original = self._pending
        self._pending = None
        self.overlay.cancel_btn.hide()
        text = view.composer.input.toPlainText().strip() or original
        if view.composer.streaming:
            self.ctx.toast("JARVIS is still answering", "Your words are in the message box.")
            self.ctx.bridge.call(self._dropped())
            return
        view.composer.input.clear()
        view.send(text, [], self._turn_started)

    def _turn_started(self, turn) -> None:
        self.voice.awaiting_reply(turn.conversation_id, turn.assistant_message_id)

    def cancel_send(self) -> None:
        if self._pending is not None:
            self._send_timer.stop()
            self._pending = None
            self.overlay.cancel_btn.hide()
            self.overlay.detail.setText("Not sent. Your words are in the message box.")
            self.ctx.bridge.call(self._dropped())

    async def _dropped(self) -> None:
        self.voice.transcript_dropped()

    # -- state display -------------------------------------------------------------------------
    def refresh(self) -> None:
        installed = self._installed()
        st = self.state
        wake = self.voice.status().get("wake_word")
        text, tone = PILL.get(st, ("Mic", "neutral"))
        if st == "idle" and wake:
            text, tone = "Listening for “Hey Jarvis”", "warning"
        tip = {
            "off": "Voice is off. Click to set it up.",
            "idle": "Voice is on; the microphone opens when you talk"
            + (f" ({self.ptt_combo})" if self.ptt_combo else "")
            + (". Wake word on: the microphone is open." if wake else "."),
        }.get(st, "Click to open Voice settings.")
        self.pill.set_status(text, tone, tip)  # type: ignore[arg-type]
        self.pill.setVisible(installed)
        for view in self._views():
            view.composer.set_mic(installed, st == "recording",
                                  f"Talk to JARVIS (or hold {self.ptt_combo})" if self.ptt_combo
                                  else "Talk to JARVIS")  # fmt: skip
        self.tray.set_voice(installed, st != "off", self.mute_combo)
        if st in ACTIVE:
            self.overlay.state.setText(PILL[st][0])
            self.overlay.level.setVisible(st == "recording")
            if not self.overlay.isVisible():
                self.overlay.place()
                self.overlay.show()
        elif self._pending is None:
            self.overlay.detail.hide()
            self.overlay.hide()

    def _on_event(self, ev: Event) -> None:
        topic = ev.topic
        if not topic.startswith("voice."):
            return
        p = ev.payload if isinstance(ev.payload, dict) else {}
        if topic == "voice.state":
            self.state = p.get("state", "off")
            if self.state != "thinking" and self._pending is None:
                self.overlay.detail.hide()
            self.refresh()
        elif topic == "voice.level":
            self.overlay.set_level(float(p.get("dbfs", -60)))
        elif topic == "voice.transcript":
            self._on_transcript(p)
        elif topic == "voice.notice":
            self.ctx.toast(p.get("message", ""), "", "info")
        elif topic == "voice.error":
            self.ctx.toast("Voice problem", f"{p.get('message', '')} {p.get('hint', '')}".strip(),
                           "warning")  # fmt: skip
        elif topic == "voice.mic":
            self.refresh()

    def teardown(self) -> None:
        """Stop timers and delete the parentless overlay on the GUI thread (not later, from
        whichever thread Python's garbage collector happens to run on)."""
        for timer in (self._ptt_timer, self._send_timer):
            timer.stop()
        self.ctx.bridge.event.disconnect(self._on_event)
        self.overlay.close()
        self.overlay.deleteLater()

"""Voice page (prompt 09 §9): models, devices with a live level meter, speaker test, modes,
language, voices (incl. the Windows Tamil voice) and the latency of the last turns."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QProgressBar

from jarvis.contracts.events import Event
from jarvis.contracts.tasks import TaskSpec
from jarvis.ui.components.basic import Button, Card, Label, Select, Toggle
from jarvis.ui.components.feedback import StatusPill
from jarvis.ui.context import UiContext
from jarvis.ui.pages.common import PageBase
from jarvis.voice import audio_io
from jarvis.voice.tts import windows_voices

LANGUAGES = [
    ("en", "English (fast, base.en)"),
    ("ta", "Tamil (small model)"),
    ("auto", "Detect the language (slower)"),
]


class VoicePage(PageBase):
    def __init__(self, ctx: UiContext) -> None:
        super().__init__(
            "Voice",
            "Talk to JARVIS. Speech is recognised and spoken on this laptop; audio is not saved.",
        )
        self.ctx = ctx
        self.voice = ctx.services.voice
        self._visible = False
        self._testing = False

        # -- on/off -------------------------------------------------------------------------
        top = Card()
        row = QHBoxLayout()
        row.addWidget(Label("Voice", "heading"))
        self.state = StatusPill("Off", "neutral")
        row.addWidget(self.state)
        row.addStretch(1)
        self.toggle_btn = Button("Turn voice on", "primary", on_click=self.toggle_voice)
        row.addWidget(self.toggle_btn)
        top.body.addLayout(row)
        self.how = Label("", "secondary")
        self.how.setWordWrap(True)
        top.body.addWidget(self.how)
        self.body.addWidget(top)

        # -- models -------------------------------------------------------------------------
        models = Card()
        models.body.addWidget(Label("Speech models", "heading"))
        self.models_grid = QGridLayout()
        models.body.addLayout(self.models_grid)
        self.dl_btn = Button("Download missing models", "secondary", on_click=self.download)
        models.body.addWidget(self.dl_btn)
        self.body.addWidget(models)

        # -- devices ------------------------------------------------------------------------
        dev = Card()
        dev.body.addWidget(Label("Microphone and speaker", "heading"))
        grid = QGridLayout()
        grid.addWidget(Label("Microphone", "caption"), 0, 0)
        self.input = Select([("", "Windows default")])
        self.input.activated.connect(lambda _i: self._save({"input_device": self.input.value()}))
        grid.addWidget(self.input, 0, 1)
        self.test_mic_btn = Button("Test microphone", "secondary", on_click=self.test_mic)
        grid.addWidget(self.test_mic_btn, 0, 2)
        self.meter = QProgressBar()
        self.meter.setRange(0, 60)
        self.meter.setTextVisible(False)
        self.meter.setFixedHeight(8)
        self.meter.setAccessibleName("Microphone level")
        grid.addWidget(self.meter, 1, 1, 1, 2)
        grid.addWidget(Label("Speaker", "caption"), 2, 0)
        self.output = Select([("", "Windows default")])
        self.output.activated.connect(lambda _i: self._save({"output_device": self.output.value()}))
        grid.addWidget(self.output, 2, 1)
        grid.addWidget(Button("Test speaker", "secondary", on_click=self.test_speaker), 2, 2)
        grid.setColumnStretch(1, 1)
        dev.body.addLayout(grid)
        self.body.addWidget(dev)

        # -- how it listens and speaks ------------------------------------------------------
        opts = Card()
        opts.body.addWidget(Label("Listening and speaking", "heading"))
        lg = QGridLayout()
        lg.addWidget(Label("Language you speak", "caption"), 0, 0)
        self.language = Select(LANGUAGES)
        self.language.activated.connect(
            lambda _i: self._save({"language": self.language.value()}, apply=True)
        )
        lg.addWidget(self.language, 0, 1)
        lg.setColumnStretch(1, 1)
        opts.body.addLayout(lg)
        self.toggles: dict[str, Toggle] = {}
        for key, text in (
            ("speak_replies", "Read answers aloud"),
            ("auto_send", "Send what I said automatically (after a short pause to check it)"),
            (
                "wake_word",
                "Listen for “Hey Jarvis” (keeps the microphone open; personal-use model)",
            ),
            ("continuous", "Conversation mode: listen for a follow-up after each answer"),
            ("barge_in", "Interrupt JARVIS by speaking (use headphones: speakers echo)"),
            ("debug_recording", "Keep my recordings for 24 hours (troubleshooting only)"),
        ):
            tg = Toggle(text)
            tg.toggled.connect(lambda on, k=key: self._save({k: on}, apply=k == "wake_word"))
            self.toggles[key] = tg
            opts.body.addWidget(tg)
        self.body.addWidget(opts)

        # -- voices -------------------------------------------------------------------------
        voices = Card()
        voices.body.addWidget(Label("Voices", "heading"))
        self.voice_info = Label("", "secondary")
        self.voice_info.setWordWrap(True)
        voices.body.addWidget(self.voice_info)
        vrow = QHBoxLayout()
        vrow.addWidget(Label("Tamil voice", "caption"))
        self.tamil = Select([("", "None installed")])
        self.tamil.activated.connect(lambda _i: self._save({"tamil_voice": self.tamil.value()}))
        vrow.addWidget(self.tamil, 1)
        vrow.addWidget(Button("Windows speech settings", "ghost", icon_name="external",
                              on_click=self.open_speech_settings))  # fmt: skip
        voices.body.addLayout(vrow)
        self.body.addWidget(voices)

        # -- latency ------------------------------------------------------------------------
        lat = Card()
        lat.body.addWidget(Label("Last voice turns", "heading"))
        self.stats = Label("No voice turns yet.", "muted")
        self.stats.setWordWrap(True)
        lat.body.addWidget(self.stats)
        lat.body.addWidget(
            Label(
                "Approvals are never given by voice: JARVIS always waits for a click or key.",
                "muted",
            )
        )
        self.body.addWidget(lat)

        ctx.bridge.event.connect(self._on_event)
        self.refresh()

    # -- data ----------------------------------------------------------------------------------
    def refresh(self) -> None:
        s = self.ctx.settings.voice
        st = self.voice.status()
        on = st["state"] != "off"
        self.state.set_status(st["label"], "success" if on else "neutral")
        self.toggle_btn.setText("Turn voice off" if on else "Turn voice on")
        ptt = s.push_to_talk_hotkey
        self.how.setText(
            f"Hold {ptt} (anywhere) or click the microphone next to the message box, then talk. "
            f"{s.mute_hotkey} or the tray menu turns the microphone off at once. The microphone "
            "is only open while JARVIS listens"
            + (" — and all the time while “Hey Jarvis” is on." if s.wake_word else ".")
        )
        status = self.voice.assets.status()
        while self.models_grid.count():
            w = self.models_grid.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        missing = False
        for r, (_g, info) in enumerate(status.items()):
            self.models_grid.addWidget(Label(str(info["title"])), r, 0)
            size = f"{int(info['size']) / 1e6:.0f} MB"
            pill = StatusPill("Installed" if info["installed"] else "Not downloaded",
                              "success" if info["installed"] else "neutral")  # fmt: skip
            self.models_grid.addWidget(pill, r, 1)
            self.models_grid.addWidget(
                Label(f"{size} · {', '.join(info['licences'])}", "muted"), r, 2
            )
            missing = missing or not info["installed"]
        self.dl_btn.setVisible(missing)
        self._load_lists()
        self.language.set_value(s.language)
        for key, tg in self.toggles.items():
            tg.blockSignals(True)
            tg.setChecked(bool(getattr(s, key)))
            tg.blockSignals(False)
        self._show_stats(st["stats"])

    def _load_lists(self) -> None:
        """Audio devices (PortAudio) and Windows voices (WinRT) are listed on the core thread:
        native audio/COM code is kept off the GUI thread."""

        async def lists():
            import asyncio

            return await asyncio.to_thread(lambda: (audio_io.list_devices(), windows_voices()))

        def show(res) -> None:
            devices, voices = res
            s = self.ctx.settings.voice
            self._fill_devices(s, devices)
            self._fill_voices(s, voices)

        self.ctx.bridge.call(lists(), show)

    def _fill_devices(self, s, devices) -> None:
        for sel, kind, current in (
            (self.input, "in", s.input_device),
            (self.output, "out", s.output_device),
        ):
            sel.blockSignals(True)
            sel.clear()
            sel.addItem("Windows default", "")
            for d in devices:
                if (d.inputs if kind == "in" else d.outputs) > 0:
                    sel.addItem(d.name, d.name)
            sel.set_value(current)
            sel.blockSignals(False)

    def _fill_voices(self, s, voices) -> None:
        tamil = [v for v in voices if v.language.lower().startswith("ta")]
        piper = (self.voice.assets.root / "piper" / f"{s.piper_voice}.onnx").is_file()
        english = "Piper British English voice" if piper else "Windows English voice"
        if tamil:
            tamil_text = f"Tamil answers are read by {tamil[0].name}."
        else:
            tamil_text = (
                "No Tamil voice is installed in Windows, so Tamil answers are shown but not read "
                "aloud. To add one: Windows Settings → Time & language → Language & region → "
                "add Tamil → Language options → Speech (free, from Microsoft)."
            )
        self.voice_info.setText(f"English answers are read by the {english}. {tamil_text}")
        self.tamil.blockSignals(True)
        self.tamil.clear()
        if tamil:
            for v in tamil:
                self.tamil.addItem(v.name, v.id)
        else:
            self.tamil.addItem("None installed", "")
        self.tamil.set_value(s.tamil_voice)
        self.tamil.blockSignals(False)
        self.tamil.setEnabled(bool(tamil))

    def _show_stats(self, stats: list[dict[str, Any]]) -> None:
        stt = [x for x in stats if "stt_s" in x]
        tts = [x for x in stats if "first_audio_s" in x]
        if not stt and not tts:
            self.stats.setText("No voice turns yet.")
            return
        parts = []
        if stt:
            last = stt[-1]
            parts.append(
                f"Recognition: {last['stt_s']:.1f} s for {last['audio_s']:.1f} s of speech"
            )
        if tts:
            parts.append(f"first spoken word {tts[-1]['first_audio_s']:.1f} s after the answer")
        self.stats.setText(" · ".join(parts))

    # -- actions ---------------------------------------------------------------------------------
    def _fail(self, title: str):
        return lambda e: self.ctx.toast(title, f"{e.message} {e.hint or ''}".strip(), "warning")

    def _save(self, patch: dict[str, Any], apply: bool = False) -> None:
        def done(_s) -> None:
            if apply:
                self.ctx.bridge.call(self.voice.apply_settings(), lambda _r: self.refresh())
            else:
                self.refresh()

        self.ctx.update_settings({"voice": patch}, done)

    def toggle_voice(self) -> None:
        if self.voice.state.value == "off":
            self.ctx.bridge.call(self.voice.enable(), lambda _r: self.refresh(),
                                 self._fail("Voice not turned on"))  # fmt: skip
        else:
            self.ctx.bridge.call(self.voice.disable(), lambda _r: self.refresh())

    def download(self) -> None:
        assets = self.voice.assets
        groups = [g for g, info in assets.status().items() if not info["installed"]]
        spec = TaskSpec(kind="voice.download", title="Download voice models", resource_class="io",
                        priority=40, notify="always", input={"groups": groups})  # fmt: skip

        async def run(ctx) -> dict[str, Any]:
            hashes = await assets.download(groups, ctx.progress)
            self.voice._sync_capability()
            return {"files": len(hashes)}

        async def submit():
            return await self.ctx.services.tasks.submit(spec, run)

        self.ctx.bridge.call(
            submit(),
            lambda _h: self.ctx.toast("Downloading voice models", "Progress is on the Tasks page."),
            self._fail("Download not started"),
        )

    def test_mic(self) -> None:
        self._testing = not self._testing
        self.test_mic_btn.setText("Stop test" if self._testing else "Test microphone")

        async def go() -> None:
            self.voice.test_mic(self._testing)

        self.ctx.bridge.call(go(), None, self._fail("Microphone test failed"))
        if not self._testing:
            self.meter.setValue(0)

    def test_speaker(self) -> None:
        self.ctx.bridge.call(self.voice.test_speaker(), None, self._fail("Speaker test failed"))

    def open_speech_settings(self) -> None:
        QDesktopServices.openUrl(QUrl("ms-settings:regionlanguage"))

    # -- events -------------------------------------------------------------------------------
    def _on_event(self, ev: Event) -> None:
        if not self._visible:
            return
        p = ev.payload if isinstance(ev.payload, dict) else {}
        if ev.topic == "voice.level":
            self.meter.setValue(int(max(0.0, min(60.0, float(p.get("dbfs", -60)) + 60))))
        elif ev.topic in ("voice.state", "capability.changed") or (
            ev.topic.startswith("task.") and getattr(ev.payload, "kind", "") == "voice.download"
        ):
            self.refresh()

    def on_shown(self) -> None:
        self._visible = True
        self.refresh()

    def on_hidden(self) -> None:
        self._visible = False
        if self._testing:
            self.test_mic()

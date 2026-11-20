"""VoiceService (docs/09 M09, FR-VOI-001…010).

Runs on the core loop. The microphone callback only hands blocks over; everything else (VAD,
wake word, buffering) runs here in small steps (< 2 ms per 32 ms block, measured).

Microphone policy (privacy): the input stream is open only while it is needed: while recording,
while the "Hey Jarvis" wake word is on, while speaking with barge-in on, and while the mic test
runs. The kill switch (:meth:`disable`) closes it immediately in every state.

A transcript is *not* sent by this service: it is published as ``voice.transcript`` and the chat
UI puts it in the composer (editable) and sends it after ``send_delay_s``, exactly like typed
text, so voice gets no shortcut around the chat → tool → permission path. Approvals are never
answered by voice.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
import wave
from collections import deque
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np

from jarvis.contracts.errors import ErrorCode, JarvisError
from jarvis.contracts.events import Event as BusEvent
from jarvis.core.capabilities import CapabilityRegistry, CapabilityStatus
from jarvis.core.config import SettingsStore
from jarvis.core.events import EventBus
from jarvis.core.procs import ProcessSupervisor
from jarvis.voice import audio_io
from jarvis.voice.assets import VoiceAssets
from jarvis.voice.state import LABEL, StateMachine, VoiceState
from jarvis.voice.stt_client import STTClient, Transcript
from jarvis.voice.text import is_tamil, speakable, split_sentences
from jarvis.voice.tts import PiperTTS, WindowsTTS, pick_windows_voice, windows_voices
from jarvis.voice.vad import FRAME, Endpointer, Event, StreamingVAD

log = logging.getLogger(__name__)
S = VoiceState
PREROLL_BLOCKS = 10  # ~320 ms kept from before the recording starts (first syllable)
MIC_CHECK_S = 1.0
MIC_SILENT_S = 3.0  # ~90 blocks missing: the device is gone, not just quiet
LEVEL_EVERY_S = 1 / 15
WAKE_COOLDOWN_S = 2.0
DEBUG_RETENTION_S = 24 * 3600


def beep(rate: int = 16000, freq: float = 880.0, ms: int = 120) -> bytes:
    t = np.arange(int(rate * ms / 1000)) / rate
    env = np.minimum(1.0, np.minimum(t, t[::-1]) * 60)
    return (np.sin(2 * np.pi * freq * t) * env * 6000).astype(np.int16).tobytes()


class VoiceService:
    def __init__(
        self,
        procs: ProcessSupervisor,
        bus: EventBus,
        store: SettingsStore,
        assets: VoiceAssets,
        capabilities: CapabilityRegistry,
        debug_dir: Path,
    ) -> None:
        self.procs = procs
        self.bus = bus
        self.store = store
        self.assets = assets
        self.caps = capabilities
        self.debug_dir = debug_dir
        self.sm = StateMachine(self._on_state)
        self.stt = STTClient(procs, threads=self.settings.stt_threads)
        self._loop: asyncio.AbstractEventLoop | None = None
        self.mic: audio_io.Microphone | None = None
        self._vad: StreamingVAD | None = None
        self._wake = None
        self._endpointer: Endpointer | None = None
        self._mode = ""  # "ptt" | "toggle" | "wake" | "barge" | "follow"
        self._recording: list[np.ndarray] = []
        self._preroll: deque[np.ndarray] = deque(maxlen=PREROLL_BLOCKS)
        self._vad_tail = np.zeros(0, dtype=np.int16)
        self._last_level = 0.0
        self._last_block = 0.0  # when the open microphone last delivered sound
        self._mic_watch: asyncio.Task[None] | None = None
        self._last_wake = 0.0
        self._testing_mic = False
        self._player: audio_io.Player | None = None
        self._tts_task: asyncio.Task[None] | None = None
        self._engine: Any = None
        self._awaiting: tuple[str, str] | None = None  # (conversation id, assistant message id)
        self._work: asyncio.Task[Any] | None = None
        self.stats: deque[dict[str, float]] = deque(maxlen=10)  # latency of the last turns
        self._turn_t0 = 0.0
        self._unsub = bus.subscribe("chat.message.completed", self._on_answer)

    @property
    def settings(self):
        return self.store.current.voice

    @property
    def state(self) -> VoiceState:
        return self.sm.state

    # -- lifecycle -------------------------------------------------------------------------
    async def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._purge_debug()
        self._sync_capability()
        if self.settings.enabled:
            try:
                await self.enable()
            except JarvisError as exc:
                log.warning("voice not enabled at start: %s", exc.info.message)

    def _sync_capability(self, error: str | None = None) -> None:
        if error:
            self.caps.set("voice", CapabilityStatus.ERROR, error)
        elif not self.assets.installed("stt_en") and not self.assets.installed("stt_multi"):
            self.caps.set("voice", CapabilityStatus.NOT_INSTALLED,
                          "Speech models are not downloaded (Voice page).")  # fmt: skip
        else:
            self.caps.set("voice", CapabilityStatus.AVAILABLE,
                          "Push-to-talk, local speech recognition and speech output.")  # fmt: skip

    def model_dir(self, language: str | None = None) -> Path:
        lang = language or self.settings.language
        group = "stt_en" if lang == "en" else "stt_multi"
        if not self.assets.installed(group):
            other = "stt_multi" if group == "stt_en" else "stt_en"
            if group == "stt_multi" or not self.assets.installed(other):
                raise JarvisError.of(
                    ErrorCode.UNAVAILABLE,
                    "The speech model for this language is not downloaded.",
                    hint="Download it on the Voice page.",
                )
            group = other
        d = self.assets.group_dir(group)
        assert d is not None
        return d

    def stt_language(self) -> str | None:
        return {"en": "en", "ta": "ta", "auto": None}[self.settings.language]

    async def enable(self) -> None:
        if self.state is not S.OFF:
            return
        self.model_dir()  # raises if nothing is installed
        self._loop = asyncio.get_running_loop()
        self._vad = await asyncio.to_thread(StreamingVAD)
        if self.settings.wake_word:
            await self._load_wake()
        self.stt.reset()
        self.stt.threads = self.settings.stt_threads
        self.sm.to(S.IDLE)
        self._persist(True)
        self._spawn(self._preload())
        self._update_mic()

    async def _preload(self) -> None:
        try:
            await self.stt.preload(self.model_dir())
        except JarvisError as exc:
            self._error(exc.info.message, exc.info.hint)

    async def _load_wake(self) -> None:
        folder = self.assets.group_dir("wakeword")
        if folder is None or not self.assets.installed("wakeword"):
            raise JarvisError.of(ErrorCode.UNAVAILABLE, "The wake-word model is not downloaded.")
        from jarvis.voice.wakeword import WakeWord

        self._wake = await asyncio.to_thread(WakeWord, folder)

    async def disable(self) -> None:
        """Kill switch (FR-VOI-009): stop everything, close the microphone, free the models."""
        await self.stop_speaking()
        self._cancel_work()
        self._recording.clear()
        self._awaiting = None
        self._wake = None
        self.sm.to(S.OFF)
        self._update_mic()
        self._persist(False)
        await self.stt.stop()

    async def close(self) -> None:
        self._unsub()
        with contextlib.suppress(Exception):
            await self.stop_speaking()
        if self.mic is not None:
            self.mic.stop()
            self.mic = None
        if self._mic_watch is not None:
            self._mic_watch.cancel()
        await self.stt.stop()

    def _persist(self, enabled: bool) -> None:
        if self.settings.enabled != enabled:
            self.store.update({"voice": {"enabled": enabled}})

    async def apply_settings(self) -> None:
        """Wake word on/off and language changes take effect without a restart."""
        if self.state is S.OFF:
            return
        if self.settings.wake_word and self._wake is None:
            try:
                await self._load_wake()
            except JarvisError as exc:
                self._error(exc.info.message, exc.info.hint)
        elif not self.settings.wake_word:
            self._wake = None
        self._update_mic()
        self._spawn(self._preload())

    # -- microphone ------------------------------------------------------------------------
    def _need_mic(self) -> bool:
        st = self.state
        if self._testing_mic:
            return True
        if st is S.OFF:
            return False
        if st is S.RECORDING:
            return True
        if st is S.SPEAKING and self.settings.barge_in:
            return True
        return st is S.IDLE and self._wake is not None

    def _update_mic(self) -> None:
        need = self._need_mic()
        if need and (self.mic is None or not self.mic.open):
            assert self._loop is not None
            self.mic = audio_io.Microphone(self._loop, self._on_block)
            device = audio_io.find_device(self.settings.input_device, kind="input")
            try:
                self.mic.start(device)
                self._last_block = time.monotonic()
                if self._mic_watch is None or self._mic_watch.done():
                    self._mic_watch = self._spawn(self._watch_mic())
            except Exception as exc:
                self.mic = None
                msg = str(exc)
                hint = ("Check that a microphone is connected and that Windows allows desktop "
                        "apps to use it (Settings → Privacy → Microphone).")  # fmt: skip
                self._error(f"The microphone could not be opened: {msg[:120]}", hint)
                if self.state is S.RECORDING:
                    self.sm.to(S.IDLE)
        elif not need and self.mic is not None:
            self.mic.stop()
            self.mic = None
        self.bus.publish("voice.mic", {"open": self.mic is not None and self.mic.open})

    async def _watch_mic(self) -> None:
        """An open microphone sends a block every 32 ms. When it falls silent at the driver level
        (unplugged USB/Bluetooth headset), PortAudio just stops calling back: close it, show it
        closed and say so, instead of "listening" to nothing (Phase 17 fault injection)."""
        while self.mic is not None and self.mic.open:
            await asyncio.sleep(MIC_CHECK_S)
            if self.mic is None or not self.mic.open:
                return
            if time.monotonic() - self._last_block > MIC_SILENT_S:
                self.mic.stop()
                self.mic = None
                self._error(
                    "The microphone stopped sending sound - it may have been unplugged.",
                    "Plug it back in (or pick another one on the Voice page), then press the "
                    "mic button or turn the wake word on again.",
                )
                if self.state is S.RECORDING:
                    self._recording.clear()
                    self.sm.to(S.IDLE)
                self.bus.publish("voice.mic", {"open": False})
                return

    def _on_block(self, block: np.ndarray) -> None:
        now = time.monotonic()
        self._last_block = now
        if now - self._last_level >= LEVEL_EVERY_S:
            self._last_level = now
            self.bus.publish("voice.level", {"dbfs": round(audio_io.level_dbfs(block), 1)})
        st = self.state
        if st is S.RECORDING:
            self._recording.append(block)
            self._run_vad(block)
        elif st is S.SPEAKING and self.settings.barge_in:
            self._barge_check(block)
        elif st is S.IDLE:
            self._preroll.append(block)
            if self._wake is not None:
                score = self._wake.process(block)
                if (
                    score >= self.settings.wake_threshold
                    and now - self._last_wake > WAKE_COOLDOWN_S
                ):
                    self._last_wake = now
                    self.bus.publish("voice.wake", {"score": round(score, 3)})
                    self._start_recording("wake", chime=True)

    def _frames(self, block: np.ndarray):
        data = np.concatenate([self._vad_tail, block]) if self._vad_tail.size else block
        n = len(data) // FRAME * FRAME
        self._vad_tail = data[n:]
        for i in range(0, n, FRAME):
            yield data[i : i + FRAME]

    def _run_vad(self, block: np.ndarray) -> None:
        if self._vad is None or self._endpointer is None:
            return
        for frame in self._frames(block):
            ev = self._endpointer.feed(self._vad(frame))
            if ev is Event.MAX_LENGTH or (ev is Event.END and self._mode != "ptt"):
                self.finish_recording()
                return
            if ev is Event.NO_SPEECH and self._mode != "ptt":
                quiet = self._mode == "follow"
                self._discard("" if quiet else "Didn't hear anything.")
                return

    def _barge_check(self, block: np.ndarray) -> None:
        if self._vad is None or self._endpointer is None:
            return
        for frame in self._frames(block):
            if self._endpointer.feed(self._vad(frame)) is Event.SPEECH_START:
                log.info("barge-in")
                self._spawn(self._barge_in())
                return

    async def _barge_in(self) -> None:
        await self.stop_speaking(to_idle=False)
        self._start_recording("barge")

    # -- recording -------------------------------------------------------------------------
    def _start_recording(self, mode: str, *, chime: bool = False) -> None:
        if self.state not in (S.IDLE, S.SPEAKING, S.THINKING):
            return
        self._mode = mode
        self._recording = list(self._preroll) if mode in ("wake",) else []
        self._preroll.clear()
        self._vad_tail = np.zeros(0, dtype=np.int16)
        if self._vad is not None:
            self._vad.reset()
        s = self.settings
        self._endpointer = Endpointer(
            silence_ms=s.silence_ms, max_ms=s.max_utterance_s * 1000,
            start_timeout_ms=int(s.follow_up_s * 1000) if mode == "follow" else 5000,
        )  # fmt: skip
        self._turn_t0 = time.monotonic()
        self.sm.to(S.RECORDING)
        self._update_mic()
        if chime:
            self._spawn(self._play_beep())

    async def push_to_talk(self, pressed: bool) -> None:
        if pressed:
            if self.state is S.OFF:
                await self.enable()
            if self.state is S.SPEAKING:
                await self.stop_speaking(to_idle=True)
            self._start_recording("ptt")
        elif self.state is S.RECORDING and self._mode == "ptt":
            self.finish_recording()

    async def toggle_listen(self) -> None:
        """Mic button: start listening (ends by itself after a pause) or finish now."""
        if self.state is S.OFF:
            await self.enable()
        if self.state is S.RECORDING:
            self.finish_recording()
        elif self.state is S.SPEAKING:
            await self.stop_speaking(to_idle=True)
            self._start_recording("toggle")
        elif self.state in (S.IDLE, S.THINKING):
            self._start_recording("toggle")

    def finish_recording(self) -> None:
        if self.state is not S.RECORDING:
            return
        pcm = np.concatenate(self._recording) if self._recording else np.zeros(0, np.int16)
        self._recording = []
        self.sm.to(S.TRANSCRIBING)
        self._update_mic()
        if len(pcm) < 16000 * 0.3:
            self._discard("Didn't catch that." if self._mode != "follow" else "")
            return
        self._save_debug(pcm)
        self._work = self._spawn(self._transcribe(pcm))

    def _discard(self, message: str) -> None:
        self._recording = []
        if self.state in (S.RECORDING, S.TRANSCRIBING):
            self.sm.to(S.IDLE)
        self._update_mic()
        if message:
            self.bus.publish("voice.notice", {"message": message})

    async def cancel(self) -> None:
        """Stop listening / speaking / waiting and go back to ready."""
        self._cancel_work()
        self._awaiting = None
        await self.stop_speaking(to_idle=False)
        if self.state not in (S.OFF, S.IDLE):
            self._recording = []
            self.sm.to(S.IDLE)  # every active state may return to ready
        self._update_mic()

    async def _transcribe(self, pcm: np.ndarray) -> None:
        try:
            t: Transcript = await self.stt.transcribe(
                pcm.tobytes(), self.model_dir(), self.stt_language()
            )
        except JarvisError as exc:
            self._error(exc.info.message, exc.info.hint)
            if self.state is S.TRANSCRIBING:
                self.sm.to(S.IDLE)
            self._update_mic()
            return
        text = t.text.strip()
        if not text or text.lower().strip(" .!?") in ("", "you", "thank you"):
            # Whisper's typical hallucinations on near-silence
            self._discard("Didn't catch that." if self._mode != "follow" else "")
            return
        since = round(time.monotonic() - self._turn_t0, 2)
        self.stats.append({"audio_s": t.audio_s, "stt_s": t.elapsed_s, "since_start_s": since})
        self.sm.to(S.THINKING)
        self.bus.publish(
            "voice.transcript",
            {"text": text, "language": t.language, "auto_send": self.settings.auto_send,
             "delay_s": self.settings.send_delay_s, "elapsed_s": t.elapsed_s},
        )  # fmt: skip

    # -- answers ---------------------------------------------------------------------------
    def awaiting_reply(self, conversation_id: str, assistant_message_id: str) -> None:
        """Called by the chat UI after it sent a voice transcript."""
        self._awaiting = (conversation_id, assistant_message_id)
        if self.state is S.TRANSCRIBING:
            self.sm.to(S.THINKING)

    def transcript_dropped(self) -> None:
        """The user cancelled the transcript before it was sent."""
        if self.state is S.THINKING:
            self.sm.to(S.IDLE)
            self._update_mic()

    def _on_answer(self, ev: BusEvent) -> None:
        p = ev.payload
        msg_id = getattr(p, "id", None) or (p.get("id") if isinstance(p, dict) else None)
        if self._awaiting is None or msg_id != self._awaiting[1]:
            return
        self._awaiting = None
        content = getattr(p, "content", None) or (p.get("content") if isinstance(p, dict) else "")
        status = getattr(p, "status", None) or (p.get("status") if isinstance(p, dict) else "")
        if self.state is not S.THINKING:
            return
        if self.settings.speak_replies and status == "complete" and content:
            self._tts_task = self._spawn(self._speak_then_follow(content))
        else:
            self.sm.to(S.IDLE)
            self._update_mic()

    async def _speak_then_follow(self, content: str) -> None:
        await self.speak(content)
        if self.settings.continuous and self.state is S.IDLE:
            self._start_recording("follow")

    # -- speaking --------------------------------------------------------------------------
    async def speak(self, text: str) -> None:
        """Read text aloud (FR-VOI-004). English → Piper voice (Windows voice if Piper is not
        installed); Tamil → the Windows Tamil voice if installed."""
        sentences = split_sentences(speakable(text))
        if not sentences:
            if self.state is S.THINKING:
                self.sm.to(S.IDLE)
            return
        if self.state in (S.IDLE, S.THINKING):
            self.sm.to(S.SPEAKING)
        if self.settings.barge_in:
            self._endpointer = Endpointer(silence_ms=10_000, max_ms=10**9, start_timeout_ms=10**9,
                                          min_speech_ms=200)  # fmt: skip
            if self._vad is not None:
                self._vad.reset()
        self._update_mic()
        t0 = time.monotonic()
        try:
            for tamil, group in _groups(sentences):
                if self.state is not S.SPEAKING:
                    break
                engine = self._engine_for(tamil)
                if engine is None:
                    self.bus.publish("voice.notice", {"message": "No Tamil voice is installed in "
                                     "Windows, so the Tamil part was not read aloud."})  # fmt: skip
                    continue
                await self._play_with(engine, group, t0)
        except JarvisError as exc:
            self._error(exc.info.message, exc.info.hint)
        finally:
            self._engine = None
            if self.state is S.SPEAKING:
                self.sm.to(S.IDLE)
            self._update_mic()

    async def synthesize(self, text: str) -> tuple[int, bytes, list[str]]:
        """Speech for ``text`` as one mono 16-bit buffer, for saving to a file (tts.to_file);
        nothing is played. Returns (sample rate, pcm, notes)."""
        sentences = split_sentences(speakable(text))
        if not sentences:
            raise JarvisError.of(ErrorCode.VALIDATION, "There is no text to speak.")
        parts: list[tuple[int, bytes]] = []
        notes: list[str] = []
        for tamil, group in _groups(sentences):
            engine = self._engine_for(tamil)
            if engine is None:
                notes.append(
                    "No Tamil voice is installed in Windows, so the Tamil part was left out."
                )
                continue
            await engine.speak(group, lambda r, pcm: parts.append((r, pcm)))
        if not parts:
            raise JarvisError.of(ErrorCode.UNAVAILABLE, "No voice could read this text.")
        rate = parts[0][0]
        out = []
        for r, pcm in parts:
            a = np.frombuffer(pcm, dtype=np.int16)
            if r != rate and len(a):
                x = np.linspace(0, len(a) - 1, int(len(a) * rate / r))
                a = np.interp(x, np.arange(len(a)), a.astype(np.float32)).astype(np.int16)
            out.append(a)
        return rate, np.concatenate(out).tobytes(), notes

    def _engine_for(self, tamil: bool):
        s = self.settings
        rate = s.speech_rate
        if tamil:
            v = pick_windows_voice(windows_voices(), "ta", s.tamil_voice or None)
            return WindowsTTS(v.id, rate=rate, volume=s.volume) if v else None
        model = self.assets.root / "piper" / f"{s.piper_voice}.onnx"
        if model.is_file():
            return PiperTTS(self.procs, model, length_scale=1.0 / rate, volume=s.volume)
        v = pick_windows_voice(windows_voices(), "en", s.windows_voice or None)
        return WindowsTTS(v.id if v else None, rate=rate, volume=s.volume)

    async def _play_with(self, engine, sentences: list[str], t0: float) -> None:
        self._engine = engine
        player: audio_io.Player | None = None
        first = [True]

        def sink(rate: int, pcm: bytes) -> None:
            nonlocal player
            if self.state is not S.SPEAKING:
                return
            if player is None:
                player = audio_io.Player(
                    audio_io.find_device(self.settings.output_device, kind="output")
                )
                player.start(rate)
                self._player = player
            if first[0]:
                first[0] = False
                self.stats.append({"first_audio_s": round(time.monotonic() - t0, 2)})
            player.feed(pcm)

        await engine.speak(sentences, sink)
        if player is not None:
            player.finish()
            await player.wait()
        self._player = None

    async def stop_speaking(self, *, to_idle: bool = True) -> None:
        """Stops speech in well under 300 ms: playback is aborted first, then the engine."""
        player, self._player = self._player, None
        if player is not None:
            player.stop()
        engine = self._engine
        if engine is not None:
            await engine.stop()
        task, self._tts_task = self._tts_task, None
        if task is not None and not task.done() and task is not asyncio.current_task():
            task.cancel()
        if self.state is S.SPEAKING and to_idle:
            self.sm.to(S.IDLE)
        self._update_mic()

    async def _play_beep(self) -> None:
        try:
            p = audio_io.Player(audio_io.find_device(self.settings.output_device, kind="output"))
            p.start(16000)
            p.feed(beep())
            p.finish()
            await p.wait()
        except Exception:
            log.debug("beep failed", exc_info=True)

    async def test_speaker(self) -> None:
        await self.speak("Hello. This is how JARVIS sounds.")

    def test_mic(self, on: bool) -> None:
        self._loop = self._loop or asyncio.get_running_loop()
        self._testing_mic = on
        self._update_mic()

    # -- helpers ---------------------------------------------------------------------------
    def _spawn(self, coro) -> asyncio.Task[Any]:
        task = asyncio.get_running_loop().create_task(coro)
        task.add_done_callback(_log_failure)
        return task

    def _cancel_work(self) -> None:
        task, self._work = self._work, None
        if task is not None and not task.done():
            task.cancel()

    def _on_state(self, old: VoiceState | None, new: VoiceState) -> None:
        self.bus.publish("voice.state", {"state": new.value, "label": LABEL[new],
                                         "wake_word": self._wake is not None})  # fmt: skip

    def _error(self, message: str, hint: str | None = None) -> None:
        log.warning("voice: %s", message)
        self.bus.publish("voice.error", {"message": message, "hint": hint or ""})

    def _save_debug(self, pcm: np.ndarray) -> None:
        if not self.settings.debug_recording:
            return
        try:
            self.debug_dir.mkdir(parents=True, exist_ok=True)
            name = self.debug_dir / f"utterance-{datetime.now(UTC):%Y%m%d-%H%M%S-%f}.wav"
            with wave.open(str(name), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(16000)
                w.writeframes(pcm.tobytes())
        except OSError:
            log.exception("debug recording failed")

    def _purge_debug(self) -> int:
        """Delete debug recordings older than 24 h (FR-VOI-010)."""
        removed = 0
        if not self.debug_dir.is_dir():
            return 0
        cutoff = time.time() - DEBUG_RETENTION_S
        for f in self.debug_dir.glob("*.wav"):
            with contextlib.suppress(OSError):
                if f.stat().st_mtime < cutoff:
                    f.unlink()
                    removed += 1
        return removed

    def status(self) -> dict[str, Any]:
        return {
            "state": self.state.value,
            "label": LABEL[self.state],
            "mic_open": self.mic is not None and self.mic.open,
            "wake_word": self._wake is not None,
            "stt_running": self.stt.running,
            "stats": list(self.stats),
        }


def _groups(sentences: list[str]) -> list[tuple[bool, list[str]]]:
    """Consecutive sentences grouped by language (Tamil or not)."""
    out: list[tuple[bool, list[str]]] = []
    for s in sentences:
        tamil = is_tamil(s)
        if out and out[-1][0] == tamil:
            out[-1][1].append(s)
        else:
            out.append((tamil, [s]))
    return out


def _log_failure(task: asyncio.Task[Any]) -> None:
    if not task.cancelled() and task.exception() is not None:
        log.error("voice task failed", exc_info=task.exception())

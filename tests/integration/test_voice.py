"""Phase 9 integration tests (prompt 09 §14) with the real models: the STT worker transcribes the
fixture clips (word error rate), restarts after a crash, the wake word fires on "Hey Jarvis" and
not on other speech, both speech engines produce audio, and the VoiceService runs whole turns
(push-to-talk, mic button, barge-in, kill switch) with a fake microphone and speaker, so tests
never open real audio devices or make sound."""

from __future__ import annotations

import asyncio
import re
import time
import wave
from pathlib import Path
from typing import ClassVar

import numpy as np
import pytest

from jarvis.core.capabilities import CapabilityRegistry
from jarvis.core.config import SettingsStore
from jarvis.core.events import EventBus
from jarvis.core.paths import resolve_paths
from jarvis.core.procs import ProcessSupervisor
from jarvis.voice import audio_io
from jarvis.voice import voice_service as vs
from jarvis.voice.assets import VoiceAssets, load_manifest
from jarvis.voice.state import VoiceState
from jarvis.voice.stt_client import STTClient
from jarvis.voice.tts import PiperTTS, WindowsTTS, windows_voices
from jarvis.voice.vad import FRAME, Endpointer, Event, StreamingVAD

pytestmark = pytest.mark.integration
REPO = Path(__file__).resolve().parents[2]
FIX = REPO / "tests" / "fixtures" / "voice"
CLIPS = {
    "open_vscode_david.wav": "open visual studio code and show me my downloads folder",
    "weather_chennai_zira.wav": "what is the weather like in chennai today",
    "remember_pandas_mark.wav": "remember that i prefer pandas over polars",
}
S = VoiceState


def real_assets() -> VoiceAssets:
    paths = resolve_paths()
    return VoiceAssets(load_manifest(REPO / "config" / "voice_assets.toml"), paths.models / "voice")


ASSETS = real_assets()
needs = {
    g: pytest.mark.skipif(not ASSETS.installed(g), reason=f"voice models '{g}' not downloaded")
    for g in ("stt_en", "stt_multi", "piper", "wakeword")
}


def pcm(name: str) -> np.ndarray:
    with wave.open(str(FIX / name)) as w:
        assert w.getframerate() == 16000
        return np.frombuffer(w.readframes(w.getnframes()), np.int16)


def words(text: str) -> list[str]:
    return re.sub(r"[^a-z0-9' ]", " ", text.lower()).split()


def wer(ref: str, hyp: str) -> float:
    r, h = words(ref), words(hyp)
    d = list(range(len(h) + 1))
    for i, rw in enumerate(r, 1):
        prev, d[0] = d[0], i
        for j, hw in enumerate(h, 1):
            prev, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, prev + (rw != hw))
    return d[len(h)] / max(1, len(r))


# -- STT worker ----------------------------------------------------------------------------------
@needs["stt_en"]
@needs["stt_multi"]
async def test_stt_worker_transcribes_fixtures() -> None:
    client = STTClient(ProcessSupervisor())
    try:
        for model, lang in (("base.en", "en"), ("small", "en")):
            d = ASSETS.root / "whisper" / model
            for name, ref in CLIPS.items():
                t = await client.transcribe(pcm(name).tobytes(), d, lang)
                assert wer(ref, t.text) <= 0.15, (model, name, t.text)
                assert t.language == "en" and t.audio_s > 2
        auto = await client.transcribe(pcm("weather_chennai_zira.wav").tobytes(),
                                       ASSETS.root / "whisper" / "small", None)  # fmt: skip
        assert auto.language == "en" and wer(CLIPS["weather_chennai_zira.wav"], auto.text) <= 0.15
    finally:
        await client.stop()
    assert not client.running


@needs["stt_en"]
async def test_stt_worker_restarts_after_crash() -> None:
    procs = ProcessSupervisor()
    client = STTClient(procs)
    d = ASSETS.root / "whisper" / "base.en"
    try:
        assert (await client.ping())["ok"]
        pid = client._proc.pid
        await procs.kill_tree(pid)  # simulate a crash
        await asyncio.sleep(0.3)
        t = await client.transcribe(pcm("weather_chennai_zira.wav").tobytes(), d, "en")
        assert "chennai" in t.text.lower() and client._proc.pid != pid
        assert len(client.policy._crashes) == 1
    finally:
        await client.stop()


async def test_stt_client_gives_up_after_repeated_crashes() -> None:
    client = STTClient(ProcessSupervisor(), python=str(REPO / "no-such-python.exe"))
    with pytest.raises(Exception):  # noqa: B017 — cannot even start
        await client.ping()


# -- VAD and wake word -------------------------------------------------------------------------------
def test_vad_endpoints_a_real_utterance() -> None:
    vad, ep = StreamingVAD(), Endpointer(silence_ms=700)
    audio = np.concatenate([np.zeros(8000, np.int16), pcm("open_vscode_david.wav"),
                            np.zeros(16000, np.int16)])  # fmt: skip
    events = []
    for i in range(0, len(audio) - FRAME + 1, FRAME):
        e = ep.feed(vad(audio[i : i + FRAME]))
        if e is not Event.NONE:
            events.append((i / 16000, e))
    assert events[0][1] is Event.SPEECH_START and 0.4 < events[0][0] < 1.0
    assert events[-1][1] is Event.END
    speech_end = 0.5 + len(pcm("open_vscode_david.wav")) / 16000
    assert events[-1][0] < speech_end + 1.0


@needs["wakeword"]
def test_wake_word_fires_only_on_hey_jarvis() -> None:
    from jarvis.voice.wakeword import WakeWord

    ww = WakeWord(ASSETS.root / "wakeword")

    def best(audio: np.ndarray) -> float:
        ww.reset()
        a = np.concatenate([np.zeros(16000, np.int16), audio, np.zeros(16000, np.int16)])
        return max(ww.process(a[i : i + 512]) for i in range(0, len(a), 512))

    assert best(pcm("hey_jarvis_zira.wav")) > 0.8
    for name in CLIPS:
        assert best(pcm(name)) < 0.3, name
    assert best((np.random.default_rng(1).normal(0, 800, 16000 * 5)).astype(np.int16)) < 0.3


# -- speech output ------------------------------------------------------------------------------------
@needs["piper"]
async def test_piper_produces_audio_and_stops_fast() -> None:
    model = ASSETS.root / "piper" / "en_GB-northern_english_male-medium.onnx"
    got: list[tuple[int, int]] = []
    eng = PiperTTS(ProcessSupervisor(), model)
    await eng.speak(
        ["Hello, I am JARVIS.", "How can I help?"], lambda r, p: got.append((r, len(p)))
    )
    assert got and got[0][0] == 22050 and sum(n for _, n in got) / 2 / 22050 > 1.5
    eng = PiperTTS(ProcessSupervisor(), model)
    task = asyncio.create_task(eng.speak(["A long sentence that keeps going and going."] * 8,
                                         lambda r, p: None))  # fmt: skip
    await asyncio.sleep(1.0)
    t0 = time.perf_counter()
    await eng.stop()
    await asyncio.wait_for(task, 5)
    assert time.perf_counter() - t0 < 0.3


@pytest.mark.skipif(not windows_voices(), reason="no Windows voices")
async def test_windows_voice_produces_audio() -> None:
    got: list[tuple[int, int]] = []
    await WindowsTTS().speak(["Hello from Windows."], lambda r, p: got.append((r, len(p))))
    assert got and got[0][0] > 8000 and got[0][1] > 8000


# -- VoiceService with a fake microphone and speaker -------------------------------------------------------
class FakeMic:
    instances: ClassVar[list[FakeMic]] = []

    def __init__(self, loop, on_block) -> None:
        self.on_block = on_block
        self.open = False
        FakeMic.instances.append(self)

    def start(self, device) -> None:
        self.open = True

    def stop(self) -> None:
        self.open = False


class FakePlayer:
    instances: ClassVar[list[FakePlayer]] = []

    def __init__(self, device=None) -> None:
        self.data = bytearray()
        self.stopped = False
        self.rate = 0
        self._done = asyncio.Event()
        FakePlayer.instances.append(self)

    def start(self, rate: int) -> None:
        self.rate = rate

    def feed(self, pcm: bytes) -> None:
        self.data.extend(pcm)

    def finish(self) -> None:
        asyncio.get_running_loop().call_later(0.2, self._done.set)

    async def wait(self) -> None:
        await self._done.wait()

    def stop(self) -> None:
        self.stopped = True
        self._done.set()


class Env:
    pass


@pytest.fixture
async def env(paths, monkeypatch):
    FakeMic.instances.clear()
    FakePlayer.instances.clear()
    monkeypatch.setattr(audio_io, "Microphone", FakeMic)
    monkeypatch.setattr(audio_io, "Player", FakePlayer)
    # FakeMic delivers sound only when a test feeds it; a real open microphone never pauses
    monkeypatch.setattr(vs, "MIC_SILENT_S", 3600.0)
    e = Env()
    e.bus = EventBus()
    e.bus.attach_loop(asyncio.get_running_loop())
    e.store = SettingsStore(paths.settings_file)
    e.store.load()
    e.events = []
    for topic in ("voice.transcript", "voice.notice", "voice.error", "voice.state", "voice.wake"):
        e.bus.subscribe(topic, lambda ev: e.events.append((ev.topic, ev.payload)))
    e.svc = vs.VoiceService(ProcessSupervisor(), e.bus, e.store, ASSETS,
                            CapabilityRegistry(e.bus), paths.data / "voice_debug")  # fmt: skip
    await e.svc.start()
    yield e
    await e.svc.close()


def mic(e) -> FakeMic | None:
    return next((m for m in reversed(FakeMic.instances) if m.open), None)


async def feed(e, audio: np.ndarray, realtime: bool = False) -> None:
    for i in range(0, len(audio), 512):
        m = mic(e)
        if m is None:
            return
        m.on_block(audio[i : i + 512])
        await asyncio.sleep(0.032 if realtime else 0)


async def wait_for(cond, timeout: float = 30.0) -> None:
    t0 = time.monotonic()
    while not cond():
        if time.monotonic() - t0 > timeout:
            raise AssertionError("timed out")
        await asyncio.sleep(0.02)


def transcripts(e) -> list[str]:
    return [p["text"] for t, p in e.events if t == "voice.transcript"]


@needs["stt_en"]
async def test_mic_button_turn_speaks_the_answer(env) -> None:
    e = env
    await e.svc.enable()
    assert e.svc.state is S.IDLE and mic(e) is None  # PTT-only: the microphone stays closed
    await e.svc.toggle_listen()
    assert e.svc.state is S.RECORDING and mic(e) is not None
    await feed(e, np.concatenate([pcm("weather_chennai_zira.wav"), np.zeros(16000, np.int16)]))
    await wait_for(lambda: transcripts(e))
    assert wer(CLIPS["weather_chennai_zira.wav"], transcripts(e)[0]) <= 0.15
    assert e.svc.state is S.THINKING and mic(e) is None
    e.svc.awaiting_reply("c1", "m1")
    e.bus.publish("chat.message.completed",
                  {"id": "m1", "content": "It is **warm** and sunny in Chennai.", "status": "complete"})  # fmt: skip
    await wait_for(lambda: FakePlayer.instances and e.svc.state is S.IDLE)
    assert len(FakePlayer.instances[0].data) > 22050  # more than half a second of speech
    assert any("since_start_s" in s for s in e.svc.stats)


@needs["stt_en"]
async def test_push_to_talk_and_empty_recordings(env) -> None:
    e = env
    await e.svc.push_to_talk(True)
    assert e.svc.state is S.RECORDING
    await feed(e, pcm("open_vscode_david.wav"))
    await e.svc.push_to_talk(False)
    await wait_for(lambda: transcripts(e))
    assert "visual studio" in transcripts(e)[0].lower()
    e.svc.transcript_dropped()
    assert e.svc.state is S.IDLE
    await e.svc.push_to_talk(True)
    await e.svc.push_to_talk(False)  # released at once: nothing to transcribe
    assert e.svc.state is S.IDLE
    await wait_for(lambda: ("voice.notice", {"message": "Didn't catch that."}) in e.events, 2)
    await e.svc.toggle_listen()
    await feed(e, np.zeros(16000 * 6, np.int16))  # silence: gives up after 5 s
    assert e.svc.state is S.IDLE
    await wait_for(lambda: ("voice.notice", {"message": "Didn't hear anything."}) in e.events, 2)


@needs["stt_en"]
@needs["piper"]
async def test_barge_in_stops_speech_and_listens(env) -> None:
    e = env
    e.store.update({"voice": {"barge_in": True}})
    await e.svc.enable()
    task = asyncio.create_task(e.svc.speak("This is a long answer. " * 12))
    await wait_for(lambda: e.svc.state is S.SPEAKING and mic(e) is not None)
    await wait_for(lambda: FakePlayer.instances and FakePlayer.instances[0].data, 15)
    await feed(e, pcm("weather_chennai_zira.wav"), realtime=True)
    await wait_for(lambda: e.svc.state in (S.RECORDING, S.TRANSCRIBING, S.THINKING))
    assert FakePlayer.instances[0].stopped
    await asyncio.wait_for(task, 10)
    await e.svc.disable()  # kill switch during the follow-up
    assert e.svc.state is S.OFF and mic(e) is None
    assert e.store.current.voice.enabled is False


@needs["stt_en"]
@needs["wakeword"]
async def test_wake_word_keeps_mic_open_and_kill_switch_closes_it(env) -> None:
    e = env
    e.store.update({"voice": {"wake_word": True}})
    await e.svc.enable()
    assert mic(e) is not None and e.svc.status()["wake_word"]
    await feed(e, np.concatenate([np.zeros(8000, np.int16), pcm("hey_jarvis_zira.wav"),
                                  np.zeros(20000, np.int16)]))  # fmt: skip
    assert any(t == "voice.wake" for t, _ in e.events)
    await wait_for(lambda: transcripts(e) or e.svc.state is S.IDLE)
    await e.svc.disable()
    assert mic(e) is None and e.svc.state is S.OFF and not e.svc.stt.running


async def test_unplugged_microphone_is_noticed_and_closed(env, monkeypatch) -> None:
    """Phase 17 fault injection: the microphone stops delivering sound (USB headset pulled).
    PortAudio simply stops calling back; JARVIS must notice, close it, show it closed and say
    what to do, not keep "listening" to nothing."""
    e = env
    monkeypatch.setattr(vs, "MIC_CHECK_S", 0.05)
    monkeypatch.setattr(vs, "MIC_SILENT_S", 0.3)
    opened = []
    e.bus.subscribe("voice.mic", lambda ev: opened.append(ev.payload["open"]))
    e.svc.test_mic(True)  # the Voice page mic test keeps it open
    await wait_for(lambda: opened)
    assert mic(e) is not None and opened[-1] is True
    for _ in range(5):  # sound arrives for a while...
        e.svc._on_block(np.zeros(512, np.int16))
        await asyncio.sleep(0.05)
    assert e.svc.mic is not None
    await wait_for(lambda: e.svc.mic is None)  # ...then nothing: unplugged
    await wait_for(lambda: opened[-1] is False)
    errors = [p for t, p in e.events if t == "voice.error"]
    assert errors and "unplugged" in errors[-1]["message"] and errors[-1]["hint"]
    assert opened[-1] is False and FakeMic.instances[-1].open is False
    e.svc.test_mic(False)


async def test_debug_recordings_are_off_by_default_and_purged(env, paths) -> None:
    e = env
    assert e.store.current.voice.debug_recording is False
    d = paths.data / "voice_debug"
    d.mkdir(parents=True, exist_ok=True)
    old = d / "old.wav"
    old.write_bytes(b"x")
    import os

    os.utime(old, (time.time() - 25 * 3600,) * 2)
    (d / "new.wav").write_bytes(b"y")
    assert e.svc._purge_debug() == 1
    assert not old.exists() and (d / "new.wav").exists()
    e.svc._save_debug(np.zeros(1600, np.int16))
    assert len(list(d.glob("utterance-*.wav"))) == 0
    e.store.update({"voice": {"debug_recording": True}})
    e.svc._save_debug(np.zeros(1600, np.int16))
    assert len(list(d.glob("utterance-*.wav"))) == 1


@needs["stt_en"]
@needs["wakeword"]
async def test_sc09_voice_part_wake_word_transcript_and_screen_tools(env) -> None:
    """SC-09 (voice part; the vision part runs through the screen tools, tested in
    test_chat_tools/test_ocr): "Hey Jarvis, what's on my screen?" wakes JARVIS, is transcribed,
    and the router offers the screen tools for it."""
    from jarvis.agents.router import route

    e = env
    e.store.update({"voice": {"wake_word": True}})
    await e.svc.enable()
    await feed(e, np.concatenate([np.zeros(8000, np.int16), pcm("hey_jarvis_screen_zira.wav"),
                                  np.zeros(24000, np.int16)]))  # fmt: skip
    assert any(t == "voice.wake" for t, _ in e.events)
    await wait_for(lambda: transcripts(e))
    text = transcripts(e)[0]
    assert "screen" in text.lower(), text
    _groups, names = route(text, {"screen.what_is_here", "screen.ocr"})
    assert "screen.what_is_here" in names

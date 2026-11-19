"""Phase 9 unit tests (prompt 09 §13): state machine (incl. kill switch from every state),
sentence splitting, VAD end-pointing on synthetic frames, worker protocol, restart policy,
asset manifest and verified downloads."""

from __future__ import annotations

import hashlib
import io
import json
import wave
from pathlib import Path

import httpx
import numpy as np
import pytest

from jarvis.contracts.errors import JarvisError
from jarvis.voice.assets import Asset, VoiceAssets, load_manifest
from jarvis.voice.state import ALLOWED, InvalidTransition, StateMachine, VoiceState
from jarvis.voice.stt_client import RestartPolicy, decode_reply, encode_request
from jarvis.voice.text import is_tamil, speakable, split_sentences
from jarvis.voice.tts import VoiceInfo, pick_windows_voice, wav_to_pcm
from jarvis.voice.vad import FRAME_MS, Endpointer, Event
from jarvis.voice.voice_service import _groups, beep

pytestmark = pytest.mark.unit
S = VoiceState


# -- state machine ------------------------------------------------------------------------------
@pytest.mark.parametrize("state", list(VoiceState))
def test_kill_switch_from_every_state(state: VoiceState) -> None:
    sm = StateMachine()
    sm.state = state
    sm.to(S.OFF)
    assert sm.state is S.OFF


def test_happy_path_and_invalid_transitions() -> None:
    seen = []
    sm = StateMachine(lambda old, new: seen.append((old.value, new.value)))
    for st in (S.IDLE, S.RECORDING, S.TRANSCRIBING, S.THINKING, S.SPEAKING, S.IDLE):
        sm.to(st)
    assert seen[-1] == ("speaking", "idle") and len(seen) == 6
    sm.to(S.RECORDING)
    with pytest.raises(InvalidTransition):
        sm.to(S.SPEAKING)  # recording → speaking skips recognition
    off = StateMachine()
    with pytest.raises(InvalidTransition):
        off.to(S.RECORDING)  # the microphone must be enabled first
    assert S.RECORDING in ALLOWED[S.SPEAKING]  # barge-in / conversation mode


# -- text -------------------------------------------------------------------------------------------
def test_speakable_drops_code_links_and_markup() -> None:
    text = speakable(
        "**Done!** See [the docs](https://x.y/z) or https://a.b.\n\n```py\nprint(1)\n```\n- item `one`"
    )
    assert "print" not in text and "https" not in text and "**" not in text
    assert "the docs" in text and "I've put the code in the chat." in text and "item one" in text


def test_split_sentences() -> None:
    assert split_sentences("Hello there. How are you? Fine, e.g. good! Ok") == [
        "Hello there.", "How are you?", "Fine, e.g. good!", "Ok"
    ]  # fmt: skip
    long = "word, " * 100
    parts = split_sentences(long, max_chars=120)
    assert all(len(p) <= 121 for p in parts) and len(parts) > 3
    assert split_sentences("  \n ") == []
    assert split_sentences("Line one\nLine two") == ["Line one", "Line two"]


def test_tamil_detection_and_grouping() -> None:
    assert is_tamil("வணக்கம், எப்படி இருக்கிறீர்கள்?")
    assert not is_tamil("Hello there")
    assert not is_tamil("1234")
    groups = _groups(["Hello.", "வணக்கம்.", "நன்றி.", "Bye."])
    assert [(t, len(g)) for t, g in groups] == [(False, 1), (True, 2), (False, 1)]


# -- VAD end-pointing ------------------------------------------------------------------------------
def frames(prob: float, ms: float) -> list[float]:
    return [prob] * int(ms / FRAME_MS)


def run(ep: Endpointer, probs: list[float]) -> list[tuple[int, Event]]:
    return [(i, e) for i, p in enumerate(probs) if (e := ep.feed(p)) is not Event.NONE]


def test_endpointer_speech_then_silence() -> None:
    ep = Endpointer(silence_ms=700)
    events = run(ep, frames(0.0, 500) + frames(0.9, 1000) + frames(0.0, 800))
    assert [e for _, e in events] == [Event.SPEECH_START, Event.END]
    end_i = events[1][0]
    assert (end_i - len(frames(0.0, 500)) - len(frames(0.9, 1000)) + 1) * FRAME_MS >= 700


def test_endpointer_ignores_blips_and_short_pauses() -> None:
    ep = Endpointer(silence_ms=700, min_speech_ms=96)
    blip = [*frames(0.0, 300), 0.9, 0.9, *frames(0.0, 300)]  # 64 ms click
    assert run(ep, blip) == []
    ep = Endpointer(silence_ms=700)
    talk = frames(0.9, 600) + frames(0.1, 400) + frames(0.9, 600) + frames(0.4, 300)
    assert [e for _, e in run(ep, talk)] == [
        Event.SPEECH_START
    ]  # pause < 700 ms; 0.4 is hysteresis


def test_endpointer_limits() -> None:
    ep = Endpointer(max_ms=2000)
    assert run(ep, frames(0.9, 2100))[-1][1] is Event.MAX_LENGTH
    ep = Endpointer(start_timeout_ms=1000)
    assert run(ep, frames(0.0, 1100))[0][1] is Event.NO_SPEECH


# -- worker protocol and restart policy ------------------------------------------------------------------
def test_protocol_round_trip() -> None:
    raw = encode_request("transcribe", audio="AAAA", language=None, model_dir="M:\\m")
    assert raw.endswith(b"\n") and raw.count(b"\n") == 1
    assert json.loads(raw) == {
        "op": "transcribe",
        "audio": "AAAA",
        "language": None,
        "model_dir": "M:\\m",
    }
    assert decode_reply(b'{"ok": true, "text": "\\u0bb5"}\n') == {"ok": True, "text": "வ"}
    for bad in (b"not json\n", b"[1,2]\n", b"\xff\xfe\n"):
        with pytest.raises(JarvisError):
            decode_reply(bad)


def test_restart_policy() -> None:
    p = RestartPolicy(limit=3, window_s=300)
    assert all(p.crashed(t) for t in (0, 10, 20))
    assert not p.crashed(30)  # 4th crash within 5 minutes: give up
    p.reset()
    assert p.crashed(40)
    q = RestartPolicy(limit=1, window_s=60)
    assert q.crashed(0) and q.crashed(100)  # the old crash fell out of the window


# -- assets ---------------------------------------------------------------------------------------------
def test_manifest_rejects_unsafe_entries(tmp_path: Path) -> None:
    good = '[assets.a]\ngroup = "piper"\nurl = "https://x/y"\ndest = "piper/a.onnx"\nsize = 3\nsha256 = ""\n'
    f = tmp_path / "m.toml"
    f.write_text(good, encoding="utf-8")
    assert load_manifest(f)[0].dest == "piper/a.onnx"
    for bad in (good.replace("https://", "http://"), good.replace("piper/a.onnx", "../a.onnx"),
                good.replace('group = "piper"', 'group = "other"')):  # fmt: skip
        f.write_text(bad, encoding="utf-8")
        with pytest.raises(ValueError):
            load_manifest(f)


def test_real_manifest_is_pinned() -> None:
    assets = load_manifest(Path(__file__).resolve().parents[3] / "config" / "voice_assets.toml")
    assert {a.group for a in assets} == {"stt_en", "stt_multi", "piper", "wakeword"}
    for a in assets:
        assert len(a.sha256) == 64, a.id
        assert "/resolve/main/" not in a.url and "/latest/" not in a.url  # immutable revisions


def _assets(tmp_path: Path, body: bytes, sha: str = "") -> VoiceAssets:
    a = Asset("x", "piper", "https://example.test/x.onnx", "piper/x.onnx", len(body), sha, "MIT")
    return VoiceAssets([a], tmp_path)


async def test_download_verifies_and_reports(tmp_path: Path) -> None:
    body = b"model-bytes" * 100
    sha = hashlib.sha256(body).hexdigest()
    client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, content=body))
    )
    va = _assets(tmp_path, body, sha)
    progress = []
    assert await va.download(["piper"], lambda f, m: progress.append(f), client=client) == {
        "x": sha
    }
    assert va.installed("piper") and progress[-1] == pytest.approx(1.0)
    assert await va.download(["piper"], client=client) == {}  # already there


@pytest.mark.parametrize("served", [b"tampered!!" * 110, b"short"])
async def test_download_rejects_wrong_files(tmp_path: Path, served: bytes) -> None:
    body = b"model-bytes" * 100
    client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, content=served))
    )
    va = _assets(tmp_path, body, hashlib.sha256(body).hexdigest())
    with pytest.raises(JarvisError):
        await va.download(["piper"], client=client)
    assert not va.installed("piper")
    assert list(tmp_path.rglob("*")) in ([], [tmp_path / "piper"])  # no partial file left


# -- TTS helpers ---------------------------------------------------------------------------------------
def _wav(channels: int, rate: int, frames: np.ndarray) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(frames.astype(np.int16).tobytes())
    return buf.getvalue()


def test_wav_to_pcm_mono_and_stereo() -> None:
    rate, pcm = wav_to_pcm(_wav(1, 16000, np.arange(100)))
    assert rate == 16000 and len(pcm) == 200
    stereo = np.stack([np.full(50, 100), np.full(50, 300)], axis=1).reshape(-1)
    rate, pcm = wav_to_pcm(_wav(2, 22050, stereo))
    assert rate == 22050 and np.frombuffer(pcm, np.int16).tolist() == [200] * 50


def test_pick_windows_voice() -> None:
    voices = [VoiceInfo("windows", "id-d", "Microsoft David", "en-US"),
              VoiceInfo("windows", "id-v", "Microsoft Valluvar", "ta-IN")]  # fmt: skip
    assert pick_windows_voice(voices, "ta", None).name == "Microsoft Valluvar"
    assert pick_windows_voice(voices, "en", "id-d").id == "id-d"
    assert pick_windows_voice(voices[:1], "ta", None) is None


def test_beep_is_short_and_quiet() -> None:
    pcm = np.frombuffer(beep(), np.int16)
    assert len(pcm) == 16000 * 120 // 1000 and np.abs(pcm).max() <= 6000

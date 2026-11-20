"""Phase 13 live tests (prompt 13 §14) with the real FFmpeg and, for speech, the real Whisper
worker and Piper voice. All media is generated here (FFmpeg lavfi test patterns and tones, Piper
speech); nothing is downloaded.

- every FFmpeg tool through its Tool class: convert, trim, extract audio, thumbnail, join,
  compress, normalise, probe
- SC-14: subtitles for a spoken video (rules checked, word error rate, burned-in copy)
- SC-16: cancelling a long conversion stops FFmpeg within 3 s and leaves no partial file
- transcription speed (× real time) for docs/06
"""

from __future__ import annotations

import asyncio
import re
import time
from pathlib import Path

import psutil
import pytest
from PIL import Image
from test_voice import ASSETS, needs, wer

from jarvis.contracts.errors import JarvisError
from jarvis.contracts.tools import ExecutionContext
from jarvis.core.capabilities import CapabilityRegistry, CapabilityStatus
from jarvis.core.config import SettingsStore
from jarvis.core.events import EventBus
from jarvis.core.externals import ExternalsRegistry
from jarvis.core.procs import ProcessSupervisor
from jarvis.integrations.ffmpeg import FFmpeg
from jarvis.media import subtitles
from jarvis.media.service import MediaService
from jarvis.tools.builtin import media as mt
from jarvis.voice import voice_service as vs
from jarvis.voice.stt_client import STTClient

pytestmark = [pytest.mark.integration, pytest.mark.live_ffmpeg]
PROCS = ProcessSupervisor()
EXT = ExternalsRegistry(PROCS)
FF_EXE = EXT.locate("ffmpeg")
if FF_EXE is None or EXT.locate("ffprobe") is None:
    pytest.skip("FFmpeg is not installed", allow_module_level=True)

SPEECH = (
    "Welcome to this short recording about local assistants. Everything you hear was spoken by a "
    "computer voice and is being transcribed on this laptop without any internet connection. "
    "The subtitles should follow the speech closely, with no more than two lines on screen. "
    "Finally, remember to back up your files every week and to keep a copy outside the house."
)


async def lavfi(dest: Path, *spec: str, seconds: float = 8) -> Path:
    """Test media from FFmpeg's built-in generators (``spec``: ``-f lavfi -i …`` pairs)."""
    argv = [FF_EXE, "-hide_banner", "-loglevel", "error"]
    for s in spec:
        argv += ["-f", "lavfi", "-i", s]
    argv += ["-t", str(seconds)]
    if any(s.startswith(("testsrc", "smptebars")) for s in spec):
        argv += ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"]
    argv += ["-c:a", "pcm_s16le" if dest.suffix == ".wav" else "aac", f"file:{dest}"]
    r = await PROCS.run(argv, timeout=300)
    assert r.returncode == 0, r.stderr
    return dest


class FakeVoice:
    """model_dir of the real VoiceService, without starting any audio."""

    def model_dir(self, language=None):
        return ASSETS.group_dir("stt_en" if language == "en" else "stt_multi")


def service(tmp_path: Path, voice=None) -> MediaService:
    return MediaService(FFmpeg(EXT, PROCS), voice or FakeVoice(), None, CapabilityRegistry(), tmp_path / "work",
                        lambda: STTClient(PROCS, timeout_s=300.0))  # fmt: skip


def ctx(log: list | None = None) -> ExecutionContext:
    return ExecutionContext(progress=lambda f, m: log.append((f, m)) if log is not None else None)


async def call(tool, **args):
    model = tool.spec.input_model.model_validate(args)
    await tool.precheck(model, ctx())
    return await tool.run(model, ctx())


@pytest.fixture
async def video(tmp_path: Path) -> Path:
    return await lavfi(
        tmp_path / "clip one.mp4", "testsrc=size=640x360:rate=25", "sine=frequency=440"
    )


async def test_service_reports_capability(tmp_path: Path) -> None:
    svc = service(tmp_path)
    await svc.start()
    cap = svc.caps.get("media")
    assert cap is not None and cap.status is CapabilityStatus.AVAILABLE and "FFmpeg 9" in cap.detail


async def test_probe_convert_trim_extract_thumbnail(tmp_path: Path, video: Path) -> None:
    svc = service(tmp_path)
    p = await call(mt.MediaProbe(svc), path=str(video))
    assert (
        p.video == "h264 640x360 25.00 fps"
        and 7.9 < p.duration_s < 8.2
        and p.audio.startswith("aac")
    )
    log: list = []
    tool = mt.MediaConvert(svc)
    args = tool.spec.input_model.model_validate({"paths": [str(video)], "preset": "mp4_h264_480p"})
    out = await tool.run(args, ctx(log))
    assert out.outputs == [str(tmp_path / "clip one-jarvis.mp4")] and "640×360" in out.meta[0]
    assert log[-1] == (1.0, "1 done") and any("0:08 of 0:08" in (m or "") for _, m in log)
    mp3 = await call(mt.MediaConvert(svc), paths=[str(video)], preset="mp3_192k")
    assert (await svc.probe(Path(mp3.outputs[0]))).format == "mp3"
    gif = await call(mt.MediaConvert(svc), paths=[str(video)], preset="gif_480")
    assert Image.open(gif.outputs[0]).size == (480, 270)
    # a second run never overwrites: a numbered name
    again = await call(mt.MediaConvert(svc), paths=[str(video)], preset="mp4_h264_480p")
    assert again.outputs == [str(tmp_path / "clip one-jarvis-2.mp4")]

    fast = await call(mt.MediaTrim(svc), path=str(video), start="0:02", end=5, accurate=False)
    acc = await call(mt.MediaTrim(svc), path=str(video), start=2.5, end="0:05.5", accurate=True)
    d_fast = (await svc.probe(Path(fast.outputs[0]))).duration
    d_acc = (await svc.probe(Path(acc.outputs[0]))).duration
    assert 3.0 <= d_fast <= 5.1 and abs(d_acc - 3.0) < 0.1

    ex = await call(mt.MediaExtractAudio(svc), paths=[str(video)], format="original")
    i = await svc.probe(Path(ex.outputs[0]))
    assert ex.outputs[0].endswith(".m4a") and i.video is None and i.audio.codec == "aac"

    th = await call(mt.MediaThumbnail(svc), path=str(video), at="0:03", width=320, format="png")
    assert th.outputs[0].endswith("clip one-thumb.png") and Image.open(th.outputs[0]).size == (
        320,
        180,
    )


async def test_concat_compress_normalize(tmp_path: Path, video: Path) -> None:
    svc = service(tmp_path)
    other = await lavfi(
        tmp_path / "two.mp4", "smptebars=size=1280x720:rate=30", "sine=frequency=660", seconds=4
    )
    j = await call(mt.MediaConcat(svc), paths=[str(video), str(other)])
    info = await svc.probe(Path(j.outputs[0]))
    assert 11.8 < info.duration < 12.3 and (info.video.width, info.video.height) == (640, 360)
    assert j.outputs[0].endswith("clip one-joined.mp4")

    c = await call(mt.MediaCompress(svc), paths=[str(video)], target_mb=0.4)
    assert Path(c.outputs[0]).stat().st_size < 0.4 * 1048576 * 1.3

    quiet = await lavfi(tmp_path / "quiet.wav", "sine=frequency=300:sample_rate=48000", seconds=6)
    quiet_wav = tmp_path / "quiet16.wav"
    r = await PROCS.run(
        [
            FF_EXE,
            "-loglevel",
            "error",
            "-i",
            f"file:{quiet}",
            "-af",
            "volume=-30dB",
            f"file:{quiet_wav}",
        ]
    )
    assert r.returncode == 0
    n = await call(mt.AudioNormalize(svc), paths=[str(quiet_wav)], target_lufs=-16)
    assert n.outputs[0].endswith(".wav")
    assert (
        abs(await loudness(Path(n.outputs[0])) - -16) < 1.5 < abs(await loudness(quiet_wav) - -16)
    )


async def loudness(path: Path) -> float:
    r = await PROCS.run(
        [
            FF_EXE,
            "-hide_banner",
            "-nostats",
            "-i",
            f"file:{path}",
            "-af",
            "ebur128",
            "-f",
            "null",
            "-",
        ]
    )
    return float(re.findall(r"I:\s+(-?[\d.]+) LUFS", r.stderr)[-1])


async def test_batch_skips_bad_files_and_validation(tmp_path: Path, video: Path) -> None:
    svc = service(tmp_path)
    broken = tmp_path / "broken.mp4"
    broken.write_bytes(b"not a video at all" * 100)
    out = await call(mt.MediaConvert(svc), paths=[str(video), str(broken)], preset="mp3_128k")
    assert len(out.outputs) == 1 and out.skipped and "broken.mp4" in out.skipped[0]
    assert not list(tmp_path.glob("broken-jarvis*"))
    with pytest.raises(JarvisError, match="not an audio or video"):
        await call(mt.MediaConvert(svc), paths=[str(tmp_path / "notes.txt")], preset="mp3_128k")
    with pytest.raises(JarvisError, match="not a media file"):
        await call(mt.MediaProbe(svc), path=str(broken))


async def test_sc16_cancel_stops_ffmpeg_quickly(tmp_path: Path) -> None:
    svc = service(tmp_path)
    long = await lavfi(
        tmp_path / "long.mp4", "testsrc=size=1280x720:rate=30", "sine=frequency=500", seconds=240
    )
    tool = mt.MediaConvert(svc)
    args = tool.spec.input_model.model_validate({"paths": [str(long)], "preset": "webm_vp9_720p"})
    log: list = []
    task = asyncio.create_task(tool.run(args, ctx(log)))
    for _ in range(100):
        await asyncio.sleep(0.1)
        if any((f or 0) > 0.002 for f, _ in log):
            break
    me = psutil.Process()
    assert any(c.name().lower() == "ffmpeg.exe" for c in me.children(recursive=True))
    t0 = time.perf_counter()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    elapsed = time.perf_counter() - t0
    print(f"\nSC-16 cancel took {elapsed:.2f} s")
    assert elapsed < 3.0
    assert not any(c.name().lower() == "ffmpeg.exe" for c in me.children(recursive=True))
    assert not list(tmp_path.glob("long-jarvis*"))


# -- speech -----------------------------------------------------------------------------------------
@pytest.fixture
async def voice(paths):
    store = SettingsStore(paths.settings_file)
    store.load()
    bus = EventBus()
    bus.attach_loop(asyncio.get_running_loop())
    svc = vs.VoiceService(
        ProcessSupervisor(), bus, store, ASSETS, CapabilityRegistry(bus), paths.data / "vd"
    )
    yield svc  # never started: no microphone or speaker is opened
    await svc.close()


@needs["piper"]
@needs["stt_en"]
async def test_sc14_tts_file_then_subtitles(tmp_path: Path, voice) -> None:
    svc = service(tmp_path, voice)
    # tts.to_file → MP3 with the Piper voice
    speech = await call(
        mt.TtsToFile(svc), text=SPEECH, output_dir=str(tmp_path), name="talk", format="mp3"
    )
    mp3 = Path(speech.outputs[0])
    info = await svc.probe(mp3)
    assert mp3.name == "talk.mp3" and info.audio.codec == "mp3" and 12 < info.duration < 50
    # a video with that speech (two 30 s windows at most)
    vid = tmp_path / "lecture.mp4"
    r = await PROCS.run([FF_EXE, "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=640x360:rate=25",
                         "-i", f"file:{mp3}", "-shortest", "-c:v", "libx264", "-preset", "ultrafast",
                         "-pix_fmt", "yuv420p", "-c:a", "aac", f"file:{vid}"], timeout=300)  # fmt: skip
    assert r.returncode == 0, r.stderr
    log: list = []
    tool = mt.MediaSubtitles(svc)
    args = tool.spec.input_model.model_validate(
        {"path": str(vid), "language": "en", "burn_in": True}
    )
    t0 = time.perf_counter()
    out = await tool.run(args, ctx(log))
    elapsed = time.perf_counter() - t0
    srt, burned = Path(out.outputs[0]), Path(out.outputs[1])
    assert srt.name == "lecture.srt" and burned.name == "lecture-subtitled.mp4"
    cues = subtitles.parse_srt(srt.read_text(encoding="utf-8"))
    assert len(cues) >= 6 and not subtitles.validate(cues)
    said = " ".join(c.text.replace("\n", " ") for c in cues)
    score = wer(SPEECH, said)
    print(
        f"\nSC-14: {len(cues)} captions, WER {score:.3f}, {info.duration:.1f} s audio in {elapsed:.1f} s (incl. burn-in)"
    )
    assert score <= 0.15, said
    assert cues[-1].end <= info.duration + 0.5
    assert (await svc.probe(burned)).video is not None
    assert any("Burning in" in (m or "") for _, m in log)


@needs["piper"]
@needs["stt_en"]
@needs["stt_multi"]
async def test_transcription_speed_and_transcript_file(tmp_path: Path, voice) -> None:
    """Measures × real time for both models (docs/06) on about 2 minutes of speech."""
    svc = service(tmp_path, voice)
    speech = await call(
        mt.TtsToFile(svc),
        text=" ".join([SPEECH] * 4),
        output_dir=str(tmp_path),
        name="long",
        format="wav",
    )
    wav = Path(speech.outputs[0])
    results = {}
    for lang in ("en", "auto"):
        tool = mt.MediaTranscribe(svc)
        args = tool.spec.input_model.model_validate({"path": str(wav), "language": lang})
        out = await tool.run(args, ctx())
        results[lang] = out
        assert (
            wer(" ".join([SPEECH] * 4), out.text and re.sub(r"\[[\d:]+\] ", "", out.text)) <= 0.15
        )
    print(
        "\nTranscription speed (× real time): "
        + ", ".join(
            f"{lang}: {o.speed_x_realtime} ({o.audio_s:.0f} s audio in {o.seconds:.1f} s)"
            for lang, o in results.items()
        )
    )
    en = results["en"]
    txt = Path(en.outputs[0])
    assert txt.name == "long-transcript.txt" and en.language == "en" and en.segments >= 8
    body = txt.read_text(encoding="utf-8")
    assert body.startswith("Transcript of long.wav") and "may contain mistakes" in body
    assert re.search(r"^\[01:\d\d\] ", body, re.M)  # timestamps past the first minute
    assert en.speed_x_realtime and en.speed_x_realtime > 1  # faster than real time
    assert (tmp_path / "work" / "transcribe" / "speed.json").is_file()


@pytest.fixture
async def models(paths, db):
    from test_chat_live import CATALOG, MODEL, FakeRuntime

    from jarvis.brain.catalog import load_catalog
    from jarvis.brain.model_manager import ModelManager
    from jarvis.brain.providers.ollama import OllamaProvider
    from jarvis.data.repos.models import ModelRepository
    from jarvis.tasks.manager import TaskManager

    provider = OllamaProvider()
    if (await provider.health()).status != "running" or MODEL not in {
        m.name for m in await provider.list_models()
    }:
        await provider.aclose()
        pytest.skip(f"Ollama is not running or {MODEL} is not installed")
    bus = EventBus()
    bus.attach_loop(asyncio.get_running_loop())
    store = SettingsStore(paths.settings_file)
    store.load()
    store.update({"models": {"profiles": {"balanced": MODEL}}})
    tasks = TaskManager(bus, None)
    await tasks.start()
    mm = ModelManager(provider, FakeRuntime("running"), load_catalog(CATALOG), ModelRepository(db), tasks, store,
                      CapabilityRegistry(bus), bus, paths.models)  # fmt: skip
    await mm.refresh()
    yield mm
    await tasks.shutdown()
    await provider.aclose()


@pytest.mark.live_ollama
@pytest.mark.slow
@needs["piper"]
@needs["stt_en"]
async def test_summary_of_a_recording(tmp_path: Path, voice, models) -> None:
    svc = MediaService(FFmpeg(EXT, PROCS), voice, models, CapabilityRegistry(), tmp_path / "work",
                       lambda: STTClient(PROCS, timeout_s=300.0))  # fmt: skip
    speech = await call(
        mt.TtsToFile(svc), text=SPEECH, output_dir=str(tmp_path), name="memo", format="mp3"
    )
    t0 = time.perf_counter()
    out = await call(mt.MediaSummarize(svc), path=speech.outputs[0], language="en")
    print(f"\nSummary of {out.audio_s:.0f} s in {time.perf_counter() - t0:.1f} s:\n{out.summary}")
    md, transcript = Path(out.outputs[0]), Path(out.outputs[1])
    assert md.name == "memo-summary.md" and transcript.name == "memo-transcript.txt"
    doc = md.read_text(encoding="utf-8")
    assert doc.startswith("# Summary of memo.mp3") and "may contain mistakes" in doc
    for heading in ("## Summary", "## Key points", "## Decisions and action items"):
        assert heading in out.summary
    assert re.search(r"\[00:\d\d\]", out.summary)  # timestamps kept
    assert re.search(r"back( |-)?up", out.summary, re.I)  # the action item in the recording

"""Subtitles, transcript windows/checkpoints and map-reduce summaries (prompt 13 §13)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from jarvis.contracts.errors import ErrorCode, JarvisError
from jarvis.integrations.ffmpeg import MediaInfo, Stream
from jarvis.media import subtitles as subs
from jarvis.media import summarize as summ
from jarvis.media import transcribe as tr

pytestmark = pytest.mark.unit


# -- timestamps ----------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("s", "srt", "vtt"),
    [
        (0, "00:00:00,000", "00:00:00.000"),
        (61.2345, "00:01:01,234", "00:01:01.234"),
        (3725.9996, "01:02:06,000", "01:02:06.000"),
        (-1, "00:00:00,000", "00:00:00.000"),
    ],
)
def test_time_formats(s, srt, vtt) -> None:
    assert subs.srt_time(s) == srt and subs.vtt_time(s) == vtt


# -- line rules ------------------------------------------------------------------------------------
LONG = (
    "Good morning everyone and welcome to the third lecture on signals and systems where we "
    "will look at the Fourier transform and why it matters for audio"
)


def test_long_segment_is_split_into_valid_cues() -> None:
    cues = subs.build_cues([{"start": 0.0, "end": 12.0, "text": LONG}])
    assert len(cues) >= 2 and not subs.validate(cues)
    assert " ".join(c.text.replace("\n", " ") for c in cues) == LONG
    assert cues[0].start == 0.0 and abs(cues[-1].end - 12.0) < 1e-6
    assert all(c.end - c.start <= subs.MAX_CUE_S for c in cues)


def test_two_lines_are_balanced() -> None:
    cue = subs.split_segment(0, 4, "this sentence is a little longer than forty two characters")[0]
    a, b = cue.text.split("\n")
    assert abs(len(a) - len(b)) <= 8 and max(len(a), len(b)) <= 42


def test_unbreakable_word_is_hard_split() -> None:
    lines = subs.wrap_lines("x" * 100)
    assert [len(x) for x in lines] == [42, 42, 16]


def test_short_cues_get_minimum_time_without_overlap() -> None:
    cues = subs.build_cues([{"start": 1.0, "end": 1.1, "text": "Hi."},
                            {"start": 1.5, "end": 3.0, "text": "Next one."},
                            {"start": 5.0, "end": 5.1, "text": "Ok."}])  # fmt: skip
    assert cues[0].end == 1.5  # min would be 1.8, capped at the next cue
    assert cues[2].end == pytest.approx(5.8)
    assert not subs.validate(cues)


def test_empty_and_unsorted_segments() -> None:
    cues = subs.build_cues([{"start": 5, "end": 6, "text": "second"}, {"start": 1, "end": 2, "text": "  "},
                            {"start": 0, "end": 1, "text": "first"}])  # fmt: skip
    assert [c.text for c in cues] == ["first", "second"]


def test_srt_and_vtt_round_trip() -> None:
    cues = subs.build_cues([{"start": 0.5, "end": 3.0, "text": "Hello world"},
                            {"start": 3.2, "end": 9.0, "text": LONG}])  # fmt: skip
    srt = subs.to_srt(cues)
    assert srt.startswith("1\n00:00:00,500 --> 00:00:03,000\nHello world\n")
    back = subs.parse_srt(srt)
    assert [(round(c.start, 3), c.text) for c in back] == [
        (round(c.start, 3), c.text) for c in cues
    ]
    vtt = subs.to_vtt(cues)
    assert vtt.startswith("WEBVTT\n\n00:00:00.500 --> 00:00:03.000\nHello world\n")
    assert "," not in vtt.split("\n")[2]


def test_validate_reports_problems() -> None:
    bad = [subs.Cue(0, 2, "a\nb\nc"), subs.Cue(1, 0.5, "x" * 50)]
    problems = subs.validate(bad)
    assert any("3 lines" in p for p in problems) and any("longer" in p for p in problems)
    assert any("ends before" in p for p in problems) and any("overlaps" in p for p in problems)


def test_transcript_lines() -> None:
    lines = subs.transcript_lines([{"start": 5.2, "end": 6, "text": " hi "}, {"start": 3725, "end": 3726, "text": "late"},
                                   {"start": 7, "end": 8, "text": ""}])  # fmt: skip
    assert lines == ["[00:05] hi", "[1:02:05] late"]


# -- windows -----------------------------------------------------------------------------------------
def test_windows_cut_at_quiet_points() -> None:
    rate = tr.RATE
    rng = np.random.default_rng(1)
    pcm = (rng.standard_normal(rate * 95) * 3000).astype(np.int16)
    pcm[int(26.0 * rate) : int(26.3 * rate)] = 0  # pause at 26 s
    wins = tr.windows(pcm)
    assert wins[0][0] == 0 and wins[-1][1] == len(pcm)
    assert all(b - a <= 30 * rate for a, b in wins)
    assert all(wins[i][1] == wins[i + 1][0] for i in range(len(wins) - 1))
    assert 26.0 <= wins[0][1] / rate <= 26.3
    assert tr.windows(pcm[: rate * 10]) == [(0, rate * 10)]
    assert tr.windows(np.zeros(0, np.int16)) == []


# -- checkpoints / resume -----------------------------------------------------------------------------
class FakeFF:
    def __init__(self, seconds: float) -> None:
        self.seconds = seconds

    async def probe(self, path):
        return MediaInfo(
            str(path),
            self.seconds,
            "wav",
            1,
            None,
            [Stream("audio", "pcm_s16le", sample_rate=16000, channels=1)],
        )

    async def execute(self, inputs, args, output, **kw):
        t = np.arange(int(self.seconds * tr.RATE)) / tr.RATE
        pcm = (np.sin(2 * np.pi * 220 * t) * 8000).astype(np.int16)
        pcm[int(25 * tr.RATE) : int(25.5 * tr.RATE)] = 0
        tr.write_wav(output, tr.RATE, pcm.tobytes())
        return output


class FakeT:
    def __init__(self, n: int) -> None:
        self.text, self.language, self.language_probability = f"w{n}", "en", 0.99
        self.segments = [{"start": 0.5, "end": 2.0, "text": f"window {n}"}]


class FakeSTT:
    calls = 0
    fail_at: int | None = None

    async def transcribe(self, pcm, model_dir, lang, *, timestamps, vad):
        assert timestamps and vad
        FakeSTT.calls += 1
        if FakeSTT.fail_at is not None and FakeSTT.calls == FakeSTT.fail_at:
            raise JarvisError.of(ErrorCode.UNAVAILABLE, "worker died")
        return FakeT(FakeSTT.calls)

    async def stop(self):
        return None


async def test_transcription_resumes_from_checkpoint(tmp_path: Path) -> None:
    src = tmp_path / "talk.wav"
    src.write_bytes(b"x")
    t = tr.MediaTranscriber(
        FakeFF(70.0), FakeSTT, lambda lang: tmp_path / "base.en", tmp_path / "work"
    )  # type: ignore[arg-type]
    FakeSTT.calls, FakeSTT.fail_at = 0, 2
    with pytest.raises(JarvisError):
        await t.transcribe(src, "en")
    key = tr.job_key(src, "base.en", "en")
    cp = t.checkpoints.load(key)
    assert cp and cp["next_window"] == 1 and cp["segments"][0]["text"] == "window 1"
    FakeSTT.fail_at = None
    progress = []
    out = await t.transcribe(src, "en", lambda f, m: progress.append(m))
    assert [s["text"] for s in out.segments] == ["window 1", "window 3", "window 4"]
    assert out.resumed_from_s > 20 and out.segments[1]["start"] > 20
    assert t.checkpoints.load(key) is None  # cleared when finished
    assert not list((tmp_path / "work").glob("*.wav"))  # temp audio removed
    assert progress[-1].startswith("Transcribed")


async def test_silence_is_not_sent_to_the_worker(tmp_path: Path) -> None:
    class Silent(FakeFF):
        async def execute(self, inputs, args, output, **kw):
            tr.write_wav(output, tr.RATE, np.zeros(tr.RATE * 40, np.int16).tobytes())
            return output

    src = tmp_path / "quiet.wav"
    src.write_bytes(b"x")
    FakeSTT.calls, FakeSTT.fail_at = 0, None
    out = await tr.MediaTranscriber(
        Silent(40.0), FakeSTT, lambda lang: tmp_path / "small", tmp_path / "w"
    ).transcribe(src, None)  # type: ignore[arg-type]
    assert FakeSTT.calls == 0 and out.segments == [] and out.text == ""


def test_speed_stats_and_estimates(tmp_path: Path) -> None:
    s = tr.SpeedStats(tmp_path / "speed.json")
    assert s.rtf("en") == tr.DEFAULT_RTF["en"]
    s.record("en", 10, 5)  # too short to count
    assert s.rtf("en") == tr.DEFAULT_RTF["en"]
    s.record("en", 100, 20)
    s.record("en", 100, 10)
    assert s.rtf("en") == pytest.approx(0.15)
    assert s.estimate("en", 600) == pytest.approx(90)
    assert tr.MediaTranscriber.kind(Path("whisper/base.en")) == "en"
    assert tr.MediaTranscriber.kind(Path("whisper/small")) == "multi"


# -- summaries ------------------------------------------------------------------------------------------
async def test_short_transcript_is_one_reduce_call() -> None:
    calls = []

    async def ask(system, user, n):
        calls.append(system)
        return "## Summary\nok"

    out = await summ.summarize(["[00:01] hello"], ask, title="a.mp3")
    assert out == "## Summary\nok" and calls == [summ.REDUCE_PROMPT]


async def test_long_transcript_is_map_reduced_with_timestamps() -> None:
    lines = [
        f"[{i // 60:02d}:{i % 60:02d}] sentence number {i} " + "word " * 20 for i in range(400)
    ]
    seen: list[tuple[str, str]] = []

    async def ask(system, user, n):
        seen.append((system, user))
        if system == summ.MAP_PROMPT:
            return "- " + user.split("\n")[0][:20]
        return "## Summary\nall"

    out = await summ.summarize(lines, ask)
    maps = [u for s, u in seen if s == summ.MAP_PROMPT]
    assert len(maps) == len(summ.chunk_lines(lines)) > 1
    assert all(len(u) <= summ.CHUNK_CHARS for u in maps)
    assert (
        seen[-1][0] == summ.REDUCE_PROMPT and "[00:00]" in seen[-1][1] and out == "## Summary\nall"
    )


async def test_empty_transcript_summary_is_honest() -> None:
    async def ask(*a):
        raise AssertionError("no model call for no speech")

    assert "No speech" in await summ.summarize([], ask)


def test_malformed_timestamps_are_repaired() -> None:
    assert (
        summ.fix_stamps("- [00-08] a [1.05] b [00:09] c [2026-11] d")
        == "- [00:08] a [1:05] b [00:09] c [2026-11] d"
    )

"""FFmpeg argument building (prompt 13 §13): injection resistance, presets, times, progress
parsing and ffprobe parsing. No FFmpeg needed."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from jarvis.contracts.errors import JarvisError
from jarvis.core.procs import ProcResult
from jarvis.integrations.ffmpeg import FFmpeg, MediaInfo, Stream, fpath, parse_probe, parse_progress
from jarvis.media import av

pytestmark = pytest.mark.unit


def info(video=True, audio=True, duration=60.0, height=1080, path="C:/m/clip.mp4") -> MediaInfo:
    streams = []
    if video:
        streams.append(Stream("video", "h264", 1920 * height // 1080, height, 25.0))
    if audio:
        streams.append(Stream("audio", "aac", sample_rate=48000, channels=2))
    return MediaInfo(path, duration, "mov,mp4", 10_000_000, 2_000_000, streams)


class FakeExternals:
    def locate(self, name: str) -> str:
        return f"C:/ff/{name}.exe"


class FakeProcs:
    def __init__(self, returncode: int = 0, create: bool = True, stderr: str = "") -> None:
        self.argv: list[str] = []
        self.returncode, self.create, self.stderr = returncode, create, stderr
        self.cwd = None

    async def run(self, argv, *, timeout=None, on_line=None, max_output_bytes=0, cwd=None):
        self.argv, self.cwd = list(argv), cwd
        out = Path(argv[-1].removeprefix("file:"))
        if on_line:
            for line in (
                "frame=1",
                "out_time_us=30000000",
                "progress=continue",
                "out_time_us=60000000",
                "progress=end",
            ):
                on_line("stdout", line)
            for line in self.stderr.splitlines():
                on_line("stderr", line)
        if self.create:
            out.write_bytes(b"x" * 10)
        return ProcResult(list(argv), self.returncode, "", self.stderr, 0.1)


# -- paths can never become options or other protocols ------------------------------------------
# (Windows forbids : " | in file names, so protocol prefixes like "http:" cannot occur in a name.)
@pytest.mark.parametrize(
    "name",
    [
        "-y.mp4",
        "-i evil.mp4",
        "a 'quoted' name.mp4",
        "x;rm -rf.mp4",
        "[0]scale=1,null.mp4",
        "$(calc).mp4",
        "%TEMP%.mp4",
        "‐dash ünïcode.mp4",
    ],
)
async def test_hostile_file_names_are_passed_as_file_protocol_paths(
    tmp_path: Path, name: str
) -> None:
    src = tmp_path / name
    src.write_bytes(b"\0")
    procs = FakeProcs()
    ff = FFmpeg(FakeExternals(), procs)  # type: ignore[arg-type]
    out = tmp_path / "out" / f"{Path(name).stem}-jarvis.mp4"
    await ff.execute([src], ["-c", "copy"], out)
    argv = procs.argv
    i = argv.index("-i")
    assert argv[i + 1] == f"file:{src.resolve()}"
    assert argv[i - 2 : i] == ["-protocol_whitelist", "file"]
    assert argv[-1] == f"file:{out.resolve()}"
    assert "-n" in argv and "-y" not in argv
    # nothing derived from the file name appears outside the two file: arguments
    others = [a for k, a in enumerate(argv) if k not in (i + 1, len(argv) - 1)]
    assert not any(Path(name).stem in a for a in others)


def test_fpath_is_absolute_and_prefixed() -> None:
    assert fpath("rel/x.mp4").startswith("file:") and Path(fpath("rel/x.mp4")[5:]).is_absolute()


async def test_existing_output_is_refused_and_kept(tmp_path: Path) -> None:
    src, out = tmp_path / "a.mp4", tmp_path / "b.mp4"
    src.write_bytes(b"1")
    out.write_bytes(b"keep")
    ff = FFmpeg(FakeExternals(), FakeProcs())  # type: ignore[arg-type]
    with pytest.raises(JarvisError) as e:
        await ff.execute([src], [], out)
    assert e.value.info.code.value == "E_CONFLICT" and out.read_bytes() == b"keep"


async def test_failure_deletes_partial_output_and_reports_hint(tmp_path: Path) -> None:
    src, out = tmp_path / "a.mp4", tmp_path / "b.mp4"
    src.write_bytes(b"1")
    ff = FFmpeg(FakeExternals(), FakeProcs(returncode=1, stderr="No space left on device"))  # type: ignore[arg-type]
    with pytest.raises(JarvisError) as e:
        await ff.execute([src], [], out)
    assert not out.exists()
    assert "No space left" in e.value.info.message and e.value.info.hint == "The disk is full."


async def test_refused_overwrite_is_never_deleted(tmp_path: Path) -> None:
    """If another program creates the output in the meantime, FFmpeg (-n) refuses; that file
    is not ours and must survive."""
    src, out = tmp_path / "a.mp4", tmp_path / "b.mp4"
    src.write_bytes(b"1")
    procs = FakeProcs(returncode=1, stderr="File 'b.mp4' already exists. Exiting.")
    ff = FFmpeg(FakeExternals(), procs)  # type: ignore[arg-type]
    with pytest.raises(JarvisError):
        await ff.execute([src], [], out)
    assert out.exists()  # the fake "other program" wrote it


async def test_progress_is_reported_as_fraction(tmp_path: Path) -> None:
    src = tmp_path / "a.mp4"
    src.write_bytes(b"1")
    seen = []
    ff = FFmpeg(FakeExternals(), FakeProcs())  # type: ignore[arg-type]
    await ff.execute(
        [src], [], tmp_path / "o.mp4", duration=120, progress=lambda f, m: seen.append((f, m))
    )
    assert seen == [(0.25, "0:30 of 2:00"), (0.5, "1:00 of 2:00")]


async def test_missing_ffmpeg_is_unavailable_with_install_hint(tmp_path: Path) -> None:
    class NoExt:
        def locate(self, name):
            return None

    ff = FFmpeg(NoExt(), FakeProcs())  # type: ignore[arg-type]
    assert not ff.available
    src = tmp_path / "a.mp4"
    src.write_bytes(b"1")
    with pytest.raises(JarvisError) as e:
        await ff.probe(src)
    assert e.value.info.code.value == "E_UNAVAILABLE" and "winget" in (e.value.info.hint or "")


def test_cancel_propagates_and_cleans_up(tmp_path: Path) -> None:
    class Slow(FakeProcs):
        async def run(self, argv, **kw):
            Path(argv[-1].removeprefix("file:")).write_bytes(b"partial")
            await asyncio.sleep(10)

    async def go():
        src = tmp_path / "a.mp4"
        src.write_bytes(b"1")
        out = tmp_path / "o.mp4"
        task = asyncio.create_task(FFmpeg(FakeExternals(), Slow()).execute([src], [], out))  # type: ignore[arg-type]
        await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        return out

    assert not asyncio.run(go()).exists()


# -- progress parser --------------------------------------------------------------------------
def test_progress_parser_handles_all_time_keys() -> None:
    st: dict[str, str] = {}
    assert parse_progress("out_time_ms=1500000", st) is None
    assert parse_progress("progress=continue", st) == 1.5
    st = {}
    parse_progress("out_time=00:01:02.500000", st)
    assert parse_progress("progress=end", st) == 62.5
    st = {}
    parse_progress("out_time_us=N/A", st)
    parse_progress("out_time=N/A", st)
    assert parse_progress("progress=continue", st) is None
    assert parse_progress("garbage", {}) is None
    st = {}
    parse_progress("out_time_us=-5000", st)
    assert parse_progress("progress=continue", st) == 0.0


# -- probe parsing ------------------------------------------------------------------------------
def test_probe_parsing_skips_cover_art_and_reads_streams() -> None:
    data = {
        "format": {
            "duration": "12.5",
            "format_name": "mp3",
            "size": "200000",
            "bit_rate": "128000",
        },
        "streams": [
            {"codec_type": "audio", "codec_name": "mp3", "sample_rate": "44100", "channels": 2},
            {"codec_type": "video", "codec_name": "mjpeg", "disposition": {"attached_pic": 1}},
        ],
    }
    i = parse_probe(data, "song.mp3")
    assert i.video is None and i.audio and i.audio.sample_rate == 44100 and i.duration == 12.5
    assert "audio mp3 44100 Hz 2 ch" in i.text()
    v = parse_probe(
        {
            "format": {},
            "streams": [
                {
                    "codec_type": "video",
                    "codec_name": "h264",
                    "width": 640,
                    "height": 360,
                    "avg_frame_rate": "30000/1001",
                }
            ],
        },
        "v.mp4",
    )
    assert v.video and round(v.video.fps or 0, 2) == 29.97 and v.duration == 0.0
    z = parse_probe(
        {"streams": [{"codec_type": "video", "codec_name": "h264", "avg_frame_rate": "0/0"}]}, "z"
    )
    assert z.video and z.video.fps is None


# -- times ------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("value", "seconds"),
    [(90, 90.0), (1.5, 1.5), ("90", 90.0), ("1:30", 90.0), ("01:02:03.5", 3723.5), (" 0:05 ", 5.0)],
)
def test_parse_time(value, seconds) -> None:
    assert av.parse_time(value) == seconds


@pytest.mark.parametrize(
    "value", ["-1", "1:2:3:4", "abc", "1e9", "13:00:00", True, float("nan"), "1:-3"]
)
def test_parse_time_rejects(value) -> None:
    with pytest.raises(JarvisError):
        av.parse_time(value)


# -- presets ----------------------------------------------------------------------------------------
@pytest.mark.parametrize("name", av.PRESET_NAMES)
def test_every_preset_is_fixed_text(name: str) -> None:
    p = av.PRESETS[name]
    assert p.ext.startswith(".") and p.kind in ("video", "audio")
    args, ext = av.convert_args(info(), name)
    assert ext == p.ext
    assert all(isinstance(a, str) and "file:" not in a and "\n" not in a for a in args)
    assert not {"-y", "-i", "-f", "-filter_script", "-protocol_whitelist"} & set(args)


def test_preset_scales_down_only() -> None:
    args, _ = av.convert_args(info(height=2160), "mp4_h264_720p")
    assert "scale=-2:720:flags=lanczos" in args
    args, _ = av.convert_args(info(height=480), "mp4_h264_720p")
    assert not any(a.startswith("scale=") for a in args)


def test_unknown_or_mismatched_preset() -> None:
    with pytest.raises(JarvisError):
        av.convert_args(info(), "mp4 -y; del")
    with pytest.raises(JarvisError, match="no video"):
        av.convert_args(info(video=False), "mp4_h264_720p")
    with pytest.raises(JarvisError, match="no audio"):
        av.convert_args(info(audio=False), "mp3_192k")


def test_silent_video_converts_without_audio_options() -> None:
    args, _ = av.convert_args(info(audio=False), "mp4_h264_720p")
    assert (
        "-an" in args and "-c:a" not in args and "-b:a" not in args and args.count("-movflags") == 1
    )


def test_trim_fast_and_accurate() -> None:
    pre, args = av.trim_args(info(), 5.0, 12.25, accurate=False)
    assert pre == ["-ss", "5.000"] and args[args.index("-t") : args.index("-t") + 2] == [
        "-t",
        "7.250",
    ]
    assert "copy" in args
    _, acc = av.trim_args(info(), 5.0, None, accurate=True)
    assert "libx264" in acc and "-t" not in acc
    assert (
        av.trim_ext(info(), True) == ".mp4"
        and av.trim_ext(info(video=False, path="a.wav"), False) == ".wav"
    )
    with pytest.raises(JarvisError):
        av.trim_args(info(), 70.0, None, False)
    with pytest.raises(JarvisError):
        av.trim_args(info(), 10.0, 5.0, False)


def test_extract_audio_original_picks_matching_container() -> None:
    assert av.extract_audio_args(info(), "original") == (
        ["-vn", "-map", "0:a:0", "-c:a", "copy"],
        ".m4a",
    )
    i = info()
    i.streams[1] = Stream("audio", "pcm_mulaw", sample_rate=8000, channels=1)
    args, ext = av.extract_audio_args(i, "original")
    assert ext == ".m4a" and "aac" in args  # no simple container: re-encoded
    with pytest.raises(JarvisError):
        av.extract_audio_args(info(audio=False), "mp3_192k")


def test_thumbnail_time_is_clamped() -> None:
    pre, args = av.thumbnail_args(info(duration=5.0), 99.0, 320)
    assert pre == ["-ss", "4.900"] and "scale=320:-2:flags=lanczos" in args
    pre, _ = av.thumbnail_args(info(duration=200.0), None, 320)
    assert pre == ["-ss", "10.000"]


def test_concat_rules() -> None:
    args, ext = av.concat_args([info(), info(height=720)])
    fc = args[args.index("-filter_complex") + 1]
    assert ext == ".mp4" and "concat=n=2:v=1:a=1[v][a]" in fc and "scale=1920:1080" in fc
    args, ext = av.concat_args([info(video=False), info(video=False)])
    assert ext == ".m4a" and "concat=n=2:v=0:a=1[a]" in args[1]
    with pytest.raises(JarvisError):
        av.concat_args([info()])
    with pytest.raises(JarvisError, match="audio-only"):
        av.concat_args([info(), info(video=False)])
    with pytest.raises(JarvisError, match="no sound"):
        av.concat_args([info(), info(audio=False)])


def test_compress_target_size_and_levels() -> None:
    args, ext = av.compress_args(info(duration=100), "medium", 10)
    vb = int(args[args.index("-b:v") + 1].removesuffix("k"))
    assert ext == ".mp4" and 600 < vb < 700  # 10 MB over 100 s ≈ 819 kbps total
    with pytest.raises(JarvisError, match="too small"):
        av.compress_args(info(duration=3600), "medium", 1)
    args, _ = av.compress_args(info(height=2160), "small", None)
    assert "-crf" in args and "scale=-2:720:flags=lanczos" in args
    args, ext = av.compress_args(info(video=False, duration=60), "small", None)
    assert ext == ".m4a" and "64k" in args


def test_normalize_keeps_video_and_container() -> None:
    args, ext = av.normalize_args(info(path="C:/x.mkv"), -16)
    assert ext == ".mkv" and "copy" in args and any(a.startswith("loudnorm=I=-16.0") for a in args)
    args, ext = av.normalize_args(info(video=False, path="C:/x.mp3"), -23)
    assert ext == ".mp3" and "libmp3lame" in args
    with pytest.raises(JarvisError):
        av.normalize_args(info(), -2)


@pytest.mark.parametrize(
    ("subs", "font"),
    [
        ("../x.srt", "Arial"),
        ("a:b.srt", "Arial"),
        ("s.srt", "Ar'ial"),
        ("s.srt", "Arial,FontSize=99"),
    ],
)
def test_burn_rejects_unsafe_names(subs: str, font: str) -> None:
    with pytest.raises(JarvisError):
        av.burn_args(info(), subs, font, 22)


def test_burn_filter_uses_only_the_fixed_name() -> None:
    args, ext = av.burn_args(info(), "subs.srt", "Nirmala UI", 24)
    vf = args[args.index("-vf") + 1]
    assert (
        vf
        == "subtitles=subs.srt:force_style='FontName=Nirmala UI,FontSize=24,Outline=2,Shadow=0,MarginV=24'"
    )
    assert ext == ".mp4"

"""Audio/video presets and FFmpeg argument builders (FR-MED-001…005).

The model never writes FFmpeg arguments. It picks a *preset name* and numbers (times, sizes)
that are validated here; every argument list below is fixed text plus validated numbers. File
paths are added by :class:`jarvis.integrations.ffmpeg.FFmpeg` (absolute, ``file:`` protocol).
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from pathlib import Path

from jarvis.contracts.errors import ErrorCode, JarvisError
from jarvis.integrations.ffmpeg import MediaInfo

VIDEO_EXT = {
    ".mp4",
    ".mkv",
    ".mov",
    ".avi",
    ".webm",
    ".m4v",
    ".wmv",
    ".flv",
    ".mpg",
    ".mpeg",
    ".3gp",
    ".ts",
}
AUDIO_EXT = {
    ".mp3",
    ".wav",
    ".m4a",
    ".aac",
    ".flac",
    ".ogg",
    ".opus",
    ".wma",
    ".aiff",
    ".aif",
    ".amr",
}
MEDIA_EXT = VIDEO_EXT | AUDIO_EXT
MAX_DURATION_S = 12 * 3600


@dataclass(frozen=True)
class Preset:
    name: str
    title: str
    ext: str
    kind: str  # video | audio | image
    args: tuple[str, ...]
    max_height: int | None = None
    notes: str = ""
    extra: dict = field(default_factory=dict)


def _h264(crf: int, audio_k: int, preset: str = "medium") -> tuple[str, ...]:
    return ("-c:v", "libx264", "-preset", preset, "-crf", str(crf), "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", f"{audio_k}k", "-movflags", "+faststart")  # fmt: skip


PRESETS: dict[str, Preset] = {p.name: p for p in [
    Preset("mp4_h264_1080p", "MP4 (H.264) up to 1080p", ".mp4", "video", _h264(22, 160), 1080),
    Preset("mp4_h264_720p", "MP4 (H.264) up to 720p", ".mp4", "video", _h264(23, 128), 720),
    Preset("mp4_h264_480p", "MP4 (H.264) up to 480p", ".mp4", "video", _h264(24, 96), 480),
    Preset("mp4_h265_small", "MP4 (H.265, smaller files, slower)", ".mp4", "video",
           ("-c:v", "libx265", "-preset", "medium", "-crf", "28", "-tag:v", "hvc1", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart")),
    Preset("whatsapp_video", "WhatsApp-friendly MP4 (720p, small)", ".mp4", "video", _h264(28, 96), 720,
           "Plays everywhere; aims for small files (WhatsApp allows 16 MB per video in chats)."),
    Preset("webm_vp9_720p", "WebM (VP9 + Opus) up to 720p", ".webm", "video",
           ("-c:v", "libvpx-vp9", "-crf", "33", "-b:v", "0", "-row-mt", "1", "-deadline", "good",
            "-cpu-used", "4", "-c:a", "libopus", "-b:a", "96k"), 720),
    Preset("gif_480", "Animated GIF (480 px wide, 12 fps)", ".gif", "video",
           ("-an", "-vf", "fps=12,scale=480:-2:flags=lanczos,split[a][b];[a]palettegen=max_colors=128[p];[b][p]paletteuse=dither=bayer"),
           notes="GIFs are large; best for clips under 10 s."),
    Preset("mp3_192k", "MP3 192 kbps", ".mp3", "audio", ("-vn", "-c:a", "libmp3lame", "-b:a", "192k")),
    Preset("mp3_128k", "MP3 128 kbps", ".mp3", "audio", ("-vn", "-c:a", "libmp3lame", "-b:a", "128k")),
    Preset("m4a_aac_160k", "M4A (AAC 160 kbps)", ".m4a", "audio", ("-vn", "-c:a", "aac", "-b:a", "160k")),
    Preset("opus_96k", "Opus 96 kbps (small, good for speech)", ".opus", "audio", ("-vn", "-c:a", "libopus", "-b:a", "96k")),
    Preset("ogg_vorbis", "OGG Vorbis (quality 5)", ".ogg", "audio", ("-vn", "-c:a", "libvorbis", "-q:a", "5")),
    Preset("flac", "FLAC (lossless)", ".flac", "audio", ("-vn", "-c:a", "flac")),
    Preset("wav", "WAV (16-bit PCM)", ".wav", "audio", ("-vn", "-c:a", "pcm_s16le")),
    Preset("wav_16k_mono", "WAV 16 kHz mono (for speech recognition)", ".wav", "audio",
           ("-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le")),
]}  # fmt: skip
PRESET_NAMES = tuple(PRESETS)

# codec → container that can hold it without re-encoding ("copy" extraction)
AUDIO_COPY_EXT = {"aac": ".m4a", "mp3": ".mp3", "opus": ".opus", "vorbis": ".ogg", "flac": ".flac",
                  "alac": ".m4a", "pcm_s16le": ".wav"}  # fmt: skip


_TIME = re.compile(r"^(?:(\d+):)?(?:(\d{1,2}):)?(\d+(?:\.\d+)?)$")


def parse_time(value: str | float | int) -> float:
    """Seconds from ``90``, ``"90.5"``, ``"1:30"`` or ``"01:02:03.5"``."""
    if isinstance(value, bool):
        raise JarvisError.of(ErrorCode.VALIDATION, "A time must be seconds or hh:mm:ss.")
    if isinstance(value, int | float):
        s = float(value)
    else:
        m = _TIME.match(value.strip())
        if not m:
            raise JarvisError.of(
                ErrorCode.VALIDATION, f"Not a time: {value!r} (use seconds, mm:ss or hh:mm:ss)."
            )
        a, b, c = m.groups()
        if a is not None and b is not None:
            s = int(a) * 3600 + int(b) * 60 + float(c)
        elif a is not None:
            s = int(a) * 60 + float(c)
        else:
            s = float(c)
    if not math.isfinite(s) or s < 0 or s > MAX_DURATION_S:
        raise JarvisError.of(ErrorCode.VALIDATION, f"Time out of range: {value!r}.")
    return s


def ts(seconds: float) -> str:
    """A number FFmpeg accepts as a time (no sexagesimal parsing surprises)."""
    return f"{seconds:.3f}"


def _scale_filter(info: MediaInfo, max_height: int | None) -> list[str]:
    v = info.video
    if max_height is None or v is None or not v.height or v.height <= max_height:
        return []
    return ["-vf", f"scale=-2:{max_height}:flags=lanczos"]


def convert_args(info: MediaInfo, preset_name: str) -> tuple[list[str], str]:
    p = PRESETS.get(preset_name)
    if p is None:
        raise JarvisError.of(
            ErrorCode.VALIDATION, f"Unknown preset {preset_name!r}.", hint=", ".join(PRESET_NAMES)
        )
    if p.kind == "video" and info.video is None:
        raise JarvisError.of(
            ErrorCode.VALIDATION, f"{Path(info.path).name} has no video; pick an audio preset."
        )
    if p.kind == "audio" and info.audio is None:
        raise JarvisError.of(ErrorCode.VALIDATION, f"{Path(info.path).name} has no audio track.")
    args = list(p.args)
    if p.name != "gif_480":
        args = _scale_filter(info, p.max_height) + args
    if p.kind == "video" and info.audio is None:
        args = [a for a in args if a not in ("-movflags", "+faststart")]
        args = [*_drop_audio(args), "-an"]
        if p.ext == ".mp4":
            args += ["-movflags", "+faststart"]
    return ["-map", "0:v:0?", "-map", "0:a:0?", "-sn", *args] if p.kind == "video" else [
        *args
    ], p.ext


def _drop_audio(args: list[str]) -> list[str]:
    out, skip = [], 0
    for a in args:
        if skip:
            skip -= 1
            continue
        if a in ("-c:a", "-b:a", "-q:a"):
            skip = 1
            continue
        out.append(a)
    return out


def trim_args(
    info: MediaInfo, start: float, end: float | None, accurate: bool
) -> tuple[list[str], list[str]]:
    """Returns (before-input args, output args). Fast mode copies streams (cuts land on the
    nearest keyframe); accurate mode re-encodes."""
    dur = info.duration
    if dur and start >= dur:
        raise JarvisError.of(
            ErrorCode.VALIDATION,
            f"The start ({start:.1f} s) is after the end of the media ({dur:.1f} s).",
        )
    if end is not None and end <= start:
        raise JarvisError.of(ErrorCode.VALIDATION, "The end must be after the start.")
    pre = ["-ss", ts(start)]
    out: list[str] = []
    if end is not None:
        out += ["-t", ts(end - start)]
    if accurate:
        if info.video is not None:
            out += ["-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p"]
        if info.audio is not None:
            out += ["-c:a", "aac", "-b:a", "160k"]
    else:
        out += ["-c", "copy", "-avoid_negative_ts", "make_zero"]
    return pre, ["-map", "0:v:0?", "-map", "0:a:0?", *out]


def trim_ext(info: MediaInfo, accurate: bool) -> str:
    src = Path(info.path).suffix.lower()
    if accurate:
        return ".mp4" if info.video is not None else ".m4a"
    return src or (".mp4" if info.video else ".m4a")


def extract_audio_args(info: MediaInfo, fmt: str) -> tuple[list[str], str]:
    a = info.audio
    if a is None:
        raise JarvisError.of(ErrorCode.VALIDATION, f"{Path(info.path).name} has no audio track.")
    if fmt == "original":
        ext = AUDIO_COPY_EXT.get(a.codec)
        if ext:
            return ["-vn", "-map", "0:a:0", "-c:a", "copy"], ext
        fmt = "m4a_aac_160k"  # codec has no simple container: re-encode
    return ["-map", "0:a:0", *convert_args(info, fmt)[0]], PRESETS[fmt].ext


def thumbnail_args(info: MediaInfo, at: float | None, width: int) -> tuple[list[str], list[str]]:
    if info.video is None:
        raise JarvisError.of(ErrorCode.VALIDATION, f"{Path(info.path).name} has no video.")
    if at is None:
        at = min(info.duration * 0.1, 10.0) if info.duration else 0.0
    if info.duration and at >= info.duration:
        at = max(0.0, info.duration - 0.1)
    return ["-ss", ts(at)], [
        "-frames:v",
        "1",
        "-vf",
        f"scale={int(width)}:-2:flags=lanczos",
        "-q:v",
        "3",
    ]


def concat_args(infos: list[MediaInfo]) -> tuple[list[str], str]:
    """The concat *filter* (re-encodes, so files may differ in size/codec). Every input is scaled
    and padded to the first video's size and frame rate."""
    if len(infos) < 2:
        raise JarvisError.of(ErrorCode.VALIDATION, "Joining needs at least two files.")
    has_v = [i.video is not None for i in infos]
    has_a = [i.audio is not None for i in infos]
    if any(has_v) and not all(has_v):
        raise JarvisError.of(
            ErrorCode.VALIDATION,
            "Mixing audio-only and video files cannot be joined; convert them first.",
        )
    video = all(has_v)
    if video and any(has_a) and not all(has_a):
        silent = [Path(i.path).name for i in infos if i.audio is None]
        raise JarvisError.of(
            ErrorCode.VALIDATION,
            f"Some videos have no sound ({', '.join(silent[:3])}); they cannot be joined with ones that do.",
        )
    audio = all(has_a)
    n = len(infos)
    parts: list[str] = []
    if video:
        v0 = infos[0].video
        assert v0 is not None
        w, h = (v0.width or 1280) // 2 * 2, (v0.height or 720) // 2 * 2
        fps = round(v0.fps or 30, 3) if v0.fps and v0.fps < 121 else 30
        for i in range(n):
            parts.append(f"[{i}:v:0]scale={w}:{h}:force_original_aspect_ratio=decrease,"
                         f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={fps},format=yuv420p[v{i}]")  # fmt: skip
    if audio:
        for i in range(n):
            parts.append(f"[{i}:a:0]aresample=48000,aformat=channel_layouts=stereo[a{i}]")
    seq = "".join((f"[v{i}]" if video else "") + (f"[a{i}]" if audio else "") for i in range(n))
    outs = ("[v]" if video else "") + ("[a]" if audio else "")
    parts.append(f"{seq}concat=n={n}:v={int(video)}:a={int(audio)}{outs}")
    args = ["-filter_complex", ";".join(parts)]
    if video:
        args += ["-map", "[v]", "-c:v", "libx264", "-preset", "medium", "-crf", "22"]
    if audio:
        args += ["-map", "[a]", "-c:a", "aac", "-b:a", "160k"]
    ext = ".mp4" if video else ".m4a"
    if video:
        args += ["-movflags", "+faststart"]
    return args, ext


COMPRESS_LEVELS = {"high": (23, None, 128), "medium": (27, 1080, 112), "small": (30, 720, 96)}


def compress_args(info: MediaInfo, level: str, target_mb: float | None) -> tuple[list[str], str]:
    """Video: CRF levels, or an average bitrate that aims at ``target_mb``. Audio: MP3/AAC
    bitrates."""
    if info.video is None:
        if info.audio is None:
            raise JarvisError.of(ErrorCode.VALIDATION, "Nothing to compress (no audio or video).")
        if target_mb:
            kbps = int(target_mb * 8192 / max(info.duration, 1))
            if kbps < 32:
                raise JarvisError.of(
                    ErrorCode.VALIDATION,
                    f"{target_mb} MB is too small for {info.duration:.0f} s of audio.",
                )
            kbps = min(kbps, 320)
        else:
            kbps = {"high": 192, "medium": 128, "small": 64}[level]
        return ["-vn", "-c:a", "aac", "-b:a", f"{kbps}k"], ".m4a"
    crf, max_h, audio_k = COMPRESS_LEVELS[level]
    rate_args: list[str]
    if target_mb:
        if not info.duration:
            raise JarvisError.of(
                ErrorCode.VALIDATION, "The duration is unknown, so a target size cannot be planned."
            )
        total_kbps = target_mb * 8192 / info.duration
        audio_k = 64 if total_kbps < 400 else audio_k
        v_kbps = int(total_kbps * 0.96 - (audio_k if info.audio else 0))
        if v_kbps < 100:
            raise JarvisError.of(ErrorCode.VALIDATION,
                                 f"{target_mb} MB is too small for {info.duration:.0f} s of video (would be under 100 kbps).",
                                 hint=f"Try at least {math.ceil((100 + audio_k) * info.duration / 8192 / 0.96)} MB, or trim it first.")  # fmt: skip
        max_h = 480 if v_kbps < 600 else 720 if v_kbps < 1500 else max_h
        rate_args = [
            "-b:v",
            f"{v_kbps}k",
            "-maxrate",
            f"{int(v_kbps * 1.5)}k",
            "-bufsize",
            f"{v_kbps * 2}k",
        ]
    else:
        rate_args = ["-crf", str(crf)]
    args = [*_scale_filter(info, max_h), "-map", "0:v:0", "-map", "0:a:0?", "-c:v", "libx264", "-preset", "medium",
            *rate_args, "-pix_fmt", "yuv420p"]  # fmt: skip
    args += ["-c:a", "aac", "-b:a", f"{audio_k}k"] if info.audio else ["-an"]
    return [*args, "-movflags", "+faststart"], ".mp4"


def normalize_args(info: MediaInfo, target_lufs: float) -> tuple[list[str], str]:
    """EBU R128 loudness (single pass). Video is copied unchanged."""
    if info.audio is None:
        raise JarvisError.of(ErrorCode.VALIDATION, f"{Path(info.path).name} has no audio track.")
    if not -30 <= target_lufs <= -5:
        raise JarvisError.of(
            ErrorCode.VALIDATION, "Loudness target must be between -30 and -5 LUFS."
        )
    af = ["-af", f"loudnorm=I={target_lufs:.1f}:TP=-1.5:LRA=11", "-ar", "48000"]
    src = Path(info.path).suffix.lower()
    if info.video is not None:
        ext = src if src in {".mp4", ".mkv", ".mov", ".m4v"} else ".mp4"
        return ["-map", "0:v:0", "-map", "0:a:0", "-c:v", "copy", *af, "-c:a", "aac", "-b:a", "192k",
                *(["-movflags", "+faststart"] if ext in {".mp4", ".mov", ".m4v"} else [])], ext  # fmt: skip
    codec = {".mp3": ("libmp3lame", "192k"), ".flac": ("flac", None), ".wav": ("pcm_s16le", None),
             ".opus": ("libopus", "128k"), ".ogg": ("libvorbis", None)}.get(src)  # fmt: skip
    if codec is None:
        return ["-vn", *af, "-c:a", "aac", "-b:a", "192k"], ".m4a"
    c, b = codec
    return ["-vn", *af, "-c:a", c, *(["-b:a", b] if b else [])], src


def burn_args(info: MediaInfo, subs_name: str, font: str, size: int) -> tuple[list[str], str]:
    """Burn subtitles. ``subs_name`` is a plain file name in the working directory (the caller
    copies the subtitles there), so no path ever enters the filter string."""
    if info.video is None:
        raise JarvisError.of(
            ErrorCode.VALIDATION, f"{Path(info.path).name} has no video to burn subtitles into."
        )
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", subs_name) or not re.fullmatch(r"[A-Za-z0-9 ]+", font):
        raise JarvisError.of(ErrorCode.VALIDATION, "Unsafe subtitle file or font name.")
    style = f"FontName={font},FontSize={int(size)},Outline=2,Shadow=0,MarginV=24"
    vf = f"subtitles={subs_name}:force_style='{style}'"
    args = ["-map", "0:v:0", "-map", "0:a:0?", "-vf", vf, "-c:v", "libx264", "-preset", "medium", "-crf", "21",
            "-pix_fmt", "yuv420p"]  # fmt: skip
    args += ["-c:a", "copy"] if info.audio else ["-an"]
    return [*args, "-movflags", "+faststart"], ".mp4"


def wav16k_args() -> list[str]:
    return ["-map", "0:a:0", "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le"]


def is_media(path: Path) -> bool:
    return path.suffix.lower() in MEDIA_EXT

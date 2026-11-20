"""FFmpeg / ffprobe (FR-MED-001): locate, probe, and run argument lists built by
``jarvis.media.av`` — never raw arguments from the model.

Safety rules applied to every run:
- every path is absolute and passed through FFmpeg's ``file:`` protocol, so a file name can never
  be read as an option (``-…``) or another protocol (``http:``, ``concat:``, ``subfile:`` …);
- inputs are restricted with ``-protocol_whitelist file``; no network inputs;
- ``-n``: an existing output is never overwritten (outputs are new names anyway);
- progress comes from ``-progress pipe:1 -nostats``; cancelling kills the process tree and deletes
  the partial output.
"""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from jarvis.contracts.errors import ErrorCode, JarvisError
from jarvis.core.externals import ExternalsRegistry
from jarvis.core.procs import ProcessSupervisor

log = logging.getLogger(__name__)
INSTALL_HINT = (
    "Install it once: winget install --id Gyan.FFmpeg.Essentials -e (or set its path in Settings)."
)


def fpath(p: Path | str) -> str:
    """A path as FFmpeg must see it: absolute, through the file protocol."""
    full = Path(p).resolve()
    return f"file:{full}"


@dataclass
class Stream:
    kind: str  # video | audio | subtitle | data
    codec: str
    width: int | None = None
    height: int | None = None
    fps: float | None = None
    sample_rate: int | None = None
    channels: int | None = None


@dataclass
class MediaInfo:
    path: str
    duration: float
    format: str
    size: int
    bitrate: int | None
    streams: list[Stream] = field(default_factory=list)

    @property
    def video(self) -> Stream | None:
        return next((s for s in self.streams if s.kind == "video"), None)

    @property
    def audio(self) -> Stream | None:
        return next((s for s in self.streams if s.kind == "audio"), None)

    def text(self) -> str:
        parts = [
            f"{Path(self.path).name}: {self.duration:.1f} s, {self.format}, {self.size / 1e6:.1f} MB"
        ]
        if self.video:
            v = self.video
            parts.append(
                f"video {v.codec} {v.width}×{v.height}" + (f" {v.fps:.2f} fps" if v.fps else "")
            )
        if self.audio:
            a = self.audio
            parts.append(f"audio {a.codec} {a.sample_rate} Hz {a.channels} ch")
        return "; ".join(parts)


def parse_probe(data: dict[str, Any], path: str) -> MediaInfo:
    fmt = data.get("format", {})
    streams = []
    for s in data.get("streams", []):
        kind = s.get("codec_type", "data")
        if kind == "video" and s.get("disposition", {}).get("attached_pic"):
            continue  # cover art, not a video stream
        fps = None
        rate = s.get("avg_frame_rate") or s.get("r_frame_rate")
        if rate and "/" in rate:
            num, den = rate.split("/")
            fps = float(num) / float(den) if float(den) else None
        streams.append(Stream(kind, s.get("codec_name", "?"), s.get("width"), s.get("height"), fps,
                              int(s["sample_rate"]) if s.get("sample_rate") else None, s.get("channels")))  # fmt: skip
    dur = float(fmt.get("duration") or 0.0)
    return MediaInfo(path, dur, fmt.get("format_name", "?"), int(fmt.get("size") or 0),
                     int(fmt["bit_rate"]) if fmt.get("bit_rate") else None, streams)  # fmt: skip


def parse_progress(line: str, state: dict[str, str]) -> float | None:
    """Feed ``key=value`` lines from ``-progress``; returns seconds done when a block ends."""
    if "=" not in line:
        return None
    k, _, v = line.strip().partition("=")
    state[k] = v
    if k != "progress":
        return None
    for key, scale in (
        ("out_time_us", 1e6),
        ("out_time_ms", 1e6),
    ):  # out_time_ms is µs too (FFmpeg quirk)
        raw = state.get(key)
        if raw and raw.lstrip("-").isdigit():
            return max(0.0, int(raw) / scale)
    t = state.get("out_time")
    if t and ":" in t:
        h, m, s = t.split(":")
        try:
            return int(h) * 3600 + int(m) * 60 + float(s)
        except ValueError:
            return None
    return None


class FFmpeg:
    def __init__(self, externals: ExternalsRegistry, procs: ProcessSupervisor) -> None:
        self.externals = externals
        self.procs = procs

    def _exe(self, name: str) -> str:
        path = self.externals.locate(name)
        if not path:
            raise JarvisError.of(
                ErrorCode.UNAVAILABLE, f"{name} is not installed.", hint=INSTALL_HINT
            )
        return path

    @property
    def available(self) -> bool:
        return (
            self.externals.locate("ffmpeg") is not None
            and self.externals.locate("ffprobe") is not None
        )

    async def version(self) -> str | None:
        info = await self.externals.detect("ffmpeg")
        return info.version if info.found else None

    async def probe(self, path: Path) -> MediaInfo:
        if not await asyncio.to_thread(path.is_file):
            raise JarvisError.of(ErrorCode.NOT_FOUND, f"{path.name} does not exist.")
        r = await self.procs.run(
            [self._exe("ffprobe"), "-v", "error", "-protocol_whitelist", "file", "-print_format", "json",
             "-show_format", "-show_streams", fpath(path)],
            timeout=60, max_output_bytes=2_000_000,
        )  # fmt: skip
        if r.returncode != 0:
            raise JarvisError.of(ErrorCode.VALIDATION,
                                 f"{path.name} is not a media file FFmpeg can read ({(r.stderr or '').strip()[-200:]}).")  # fmt: skip
        try:
            return parse_probe(json.loads(r.stdout), str(path))
        except (ValueError, KeyError) as exc:
            raise JarvisError.of(ErrorCode.EXTERNAL, f"Unexpected ffprobe output: {exc}") from None

    async def execute(self, inputs: list[Path], args: list[str], output: Path, *, duration: float | None = None,
                      progress=None, timeout: float = 4 * 3600, pre_input: list[list[str]] | None = None,
                      cwd: Path | None = None) -> Path:  # fmt: skip
        """``ffmpeg -n [pre_input_i] -i in_i … args out``. ``args`` come from the preset builders
        only. Deletes a partial output on failure or cancel."""
        if await asyncio.to_thread(output.exists):
            raise JarvisError.of(ErrorCode.CONFLICT, f"{output.name} already exists.")
        argv = [self._exe("ffmpeg"), "-hide_banner", "-nostdin", "-n", "-nostats", "-progress", "pipe:1",
                "-loglevel", "error"]  # fmt: skip
        for i, src in enumerate(inputs):
            if pre_input and i < len(pre_input):
                argv += pre_input[i]
            argv += ["-protocol_whitelist", "file", "-i", fpath(src)]
        argv += [*args, fpath(output)]
        state: dict[str, str] = {}
        errors: list[str] = []

        def on_line(stream: str, line: str) -> None:
            if stream == "stderr":
                if line.strip():
                    errors.append(line.strip())
                return
            done = parse_progress(line, state)
            if done is not None and progress is not None:
                frac = min(1.0, done / duration) if duration else None
                progress(frac, f"{_clock(done)} of {_clock(duration) if duration else '?'}")

        await asyncio.to_thread(output.parent.mkdir, parents=True, exist_ok=True)
        ok = False
        try:
            r = await self.procs.run(
                argv, timeout=timeout, on_line=on_line, max_output_bytes=200_000, cwd=cwd
            )
            if r.returncode != 0:
                last = errors[-1] if errors else f"exit code {r.returncode}"
                raise JarvisError.of(
                    ErrorCode.EXTERNAL,
                    f"FFmpeg failed: {last}"[:300],
                    hint=_hint("\n".join(errors[-20:])),
                )
            if not await asyncio.to_thread(_nonempty, output):
                raise JarvisError.of(ErrorCode.EXTERNAL, "FFmpeg produced no output.")
            ok = True
            return output
        finally:
            # never delete a file FFmpeg refused to overwrite (-n): it is not ours
            if not ok and not any("already exists" in e for e in errors):
                await asyncio.shield(asyncio.to_thread(output.unlink, missing_ok=True))


def _nonempty(path: Path) -> bool:
    return path.is_file() and path.stat().st_size > 0


def _clock(s: float | None) -> str:
    if s is None:
        return "?"
    s = int(s)
    return (
        f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"
    )


def _hint(text: str) -> str | None:
    t = text.lower()
    if "no space left" in t:
        return "The disk is full."
    if "invalid data found" in t or "moov atom not found" in t:
        return "The file looks damaged or incomplete."
    if "encoder" in t and "not found" in t:
        return "This FFmpeg build lacks that encoder."
    if "permission denied" in t:
        return "Windows refused access to the file (is it open in another program?)."
    return None

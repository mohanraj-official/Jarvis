"""Audio and video tools (docs/09 M13, FR-MED-001…008).

The model picks presets, times and sizes; it never writes FFmpeg arguments (see
``jarvis.media.av``). Results are new files — ``<name>-jarvis.<ext>`` next to the originals or in
a chosen folder — and originals are never changed. Long jobs show progress and stop (deleting the
partial file) when cancelled.

Generating video or music is not offered: it is not possible on this hardware (FR-MED-008).
"""

from __future__ import annotations

import asyncio
import contextlib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from jarvis.contracts.errors import ErrorCode, JarvisError
from jarvis.contracts.tools import (
    ActionPreview,
    ExecutionContext,
    PermissionLevel,
    PreviewItem,
    StrictModel,
    ToolSpec,
    TrustLevel,
)
from jarvis.integrations.ffmpeg import INSTALL_HINT
from jarvis.media import av, subtitles
from jarvis.media.service import MediaService
from jarvis.tools.base import Tool

MAX_BATCH = 100
OUT_DIR = Field(default=None, description="Folder for the results (default: next to the originals)")
LANG = Field(default="auto", description="Spoken language: auto, en (English) or ta (Tamil)")
TimeValue = str | float


class MediaOut(BaseModel):
    outputs: list[str]
    meta: list[str] = []
    skipped: list[str] = []
    notes: list[str] = []
    seconds: float


class ProbeOut(BaseModel):
    text: str
    duration_s: float
    format: str
    size_mb: float
    video: str | None
    audio: str | None


class TranscribeOut(BaseModel):
    outputs: list[str]
    meta: list[str] = []
    text: str
    language: str | None
    audio_s: float
    seconds: float
    speed_x_realtime: float | None
    segments: int


class SummaryOut(BaseModel):
    outputs: list[str]
    meta: list[str] = []
    summary: str
    audio_s: float
    seconds: float


def _spec(name: str, title: str, desc: str, args_model, out_model=MediaOut, *, batch: bool = False,
          path_args=(("path", "read"), ("output_dir", "write")), timeout: float = 7200,
          trust: TrustLevel = TrustLevel.TRUSTED, level=PermissionLevel.NORMAL) -> ToolSpec:  # fmt: skip
    return ToolSpec(
        name=name, title=title, description=desc, input_model=args_model, output_model=out_model,
        level=level, timeout_s=timeout, batch=batch, supports_preview=level is PermissionLevel.NORMAL,
        resource_class="cpu_heavy", capability="media", path_args=tuple(path_args), output_trust=trust,
    )  # fmt: skip


class _MediaTool(Tool):
    out_tag = "-jarvis"

    def __init__(self, svc: MediaService, guard=None) -> None:
        self.svc = svc
        self.guard = guard

    def _sources(self, args) -> list[Path]:
        if hasattr(args, "paths"):
            return [Path(p) for p in args.paths]
        return [Path(args.path)]

    async def precheck(self, args, ctx: ExecutionContext) -> None:
        if not self.svc.ffmpeg.available:
            raise JarvisError.of(ErrorCode.UNAVAILABLE, "FFmpeg is not installed, so audio and video tools cannot run.",
                                 hint=INSTALL_HINT)  # fmt: skip
        for src in self._sources(args):
            if not av.is_media(src):
                raise JarvisError.of(ErrorCode.VALIDATION, f"{src.name} is not an audio or video file JARVIS handles.",
                                     hint="Supported: " + ", ".join(sorted(av.MEDIA_EXT)))  # fmt: skip
        if self.guard is None or getattr(args, "output_dir", None):
            return
        for folder in sorted({str(p.parent) for p in self._sources(args)}):
            c = self.guard.check(folder, "write")
            if c.verdict != "inside":
                raise JarvisError.of(ErrorCode.PERMISSION_DENIED, f"JARVIS may not add files to {folder} ({c.reason}).",
                                     hint="Choose an output folder, or give that folder read-and-change access.")  # fmt: skip

    def _out_dir(self, args) -> Path | None:
        return Path(args.output_dir) if getattr(args, "output_dir", None) else None

    def planned(self, args, src: Path) -> str:
        """Extension (or name) shown in the preview."""
        return src.suffix

    async def preview(self, args, ctx: ExecutionContext) -> ActionPreview:
        srcs = self._sources(args)
        items = [PreviewItem(action="create", source=str(s),
                             target=str(self.svc.out(s, self._out_dir(args), self.planned(args, s), self.out_tag)))
                 for s in srcs[:30]]  # fmt: skip
        total = 0.0
        for s in srcs[:30]:
            with contextlib.suppress(JarvisError):
                total += (await self.svc.ffmpeg.probe(s)).duration
        more = f" (+{len(srcs) - 30} more)" if len(srcs) > 30 else ""
        return ActionPreview(summary=f"{self.spec.title}: {len(srcs)} file(s){more}, {_dur(total)} in total; "
                             "originals are not changed", items=items, reversible=True,
                             estimated_duration_s=self.estimate(args, total))  # fmt: skip

    def estimate(self, args, total_s: float) -> float | None:
        return None

    async def _batch(self, args, ctx: ExecutionContext, one) -> MediaOut:
        loop = asyncio.get_running_loop()
        t0 = loop.time()
        srcs = self._sources(args)
        outputs, meta, skipped = [], [], []
        for i, src in enumerate(srcs):
            if ctx.cancel is not None and ctx.cancel.cancelled:
                raise asyncio.CancelledError
            if ctx.pause_point is not None:
                await ctx.pause_point()

            def prog(f: float | None, m: str, i=i, src=src) -> None:
                base = i / len(srcs)
                ctx.progress(
                    base + (f or 0) / len(srcs), f"{i + 1} of {len(srcs)}: {src.name} {m}".strip()
                )

            try:
                out = await one(src, prog)
                outputs.append(str(out))
                meta.append(await self.svc.describe(out))
            except JarvisError as exc:
                if len(srcs) == 1:
                    raise
                skipped.append(f"{src.name}: {exc.info.message}")
        ctx.progress(1.0, f"{len(outputs)} done" + (f", {len(skipped)} skipped" if skipped else ""))
        return MediaOut(
            outputs=outputs, meta=meta, skipped=skipped, seconds=round(loop.time() - t0, 1)
        )


def _dur(s: float) -> str:
    s = int(s)
    return (
        f"{s // 3600} h {s % 3600 // 60} min"
        if s >= 3600
        else f"{s // 60} min {s % 60} s"
        if s >= 60
        else f"{s} s"
    )


def _time(v: TimeValue | None) -> float | None:
    return None if v is None else av.parse_time(v)


# --------------------------------------------------------------------------------------------
class ProbeArgs(StrictModel):
    path: str = Field(description="Audio or video file")


class MediaProbe(_MediaTool):
    spec = _spec("media.probe", "Read media details",
                 "Duration, format, size, video resolution/codec/frame rate and audio codec of an audio or video file.",
                 ProbeArgs, ProbeOut, path_args=(("path", "read"),), timeout=60, level=PermissionLevel.READ,
                 trust=TrustLevel.UNTRUSTED)  # file name and metadata come from outside  # fmt: skip

    async def run(self, args: ProbeArgs, ctx: ExecutionContext) -> ProbeOut:
        info = await self.svc.probe(Path(args.path))
        v, a = info.video, info.audio
        return ProbeOut(text=info.text(), duration_s=round(info.duration, 2), format=info.format,
                        size_mb=round(info.size / 1e6, 2),
                        video=f"{v.codec} {v.width}x{v.height}" + (f" {v.fps:.2f} fps" if v.fps else "") if v else None,
                        audio=f"{a.codec} {a.sample_rate} Hz {a.channels} ch" if a else None)  # fmt: skip


class ConvertArgs(StrictModel):
    paths: list[str] = Field(min_length=1, max_length=MAX_BATCH, description="Audio/video files")
    preset: Literal[av.PRESET_NAMES] = Field(  # type: ignore[valid-type]
        description="mp4_h264_1080p/720p/480p, mp4_h265_small, whatsapp_video, webm_vp9_720p, gif_480, "
        "mp3_192k, mp3_128k, m4a_aac_160k, opus_96k, ogg_vorbis, flac, wav, wav_16k_mono"
    )
    output_dir: str | None = OUT_DIR


class MediaConvert(_MediaTool):
    spec = _spec("media.convert", "Convert audio or video",
                 "Convert to a preset format (MP4 720p, WhatsApp video, WebM, GIF, MP3, M4A, Opus, FLAC, WAV…). "
                 "Audio presets on a video keep only the sound.",
                 ConvertArgs, batch=True, path_args=(("paths[]", "read"), ("output_dir", "write")))  # fmt: skip

    def planned(self, args, src):
        return av.PRESETS[args.preset].ext

    async def run(self, args: ConvertArgs, ctx: ExecutionContext) -> MediaOut:
        async def one(src: Path, prog):
            info = await self.svc.probe(src)
            a, ext = av.convert_args(info, args.preset)
            return await self.svc.ffmpeg.execute([src], a, self.svc.out(src, self._out_dir(args), ext),
                                                 duration=info.duration, progress=prog)  # fmt: skip

        return await self._batch(args, ctx, one)


class TrimArgs(StrictModel):
    path: str
    start: TimeValue = Field(default=0, description="Start: seconds, mm:ss or hh:mm:ss")
    end: TimeValue | None = Field(default=None, description="End (same format); empty = to the end")
    accurate: bool = Field(default=True, description="Exact cut (re-encodes). false = fast copy without "
                           "re-encoding, but the clip may start a few seconds early (at a keyframe).")  # fmt: skip
    output_dir: str | None = OUT_DIR


class MediaTrim(_MediaTool):
    spec = _spec("media.trim", "Cut a clip from audio or video",
                 "Keep the part between a start and an end time (seconds, mm:ss or hh:mm:ss).", TrimArgs)  # fmt: skip

    async def run(self, args: TrimArgs, ctx: ExecutionContext) -> MediaOut:
        start, end = _time(args.start) or 0.0, _time(args.end)

        async def one(src: Path, prog):
            info = await self.svc.probe(src)
            pre, a = av.trim_args(info, start, end, args.accurate)
            dest = self.svc.out(src, self._out_dir(args), av.trim_ext(info, args.accurate))
            length = (end if end is not None else info.duration) - start
            return await self.svc.ffmpeg.execute(
                [src], a, dest, duration=length, progress=prog, pre_input=[pre]
            )

        return await self._batch(args, ctx, one)


class ExtractArgs(StrictModel):
    paths: list[str] = Field(min_length=1, max_length=MAX_BATCH)
    format: Literal["original", "mp3_192k", "mp3_128k", "m4a_aac_160k", "opus_96k", "flac", "wav", "wav_16k_mono"] = Field(
        default="mp3_192k", description="'original' copies the sound without re-encoding when possible")  # fmt: skip
    output_dir: str | None = OUT_DIR


class MediaExtractAudio(_MediaTool):
    spec = _spec("media.extract_audio", "Extract the sound from videos",
                 "Save the audio track of videos as MP3, M4A, Opus, FLAC or WAV, or copy it unchanged ('original').",
                 ExtractArgs, batch=True, path_args=(("paths[]", "read"), ("output_dir", "write")))  # fmt: skip

    def planned(self, args, src):
        return ".m4a" if args.format == "original" else av.PRESETS[args.format].ext

    async def run(self, args: ExtractArgs, ctx: ExecutionContext) -> MediaOut:
        async def one(src: Path, prog):
            info = await self.svc.probe(src)
            a, ext = av.extract_audio_args(info, args.format)
            return await self.svc.ffmpeg.execute([src], a, self.svc.out(src, self._out_dir(args), ext),
                                                 duration=info.duration, progress=prog)  # fmt: skip

        return await self._batch(args, ctx, one)


class ThumbArgs(StrictModel):
    path: str
    at: TimeValue | None = Field(
        default=None, description="Moment to capture (default: 10% in, at most 10 s)"
    )
    width: int = Field(default=640, ge=64, le=3840)
    format: Literal["jpg", "png"] = "jpg"
    output_dir: str | None = OUT_DIR


class MediaThumbnail(_MediaTool):
    spec = _spec("media.thumbnail", "Save a frame from a video",
                 "Save one frame of a video as a JPEG/PNG picture (a thumbnail), at a chosen time.", ThumbArgs, timeout=120)  # fmt: skip
    out_tag = "-thumb"

    def planned(self, args, src):
        return f".{args.format}"

    async def run(self, args: ThumbArgs, ctx: ExecutionContext) -> MediaOut:
        at = _time(args.at)

        async def one(src: Path, prog):
            info = await self.svc.probe(src)
            pre, a = av.thumbnail_args(info, at, args.width)
            dest = self.svc.out(src, self._out_dir(args), f".{args.format}", self.out_tag)
            return await self.svc.ffmpeg.execute([src], a, dest, pre_input=[pre], timeout=120)

        return await self._batch(args, ctx, one)


class ConcatArgs(StrictModel):
    paths: list[str] = Field(min_length=2, max_length=50, description="Files to join, in order")
    output_dir: str | None = OUT_DIR


class MediaConcat(_MediaTool):
    spec = _spec("media.concat", "Join audio or video files",
                 "Join files end to end, in the given order, into one MP4 (videos) or M4A (audio). Different "
                 "sizes are fitted to the first video's size.",
                 ConcatArgs, path_args=(("paths[]", "read"), ("output_dir", "write")))  # fmt: skip
    out_tag = "-joined"

    async def preview(self, args, ctx):
        p = await super().preview(args, ctx)
        first = Path(args.paths[0])
        ext = ".mp4" if first.suffix.lower() in av.VIDEO_EXT else ".m4a"
        p.items = [PreviewItem(action="create", source=", ".join(Path(x).name for x in args.paths[:10]),
                               target=str(self.svc.out(first, self._out_dir(args), ext, self.out_tag)))]  # fmt: skip
        return p

    async def run(self, args: ConcatArgs, ctx: ExecutionContext) -> MediaOut:
        loop = asyncio.get_running_loop()
        t0 = loop.time()
        srcs = self._sources(args)
        infos = [await self.svc.probe(s) for s in srcs]
        a, ext = av.concat_args(infos)
        dest = self.svc.out(srcs[0], self._out_dir(args), ext, self.out_tag)
        out = await self.svc.ffmpeg.execute(
            srcs, a, dest, duration=sum(i.duration for i in infos), progress=ctx.progress
        )
        return MediaOut(
            outputs=[str(out)],
            meta=[await self.svc.describe(out)],
            seconds=round(loop.time() - t0, 1),
        )


class CompressArgs(StrictModel):
    paths: list[str] = Field(min_length=1, max_length=MAX_BATCH)
    level: Literal["high", "medium", "small"] = Field(
        default="medium", description="Quality vs size"
    )
    target_mb: float | None = Field(
        default=None,
        gt=0.1,
        le=10000,
        description="Aim for about this size in MB (overrides level)",
    )
    output_dir: str | None = OUT_DIR


class MediaCompress(_MediaTool):
    spec = _spec("media.compress", "Make audio or video files smaller",
                 "Re-encode to a smaller file: level high/medium/small, or aim for a target size in MB "
                 "(e.g. to fit an email or chat limit). Sizes are approximate.",
                 CompressArgs, batch=True, path_args=(("paths[]", "read"), ("output_dir", "write")))  # fmt: skip

    def planned(self, args, src):
        return ".mp4" if src.suffix.lower() in av.VIDEO_EXT else ".m4a"

    async def run(self, args: CompressArgs, ctx: ExecutionContext) -> MediaOut:
        async def one(src: Path, prog):
            info = await self.svc.probe(src)
            a, ext = av.compress_args(info, args.level, args.target_mb)
            return await self.svc.ffmpeg.execute([src], a, self.svc.out(src, self._out_dir(args), ext),
                                                 duration=info.duration, progress=prog)  # fmt: skip

        return await self._batch(args, ctx, one)


class NormalizeArgs(StrictModel):
    paths: list[str] = Field(min_length=1, max_length=MAX_BATCH)
    target_lufs: float = Field(
        default=-16.0, ge=-30, le=-5, description="-16 for podcasts/online, -23 for broadcast"
    )
    output_dir: str | None = OUT_DIR


class AudioNormalize(_MediaTool):
    spec = _spec("audio.normalize", "Even out loudness",
                 "Make the sound of audio or video files a standard loudness (EBU R128). Video is copied unchanged.",
                 NormalizeArgs, batch=True, path_args=(("paths[]", "read"), ("output_dir", "write")))  # fmt: skip

    async def run(self, args: NormalizeArgs, ctx: ExecutionContext) -> MediaOut:
        async def one(src: Path, prog):
            info = await self.svc.probe(src)
            a, ext = av.normalize_args(info, args.target_lufs)
            return await self.svc.ffmpeg.execute([src], a, self.svc.out(src, self._out_dir(args), ext),
                                                 duration=info.duration, progress=prog)  # fmt: skip

        return await self._batch(args, ctx, one)


# -- speech ---------------------------------------------------------------------------------------
class _SpeechTool(_MediaTool):
    def estimate(self, args, total_s):
        return round(
            self.svc.transcriber.estimate_s(
                total_s, {"auto": None}.get(args.language, args.language)
            )
            + 5,
            0,
        )

    async def preview(self, args, ctx):
        p = await super().preview(args, ctx)
        if p.estimated_duration_s and p.estimated_duration_s > 30 * 60:
            p.summary += f". Long recording: transcribing takes about {_dur(p.estimated_duration_s)} on this computer"
        return p


class TranscribeArgs(StrictModel):
    path: str
    language: Literal["auto", "en", "ta"] = LANG
    output_dir: str | None = OUT_DIR


def _transcript_file(t, src: Path) -> str:
    head = (f"Transcript of {src.name} ({_dur(t.audio_s)}, language: {t.language or 'unknown'}, model: {t.model}).\n"
            "Made by local speech recognition; it may contain mistakes.\n\n")  # fmt: skip
    return head + "\n".join(subtitles.transcript_lines(t.segments)) + "\n"


class MediaTranscribe(_SpeechTool):
    spec = _spec("media.transcribe", "Transcribe a recording",
                 "Write what is said in an audio or video file to a text file with [mm:ss] timestamps "
                 "(local Whisper; English or Tamil). Resumes where it stopped if interrupted.",
                 TranscribeArgs, TranscribeOut, trust=TrustLevel.UNTRUSTED)  # fmt: skip
    out_tag = "-transcript"

    def planned(self, args, src):
        return ".txt"

    async def run(self, args: TranscribeArgs, ctx: ExecutionContext) -> TranscribeOut:
        src = Path(args.path)
        await self.svc.probe(src)
        t = await self.svc.transcribe(src, args.language, ctx.progress)
        dest = self.svc.out(src, self._out_dir(args), ".txt", self.out_tag)
        dest.parent.mkdir(parents=True, exist_ok=True)
        await asyncio.to_thread(dest.write_text, _transcript_file(t, src), encoding="utf-8")
        lines = subtitles.transcript_lines(t.segments)
        return TranscribeOut(outputs=[str(dest)], meta=[f"{len(t.segments)} segments, {_dur(t.audio_s)}"],
                             text="\n".join(lines)[:4000], language=t.language, audio_s=round(t.audio_s, 1),
                             seconds=t.elapsed_s, speed_x_realtime=t.speed, segments=len(t.segments))  # fmt: skip


class SubtitleArgs(StrictModel):
    path: str
    language: Literal["auto", "en", "ta"] = LANG
    format: Literal["srt", "vtt"] = "srt"
    burn_in: bool = Field(
        default=False, description="Also make a copy of the video with the subtitles drawn in"
    )
    font_size: int = Field(default=22, ge=12, le=48)
    output_dir: str | None = OUT_DIR


class MediaSubtitles(_SpeechTool):
    spec = _spec("media.subtitles", "Make subtitles",
                 "Create SRT or WebVTT subtitles from the speech in a video or audio file (at most 2 lines of 42 "
                 "characters per caption); optionally burn them into a copy of the video.",
                 SubtitleArgs, trust=TrustLevel.UNTRUSTED)  # fmt: skip
    out_tag = ""

    def planned(self, args, src):
        return f".{args.format}"

    async def run(self, args: SubtitleArgs, ctx: ExecutionContext) -> MediaOut:
        loop = asyncio.get_running_loop()
        t0 = loop.time()
        src = Path(args.path)
        info = await self.svc.probe(src)
        if args.burn_in and info.video is None:
            raise JarvisError.of(
                ErrorCode.VALIDATION, f"{src.name} has no video to burn subtitles into."
            )
        share = 0.7 if args.burn_in else 1.0
        t = await self.svc.transcribe(
            src, args.language, lambda f, m: ctx.progress((f or 0) * share, m)
        )
        cues = subtitles.build_cues(t.segments)
        if not cues:
            raise JarvisError.of(
                ErrorCode.EXTERNAL, "No speech was recognised, so there are no subtitles to write."
            )
        text = subtitles.to_srt(cues) if args.format == "srt" else subtitles.to_vtt(cues)
        # same name as the video (players load it automatically)
        dest = self.svc.out(src, self._out_dir(args), f".{args.format}", "")
        dest.parent.mkdir(parents=True, exist_ok=True)
        await asyncio.to_thread(dest.write_text, text, encoding="utf-8")
        outputs, meta = [str(dest)], [f"{len(cues)} captions, language {t.language or '?'}"]
        if args.burn_in:
            burned = self.svc.out(src, self._out_dir(args), ".mp4", "-subtitled")
            await self.svc.burn(src, info, cues, t.language, args.font_size, burned,
                                lambda f, m: ctx.progress(0.7 + 0.3 * (f or 0), f"Burning in subtitles {m}"))  # fmt: skip
            outputs.append(str(burned))
            meta.append(await self.svc.describe(burned))
        return MediaOut(outputs=outputs, meta=meta, seconds=round(loop.time() - t0, 1))


class SummarizeArgs(StrictModel):
    path: str
    language: Literal["auto", "en", "ta"] = LANG
    output_dir: str | None = OUT_DIR


class MediaSummarize(_SpeechTool):
    spec = _spec("media.summarize", "Summarise a recording",
                 "Transcribe an audio or video file and write a Markdown summary with key points, timestamps and "
                 "action items (also saves the transcript).",
                 SummarizeArgs, SummaryOut, trust=TrustLevel.UNTRUSTED)  # fmt: skip
    out_tag = "-summary"

    def planned(self, args, src):
        return ".md"

    async def run(self, args: SummarizeArgs, ctx: ExecutionContext) -> SummaryOut:
        loop = asyncio.get_running_loop()
        t0 = loop.time()
        src = Path(args.path)
        await self.svc.probe(src)
        t = await self.svc.transcribe(
            src, args.language, lambda f, m: ctx.progress((f or 0) * 0.7, m)
        )
        out_dir = self._out_dir(args)
        tr = self.svc.out(src, out_dir, ".txt", "-transcript")
        tr.parent.mkdir(parents=True, exist_ok=True)
        await asyncio.to_thread(tr.write_text, _transcript_file(t, src), encoding="utf-8")
        md = await self.svc.summarize(t, lambda f, m: ctx.progress(0.7 + 0.3 * (f or 0), m))
        dest = self.svc.out(src, out_dir, ".md", self.out_tag)
        doc = (f"# Summary of {src.name}\n\n_{_dur(t.audio_s)}; made from a local automatic transcript "
               f"({tr.name}), which may contain mistakes._\n\n{md}\n")  # fmt: skip
        await asyncio.to_thread(dest.write_text, doc, encoding="utf-8")
        return SummaryOut(outputs=[str(dest), str(tr)], meta=[f"summary of {_dur(t.audio_s)}", f"{len(t.segments)} transcript segments"],
                          summary=md[:3000], audio_s=round(t.audio_s, 1), seconds=round(loop.time() - t0, 1))  # fmt: skip


class TtsArgs(StrictModel):
    text: str = Field(min_length=1, max_length=20000)
    output_dir: str = Field(description="Folder to save the audio in")
    name: str = Field(
        default="speech", min_length=1, max_length=60, description="File name without extension"
    )
    format: Literal["mp3", "wav"] = "mp3"

    @field_validator("name")
    @classmethod
    def _safe(cls, v: str) -> str:
        clean = "".join(c if c.isalnum() or c in " -_" else "-" for c in v).strip(" .-")
        if not clean:
            raise ValueError("name must contain letters or digits")
        return clean


class TtsToFile(_MediaTool):
    spec = _spec("tts.to_file", "Save speech to an audio file",
                 "Read text aloud into an MP3 or WAV file (Piper English voice; Windows Tamil voice for Tamil text).",
                 TtsArgs, path_args=(("output_dir", "write"),), timeout=1800)  # fmt: skip

    def _sources(self, args):
        return []

    def _dest(self, args: TtsArgs) -> Path:
        return self.svc.out(
            Path(args.output_dir) / f"{args.name}.{args.format}", None, f".{args.format}", ""
        )

    async def precheck(self, args: TtsArgs, ctx) -> None:
        if args.format == "mp3" and not self.svc.ffmpeg.available:
            raise JarvisError.of(ErrorCode.UNAVAILABLE, "MP3 needs FFmpeg, which is not installed.",
                                 hint="Choose WAV, or " + INSTALL_HINT)  # fmt: skip

    async def preview(self, args: TtsArgs, ctx) -> ActionPreview:
        words = len(args.text.split())
        return ActionPreview(summary=f"Speak {words} words into {args.format.upper()}",
                             items=[PreviewItem(action="create", target=str(self._dest(args)))],
                             estimated_duration_s=round(words / 40 + 3, 0))  # fmt: skip

    async def run(self, args: TtsArgs, ctx: ExecutionContext) -> MediaOut:
        loop = asyncio.get_running_loop()
        t0 = loop.time()
        dest, secs, notes = await self.svc.speech_to_file(
            args.text, self._dest(args), args.format, ctx.progress
        )
        return MediaOut(outputs=[str(dest)], meta=[f"{dest.name}: {secs:.1f} s of speech"], notes=notes,
                        seconds=round(loop.time() - t0, 1))  # fmt: skip


def media_tools(svc: MediaService, guard=None) -> list[Tool]:
    return [cls(svc, guard) for cls in (
        MediaProbe, MediaConvert, MediaTrim, MediaExtractAudio, MediaThumbnail, MediaConcat, MediaCompress,
        AudioNormalize, MediaTranscribe, MediaSubtitles, MediaSummarize, TtsToFile,
    )]  # fmt: skip

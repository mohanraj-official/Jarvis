"""Media service (Phase 13): FFmpeg operations, file transcription, subtitles, summaries and
speech-to-file, for the ``media.*`` / ``audio.*`` / ``tts.*`` tools."""

from __future__ import annotations

import asyncio
import logging
import shutil
import tempfile
from collections.abc import Callable
from pathlib import Path

from jarvis.contracts.errors import ErrorCode, JarvisError
from jarvis.contracts.llm import ChatMessage
from jarvis.core.capabilities import CapabilityRegistry, CapabilityStatus
from jarvis.integrations.ffmpeg import INSTALL_HINT, FFmpeg, MediaInfo
from jarvis.media import av, subtitles
from jarvis.media.image import output_path
from jarvis.media.summarize import summarize
from jarvis.media.transcribe import FileTranscript, MediaTranscriber, write_wav

log = logging.getLogger(__name__)
LANGS = {"auto": None, "en": "en", "ta": "ta"}
FONT_FOR = {"ta": "Nirmala UI"}  # Windows font with Tamil glyphs; Segoe UI otherwise

Progress = Callable[[float | None, str], None]


class MediaService:
    def __init__(self, ffmpeg: FFmpeg, voice, models, caps: CapabilityRegistry, work_dir: Path,
                 stt_factory: Callable[[], object]) -> None:  # fmt: skip
        self.ffmpeg = ffmpeg
        self.voice = voice
        self.models = models
        self.caps = caps
        self.work_dir = work_dir
        self.transcriber = MediaTranscriber(
            ffmpeg, stt_factory, self.model_for, work_dir / "transcribe"
        )

    async def start(self) -> None:
        version = await self.ffmpeg.version() if self.ffmpeg.available else None
        if version:
            self.caps.set("media", CapabilityStatus.AVAILABLE,
                          f"FFmpeg {version}: convert, trim, extract audio, thumbnails, join, compress, "
                          "normalise loudness, transcribe, subtitles, summaries, text to speech files.")  # fmt: skip
        else:
            self.caps.set(
                "media", CapabilityStatus.NOT_INSTALLED, "FFmpeg is not installed. " + INSTALL_HINT
            )

    # -- helpers ------------------------------------------------------------------------------
    def model_for(self, language: str | None) -> Path:
        """Whisper model folder: English model for "en", the multilingual one otherwise (falls
        back to English for "auto" if only that is downloaded)."""
        if self.voice is None:
            raise JarvisError.of(ErrorCode.UNAVAILABLE, "Speech recognition is not set up.")
        try:
            return self.voice.model_dir(language or "auto")
        except JarvisError:
            if language is None:
                return self.voice.model_dir("en")
            raise

    async def probe(self, path: Path) -> MediaInfo:
        info = await self.ffmpeg.probe(path)
        if info.duration > av.MAX_DURATION_S:
            raise JarvisError.of(ErrorCode.RESOURCE_LIMIT, f"{path.name} is longer than 12 hours.")
        return info

    @staticmethod
    def out(src: Path, out_dir: Path | None, ext: str, tag: str = "-jarvis") -> Path:
        return output_path(src, out_dir, ext, tag=tag)

    async def describe(self, path: Path) -> str:
        try:
            return (await self.ffmpeg.probe(path)).text()
        except JarvisError:
            return path.name

    # -- transcripts ----------------------------------------------------------------------------
    async def transcribe(self, path: Path, language: str, progress: Progress) -> FileTranscript:
        return await self.transcriber.transcribe(path, LANGS[language], progress)

    async def ask(self, system: str, user: str, max_tokens: int) -> str:
        if self.models is None:
            raise JarvisError.of(ErrorCode.UNAVAILABLE, "No language model is set up.")
        resp = await self.models.chat("balanced", [ChatMessage(role="system", content=system),
                                                   ChatMessage(role="user", content=user)],
                                      options={"num_predict": max_tokens, "temperature": 0.2})  # fmt: skip
        return resp.message.content

    async def summarize(self, t: FileTranscript, progress: Progress) -> str:
        lines = subtitles.transcript_lines(t.segments)
        return await summarize(lines, self.ask, progress, Path(t.path).name)

    async def burn(self, src: Path, info: MediaInfo, cues: list[subtitles.Cue], language: str | None,
                   font_size: int, dest: Path, progress: Progress) -> Path:  # fmt: skip
        """Burn subtitles: the SRT is copied into a private temp folder under a fixed name and
        FFmpeg runs there, so no user path is ever written into the filter text."""
        tmp = Path(await asyncio.to_thread(tempfile.mkdtemp, prefix="burn-", dir=self._tmp()))
        try:
            (tmp / "subs.srt").write_text(subtitles.to_srt(cues), encoding="utf-8")
            args, _ext = av.burn_args(
                info, "subs.srt", FONT_FOR.get(language or "", "Segoe UI"), font_size
            )
            return await self.ffmpeg.execute(
                [src], args, dest, duration=info.duration, progress=progress, cwd=tmp
            )
        finally:
            await asyncio.to_thread(shutil.rmtree, tmp, True)

    def _tmp(self) -> Path:
        d = self.work_dir / "tmp"
        d.mkdir(parents=True, exist_ok=True)
        return d

    # -- speech to file ---------------------------------------------------------------------------
    async def speech_to_file(
        self, text: str, dest: Path, fmt: str, progress: Progress
    ) -> tuple[Path, float, list[str]]:
        if self.voice is None:
            raise JarvisError.of(ErrorCode.UNAVAILABLE, "Speech output is not set up.")
        progress(None, "Synthesising speech")
        rate, pcm, notes = await self.voice.synthesize(text)
        seconds = len(pcm) / 2 / rate
        if fmt == "wav":
            dest.parent.mkdir(parents=True, exist_ok=True)
            await asyncio.to_thread(write_wav, dest, rate, pcm)
            return dest, seconds, notes
        wav = self._tmp() / f"tts-{dest.stem}.wav"
        try:
            await asyncio.to_thread(write_wav, wav, rate, pcm)
            progress(0.8, "Encoding MP3")
            await self.ffmpeg.execute(
                [wav], ["-c:a", "libmp3lame", "-b:a", "128k"], dest, duration=seconds
            )
        finally:
            wav.unlink(missing_ok=True)
        return dest, seconds, notes

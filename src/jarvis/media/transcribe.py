"""Transcribe audio/video files (FR-MED-005) with the local Whisper worker from Phase 9.

1. FFmpeg extracts 16 kHz mono 16-bit audio to a temporary WAV.
2. The audio is cut into windows of at most 30 s, each cut placed at the quietest moment between
   20 and 30 s so words are not split.
3. Each window goes to the speech worker (Whisper's own VAD skips silence; segment timestamps on);
   times are shifted to the file's timeline.
4. After every window a checkpoint is written, so a cancelled or crashed job resumes where it
   stopped (same file, same model, same language).

A separate worker process is used, so live voice keeps working while a file is transcribed.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import time
import wave
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from jarvis.contracts.errors import ErrorCode, JarvisError
from jarvis.integrations.ffmpeg import FFmpeg
from jarvis.media import av

log = logging.getLogger(__name__)
RATE = 16000
WINDOW_S = 30.0
MIN_WINDOW_S = 20.0
SILENCE_RMS = 60.0  # int16 RMS below this is treated as silence (about -55 dBFS)
DEFAULT_RTF = {"en": 0.12, "multi": 0.45}  # seconds of work per second of audio until measured


@dataclass
class FileTranscript:
    path: str
    language: str | None
    segments: list[dict] = field(default_factory=list)
    audio_s: float = 0.0
    elapsed_s: float = 0.0
    model: str = ""
    resumed_from_s: float = 0.0

    @property
    def text(self) -> str:
        return " ".join(s["text"] for s in self.segments).strip()

    @property
    def speed(self) -> float | None:
        """× real time (audio seconds per wall second)."""
        work = self.audio_s - self.resumed_from_s
        return round(work / self.elapsed_s, 2) if self.elapsed_s > 0 and work > 0 else None


def windows(pcm: np.ndarray, rate: int = RATE, window_s: float = WINDOW_S,
            min_s: float = MIN_WINDOW_S) -> list[tuple[int, int]]:  # fmt: skip
    """(start, end) sample ranges of at most ``window_s``; cuts at the quietest 50 ms frame
    between ``min_s`` and ``window_s``."""
    n = len(pcm)
    out: list[tuple[int, int]] = []
    start = 0
    win, lo, frame = int(window_s * rate), int(min_s * rate), int(0.05 * rate)
    while start < n:
        if n - start <= win:
            out.append((start, n))
            break
        seg = pcm[start + lo : start + win].astype(np.float32)
        usable = len(seg) // frame * frame
        energy = np.sqrt(np.mean(seg[:usable].reshape(-1, frame) ** 2, axis=1))
        cut = start + lo + int(np.argmin(energy)) * frame + frame // 2
        out.append((start, cut))
        start = cut
    return out


def rms(pcm: np.ndarray) -> float:
    return float(np.sqrt(np.mean(pcm.astype(np.float32) ** 2))) if len(pcm) else 0.0


def job_key(path: Path, model: str, language: str | None) -> str:
    st = path.stat()
    raw = f"{path.resolve()}|{st.st_size}|{st.st_mtime_ns}|{model}|{language or 'auto'}"
    return hashlib.sha1(raw.encode("utf-8"), usedforsecurity=False).hexdigest()[:20]


def read_wav(path: Path) -> np.ndarray:
    with wave.open(str(path)) as w:
        if w.getframerate() != RATE or w.getnchannels() != 1 or w.getsampwidth() != 2:
            raise JarvisError.of(ErrorCode.EXTERNAL, "Unexpected audio format from FFmpeg.")
        return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)


def write_wav(path: Path, rate: int, pcm: bytes) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)


class Checkpoints:
    def __init__(self, folder: Path) -> None:
        self.folder = folder

    def _file(self, key: str) -> Path:
        return self.folder / f"{key}.json"

    def load(self, key: str) -> dict | None:
        try:
            data = json.loads(self._file(key).read_text(encoding="utf-8"))
            return data if isinstance(data, dict) and "next_window" in data else None
        except (OSError, ValueError):
            return None

    def save(self, key: str, data: dict) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        tmp = self._file(key).with_suffix(".tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        tmp.replace(self._file(key))

    def clear(self, key: str) -> None:
        self._file(key).unlink(missing_ok=True)


class SpeedStats:
    """Measured × real-time speeds, per model kind, for duration estimates."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def _read(self) -> dict:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def rtf(self, kind: str) -> float:
        """Seconds of work per second of audio."""
        v = self._read().get(kind)
        return float(v) if isinstance(v, int | float) and v > 0 else DEFAULT_RTF.get(kind, 0.5)

    def record(self, kind: str, audio_s: float, elapsed_s: float) -> None:
        if audio_s < 20 or elapsed_s <= 0:
            return
        data = self._read()
        new = elapsed_s / audio_s
        old = data.get(kind)
        data[kind] = round(new if not isinstance(old, int | float) else 0.5 * old + 0.5 * new, 4)
        with contextlib.suppress(OSError):
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(data), encoding="utf-8")

    def estimate(self, kind: str, audio_s: float) -> float:
        return audio_s * self.rtf(kind)


Progress = Callable[[float | None, str], None]


class MediaTranscriber:
    """``stt_factory()`` makes an STT client (``transcribe``/``stop``); ``model_for(lang)``
    returns the model folder for "en", "ta" or None (auto)."""

    def __init__(self, ffmpeg: FFmpeg, stt_factory: Callable[[], object],
                 model_for: Callable[[str | None], Path], work_dir: Path) -> None:  # fmt: skip
        self.ffmpeg = ffmpeg
        self.stt_factory = stt_factory
        self.model_for = model_for
        self.work_dir = work_dir
        self.checkpoints = Checkpoints(work_dir / "checkpoints")
        self.stats = SpeedStats(work_dir / "speed.json")
        self._lock = asyncio.Lock()

    @staticmethod
    def kind(model_dir: Path) -> str:
        return "en" if model_dir.name.endswith(".en") or "-en" in model_dir.name else "multi"

    def estimate_s(self, duration: float, language: str | None) -> float:
        try:
            kind = self.kind(self.model_for(language))
        except JarvisError:
            kind = "en" if language == "en" else "multi"
        return self.stats.estimate(kind, duration)

    async def transcribe(
        self, path: Path, language: str | None, progress: Progress | None = None
    ) -> FileTranscript:
        async with self._lock:  # one file at a time: Whisper uses every core
            return await self._transcribe(path, language, progress or (lambda f, m: None))

    async def _transcribe(
        self, path: Path, language: str | None, progress: Progress
    ) -> FileTranscript:
        model_dir = self.model_for(language)
        info = await self.ffmpeg.probe(path)
        if info.audio is None:
            raise JarvisError.of(
                ErrorCode.VALIDATION, f"{path.name} has no audio track to transcribe."
            )
        key = job_key(path, model_dir.name, language)
        wav = self.work_dir / f"{key}.wav"
        self.work_dir.mkdir(parents=True, exist_ok=True)
        wav.unlink(missing_ok=True)
        progress(0.0, "Extracting audio")
        stt = self.stt_factory()
        try:
            await self.ffmpeg.execute([path], av.wav16k_args(), wav, duration=info.duration,
                                      progress=lambda f, m: progress((f or 0) * 0.05, f"Extracting audio {m}"))  # fmt: skip
            pcm = await asyncio.to_thread(read_wav, wav)
            wins = windows(pcm)
            audio_s = len(pcm) / RATE
            cp = self.checkpoints.load(key) or {}
            first = int(cp.get("next_window", 0)) if cp.get("windows") == len(wins) else 0
            segments: list[dict] = list(cp.get("segments", [])) if first else []
            lang_used = cp.get("language") if first else language
            resumed = wins[first][0] / RATE if 0 < first < len(wins) else 0.0
            out = FileTranscript(
                str(path),
                lang_used,
                segments,
                audio_s,
                model=model_dir.name,
                resumed_from_s=resumed,
            )
            t0 = time.monotonic()
            for i in range(first, len(wins)):
                a, b = wins[i]
                done_s = a / RATE
                frac = 0.05 + 0.95 * (done_s / audio_s if audio_s else 0)
                progress(
                    frac,
                    f"{_mmss(done_s)} of {_mmss(audio_s)}"
                    + self._eta(t0, done_s - resumed, audio_s - done_s),
                )
                chunk = pcm[a:b]
                if rms(chunk) >= SILENCE_RMS:
                    t = await stt.transcribe(chunk.tobytes(), model_dir, lang_used,  # type: ignore[attr-defined]
                                             timestamps=True, vad=True)  # fmt: skip
                    if lang_used is None and t.language and t.language_probability >= 0.7:
                        lang_used = t.language  # keep one language for the whole file
                    out.language = lang_used or t.language
                    off = a / RATE
                    for s in t.segments:
                        text = str(s.get("text", "")).strip()
                        if text:
                            segments.append({"start": round(off + float(s["start"]), 2),
                                             "end": round(min(off + float(s["end"]), b / RATE), 2), "text": text})  # fmt: skip
                self.checkpoints.save(key, {"windows": len(wins), "next_window": i + 1,
                                            "segments": segments, "language": lang_used})  # fmt: skip
            out.elapsed_s = round(time.monotonic() - t0, 2)
            out.segments = segments
            self.stats.record(self.kind(model_dir), audio_s - resumed, out.elapsed_s)
            self.checkpoints.clear(key)
            progress(1.0, f"Transcribed {_mmss(audio_s)}")
            return out
        finally:
            with contextlib.suppress(Exception):
                await asyncio.shield(stt.stop())  # type: ignore[attr-defined]
            wav.unlink(missing_ok=True)

    @staticmethod
    def _eta(t0: float, done_s: float, left_s: float) -> str:
        spent = time.monotonic() - t0
        if done_s < 15 or spent < 3:
            return ""
        return f" · about {_mmss(left_s * spent / done_s)} left"


def _mmss(s: float) -> str:
    s = int(s)
    return (
        f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"
    )

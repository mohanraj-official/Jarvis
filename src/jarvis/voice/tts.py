"""Speech output (FR-VOI-004).

- ``PiperTTS``: one ``python -m piper --output-raw`` process per reply (piper-tts, GPL-3.0, run
  only as a separate process). Sentences go in on stdin, raw 16-bit audio streams out and is
  played as it arrives. :meth:`stop` kills the process.
- ``WindowsTTS``: Windows' own speech engine through WinRT (all installed voices, including the
  newer "OneCore" ones such as the Tamil voice *Microsoft Valluvar*). Used for Tamil text, and
  for everything when Piper is not installed.

Both deliver ``(sample_rate, pcm bytes)`` chunks to a callback; the voice service plays them.
"""

from __future__ import annotations

import asyncio
import io
import logging
import wave
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from jarvis.contracts.errors import ErrorCode, JarvisError
from jarvis.core.launch import helper_argv
from jarvis.core.procs import ProcessSupervisor

log = logging.getLogger(__name__)

AudioSink = Callable[[int, bytes], None]  # (sample rate, int16 mono pcm)


@dataclass(frozen=True)
class VoiceInfo:
    engine: str  # "piper" | "windows"
    id: str
    name: str
    language: str


class TTSEngine(Protocol):
    async def speak(self, sentences: list[str], sink: AudioSink) -> None: ...
    async def stop(self) -> None: ...


class PiperTTS:
    def __init__(self, procs: ProcessSupervisor, model: Path, *, python: str | None = None,
                 length_scale: float = 1.0, volume: float = 1.0) -> None:  # fmt: skip
        self.procs = procs
        self.model = model
        self.python = python  # None: this installation's own Piper (core.launch)
        self.length_scale = length_scale
        self.volume = volume
        self._proc: asyncio.subprocess.Process | None = None

    @property
    def rate(self) -> int:
        import json

        cfg = Path(str(self.model) + ".json")
        try:
            return int(json.loads(cfg.read_text(encoding="utf-8"))["audio"]["sample_rate"])
        except (OSError, KeyError, ValueError):
            return 22050

    async def speak(self, sentences: list[str], sink: AudioSink) -> None:
        if not self.model.is_file():
            raise JarvisError.of(ErrorCode.UNAVAILABLE, "The Piper voice is not installed.")
        rate = self.rate
        proc = await self.procs.start_pipe(
            helper_argv("piper", "-m", str(self.model), "--output-raw",
                        "--sentence-silence", "0.25", "--length-scale", f"{self.length_scale:.2f}",
                        "--volume", f"{self.volume:.2f}", python=self.python),
            env_overrides={"PYTHONIOENCODING": "utf-8"},
            priority="normal",
        )  # fmt: skip
        self._proc = proc
        assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None
        err = asyncio.create_task(proc.stderr.read())
        try:
            text = "\n".join(s.replace("\n", " ") for s in sentences) + "\n"
            proc.stdin.write(text.encode("utf-8"))
            await proc.stdin.drain()
            proc.stdin.close()
            leftover = b""
            while True:
                chunk = await proc.stdout.read(8192)
                if not chunk:
                    break
                chunk = leftover + chunk
                cut = len(chunk) - (len(chunk) % 2)
                leftover = chunk[cut:]
                if cut:
                    sink(rate, chunk[:cut])
            code = await proc.wait()
            if code not in (0, None) and self._proc is proc:
                tail = (await err).decode("utf-8", "replace")[-300:]
                raise JarvisError.of(ErrorCode.EXTERNAL, f"Piper failed ({code}): {tail.strip()}")
        finally:
            err.cancel()
            if self._proc is proc:
                self._proc = None
            await self.procs.stop_pipe(proc)

    async def stop(self) -> None:
        proc, self._proc = self._proc, None
        if proc is not None:
            await self.procs.stop_pipe(proc)


def windows_voices() -> list[VoiceInfo]:
    try:
        from winrt.windows.media.speechsynthesis import SpeechSynthesizer
    except ImportError:
        return []
    try:
        return [VoiceInfo("windows", v.id, v.display_name, v.language)
                for v in SpeechSynthesizer.all_voices]  # fmt: skip
    except Exception:
        log.exception("cannot list Windows voices")
        return []


def wav_to_pcm(data: bytes) -> tuple[int, bytes]:
    with wave.open(io.BytesIO(data)) as w:
        if w.getsampwidth() != 2:
            raise JarvisError.of(ErrorCode.EXTERNAL, "Unexpected audio format from Windows speech.")
        frames = w.readframes(w.getnframes())
        if w.getnchannels() == 2:
            import numpy as np

            frames = (
                np.frombuffer(frames, np.int16)
                .reshape(-1, 2)
                .mean(axis=1)
                .astype(np.int16)
                .tobytes()
            )
        return w.getframerate(), frames


class WindowsTTS:
    def __init__(
        self, voice_id: str | None = None, *, rate: float = 1.0, volume: float = 1.0
    ) -> None:
        self.voice_id = voice_id
        self.rate = rate
        self.volume = volume
        self._stopped = False

    async def _synth(self, text: str) -> bytes:
        from winrt.windows.media.speechsynthesis import SpeechSynthesizer
        from winrt.windows.storage.streams import DataReader

        s = SpeechSynthesizer()
        if self.voice_id:
            for v in SpeechSynthesizer.all_voices:
                if v.id == self.voice_id:
                    s.voice = v
                    break
        s.options.speaking_rate = max(0.5, min(3.0, self.rate))
        s.options.audio_volume = max(0.0, min(1.0, self.volume))
        stream = await s.synthesize_text_to_stream_async(text)
        reader = DataReader(stream.get_input_stream_at(0))
        n = stream.size
        await reader.load_async(n)
        buf = bytearray(n)
        reader.read_bytes(buf)
        return bytes(buf)

    async def speak(self, sentences: list[str], sink: AudioSink) -> None:
        self._stopped = False
        for s in sentences:
            if self._stopped:
                return
            rate, pcm = wav_to_pcm(await self._synth(s))
            if not self._stopped:
                sink(rate, pcm)

    async def stop(self) -> None:
        self._stopped = True


def pick_windows_voice(
    voices: list[VoiceInfo], language: str, preferred: str | None
) -> VoiceInfo | None:
    """The preferred voice if it speaks ``language`` (e.g. "ta", "en"), else the first one that
    does."""
    lang = language.lower()
    matching = [v for v in voices if v.language.lower().startswith(lang)]
    for v in matching:
        if preferred and (v.id == preferred or v.name == preferred):
            return v
    return matching[0] if matching else None

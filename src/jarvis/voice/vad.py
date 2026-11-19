"""Voice activity detection (FR-VOI-005).

``StreamingVAD`` runs the Silero VAD model bundled with faster-whisper (ONNX, MIT) on 512-sample
frames (32 ms at 16 kHz), keeping the model state between frames. ``Endpointer`` is pure logic:
it turns speech probabilities into "speech started" / "utterance ended" decisions.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

import numpy as np

FRAME = 512  # samples per VAD frame at 16 kHz
CONTEXT = 64
FRAME_MS = FRAME * 1000 / 16000  # 32 ms


def silero_path() -> Path:
    from faster_whisper.vad import get_assets_path

    return Path(get_assets_path()) / "silero_vad_v6.onnx"


class StreamingVAD:
    def __init__(self, model_path: Path | None = None) -> None:
        import onnxruntime

        opts = onnxruntime.SessionOptions()
        opts.inter_op_num_threads = 1
        opts.intra_op_num_threads = 1
        opts.log_severity_level = 4
        path = model_path or silero_path()
        if not path.exists():  # older faster-whisper releases bundle another file name
            found = sorted(path.parent.glob("silero*.onnx"))
            path = found[-1] if found else path
        self.session = onnxruntime.InferenceSession(
            str(path), providers=["CPUExecutionProvider"], sess_options=opts
        )
        self.reset()

    def reset(self) -> None:
        self._h = np.zeros((1, 1, 128), dtype=np.float32)
        self._c = np.zeros((1, 1, 128), dtype=np.float32)
        self._context = np.zeros((1, CONTEXT), dtype=np.float32)

    def __call__(self, frame: np.ndarray) -> float:
        """Speech probability for one 512-sample frame (int16 or float32 in -1…1)."""
        if frame.dtype == np.int16:
            frame = frame.astype(np.float32) / 32768.0
        x = np.concatenate([self._context, frame.reshape(1, FRAME)], axis=1).astype(np.float32)
        out, self._h, self._c = self.session.run(None, {"input": x, "h": self._h, "c": self._c})
        self._context = x[:, -CONTEXT:]
        return float(np.asarray(out).reshape(-1)[0])


class Event(StrEnum):
    NONE = "none"
    SPEECH_START = "speech_start"
    END = "end"  # enough silence after speech
    MAX_LENGTH = "max_length"
    NO_SPEECH = "no_speech"  # nothing said within the start timeout


@dataclass
class Endpointer:
    """Feed one probability per frame. Thresholds with hysteresis (start above ``on``, count
    silence below ``off``); short blips under ``min_speech_ms`` don't count as speech."""

    silence_ms: int = 700
    max_ms: int = 30_000
    start_timeout_ms: int = 5_000
    on: float = 0.5
    off: float = 0.35
    min_speech_ms: int = 96
    frame_ms: float = FRAME_MS
    elapsed_ms: float = field(default=0.0, init=False)
    speech_ms: float = field(default=0.0, init=False)
    silence_run_ms: float = field(default=0.0, init=False)
    _run_ms: float = field(default=0.0, init=False)
    started: bool = field(default=False, init=False)
    done: bool = field(default=False, init=False)

    def feed(self, prob: float) -> Event:
        """END, MAX_LENGTH and NO_SPEECH are reported once; after that only NONE."""
        if self.done:
            return Event.NONE
        ev = self._feed(prob)
        if ev in (Event.END, Event.MAX_LENGTH, Event.NO_SPEECH):
            self.done = True
        return ev

    def _feed(self, prob: float) -> Event:
        self.elapsed_ms += self.frame_ms
        if prob >= self.on:
            self._run_ms += self.frame_ms
            self.silence_run_ms = 0.0
            if not self.started and self._run_ms >= self.min_speech_ms:
                self.started = True
                self.speech_ms = self._run_ms
                return Event.SPEECH_START
            if self.started:
                self.speech_ms += self.frame_ms
        elif prob < self.off:
            self._run_ms = 0.0
            if self.started:
                self.silence_run_ms += self.frame_ms
                if self.silence_run_ms >= self.silence_ms:
                    return Event.END
        if self.elapsed_ms >= self.max_ms:
            return Event.MAX_LENGTH
        if not self.started and self.elapsed_ms >= self.start_timeout_ms:
            return Event.NO_SPEECH
        return Event.NONE

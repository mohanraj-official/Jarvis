"""Wake word "Hey Jarvis" (FR-VOI-006): openWakeWord's pretrained ONNX models run directly
with onnxruntime (no scipy / scikit-learn).

Pipeline per 80 ms (1 280 samples at 16 kHz), as in openWakeWord's ``AudioFeatures``:
raw int16 → mel-spectrogram model (last 1 280 + 480 samples, transform ``x/10 + 2``, 8 new
frames) → embedding model on the last 76 frames (96 values) → wake-word model on the last 16
embeddings → score 0…1. Models: ``melspectrogram.onnx`` and ``embedding_model.onnx``
(Apache-2.0), ``hey_jarvis_v0.1.onnx`` (CC BY-NC-SA 4.0: personal, non-commercial use).
"""

from __future__ import annotations

from collections import deque
from pathlib import Path

import numpy as np

CHUNK = 1280


def _session(path: Path):
    import onnxruntime

    opts = onnxruntime.SessionOptions()
    opts.inter_op_num_threads = 1
    opts.intra_op_num_threads = 1
    opts.log_severity_level = 4
    return onnxruntime.InferenceSession(
        str(path), providers=["CPUExecutionProvider"], sess_options=opts
    )


class WakeWord:
    def __init__(self, folder: Path, model_name: str = "hey_jarvis_v0.1.onnx") -> None:
        self.mel_sess = _session(folder / "melspectrogram.onnx")
        self.emb_sess = _session(folder / "embedding_model.onnx")
        self.ww_sess = _session(folder / model_name)
        self._mel_in = self.mel_sess.get_inputs()[0].name
        self._emb_in = self.emb_sess.get_inputs()[0].name
        self._model_in = self.ww_sess.get_inputs()[0].name
        self.n_features = int(self.ww_sess.get_inputs()[0].shape[1] or 16)
        self.reset()

    def reset(self) -> None:
        self._raw = np.zeros(CHUNK * 4, dtype=np.int16)  # history for the mel window
        self._mel = np.ones((76, 32), dtype=np.float32)
        self._features: deque[np.ndarray] = deque(maxlen=self.n_features)
        for _ in range(self.n_features):
            self._features.append(np.zeros(96, dtype=np.float32))
        self._warm = 0
        self._pending = np.zeros(0, dtype=np.int16)

    def process(self, pcm: np.ndarray) -> float:
        """Feed int16 audio of any length; returns the highest score of the chunks completed."""
        self._pending = np.concatenate([self._pending, pcm.astype(np.int16, copy=False)])
        best = 0.0
        while len(self._pending) >= CHUNK:
            chunk, self._pending = self._pending[:CHUNK], self._pending[CHUNK:]
            best = max(best, self._chunk(chunk))
        return best

    def _chunk(self, chunk: np.ndarray) -> float:
        self._raw = np.concatenate([self._raw[CHUNK:], chunk])
        window = self._raw[-(CHUNK + 160 * 3) :].astype(np.float32)[None, :]
        spec = np.squeeze(self.mel_sess.run(None, {self._mel_in: window})[0]) / 10 + 2
        self._mel = np.vstack([self._mel, spec.reshape(-1, 32)])[-97:]
        x = self._mel[-76:].astype(np.float32)[None, :, :, None]
        emb = np.asarray(self.emb_sess.run(None, {self._emb_in: x})[0]).reshape(-1)
        self._features.append(emb.astype(np.float32))
        feats = np.stack(self._features)[None, :, :].astype(np.float32)
        score = float(np.asarray(self.ww_sess.run(None, {self._model_in: feats})[0]).reshape(-1)[0])
        self._warm += 1
        return score if self._warm > 5 else 0.0  # as openWakeWord: ignore the first frames

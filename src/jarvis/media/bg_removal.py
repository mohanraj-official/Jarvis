"""Background removal (FR-IMG-002) with the ISNet general-use ONNX model (Apache-2.0).

Pre/post-processing as for the DIS model: 1024×1024 input, scaled to 0…1, mean
(0.485, 0.456, 0.406) subtracted (std 1); the predicted mask is min-max normalised, resized back
and lightly refined (a small blur on the edge, values near 0/1 snapped) before it becomes the
alpha channel. One onnxruntime session is reused, with at most 4 threads.
"""

from __future__ import annotations

import threading
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

from jarvis.contracts.errors import ErrorCode, JarvisError

SIZE = 1024
MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)


class BackgroundRemover:
    def __init__(self, model: Path, threads: int = 4) -> None:
        self.model = model
        self.threads = threads
        self._session = None
        self._lock = threading.Lock()

    @property
    def available(self) -> bool:
        return self.model.is_file()

    def _get(self):
        if self._session is None:
            if not self.available:
                raise JarvisError.of(ErrorCode.UNAVAILABLE, "The background-removal model is not downloaded.",
                                     hint="Download it on the Settings page (Image tools).")  # fmt: skip
            import onnxruntime

            opts = onnxruntime.SessionOptions()
            opts.intra_op_num_threads = self.threads
            opts.inter_op_num_threads = 1
            opts.log_severity_level = 3
            self._session = onnxruntime.InferenceSession(
                str(self.model), opts, providers=["CPUExecutionProvider"]
            )
        return self._session

    def mask(self, im: Image.Image) -> Image.Image:
        """Foreground probability as an 8-bit mask the size of ``im``."""
        rgb = im.convert("RGB")
        x = np.asarray(rgb.resize((SIZE, SIZE), Image.Resampling.LANCZOS), dtype=np.float32)
        x = x / max(float(x.max()), 1e-6)
        x = (x - MEAN).transpose(2, 0, 1)[None].astype(np.float32)
        with self._lock:  # one inference at a time per session (memory)
            session = self._get()
            out = session.run(None, {session.get_inputs()[0].name: x})[0]
        pred = out[:, 0, :, :][0]
        lo, hi = float(pred.min()), float(pred.max())
        pred = (pred - lo) / (hi - lo) if hi > lo else np.zeros_like(pred)
        m = Image.fromarray((pred * 255).astype(np.uint8), "L").resize(
            im.size, Image.Resampling.LANCZOS
        )
        return refine(m)

    def remove(self, im: Image.Image) -> Image.Image:
        out = im.convert("RGBA")
        out.putalpha(self.mask(im))
        out.info = {k: v for k, v in im.info.items() if k == "icc_profile"}
        return out


def refine(mask: Image.Image) -> Image.Image:
    """Snap near-certain pixels to fully opaque/transparent and soften the edge by one pixel."""
    a = np.asarray(mask, dtype=np.float32) / 255.0
    a = np.where(a > 0.95, 1.0, np.where(a < 0.05, 0.0, a))
    m = Image.fromarray((a * 255).astype(np.uint8), "L")
    return m.filter(ImageFilter.GaussianBlur(0.6))


def iou(a: Image.Image, b: Image.Image, threshold: int = 128) -> float:
    """Intersection-over-union of two masks (tests and the quality check)."""
    x = np.asarray(a.convert("L")) >= threshold
    y = np.asarray(b.convert("L").resize(a.size)) >= threshold
    union = np.logical_or(x, y).sum()
    return float(np.logical_and(x, y).sum() / union) if union else 1.0

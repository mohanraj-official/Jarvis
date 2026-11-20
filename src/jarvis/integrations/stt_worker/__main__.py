"""Speech-to-text worker process (FR-VOI-003): ``python -m jarvis.integrations.stt_worker``.

Runs faster-whisper outside the JARVIS process, so a crash or a 700 MB model never takes the app
down. Protocol: one JSON object per line on stdin, one JSON reply per line on stdout. Logs go to
stderr. Audio arrives as base64 16 kHz mono int16. At most one model is kept loaded; switching
language model unloads the other (RAM).

Requests:
  {"op": "ping"}
  {"op": "load", "model_dir": "...", "threads": 4}
  {"op": "transcribe", "id": "...", "model_dir": "...", "audio": "<b64>", "language": "en"|null,
   "threads": 4}
  {"op": "quit"}
Replies: {"ok": true, ...} or {"ok": false, "error": "..."}
"""

from __future__ import annotations

import base64
import gc
import json
import sys
import time
from typing import Any

_model: Any = None
_model_dir: str | None = None


def _load(model_dir: str, threads: int) -> float:
    global _model, _model_dir
    if _model is not None and _model_dir == model_dir:
        return 0.0
    _model = None
    gc.collect()
    from faster_whisper import WhisperModel

    t0 = time.perf_counter()
    _model = WhisperModel(model_dir, device="cpu", compute_type="int8", cpu_threads=threads,
                          num_workers=1)  # fmt: skip
    _model_dir = model_dir
    return time.perf_counter() - t0


def _transcribe(req: dict[str, Any]) -> dict[str, Any]:
    import numpy as np

    load_s = _load(req["model_dir"], int(req.get("threads", 4)))
    pcm = np.frombuffer(base64.b64decode(req["audio"]), dtype=np.int16)
    audio = pcm.astype(np.float32) / 32768.0
    t0 = time.perf_counter()
    lang = req.get("language") or None
    segments, info = _model.transcribe(
        audio,
        language=lang,
        beam_size=int(req.get("beam_size", 1)),
        # live voice: JARVIS already cut the utterance with its own VAD; files: VAD + timestamps
        vad_filter=bool(req.get("vad", False)),
        condition_on_previous_text=False,
        without_timestamps=not req.get("timestamps", False),
        task="transcribe",
    )
    segs = [{"start": round(s.start, 2), "end": round(s.end, 2), "text": s.text.strip()}
            for s in segments]  # fmt: skip
    return {
        "ok": True,
        "id": req.get("id"),
        "text": " ".join(s["text"] for s in segs).strip(),
        "segments": segs,
        "language": info.language,
        "language_probability": round(float(info.language_probability), 3),
        "audio_s": round(len(pcm) / 16000, 2),
        "elapsed_s": round(time.perf_counter() - t0, 3),
        "load_s": round(load_s, 3),
    }


def main() -> int:
    out = sys.stdout
    for raw in sys.stdin.buffer:
        line = raw.decode("utf-8", errors="replace").strip()
        if not line:
            continue
        try:
            req = json.loads(line)
            op = req.get("op")
            if op == "ping":
                reply = {"ok": True, "pong": True, "loaded": _model_dir}
            elif op == "load":
                reply = {
                    "ok": True,
                    "load_s": round(_load(req["model_dir"], int(req.get("threads", 4))), 3),
                }
            elif op == "transcribe":
                reply = _transcribe(req)
            elif op == "quit":
                out.write(json.dumps({"ok": True, "bye": True}) + "\n")
                out.flush()
                return 0
            else:
                reply = {"ok": False, "error": f"unknown op {op!r}"}
        except Exception as exc:  # report, keep serving
            reply = {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:500]}
        out.write(json.dumps(reply, ensure_ascii=False) + "\n")
        out.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())

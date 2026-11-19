"""Microphone and speaker I/O with sounddevice (PortAudio, MIT) — FR-VOI-001.

- ``Microphone``: 16 kHz mono int16 input stream; the PortAudio callback thread only copies the
  block and hands it to the core loop with ``call_soon_threadsafe`` (never blocks). Closing it
  turns the Windows microphone indicator off (kill switch, FR-VOI-009).
- ``Player``: streaming int16 output; :meth:`stop` aborts playback immediately (barge-in, Stop).
- Devices are listed from one host API (MME by default: it resamples, so 16 kHz always works).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

log = logging.getLogger(__name__)

RATE = 16000
BLOCK = 512  # 32 ms: one VAD frame


@dataclass(frozen=True)
class Device:
    index: int
    name: str
    inputs: int
    outputs: int
    default_input: bool = False
    default_output: bool = False


def list_devices() -> list[Device]:
    import sounddevice as sd

    try:
        devices = sd.query_devices()
        api = sd.default.hostapi if sd.default.hostapi >= 0 else 0
        din, dout = sd.default.device
    except Exception as exc:  # PortAudio missing or no audio service
        log.warning("cannot list audio devices: %s", exc)
        return []
    out = []
    for i, d in enumerate(devices):
        if d["hostapi"] != api:
            continue
        name = d["name"]
        if "Sound Mapper" in name or "Primary Sound" in name:
            continue  # "default device" aliases
        out.append(Device(i, name, d["max_input_channels"], d["max_output_channels"],
                          i == din, i == dout))  # fmt: skip
    return out


def find_device(name: str | None, *, kind: str) -> int | None:
    """Index of the device whose name matches (devices renumber when plugged in or out)."""
    if not name:
        return None
    for d in list_devices():
        if d.name == name and (d.inputs if kind == "input" else d.outputs) > 0:
            return d.index
    return None


def level_dbfs(pcm: np.ndarray) -> float:
    if pcm.size == 0:
        return -90.0
    rms = float(np.sqrt(np.mean(np.square(pcm.astype(np.float32) / 32768.0))))
    return max(-90.0, 20 * np.log10(rms)) if rms > 0 else -90.0


class Microphone:
    def __init__(self, loop: asyncio.AbstractEventLoop, on_block: Callable[[np.ndarray], None]):
        self._loop = loop
        self._on_block = on_block
        self._stream = None
        self.error: str | None = None

    @property
    def open(self) -> bool:
        return self._stream is not None

    def start(self, device: int | None) -> None:
        import sounddevice as sd

        if self._stream is not None:
            return

        def callback(indata, _frames, _time, status) -> None:  # PortAudio thread
            if status.input_overflow:
                log.debug("microphone overflow")
            block = np.frombuffer(bytes(indata), dtype=np.int16).copy()
            with contextlib.suppress(RuntimeError):  # loop closed during shutdown
                self._loop.call_soon_threadsafe(self._on_block, block)

        stream = sd.RawInputStream(
            samplerate=RATE, blocksize=BLOCK, channels=1, dtype="int16", device=device,
            callback=callback,
        )  # fmt: skip
        stream.start()
        self._stream = stream

    def stop(self) -> None:
        stream, self._stream = self._stream, None
        if stream is not None:
            try:
                stream.abort()
                stream.close()
            except Exception:
                log.exception("closing the microphone failed")


class Player:
    """Streaming playback of int16 mono audio. ``feed`` from the loop; ``finish`` marks the
    end; ``wait`` returns when everything played (or :meth:`stop` was called)."""

    def __init__(self, device: int | None = None) -> None:
        self.device = device
        self._buf = bytearray()
        self._lock = threading.Lock()
        self._finished = False
        self._stream = None
        self._done = threading.Event()
        self.rate = 0

    def start(self, rate: int) -> None:
        import sounddevice as sd

        self.rate = rate
        self._done.clear()

        def callback(outdata, frames, _time, _status) -> None:
            need = frames * 2
            with self._lock:
                chunk = bytes(self._buf[:need])
                del self._buf[:need]
                finished = self._finished and not self._buf
            outdata[: len(chunk)] = chunk
            if len(chunk) < need:
                outdata[len(chunk) :] = b"\x00" * (need - len(chunk))
                if finished:
                    raise sd.CallbackStop

        self._stream = sd.RawOutputStream(
            samplerate=rate, channels=1, dtype="int16", device=self.device, callback=callback,
            finished_callback=self._done.set, blocksize=1024,
        )  # fmt: skip
        self._stream.start()

    def feed(self, pcm: bytes) -> None:
        with self._lock:
            self._buf.extend(pcm)

    def finish(self) -> None:
        with self._lock:
            self._finished = True

    async def wait(self) -> None:
        await asyncio.to_thread(self._done.wait)
        self._close()

    def stop(self) -> None:
        """Stop now (< 50 ms): drop what is queued and abort the stream."""
        with self._lock:
            self._buf.clear()
            self._finished = True
        stream = self._stream
        if stream is not None:
            try:
                stream.abort()
            except Exception:
                log.debug("abort failed", exc_info=True)
        self._done.set()
        self._close()

    def _close(self) -> None:
        stream, self._stream = self._stream, None
        if stream is not None:
            try:
                stream.close()
            except Exception:
                log.debug("close failed", exc_info=True)

"""STT client (FR-VOI-003): talks to the faster-whisper worker process.

- The worker starts on first use (or :meth:`start`) through the ProcessSupervisor (Job Object,
  below-normal priority, no window) and stays up while voice is enabled.
- One request at a time; each has a timeout. If the worker dies or hangs it is killed and
  restarted; after ``MAX_RESTARTS`` crashes within ``RESTART_WINDOW_S`` the client gives up and
  reports *unavailable* until :meth:`reset` (docs/14 §8).
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from jarvis.contracts.errors import ErrorCode, JarvisError
from jarvis.core.launch import helper_argv
from jarvis.core.procs import ProcessSupervisor

log = logging.getLogger(__name__)

MAX_RESTARTS = 3
RESTART_WINDOW_S = 300.0


@dataclass
class Transcript:
    text: str
    language: str | None
    language_probability: float = 0.0
    audio_s: float = 0.0
    elapsed_s: float = 0.0
    load_s: float = 0.0
    segments: list[dict[str, Any]] = field(default_factory=list)


class RestartPolicy:
    """Allows ``limit`` restarts within ``window_s``; pure, testable."""

    def __init__(self, limit: int = MAX_RESTARTS, window_s: float = RESTART_WINDOW_S) -> None:
        self.limit = limit
        self.window_s = window_s
        self._crashes: deque[float] = deque()

    def crashed(self, now: float) -> bool:
        """Record a crash; returns True if another restart is allowed."""
        self._crashes.append(now)
        while self._crashes and now - self._crashes[0] > self.window_s:
            self._crashes.popleft()
        return len(self._crashes) <= self.limit

    def reset(self) -> None:
        self._crashes.clear()


def encode_request(op: str, **fields: Any) -> bytes:
    return (json.dumps({"op": op, **fields}, ensure_ascii=False) + "\n").encode("utf-8")


def decode_reply(line: bytes) -> dict[str, Any]:
    try:
        data = json.loads(line.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise JarvisError.of(ErrorCode.EXTERNAL, f"Speech worker sent bad data: {exc}") from None
    if not isinstance(data, dict):
        raise JarvisError.of(ErrorCode.EXTERNAL, "Speech worker sent bad data.")
    return data


class STTClient:
    def __init__(
        self,
        procs: ProcessSupervisor,
        *,
        threads: int = 4,
        python: str | None = None,
        timeout_s: float = 120.0,
    ) -> None:
        self.procs = procs
        self.threads = threads
        self.python = python  # None: this installation's own worker (core.launch)
        self.timeout_s = timeout_s
        self.policy = RestartPolicy()
        self._proc: asyncio.subprocess.Process | None = None
        self._stderr: asyncio.Task[None] | None = None
        self._lock = asyncio.Lock()
        self.failed = False
        self.last: Transcript | None = None

    @property
    def running(self) -> bool:
        return self._proc is not None and self._proc.returncode is None

    async def start(self) -> None:
        if self.running:
            return
        self._proc = await self.procs.start_pipe(
            helper_argv("jarvis.integrations.stt_worker", python=self.python),
            env_overrides={"PYTHONIOENCODING": "utf-8", "HF_HUB_OFFLINE": "1"},
        )
        self._stderr = asyncio.create_task(self._drain(self._proc))

    @staticmethod
    async def _drain(proc: asyncio.subprocess.Process) -> None:
        assert proc.stderr is not None
        while True:
            raw = await proc.stderr.readline()
            if not raw:
                return
            log.debug("stt worker: %s", raw.decode("utf-8", "replace").rstrip())

    async def stop(self) -> None:
        proc, self._proc = self._proc, None
        if proc is not None:
            if proc.returncode is None and proc.stdin is not None:
                try:
                    proc.stdin.write(encode_request("quit"))
                    await proc.stdin.drain()
                    await asyncio.wait_for(proc.wait(), 2.0)
                except (TimeoutError, ConnectionError, OSError):
                    pass
            await self.procs.stop_pipe(proc)
        if self._stderr is not None:
            self._stderr.cancel()

    def reset(self) -> None:
        self.failed = False
        self.policy.reset()

    async def _request(self, payload: bytes, timeout: float) -> dict[str, Any]:
        if self.failed:
            raise JarvisError.of(
                ErrorCode.UNAVAILABLE, "Speech recognition stopped after repeated crashes.",
                hint="Turn voice off and on again on the Voice page.",
            )  # fmt: skip
        async with self._lock:
            if self._proc is not None and self._proc.returncode is not None:
                # died between requests (crash, killed, out of memory): counts as a crash
                log.warning("speech worker exited with code %s", self._proc.returncode)
                await self.stop()
                if not self.policy.crashed(time.monotonic()):
                    self.failed = True
                    raise JarvisError.of(
                        ErrorCode.UNAVAILABLE,
                        "Speech recognition keeps failing and was stopped.",
                        hint="Details are in the log file.",
                    )
            for _attempt in range(2):
                await self.start()
                proc = self._proc
                assert proc is not None and proc.stdin is not None and proc.stdout is not None
                try:
                    proc.stdin.write(payload)
                    await proc.stdin.drain()
                    line = await asyncio.wait_for(proc.stdout.readline(), timeout)
                    if not line:
                        raise ConnectionError("worker exited")
                    return decode_reply(line)
                except asyncio.CancelledError:
                    # the worker is still busy with this request; its late reply would be read
                    # as the answer to the next one, so stop it (not counted as a crash)
                    await asyncio.shield(self.stop())
                    raise
                except (TimeoutError, ConnectionError, OSError) as exc:
                    log.warning("speech worker failed: %s", type(exc).__name__)
                    await self.stop()
                    if not self.policy.crashed(time.monotonic()):
                        self.failed = True
                        raise JarvisError.of(
                            ErrorCode.UNAVAILABLE,
                            "Speech recognition keeps failing and was stopped.",
                            hint="Details are in the log file.",
                        ) from None
                    if isinstance(exc, TimeoutError):
                        raise JarvisError.of(
                            ErrorCode.TIMEOUT, "Speech recognition took too long.", retryable=True
                        ) from None
            raise JarvisError.of(ErrorCode.UNAVAILABLE, "Speech recognition is not responding.")

    async def ping(self) -> dict[str, Any]:
        return await self._request(encode_request("ping"), 30.0)

    async def preload(self, model_dir: Path) -> float:
        reply = await self._request(
            encode_request("load", model_dir=str(model_dir), threads=self.threads), 180.0
        )
        if not reply.get("ok"):
            raise JarvisError.of(
                ErrorCode.EXTERNAL, f"Speech model did not load: {reply.get('error')}"
            )
        return float(reply.get("load_s", 0.0))

    async def transcribe(
        self,
        pcm16: bytes,
        model_dir: Path,
        language: str | None = None,
        sample_rate: int = 16000,
        *,
        timestamps: bool = False,
        vad: bool = False,
    ) -> Transcript:
        if sample_rate != 16000:
            raise JarvisError.of(ErrorCode.VALIDATION, "Speech recognition needs 16 kHz audio.")
        reply = await self._request(
            encode_request(
                "transcribe",
                audio=base64.b64encode(pcm16).decode("ascii"),
                model_dir=str(model_dir),
                language=language,
                threads=self.threads,
                timestamps=timestamps,
                vad=vad,
            ),
            self.timeout_s,
        )
        if not reply.get("ok"):
            raise JarvisError.of(
                ErrorCode.EXTERNAL, f"Speech recognition failed: {reply.get('error')}"
            )
        t = Transcript(
            text=reply.get("text", ""),
            language=reply.get("language"),
            language_probability=float(reply.get("language_probability", 0.0)),
            audio_s=float(reply.get("audio_s", 0.0)),
            elapsed_s=float(reply.get("elapsed_s", 0.0)),
            load_s=float(reply.get("load_s", 0.0)),
            segments=reply.get("segments", []),
        )
        self.last = t
        return t

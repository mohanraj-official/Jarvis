"""Ollama server lifecycle (FR-BRN-003).

States: ``not_installed | stopped | starting | running | error``.
- If a server already answers on the configured loopback address (e.g. the Ollama tray app),
  JARVIS uses it as **external** and never stops it.
- Otherwise, if ``models.manage_ollama`` is on, JARVIS starts a **managed** ``ollama serve``
  via the ProcessSupervisor (Job Object, below-normal priority) with privacy and resource
  settings, health-checks it, and restarts it with back-off (max 3 in 5 min, NFR-REL-004).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import time
from collections import deque
from pathlib import Path
from typing import Protocol
from urllib.parse import urlparse

from jarvis.contracts.errors import ErrorCode, JarvisError
from jarvis.contracts.llm import ProviderHealth
from jarvis.core.config import ModelSettings
from jarvis.core.externals import ExternalsRegistry
from jarvis.core.procs import ManagedProcess, ProcessSupervisor

log = logging.getLogger(__name__)
SERVICE_NAME = "ollama"
START_TIMEOUT_S = 25.0
WATCH_INTERVAL_S = 30.0
MAX_RESTARTS = 3
RESTART_WINDOW_S = 300.0


class HealthProvider(Protocol):
    async def health(self) -> ProviderHealth: ...


def managed_models_dir(settings: ModelSettings, default_dir: Path) -> Path:
    if settings.models_dir:
        return Path(settings.models_dir)
    env = os.environ.get("OLLAMA_MODELS")
    return Path(env) if env else default_dir / "ollama"


class OllamaRuntime:
    def __init__(
        self,
        provider: HealthProvider,
        procs: ProcessSupervisor,
        externals: ExternalsRegistry,
        settings: ModelSettings,
        default_models_dir: Path,
    ) -> None:
        self.provider = provider
        self.procs = procs
        self.externals = externals
        self.settings = settings
        self.default_models_dir = default_models_dir
        self._managed: ManagedProcess | None = None
        self._state = "stopped"
        self._restarts: deque[float] = deque()
        self._lock = asyncio.Lock()
        self._watch_task: asyncio.Task[None] | None = None
        self.version: str | None = None
        # Device-selection lines printed by a managed server (which CPU/GPU it uses).
        self.device_info: list[str] = []

    @property
    def managed(self) -> bool:
        return self._managed is not None and self._managed.running

    async def status(self) -> ProviderHealth:
        health = await self.provider.health()
        if health.status == "running":
            self.version = health.version
            return health.model_copy(update={"managed": self.managed})
        if self._state == "starting":
            return ProviderHealth(provider="ollama", status="starting", managed=True)
        info = await self.externals.detect("ollama")
        if not info.found:
            return ProviderHealth(
                provider="ollama",
                status="not_installed",
                detail="Ollama is not installed. Install it with: "
                "winget install --id Ollama.Ollama -e",
            )
        return ProviderHealth(
            provider="ollama",
            status="stopped",
            version=info.version,
            detail="Ollama is installed but not running.",
        )

    def _env(self) -> dict[str, str]:
        host = urlparse(self.settings.provider_url)
        env = {
            "OLLAMA_HOST": f"{host.hostname}:{host.port or 11434}",
            "OLLAMA_MODELS": str(managed_models_dir(self.settings, self.default_models_dir)),
            "OLLAMA_NO_CLOUD": "1",  # privacy: no remote inference / web search
            "OLLAMA_NUM_PARALLEL": "1",
            "OLLAMA_MAX_LOADED_MODELS": "1",
            "OLLAMA_KEEP_ALIVE": self.settings.keep_alive,
        }
        if self.settings.igpu:
            env["OLLAMA_IGPU_ENABLE"] = "1"
        return env

    async def start(self) -> ProviderHealth:
        """Ensure a server is reachable, starting a managed one if needed and allowed."""
        async with self._lock:
            current = await self.status()
            if current.status in ("running", "not_installed"):
                if current.status == "not_installed":
                    raise JarvisError.of(ErrorCode.UNAVAILABLE, current.detail)
                return current
            if not self.settings.manage_ollama:
                raise JarvisError.of(
                    ErrorCode.UNAVAILABLE,
                    "Ollama is not running and automatic start is turned off.",
                    hint="Start the Ollama app, or enable automatic start in Models settings.",
                )
            info = await self.externals.detect("ollama")
            models_dir = Path(self._env()["OLLAMA_MODELS"])
            await asyncio.to_thread(models_dir.mkdir, parents=True, exist_ok=True)
            self._state = "starting"
            try:
                self._managed = await self.procs.start_service(
                    SERVICE_NAME,
                    [info.path or "ollama", "serve"],
                    env_overrides=self._env(),
                    priority="below_normal",
                    on_line=self._on_server_line,
                )
                deadline = time.monotonic() + START_TIMEOUT_S
                while time.monotonic() < deadline:
                    health = await self.provider.health()
                    if health.status == "running":
                        self.version = health.version
                        log.info(
                            "managed ollama started",
                            extra={"pid": self._managed.pid, "models_dir": str(models_dir)},
                        )
                        self._state = "running"
                        return health.model_copy(update={"managed": True})
                    if not self._managed.running:
                        break
                    await asyncio.sleep(0.25)
            finally:
                if self._state == "starting":
                    self._state = "error"
            await self.procs.stop_service(SERVICE_NAME)
            self._managed = None
            raise JarvisError.of(
                ErrorCode.EXTERNAL,
                "Ollama did not start.",
                hint="Another program may be using port 11434, or Ollama's installation "
                "is damaged. See the log.",
                retryable=True,
            )

    def _on_server_line(self, _stream: str, line: str) -> None:
        if "inference compute" in line or "dropping integrated GPU" in line:
            self.device_info.append(
                line[line.find("msg=") :][:300] if "msg=" in line else line[:300]
            )
            log.info("ollama device: %s", line[:300])
        else:
            log.debug("ollama: %s", line[:300])

    async def stop(self) -> None:
        """Stop the server only if JARVIS started it."""
        if self._watch_task is not None:
            self._watch_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._watch_task
            self._watch_task = None
        if self._managed is not None:
            await self.procs.stop_service(SERVICE_NAME)
            self._managed = None
            self._state = "stopped"

    def start_watchdog(self) -> None:
        if self._watch_task is None:
            self._watch_task = asyncio.create_task(self._watch(), name="ollama-watchdog")

    async def _watch(self) -> None:
        while True:
            await asyncio.sleep(WATCH_INTERVAL_S)
            if self._managed is None or self._managed.running:
                continue
            now = time.monotonic()
            while self._restarts and now - self._restarts[0] > RESTART_WINDOW_S:
                self._restarts.popleft()
            if len(self._restarts) >= MAX_RESTARTS:
                log.error("managed ollama keeps crashing; giving up until restarted manually")
                self._managed = None
                self._state = "error"
                continue
            self._restarts.append(now)
            log.warning("managed ollama exited; restarting")
            self._managed = None
            with contextlib.suppress(JarvisError):
                await self.start()

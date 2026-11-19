"""Experimental: does Ollama's integrated-GPU (Vulkan) mode help on this laptop? (Phase 3)

Starts a *temporary* second Ollama server on 127.0.0.1:11435 that shares the model folder,
with OLLAMA_IGPU_ENABLE=1, runs the standard JARVIS benchmark for one model there, prints the
result next to the CPU benchmark stored in the JARVIS database, and stops the server.
Nothing is changed permanently. Results go to a temporary database, not the JARVIS one.

Usage:  uv run python scripts/igpu_experiment.py qwen3:1.7b
"""

from __future__ import annotations

import asyncio
import json
import sys
import tempfile
from pathlib import Path

from jarvis.brain.catalog import load_catalog
from jarvis.brain.model_manager import ModelManager
from jarvis.brain.providers.ollama import OllamaProvider
from jarvis.core.capabilities import CapabilityRegistry
from jarvis.core.config import ModelSettings, SettingsStore
from jarvis.core.events import EventBus
from jarvis.core.externals import ExternalsRegistry
from jarvis.core.paths import resolve_paths
from jarvis.core.procs import ProcessSupervisor
from jarvis.data import migrate
from jarvis.data.db import Database
from jarvis.data.repos.models import ModelRepository
from jarvis.integrations.ollama_runtime import OllamaRuntime
from jarvis.tasks.manager import TaskManager

PORT = 11435


async def main(tag: str) -> int:
    paths = resolve_paths().ensure()
    real_store = SettingsStore(paths.settings_file)
    real = real_store.load()
    tmp = Path(tempfile.mkdtemp(prefix="jarvis-igpu-"))
    store = SettingsStore(tmp / "settings.toml")
    store.load()
    url = f"http://127.0.0.1:{PORT}"
    store.update(
        {"models": {"provider_url": url, "models_dir": real.models.models_dir, "igpu": True}}
    )
    ms: ModelSettings = store.current.models
    procs = ProcessSupervisor()
    provider = OllamaProvider(url)
    runtime = OllamaRuntime(provider, procs, ExternalsRegistry(procs), ms, paths.models)
    migrate.migrate(tmp / "x.db", tmp / "b")
    db = Database(tmp / "x.db")
    await db.open()
    bus = EventBus()
    tasks = TaskManager(bus, None)
    await tasks.start()
    mm = ModelManager(provider, runtime, load_catalog(paths.config / "model_catalog.toml"),
                      ModelRepository(db), tasks, store, CapabilityRegistry(bus), bus, paths.models)  # fmt: skip
    main_provider = OllamaProvider(real.models.provider_url)
    try:
        for m in await main_provider.loaded():  # free RAM held by the everyday server
            await main_provider.unload(m.name)
        health = await runtime.start()
        print(f"temporary iGPU server: Ollama {health.version} on {url}", flush=True)
        result = await mm.run_benchmark(tag)
        cpu_db = Database(paths.database_file)
        await cpu_db.open()
        cpu = (await ModelRepository(cpu_db).all()).get(tag, {}).get("benchmark")
        await cpu_db.close()
        report = {
            "model": tag,
            "igpu": {k: result.model_dump()[k] for k in ("load_ms", "first_token_ms", "tokens_per_second", "prompt_tokens_per_second", "peak_rss_mb")},
            "cpu": None if cpu is None else {k: cpu.model_dump()[k] for k in ("load_ms", "first_token_ms", "tokens_per_second", "prompt_tokens_per_second", "peak_rss_mb")},
        }  # fmt: skip
        log = Path.home() / "AppData" / "Local" / "Ollama" / "server.log"
        report["server_device_lines"] = runtime.device_info
        print(json.dumps(report, indent=2), flush=True)
        print(
            f"(device selection details for a managed server are in JARVIS's log; Ollama app log: {log})"
        )
    finally:
        await runtime.stop()
        await provider.aclose()
        await main_provider.aclose()
        await tasks.shutdown()
        await db.close()
        await procs.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "qwen3:1.7b")))

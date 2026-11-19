"""Command-line access to the ModelManager (same code path as the Models page).

Usage:
  uv run python scripts/model_tool.py status
  uv run python scripts/model_tool.py pull qwen3:4b [qwen3:1.7b ...]   # one at a time
  uv run python scripts/model_tool.py bench qwen3:4b [...]             # writes results to the DB
  uv run python scripts/model_tool.py profile balanced qwen3:4b
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time

from jarvis.core.config import SettingsStore
from jarvis.core.events import EventBus
from jarvis.core.logging import setup_logging
from jarvis.core.paths import resolve_paths
from jarvis.services import build_services


async def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=["status", "pull", "bench", "profile"])
    ap.add_argument("args", nargs="*")
    a = ap.parse_args(argv)

    paths = resolve_paths().ensure()
    store = SettingsStore(paths.settings_file)
    settings = store.load()
    setup_logging(paths.log_file, "INFO", console=False)
    bus = EventBus()
    bus.attach_loop(asyncio.get_running_loop())
    services = await build_services(paths, settings, bus, store, start_engine=False)
    mm = services.models
    last = {"t": 0.0}

    def on_task(ev) -> None:
        p = ev.payload
        if p.get("kind", "").startswith("model.") and time.monotonic() - last["t"] > 3:
            last["t"] = time.monotonic()
            frac = p.get("progress")
            print(
                f"  {p['title']}: {'' if frac is None else f'{frac:.0%} '}{p.get('progress_message') or ''}",
                flush=True,
            )

    bus.subscribe("task.updated", on_task)
    try:
        if a.command == "status":
            state = await mm.refresh()
            print(json.dumps({
                "engine": state.health.model_dump(),
                "profiles": state.profiles,
                "models_dir": state.models_dir or "set in the Ollama app (external server)",
                "installed": [m.tag for m in state.models if m.installed],
            }, indent=2))  # fmt: skip
        elif a.command == "pull":
            for tag in a.args:
                t0 = time.monotonic()
                print(f"Downloading {tag} …", flush=True)
                snap = await (await mm.download(tag)).wait()
                print(f"{tag}: {snap.status.value} in {time.monotonic() - t0:.0f} s"
                      + (f" ({snap.error.message})" if snap.error else f" {snap.result}"), flush=True)  # fmt: skip
                if snap.error:
                    return 1
        elif a.command == "bench":
            for tag in a.args:
                print(f"Benchmarking {tag} …", flush=True)
                snap = await (await mm.benchmark(tag)).wait()
                if snap.error:
                    print(f"{tag}: {snap.status.value} ({snap.error.message})")
                    return 1
                print(json.dumps(snap.result, indent=2, default=str), flush=True)
        elif a.command == "profile":
            profile, tag = a.args
            state = await mm.set_profile(profile, tag)  # type: ignore[arg-type]
            print(json.dumps(state.profiles, indent=2))
    finally:
        await services.close()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))

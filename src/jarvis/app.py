"""Application bootstrap (docs/08 §8).

``python -m jarvis`` starts the desktop app (Phase 2). ``--headless`` runs only the core
(used by the self-test and scripts).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import sys
import threading
from pathlib import Path

from jarvis import __version__
from jarvis.contracts.errors import JarvisError
from jarvis.core.config import SettingsStore
from jarvis.core.crash import console_crash_message, install_crash_handlers
from jarvis.core.events import EventBus
from jarvis.core.logging import setup_logging, shutdown_logging
from jarvis.core.paths import resolve_paths
from jarvis.core.runtime import CoreRuntime

log = logging.getLogger("jarvis.app")


def _parse(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="jarvis", description="JARVIS personal AI assistant")
    p.add_argument("--headless", action="store_true", help="run the core without the desktop UI")
    p.add_argument("--selftest", action="store_true", help="run the foundation self-test and exit")
    p.add_argument("--minimized", action="store_true", help="start in the system tray")
    p.add_argument("--version", action="version", version=f"JARVIS {__version__}")
    p.add_argument("--instance", default=None, help=argparse.SUPPRESS)  # tests only
    # --selftest writes its JSON here too: a windowed packaged build has no console to print to
    p.add_argument("--report", default=None, help=argparse.SUPPRESS)
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse(argv)
    if args.selftest and not args.headless:
        print("--selftest requires --headless", file=sys.stderr)
        return 2

    paths = resolve_paths().ensure()

    if not args.headless:
        from jarvis.ui.application import run_gui

        return run_gui(paths, args.instance, args.minimized)

    # Imported lazily: pywin32 is only needed once we actually start.
    from jarvis.core.single_instance import SingleInstance

    name = args.instance
    if args.selftest and name is None:
        # A self-test checks its own data folder. With the app's lock it handed off to an open
        # JARVIS window and exited 0 having tested nothing (found 2026-11-27, release smoke test
        # while the installed app was open).
        name = "selftest-" + hashlib.sha256(str(paths.root).lower().encode()).hexdigest()[:12]
    instance = SingleInstance(name)
    if not instance.acquire():
        if args.selftest:
            print("Another self-test is using this data folder.", file=sys.stderr, flush=True)
            return 3
        delivered = instance.notify_primary()
        print(
            "JARVIS is already running" + (" - asked it to come forward." if delivered else "."),
            flush=True,
        )
        return 0

    store = SettingsStore(paths.settings_file)
    settings = store.load()
    setup_logging(paths.log_file, settings.logging.level, console=not args.selftest)
    install_crash_handlers(console_crash_message)
    log.info("JARVIS %s starting", __version__, extra={"mode": paths.mode, "root": str(paths.root)})
    if store.load_warning:
        log.warning(store.load_warning)

    bus = EventBus()
    runtime = CoreRuntime(bus, io_workers=settings.runtime.io_workers)
    exit_code = 0
    try:
        runtime.start()
        from jarvis.services import build_services

        try:
            services = runtime.call(
                build_services(paths, settings, bus, store, start_engine=not args.selftest),
                timeout=60,
            )
        except JarvisError as exc:
            print(f"JARVIS could not start: {exc.info.message}", file=sys.stderr)
            if exc.info.hint:
                print(exc.info.hint, file=sys.stderr)
            return 1
        runtime.add_shutdown_hook("services", services.close)
        instance.serve(lambda: log.info("focus requested by a second instance"))

        if args.selftest:
            from jarvis.selftest import run_selftest

            summary = runtime.call(run_selftest(services), timeout=60)
            summary["paths"] = {"mode": paths.mode, "root": str(paths.root),
                                "resources": str(paths.resources)}  # fmt: skip
            summary["version"] = __version__
            text = json.dumps(summary, indent=2)
            print(text)
            if args.report:
                Path(args.report).write_text(text, encoding="utf-8")
            exit_code = 0 if summary["ok"] else 1
        else:
            print("JARVIS core running headless. Press Ctrl+C to stop.", flush=True)
            stop = threading.Event()
            try:
                while not stop.wait(0.5):
                    pass
            except KeyboardInterrupt:
                pass
    finally:
        clean = runtime.stop(timeout=settings.runtime.shutdown_timeout_s + 5)
        instance.release()
        log.info("JARVIS stopped", extra={"clean": clean})
        shutdown_logging()
    return exit_code

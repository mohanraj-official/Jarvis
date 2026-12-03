"""CoreRuntime, single-instance guard, crash handling and the CLI entry point."""

from __future__ import annotations

import asyncio
import json
import logging
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

import pytest

from jarvis.contracts.events import Event
from jarvis.core import crash
from jarvis.core.events import EventBus
from jarvis.core.paths import AppPaths
from jarvis.core.procs import kill_tree_sync
from jarvis.core.runtime import CoreRuntime, RuntimeNotRunningError
from jarvis.core.single_instance import SingleInstance

pytestmark = pytest.mark.integration
PY = sys.executable


# -- CoreRuntime ------------------------------------------------------------------------
def test_runtime_start_submit_stop() -> None:
    bus = EventBus()
    rt = CoreRuntime(bus)
    rt.start()
    try:

        async def where() -> tuple[int, bool]:
            return threading.get_ident(), asyncio.get_running_loop() is rt.loop

        tid, same_loop = rt.call(where())
        assert tid != threading.get_ident() and same_loop
        got: list[str] = []
        done = threading.Event()

        def handler(e: Event) -> None:
            got.append(threading.current_thread().name)
            done.set()

        bus.subscribe("ping", handler)
        bus.publish("ping")  # from the test thread -> delivered on the core thread
        assert done.wait(2)
        assert got == ["jarvis-core"]
    finally:
        t0 = time.monotonic()
        assert rt.stop(timeout=5)
        assert time.monotonic() - t0 < 5
    with pytest.raises(RuntimeNotRunningError):
        rt.submit(asyncio.sleep(0))


def test_shutdown_hooks_run_in_reverse_and_tasks_are_cancelled() -> None:
    rt = CoreRuntime(EventBus())
    rt.start()
    order: list[str] = []
    cancelled = threading.Event()

    async def hook(name: str) -> None:
        order.append(name)

    async def forever() -> None:
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            cancelled.set()
            raise

    rt.add_shutdown_hook("first", lambda: hook("first"))
    rt.add_shutdown_hook("second", lambda: hook("second"))
    rt.submit(forever())
    time.sleep(0.05)
    assert rt.stop(timeout=5)
    assert order == ["second", "first"]
    assert cancelled.is_set()


def test_call_from_core_thread_is_refused() -> None:
    rt = CoreRuntime(EventBus())
    rt.start()
    try:

        async def nested() -> None:
            with pytest.raises(RuntimeError):
                rt.call(asyncio.sleep(0))

        rt.call(nested())
    finally:
        rt.stop()


def test_loop_exception_handler_publishes_app_state() -> None:
    bus = EventBus()
    rt = CoreRuntime(bus)
    rt.start()
    got = threading.Event()
    bus.subscribe("app.state", lambda e: got.set() if e.payload["state"] == "error" else None)
    try:
        rt.loop.call_soon_threadsafe(
            rt.loop.call_exception_handler, {"message": "boom", "exception": RuntimeError("x")}
        )
        assert got.wait(2)
    finally:
        rt.stop()


# -- single instance ------------------------------------------------------------------
def test_single_instance_and_focus_message() -> None:
    name = f"test-{uuid.uuid4().hex}"
    primary = SingleInstance(name)
    assert primary.acquire()
    focused = threading.Event()
    primary.serve(focused.set)
    try:
        secondary = SingleInstance(name)
        assert not secondary.acquire()
        assert secondary.notify_primary()
        assert focused.wait(3)
    finally:
        primary.release()
    again = SingleInstance(name)
    assert again.acquire()  # released mutex can be re-acquired
    again.release()


def test_pipe_ignores_other_messages() -> None:
    import win32file

    name = f"test-{uuid.uuid4().hex}"
    primary = SingleInstance(name)
    assert primary.acquire()
    focused = threading.Event()
    primary.serve(focused.set)
    try:
        time.sleep(0.1)
        h = win32file.CreateFile(primary.pipe_name, 0x40000000, 0, None, 3, 0, None)
        win32file.WriteFile(h, b"run calc.exe")
        h.Close()
        assert not focused.wait(0.5)
    finally:
        primary.release()


# -- crash handling ---------------------------------------------------------------------
def test_thread_crash_is_logged_with_trace_id(caplog: pytest.LogCaptureFixture) -> None:
    old_sys, old_thread = sys.excepthook, threading.excepthook
    seen: list[str] = []
    crash.install_crash_handlers(lambda trace_id, _exc: seen.append(trace_id))
    try:
        with caplog.at_level(logging.CRITICAL, logger="jarvis.crash"):
            t = threading.Thread(target=lambda: 1 / 0, name="worker-x")
            t.start()
            t.join()
    finally:
        sys.excepthook, threading.excepthook = old_sys, old_thread
    assert seen and len(seen[0]) == 12
    record = next(r for r in caplog.records if r.name == "jarvis.crash")
    assert "worker-x" in record.getMessage() and record.trace_id == seen[0]


# -- CLI --------------------------------------------------------------------------------
def _run_cli(
    args: list[str], env: dict[str, str], timeout: float = 60
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [PY, "-m", "jarvis", *args],
        capture_output=True,
        text=True,
        env=env,
        timeout=timeout,
        check=False,
    )


def test_selftest_passes_and_is_fast(child_env: dict[str, str]) -> None:
    t0 = time.monotonic()
    res = _run_cli(["--headless", "--selftest", "--instance", uuid.uuid4().hex], child_env)
    elapsed = time.monotonic() - t0
    assert res.returncode == 0, res.stderr
    summary = json.loads(res.stdout)
    assert summary["ok"] is True
    assert summary["mode"] == "override"
    assert summary["checks"]["cancel_subprocess"]["child_alive_after_cancel"] is False
    assert elapsed < 10
    home = Path(child_env["JARVIS_HOME"])
    assert (home / "data" / "jarvis.db").exists()
    assert (home / "data" / "settings.toml").exists()
    log_lines = (home / "logs" / "jarvis.log").read_text(encoding="utf-8").splitlines()
    assert any(json.loads(line)["msg"] == "JARVIS stopped" for line in log_lines)


def test_selftest_runs_while_the_app_is_open(child_env: dict[str, str]) -> None:
    """The app's lock is held (as by an open JARVIS window); a self-test of another data folder
    must still run, not hand off to the window and exit 0 having tested nothing."""
    app_lock = SingleInstance()  # the default lock an installed app holds
    held = app_lock.acquire()
    try:
        res = _run_cli(["--headless", "--selftest"], child_env)
        assert res.returncode == 0, res.stderr
        assert "already running" not in res.stdout
        assert json.loads(res.stdout)["ok"] is True
    finally:
        if held:
            app_lock.release()


def test_selftest_requires_headless(child_env: dict[str, str]) -> None:
    res = _run_cli(["--selftest"], child_env)
    assert res.returncode == 2
    assert "--selftest requires --headless" in res.stderr


def test_second_instance_exits_zero(child_env: dict[str, str]) -> None:
    instance = uuid.uuid4().hex
    primary = subprocess.Popen(
        [PY, "-m", "jarvis", "--headless", "--instance", instance],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        env=child_env,
    )
    # Guard: never let a missing line hang the suite.
    watchdog = threading.Timer(30, lambda: kill_tree_sync(primary.pid))
    watchdog.start()
    try:
        line = primary.stdout.readline()
        assert "running headless" in line
        res = _run_cli(["--headless", "--instance", instance], child_env, timeout=20)
        assert res.returncode == 0
        assert "already running" in res.stdout
        assert "asked it to come forward" in res.stdout
        log_text = (Path(child_env["JARVIS_HOME"]) / "logs" / "jarvis.log").read_text("utf-8")
        assert "focus requested by a second instance" in log_text
    finally:
        watchdog.cancel()
        kill_tree_sync(primary.pid)  # the venv launcher starts the real interpreter as a child
        primary.wait(10)


def test_corrupt_settings_still_start(child_env: dict[str, str], paths: AppPaths) -> None:
    home = Path(child_env["JARVIS_HOME"])
    (home / "data").mkdir(parents=True, exist_ok=True)
    (home / "data" / "settings.toml").write_text("[[[ broken", encoding="utf-8")
    res = _run_cli(["--headless", "--selftest", "--instance", uuid.uuid4().hex], child_env)
    assert res.returncode == 0, res.stderr
    assert list((home / "data").glob("settings.toml.bak-*"))

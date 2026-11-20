"""Start-up, idle memory and shutdown of the real desktop app (NFR-PERF-002, NFR-PERF-004,
NFR-REL-005, SC-18). Prints the measured values for docs/REPORT_RELEASE_READINESS.md."""

from __future__ import annotations

import time
from pathlib import Path

import psutil
import pytest
import win32con
import win32gui
from app_process import launch, session_locked

pytestmark = [pytest.mark.live_desktop, pytest.mark.timing, pytest.mark.slow]


def test_cold_start_idle_and_clean_shutdown(tmp_path: Path) -> None:
    if session_locked():
        pytest.skip("the Windows session is locked")
    with launch(tmp_path) as app:
        ready = app.wait_ready()
        ui_ms = next(r.get("ms") for r in app.log() if r.get("msg") == "UI ready")
        time.sleep(5)  # let start-up work settle
        proc = app.proc
        rss_mb = proc.memory_info().rss / 2**20
        threads = proc.num_threads()
        kids_before = [c.pid for c in proc.children(recursive=True)]
        main = app.windows().get("JARVIS")
        assert main, app.windows()
        t0 = time.perf_counter()
        win32gui.PostMessage(main, win32con.WM_CLOSE, 0, 0)  # close_to_tray off: same as Quit
        code = app.launcher.wait(20)
        shutdown_s = time.perf_counter() - t0
        left = [p for p in kids_before if psutil.pid_exists(p)]
        msgs = [r.get("msg") for r in app.log()]
        print(f"\nPERF startup: process -> UI ready {ready:.2f} s (UI build {ui_ms} ms); idle RSS "
              f"{rss_mb:.0f} MB, {threads} threads; shutdown {shutdown_s:.2f} s, exit {code}, "
              f"children left {left}")  # fmt: skip
    assert ready <= 3.0, f"cold start {ready:.2f} s (NFR-PERF-002: ≤ 3 s)"
    assert rss_mb <= 400, f"idle RSS {rss_mb:.0f} MB (NFR-PERF-004: ≤ 400 MB)"
    assert code == 0 and shutdown_s <= 10, (code, shutdown_s)  # NFR-REL-005
    assert not left, f"child processes left running: {left}"
    assert "JARVIS stopped" in msgs

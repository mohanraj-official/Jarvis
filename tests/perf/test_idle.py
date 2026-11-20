"""Idle CPU of the real desktop app over 60 s, no wake word (NFR-PERF-005: < 1 %)."""

from __future__ import annotations

import time
from pathlib import Path

import psutil
import pytest
from app_process import launch, session_locked

pytestmark = [pytest.mark.live_desktop, pytest.mark.timing, pytest.mark.slow]


def test_idle_cpu_over_60_seconds(tmp_path: Path) -> None:
    if session_locked():
        pytest.skip("the Windows session is locked")
    with launch(tmp_path, "--minimized") as app:
        app.wait_ready()
        time.sleep(10)  # start-up work (model refresh, first paint) settles
        proc = app.proc
        cpu0 = sum(proc.cpu_times()[:2])
        t0 = time.perf_counter()
        threads, handles = [], []
        for _ in range(12):
            time.sleep(5)
            threads.append(proc.num_threads())
            handles.append(proc.num_handles())
        busy = sum(proc.cpu_times()[:2]) - cpu0
        wall = time.perf_counter() - t0
        pct = busy / wall / (psutil.cpu_count() or 1) * 100
        print(f"\nPERF idle: {pct:.2f} % of the processor over {wall:.0f} s "
              f"({busy:.2f} CPU-s); threads {min(threads)}–{max(threads)}, handles "
              f"{min(handles)}–{max(handles)}")  # fmt: skip
    assert pct < 1.0, f"idle CPU {pct:.2f} % (NFR-PERF-005: < 1 %)"
    assert max(threads) - min(threads) <= 3 and max(handles) - min(handles) <= 50
